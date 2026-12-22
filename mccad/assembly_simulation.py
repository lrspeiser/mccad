"""Approved local simulation profiles for immutable imported arrangements."""

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4

from pydantic import Field

from .validation import Strict

ASSETS = Path(__file__).with_name("simulators")


class RollerCase(Strict):
    engine: Literal["roller_contact"]


class ReplayCase(Strict):
    engine: Literal["maple_motor"]


class PowerCase(Strict):
    engine: Literal["battery_sag"]


class DesignCase(Strict):
    engine: Literal["power_design"]
    reserve: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,32}$")


def pinned(pin):
    from .studio import board

    with board.board_lock(pin.thread) as directory:
        state = board.load(directory / "state.json")
        if not state or (state["sha"], state["revision"]) != (pin.sha, pin.revision):
            raise ValueError("The assembly changed. Reopen it before simulating.")
        if any(any(delta) for delta in state["offsets"].values()):
            raise ValueError(
                "The profile needs the unmodified layout. Reset or export and remap it."
            )
        key = state["source"]
        return board.source_cache(key) / "source.step" if key == "kitbot" else board.custom(key)


def profile(pin):
    path = ASSETS / (pin.sha + ".json")
    if path.is_file():
        data = json.loads(path.read_bytes())
        if data["survey"]["source"] == pin.sha:
            return data
    return {}


def inputs(pin):
    from .studio import board

    base = board.folder(pin.thread) / "simulation-inputs" / pin.sha
    return [base / (key + ".wpilog") for key in ("calibration", "holdout")]


def packages(power=False):
    return [
        SimpleNamespace(**entry)
        for entry in json.loads((ASSETS / ("power.json" if power else "maple.json")).read_bytes())
    ]


def cached_jar(module):
    from .simulator_modules import cache_dir

    path = cache_dir() / "jvm" / (module.sha256 + ".jar")
    if not path.is_symlink() and path.is_file() and path.stat().st_size <= 8_000_000:
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == module.sha256:
            return path, data
    return path, None


