"""Read and compare signed model results without launching the geometry kernel."""

import json
import math
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import Field

from .api import outputs
from .assembly_edit import Handle
from .circuit_review import Cable, PowerCase, electrical
from .engineering import metrics, screens
from .packages import publish_files, save, sha, verified_manifest
from .project_parts import Token, json_file, stored_result
from .revisions import sign
from .validation import Strict
from .viewer import ViewerCompare, difference, enqueue, viewer_compare


class Terrain(Strict):
    tire_deflection_mm: float = Field(ge=0, le=500)
    flex_mm: float = Field(ge=0, le=500)
    obstacle_mm: float = Field(ge=0, le=5000)
    crest_break_deg: float = Field(
        ge=0,
        lt=120,
        description="Total direction change at a symmetric sharp crest in the travel direction.",
    )


class Scenario(Strict):
    terrain: Terrain | None = None
    cables: list[Cable] = Field(default_factory=list, max_length=128)
    power: PowerCase | None = None


class ReviewRequest(Strict):
    handle: Handle
    baseline: Handle | None = None
    scenario: Scenario | None = None
    record: bool = False
    compare_in_viewer: bool = False
    show_wiring: bool | None = None


class LocalReview(Strict):
    run: Token
    compare_in_viewer: bool = False
    baseline: Token | None = None


def project(root, m):
    return (
        json_file(root, m, "provenance.json", {}).get("project") or m.get("project"),
        m.get("branch", "main"),
    )


def local_handle(run):
    file = outputs() / "v2" / run / "manifest.json"
    if not file.is_file():
        raise ValueError("Unknown review run")
    return run + "." + sign(run + ":" + sha(file))


def prior(root, m):
    project_id, branch = project(root, m)
    if not project_id:
        return
    base = (
        m.get("base")
        if m.get("status") == "preview"
        else json_file(root, m, "provenance.json", {}).get("parent")
    )
    selected = m.get("compared_to")
    if not selected and m.get("status") == "preview":
        # Legacy preview manifests omitted the viewed run. Confirm the original
        # turn receipt before using its suggestion, then validate the pair below.
        for receipt in (outputs() / "desktop" / "chats").glob(f"*/option-{root.name}.json"):
            try:
                if json.loads(receipt.read_bytes())["handle"] != local_handle(root.name):
                    continue
                context = json.loads((receipt.parent / "context.json").read_bytes())
                if (context.get("project"), context.get("branch", "main"), context.get("base")) == (
                    project_id,
                    branch,
                    base,
                ):
                    selected = context.get("viewed_run")
                    break
            except (OSError, ValueError, KeyError):
                continue
    if not base and not selected:
        return None
    for folder in sorted(root.parent.iterdir(), key=lambda path: path.name != selected):
        run = folder.name
        if len(run) != 32 or not all(c in "0123456789abcdef" for c in run) or run == root.name:
            continue
        path = folder / "manifest.json"
        if not path.is_file():
            continue
        try:
            before, entry = stored_result(run)
            if entry.get("iteration_phase") or project(before, entry) != (project_id, branch):
                continue
            if entry.get("status") == "preview":
                if run != selected or entry.get("base") != base:
                    continue
            elif not base or entry.get("revision") != base:
                continue
            if not {"robot.glb", "assembly.glb", "original.glb", "single.glb"}.intersection(
                entry["sha256"]
            ):
                continue
            return local_handle(run)
        except (ValueError, OSError, KeyError):
            continue


def clearance(ground, axes, case):
    if not case:
        return None
    if not ground or not axes:
        raise ValueError("Terrain checks require a measured wheel and motor datum")
    ys = [p["origin"][1] for p in axes.values()]
    span = max(ys) - min(ys)
    if span <= 0:
        raise ValueError("Missing wheelbase")
    rise = span / 2 * math.tan(math.radians(case.crest_break_deg / 2))
    available = ground["motor_floor_mm"] - case.tire_deflection_mm - case.flex_mm
    return {
        "wheelbase_mm": span,
        "crest_rise_mm": rise,
        "loaded_floor_mm": available,
        "obstacle_margin_mm": available - case.obstacle_mm,
        "crest_margin_mm": available - rise,
        "scope": "Separate obstacle and symmetric sharp crest screens. Peak rise is conservatively applied at every motor. No wheel contact simulation or dynamic qualification.",
    }


def scenario_history(run):
    folder = outputs() / "desktop" / "engineering" / run
    return sorted(folder.glob("*.json"), reverse=True)


def dimensions(read):
    # Legacy fitted assemblies predate the vendor ground report. Only use
    # model dimensions here for the change list, never to certify clearances.
    values = metrics(read)
    if (read("source.json").get("swerve") or {}).get("outfit"):
        plan = read("plan.json")
        model = plan["model"]
        placement = plan["placements"]
        part = model["occurrences"]["battery"]["part"]
        body = model["features"][model["parts"][part]["body"]]
        if body["op"] == "box":
            values.setdefault("battery_height_mm", (body["size"][2], "plan.json"))
        for label, key in (("radio_post_mm", "bridge"), ("breaker_post_mm", "switchplate")):
            values.setdefault(
                label,
                (placement[key]["origin"][2] - placement[key + "_leg_0"]["origin"][2], "plan.json"),
            )
    return values


