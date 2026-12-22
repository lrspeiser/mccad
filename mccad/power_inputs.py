"""Local data boundary. Only the format adapter knows which logger produced the recordings."""

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from . import assembly_simulation as sim
from .power_design import read_run, study


def sources(pin):
    root = sim.inputs(pin)[0].parent
    if root.is_symlink() or not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if re.fullmatch(r"run-\d\d\.(wpilog|csv)", p.name))


def capability(pin):
    paths = sources(pin)
    plain = bool(paths and paths[0].suffix == ".csv")
    if not paths:
        return []
    return [
        {
            "engine": "power_design",
            "installed": plain or all(sim.cached_jar(m)[1] for m in sim.packages(True)),
            "available_on_host": plain
            or (sim.java() is not None and bool(sim.profile(pin).get("power_channels"))),
            "recordings": len(paths),
            "supports": "Characterize battery or power source, predict brownouts on held-out logs, model shared loads and wiring losses, optimize without cutting protected loads. Runs all recordings once. Set reserve to the exact run ID as a string (numeric match number only for WPILOG).",
        }
    ]


def decode(work, paths, profile, allowed):
    from .simulator_modules import download

    runtime = sim.java()
    if not runtime or not profile.get("power_channels"):
        raise ValueError(
            "This log format needs a reviewed channel map and JDK 17+. Alternatively use power CSVs."
        )
    jars = []
    updates = []
    for module in sim.packages(True):
        target, data = sim.cached_jar(module)
        if data is None:
            if not allowed:
                raise ValueError(
                    "Enable verified simulator downloads in Projects for the WPILOG reader."
                )
            data = download(module)
            updates.append((target, data))
        jar = work / (module.name + ".jar")
        jar.write_bytes(data)
        jars.append(str(jar))
    (work / "groups.tsv").write_text(
        "".join(
            f"{role}\t{name}\n" for role, keys in profile["power_channels"].items() for name in keys
        )
    )
    motor = profile["motor"]
    task = subprocess.run(
        [
            runtime,
            "-Xmx512m",
            "-cp",
            os.pathsep.join(jars),
            sim.ASSETS / "PowerReplay.java",
            "--series",
            str(motor["team"]),
            motor["project"],
            *[p.name for p in paths],
        ],
        env={"HOME": str(work), "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"},
        cwd=work,
        capture_output=True,
        text=True,
        timeout=100,
        check=False,
    )
    if task.returncode:
        reasons = (
            "Unexpected state vector",
            "Unexpected load channels",
            "Missing performance channel",
            "Mismatched logs",
            "Incomplete enabled samples",
            "Invalid telemetry",
            "Invalid match length",
            "Multiple enabled matches",
            "Missing enabled match identity",
            "Unknown robot, match or brownout threshold",
            "Threshold changed",
        )
        reason = next((r for r in reasons if r in task.stderr), "Invalid or incompatible file")
        raise ValueError("Telemetry import failed. " + reason)
    runs = [read_run(work / f"series-{i}.csv") for i in range(len(paths))]
    for target, data in updates:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
            f.write(data)
        os.replace(f.name, target)
    return runs, "Verified local adapter" if not updates else "Downloaded and verified adapter"


def digest(path):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 128 * 1024**2:
        raise ValueError("Invalid recording")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run(pin, config, folder, allowed, case):
    paths = sources(pin)
    if (
        not 4 <= len(paths) <= 16
        or len({p.suffix for p in paths}) != 1
        or sum(p.stat().st_size for p in paths) > 1024**3
    ):
        raise ValueError(
            "Projects → Attach test data needs 4–16 independent runs of the same format."
        )
    hashes = [digest(p) for p in paths]
    if len(set(hashes)) != len(paths):
        raise ValueError("Duplicate recordings")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for file, expected in zip(paths, hashes, strict=True):
            data = file.read_bytes()
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError("Attachments changed during import")
            (work / file.name).write_bytes(data)
            del data
        if paths[0].suffix == ".csv":
            runs = [read_run(work / p.name) for p in paths]
            install = "Built-in CSV"
        else:
            runs, install = decode(work, paths, config, allowed)
    if len({hashlib.sha256(s.values.tobytes()).digest() for s in runs}) != len(runs):
        raise ValueError("Duplicate telemetry under different identifiers")
    if case.reserve not in [s.name for s in runs]:
        raise ValueError("Choose a reserved ID from " + ", ".join(s.name for s in runs))
    (folder / "sources.json").write_text(
        json.dumps(
            {
                "runs": {r.name: h for r, h in zip(runs, hashes, strict=True)},
                "adapter": install,
                "jars": [m.sha256 for m in sim.packages(True)]
                if paths[0].suffix == ".wpilog"
                else [],
            }
        )
    )
    result = study(folder, runs, case.reserve)
    if paths != sources(pin) or hashes != [digest(p) for p in paths]:
        raise ValueError("Attachments changed during the study")
    return result | {"installation": install}