def java():
    try:
        check = subprocess.run(
            ["/usr/libexec/java_home"],
            check=False,
            capture_output=True,
            timeout=5,
            text=True,
            env={"PATH": "/usr/bin:/bin"},
        )
        if check.returncode == 0:
            home = Path(check.stdout.strip()) / "bin"
            if (
                home.is_absolute()
                and (home / "javac").is_file()
                and (home.parent / "release").is_file()
            ):
                import re

                version = re.search(
                    r'(?m)^JAVA_VERSION="(\d+)', (home.parent / "release").read_text()
                )
                if not version or int(version[1]) < 17:
                    return None
                return home / "java"
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def contact_ready():
    # Packaged builds load the signed vision component on first use.
    engine = ASSETS.parents[1]
    vision = (engine / "components.json").is_file() or importlib.util.find_spec("cv2") is not None
    encoder = any(
        (p / "ffmpeg").is_file()
        for p in [engine / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    )
    return vision and (encoder or shutil.which("ffmpeg") is not None)


def capabilities(pin):
    if not pin:
        return []
    config = profile(pin)
    from .power_inputs import capability

    try:
        pinned(pin)
    except ValueError:
        return []
    study = capability(pin)
    if not config:
        return study
    adapted = [
        {
            "engine": "roller_contact",
            "installed": True,
            "available_on_host": contact_ready(),
            "requires": "Outpace vision component and FFmpeg",
            "supports": "3D contact on this exact STEP profile. Compare installed rollers, reverse pulse and redesigned guides on matched starts, including four-object loads. Produces film. Screening only. May take several minutes.",
        },
        {
            "engine": "maple_motor",
            "installed": all(cached_jar(m)[1] for m in packages()),
            "available_on_host": java() is not None,
            "requires": "JDK 17+ and two WPILOGs attached via Projects",
            "version": "MapleSim 0.4.0-beta + WPILib 2026.2.1",
            "logs_attached": all(p.is_file() for p in inputs(pin)),
            "supports": f"Fit {config['motor']['channel']} voltage to speed on first match, test on second. Cannot observe object flow or prove a change works.",
        },
        {
            "engine": "battery_sag",
            "installed": all(cached_jar(m)[1] for m in packages(True)),
            "available_on_host": java() is not None,
            "requires": "JDK 17+ and two WPILOGs attached via Projects",
            "version": "WPILib BatterySim 2026.2.1",
            "logs_attached": all(p.is_file() for p in inputs(pin)),
            "supports": "Test brownout risk, battery voltage sag and advance alerts in both held-out directions. Compare WPILib current replay, a causal forecast and actual controller flags. No CAD-only prediction.",
        },
    ]
    return [adapted[0], *study] if study else adapted


def score(trials, rows):
    pairs = list(zip(trials, rows, strict=True))
    full = [t["load"] == row["passed"] for t, row in pairs]
    return {
        "cleared": sum(full),
        "passed": sum(row["passed"] for row in rows),
        "four_cleared": sum(ok for t, ok in zip(trials, full) if t["load"] == 4),
    }


def drive_description(program):
    # contact.rs starts the program clock at the first accepted passage.
    return {
        "trigger": "first accepted exit, never trial start. No exit means no reversal",
        "changes": [
            {"seconds_after_first_exit": after, "speed_multiplier": multiplier}
            for after, multiplier in program
        ],
    }


def contact(pin, config, folder):
    from .experiments import sha, upstream
    from .imports import install
    from .packages import verified_manifest
    from .roller_recovery import run_set
    from .roller_requests import RailSearch, Recovery, roller_recovery, roller_redesign
    from .roller_scene import Solver
    from .roller_studies import Survey, roller_survey

    if not contact_ready():
        raise ValueError(
            "The contact study needs FFmpeg and the Outpace vision component (tracking extra in a source checkout)."
        )
    install(pinned(pin), expected_sha=pin.sha, publish_review=False)
    survey = roller_survey(Survey(**config["survey"]))
    recovery = Recovery(handle=survey["handle"], **config["recovery"])
    pulse = roller_recovery(recovery)
    design = roller_redesign(RailSearch(handle=pulse["handle"], **config["guides"]))
    if not design["summary"]["finalists"]:
        raise ValueError("No guide cleared the static CAD check.")
    _, read = upstream(design["handle"], {"roller-redesign"})
    _, previous = upstream(pulse["handle"], {"roller-recovery"})
    scene = previous("scene.json")
    validation = read("validation.json")
    trials = validation["trials"]
    base = scene["base"]
    program = recovery.programs[0].changes
    command = {"bank": base["bank"] | {"program": program}}
    reverse = run_set(Solver(scene["surfaces"]), base, [command], trials, 2, recovery.deadline_s)[0]
    installed, guides = validation["fine"][:2]
    candidate = validation["keys"][1]
    fit = read("fit.json")["candidates"]
    check = next(x for x in fit if x["name"] == candidate["name"])
    nominal = next(x for x in check["checks"] if x["shift_mm"] == 0)
    if candidate["shift_mm"] != 0 or nominal["status"] != "clear":
        raise ValueError("Missing nominal CAD check")
    result = {}
    for name, rows in [("Installed", installed), ("Reverse", reverse), ("Guides", guides)]:
        result[name] = score(trials, rows)
        result[name]["regressed"] = sum(
            a["passed"] == t["load"] > b["passed"] for a, t, b in zip(installed, trials, rows)
        )
    root, meta, _, _ = verified_manifest(design["handle"])
    for original, filename in [
        ("redesign.mp4", "comparison.mp4"),
        (candidate["name"] + ".step", "guides.step"),
    ]:
        if sha(root / original) != meta["sha256"][original]:
            raise ValueError("Result file changed")
        (folder / filename).write_bytes((root / original).read_bytes())
    (folder / "scores.json").write_text(
        json.dumps({"trials": trials, "reverse": reverse, "installed": installed, "guides": guides})
    )
    (folder / "profile.json").write_text(json.dumps(config, indent=2))
    total = len(trials)
    return {
        "engine": "roller_contact",
        "installation": "bundled contact solver",
        "title": "Feeder comparison",
        "summary": f"{result['Guides']['cleared']} of {total} starts cleared with new guides. Simulated only.",
        "starts": total,
        "four_starts": sum(t["load"] == 4 for t in trials),
        "objects": sum(t["load"] for t in trials),
        "deadline_s": recovery.deadline_s,
        "results": result,
        "guide": candidate["name"],
        "candidates": design["summary"]["simulated_candidates"],
        "nominal_gap_mm": round(nominal["closest"]["distance_mm"], 3),
        "checked_bodies": design["summary"]["installed_bodies"],
        "invalid_solids": len(survey["summary"]["invalid_parent_solids"]),
        "rollers": survey["summary"]["measured"],
        "reverse_program": drive_description(program),
        "limits": "Profile with assumed material, speeds and selected boundaries. Matched starts, 0.5 ms step. Static fit only. Regressed counts lost successes vs installed. No physical jam counts or attachment validation.",
    }


def replay(pin, config, folder, allowed, *, power=False):
    from .simulator_modules import download

    runtime = java()
    if runtime is None:
        raise ValueError("Install a JDK 17 or newer before using this adapter.")
    motor = config["motor"]
    logs = inputs(pin)
    if not all(
        p.is_file() and not p.is_symlink() and 12 <= p.stat().st_size <= 128 * 1024**2 for p in logs
    ):
        raise ValueError("In Projects, attach two WPILOG matches for this assembly.")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        hashes = []
        for p in logs:
            data = p.read_bytes()
            if not data.startswith(b"WPILOG"):
                raise ValueError("Invalid WPILOG format")
            hashes.append(hashlib.sha256(data).hexdigest())
            (work / p.name).write_bytes(data)
        if hashes[0] == hashes[1]:
            raise ValueError("Select a different validation match")
        jars = []
        fresh = []
        for module in packages(power):
            target, data = cached_jar(module)
            if data is None:
                if not allowed:
                    raise ValueError(
                        "Enable Allow verified simulator downloads in Projects to install the selected WPILib adapter."
                    )
                data = download(module)
                fresh.append((target, data))
            jar = work / (module.name + ".jar")
            jar.write_bytes(data)
            jars.append(str(jar))
        task = subprocess.run(
            [
                runtime,
                "-Xmx256m",
                "-cp",
                os.pathsep.join(jars),
                ASSETS / ("PowerReplay.java" if power else "RollerReplay.java"),
                *[p.name for p in logs],
                motor["channel"],
                str(motor["team"]),
                motor["project"],
            ],
            env={"HOME": tmp, "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"},
            cwd=work,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if task.returncode and power:
            reasons = (
                "Unknown robot, match or brownout threshold",
                "Mismatched logs",
                "Multiple enabled matches",
                "Missing enabled match identity",
                "Unidentifiable sag",
                "Incomplete enabled samples",
                "Invalid match length",
                "Invalid telemetry",
            )
            detail = next(
                (reason for reason in reasons if reason in task.stderr),
                "Invalid or incompatible WPILOG data",
            )
            raise ValueError("Power replay failed. " + detail)
        if task.returncode:
            raise ValueError(
                "Replay failed. Check the two matches have distinct numbers, the expected team, event, project and connected motor samples."
            )
        lines = task.stdout.splitlines()
        values = json.loads(lines[-1])
        json.dumps(values, allow_nan=False)
        if hashes != [hashlib.sha256(p.read_bytes()).hexdigest() for p in logs]:
            raise ValueError("Telemetry changed. Rerun with the current attachments.")
        if power:
            from .power_study import compare

            values = compare(folder, lines[:-1], values)
        else:
            (folder / "trace.csv").write_text(
                "time_s,volts,actual_rps,predicted_rps,current_a\n" + "\n".join(lines[:-1]) + "\n"
            )
        (folder / "sources.json").write_text(
            json.dumps({"logs": hashes, "jars": [m.sha256 for m in packages(power)]})
        )
        for target, data in fresh:
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
                f.write(data)
            os.replace(f.name, target)
    if power:
        return values | {
            "installation": f"downloaded and verified {len(fresh)} jars"
            if fresh
            else "verified local cache"
        }
    return dict(
        engine="maple_motor",
        version="MapleSim 0.4.0-beta + WPILib 2026.2.1",
        installation=f"downloaded and verified {len(fresh)} jars"
        if fresh
        else "verified local cache",
        title="Motor replay",
        summary=f"{values['mae_rps']:.2f} rotations/s mean absolute error on match {values['check_match']}.",
        channel=motor["channel"],
        **values,
        limits="First-order voltage response. Held-out applied voltage drives MapleSim from rest. Enabled, connected, |V| >= 2 after 100 ms. No ball counts, jam labels, or proof of identical mechanical configuration.",
    )


def simulate(context, case):
    from .studio import board

    pin = context.placement
    config = profile(pin) if pin else {}
    if not pin or (not config and not isinstance(case, DesignCase)):
        raise ValueError("No approved simulation profile for this exact STEP.")
    pinned(pin)
    directory = board.folder(pin.thread) / "simulations"
    directory.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        folder = Path(temp)
        if isinstance(case, DesignCase):
            from .power_inputs import run as design

            result = design(pin, config, folder, context.allow_simulator_download, case)
        elif isinstance(case, ReplayCase):
            result = replay(pin, config, folder, context.allow_simulator_download)
        elif isinstance(case, PowerCase):
            result = replay(pin, config, folder, context.allow_simulator_download, power=True)
        elif isinstance(case, RollerCase):
            result = contact(pin, config, folder)
        else:
            raise TypeError("Unsupported simulation")
        pinned(pin)
        run = uuid4().hex
        result["evidence"] = run
        (folder / "result.json").write_text(
            json.dumps(result | {"source": pin.sha, "revision": pin.revision}, allow_nan=False)
        )
        folder.rename(directory / run)
        return result


def receipt(value):
    fields = [
        ("Solver", value.get("version", "3D roller contact")),
        ("Installation", value["installation"]),
    ]
    if value["engine"] == "power_design":
        from .power_design import card as design_card

        return design_card(value, fields)
    if value["engine"] == "battery_sag":
        from .power_study import card

        return card(value, fields)
    if value["engine"] == "maple_motor":
        summary = (
            f"{value['channel']} · Fit Q{value['fit_match']} → check Q{value['check_match']}\n"
            f"{value['mae_rps']:.2f} rotations/s mean absolute error at {value['mean_abs_rps']:.2f} average absolute speed.\n"
            "Motor speed only. No ball count."
        )
        fields.extend(
            [
                (
                    "Match",
                    f"Team {value['team']} · {value['event']} · {value['active_seconds']} s active",
                ),
                (
                    "Fit",
                    f"{value['fit_windows']} windows · {value['gain_rps_per_volt']} rotations/s per V · {value['time_constant_ms']} ms",
                ),
                ("Error", f"RMS {value['rmse_rps']} · peak {value['peak_error_rps']} rotations/s"),
            ]
        )
    else:
        summary = f"Cleared within {value['deadline_s']:g} s · {value['starts']} simulated starts"
        for name, data in value["results"].items():
            summary += f"\n{name}  {data['cleared']}   ·   {data['four_cleared']}/{value['four_starts']} with four"
            fields.append(
                (
                    name,
                    f"{data['passed']}/{value['objects']} through · {data['regressed']} previously clear starts failed",
                )
            )
        changes = value["reverse_program"]["changes"]
        if len(changes) == 2:
            wait, stop = [item["seconds_after_first_exit"] for item in changes]
            summary += f"\nReverse for {(stop - wait) * 1000:.0f} ms, {wait:g} s after first exit."
        fields.append(("Trigger", value["reverse_program"]["trigger"]))
        fields.append(
            (
                "Static fit",
                f"{value['guide']} · nominal {value['nominal_gap_mm']} mm · {value['invalid_solids']} invalid solids",
            )
        )
    fields.append(("Limits", value["limits"]))
    return {
        "tool": "run_simulator",
        "topic": "inline",
        "title": value["title"],
        "component": False,
        "limited": False,
        "summary": summary[:220],
        "simulationRun": value["evidence"],
        "fields": [{"label": k, "value": v} for k, v in fields],
    }