def review(request: ReviewRequest):
    if request.compare_in_viewer and request.show_wiring is not None:
        raise ValueError("Choose comparison or wiring")
    root, m, *_ = verified_manifest(request.handle)
    read = lambda name: json_file(root, m, name, {})
    run = m["run"]
    scenario = request.scenario
    history = scenario_history(run)
    saved = None
    if scenario is None and history:
        saved = json.loads(history[0].read_bytes())["handle"]
        where, ref, *_ = verified_manifest(saved)
        record = json_file(where, ref, "scenario.json")
        if record["source"] != request.handle:
            raise ValueError("Scenario source mismatch")
        scenario = Scenario.model_validate(record["inputs"])
    if request.record and request.scenario is None:
        raise ValueError("Supply a scenario to record")
    scenario = scenario or Scenario()
    values = metrics(read)
    checked = screens(read, values)
    fit = read("vendor-fit.json")
    ground = fit.get("ground")
    terrain = clearance(ground, read("drive.json").get("axes"), scenario.terrain)
    circuits = electrical(root, m, read, scenario.cables, scenario.power)
    if circuits:
        if circuits["power"]:
            checked.extend(circuits["power"]["checks"])
        for warning in circuits["warnings"]:
            checked.append({"label": "Wiring review", "status": "unverified", "detail": warning})
    if terrain:
        for key in ("obstacle_margin_mm", "crest_margin_mm"):
            checked.append(
                {
                    "label": key.replace("_", " "),
                    "status": "passed" if terrain[key] > 0 else "failed",
                    "detail": f"{terrain[key]:.2f} mm under stated assumptions only",
                }
            )
    baseline = request.baseline or prior(root, m)
    delta = []
    change = None
    command = None
    if baseline:
        a, b, *_ = verified_manifest(baseline)
        if project(a, b) != project(root, m) or a == root:
            raise ValueError("Select distinct results on the same project branch")
        for name, label in [
            ("vendor-fit.json", "Vendor fit and motor clearance"),
            ("electrical.json", "Wiring and electrical anchors"),
            ("loads.json", "Structural calculations"),
        ]:
            if name in b["sha256"] and name not in m["sha256"]:
                checked.append(
                    {
                        "label": label,
                        "status": "unverified",
                        "detail": "Only the previous model has this evidence. Recheck the changed assembly.",
                    }
                )
        current = dimensions(read)
        old = dimensions(lambda n: json_file(a, b, n, {}))
        for k in sorted(old.keys() & current.keys()):
            x, y = old[k][0], current[k][0]
            if abs(x - y) > 1e-6:
                delta.append({"name": k, "before": x, "after": y})
        change = difference((a, b), (root, m))
        if request.compare_in_viewer:
            command = viewer_compare(
                ViewerCompare.model_validate(
                    {
                        "baseline": {"kind": "bundle", "handle": baseline},
                        "candidate": {"kind": "bundle", "handle": request.handle},
                    }
                )
            )["command"]
    elif request.compare_in_viewer:
        raise ValueError("No earlier compatible CAD result")
    if request.show_wiring is not None:
        if request.compare_in_viewer:
            raise ValueError("Compare and wire overlays are separate views")
        if request.show_wiring and not circuits:
            raise ValueError("There is no wire plan on this result")
        command = enqueue(
            "style", run=run, style={"wiring": circuits["links"] if request.show_wiring else []}
        )["command"]
    result = {
        "run": run,
        "baseline": baseline.split(".")[0] if baseline else None,
        "delta": delta,
        "difference": change,
        "checks": checked,
        "metrics": {k: v[0] for k, v in values.items()},
        "ground": ground,
        "terrain": terrain,
        "electrical": circuits,
        "command": command,
        "brief": m.get("brief_checks"),
        **{
            k: m[k]
            for k in (
                "scope",
                "removed_occurrences",
                "changed_part_ids",
                "repaired_pairs",
                "previous_checkpoint",
            )
            if k in m
        },
        "rejected": m.get("rejected"),
        "issues": m.get("issues", []),
        "scenario": scenario.model_dump(),
    }
    if request.record:
        folder = outputs() / "desktop" / "engineering" / run
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with TemporaryDirectory(dir=outputs() / "v2") as tmp:
            save(
                Path(tmp),
                "scenario.json",
                {"inputs": scenario.model_dump(), "source": request.handle},
            )
            save(Path(tmp), "engineering.json", result)
            saved = publish_files(Path(tmp), {"status": "engineering_review", "source_run": run})[
                "handle"
            ]
        name = str(time.time_ns())
        save(folder, name + ".tmp", {"handle": saved})
        (folder / (name + ".tmp")).replace(folder / (name + ".json"))
    return result | {"scenario_handle": saved}


def local_review(request):
    return review(
        ReviewRequest(
            handle=local_handle(request.run),
            baseline=local_handle(request.baseline) if request.baseline else None,
            compare_in_viewer=request.compare_in_viewer,
        )
    )
