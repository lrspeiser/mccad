"""Run endpoint interference checks and publish only a verified STEP revision."""

import os
import sys
import tempfile
import time

from .board import PENDING, board_lock, bodies, index_at, source_cache, updated
from .session import load, save


def moved(pieces, rows, offsets):
    import cadquery as cq

    return [
        part.moved(cq.Location(cq.Vector(*offsets[row["id"]]))) if row["id"] in offsets else part
        for row, part in zip(rows, pieces, strict=True)
    ]


def collisions(rows, before, after, offsets, selected):
    from .board import span

    boxes = [span([r], offsets) for r in rows]
    candidates = 0
    retained = []
    for i, row in enumerate(rows):
        if row["id"] not in selected:
            continue
        if not after[i].Solids() or not after[i].isValid():
            raise ValueError(
                f"Selected occurrence {row['id']} requires a valid solid for verification."
            )
        for j, other in enumerate(rows):
            if other["id"] in selected:
                continue
            a, b = boxes[i], boxes[j]
            if any(min(a[d + 3], b[d + 3]) - max(a[d], b[d]) <= 1e-6 for d in range(3)):
                continue
            candidates += 1
            if not after[j].Solids():
                raise ValueError(f"Cannot check clearance against non-solid {other['id']}.")

            def overlap(parts, i=i, j=j):
                return sum(abs(s.Volume()) for s in parts[i].intersect(parts[j]).Solids())

            volume = overlap(after)
            if volume > 0.01:
                original = overlap(before)
                if volume > original + 0.01:
                    raise ValueError(
                        f"Move blocked. {row['name']} overlaps {other['name']} ({other['id']}) by {volume:.2f} mm³. Try another destination."
                    )
                retained.append([row["id"], other["id"], round(volume, 5)])
    return {"candidate_pairs": candidates, "existing_overlaps": retained}


def write(file, rows, parts, offsets):
    import cadquery as cq

    from ..step_instances import groups_for, write_instances
    from .board import span

    leaves = []
    shapes = {}
    for row, part in zip(rows, parts, strict=True):
        ref = row["ref"]
        if ref not in shapes:
            shapes[ref] = part.located(cq.Location())
        matrix = [r[:] for r in row["matrix"]]
        for k, d in enumerate(offsets.get(row["id"], [0, 0, 0])):
            matrix[k][3] += d
        leaves.append(
            {
                "id": row["id"],
                "ref": ref,
                "matrix": matrix,
                "names": [*row["parents"], row["name"]],
                "bounds": span([row], offsets),
            }
        )
    groups = groups_for({"instances": leaves})
    write_instances(file, leaves, {ref: {} for ref in shapes}, shapes, groups)
    return leaves, shapes, groups


def run(thread, key):
    def stage(status, **extra):
        with board_lock(thread) as folder:
            path = folder / "state.json"
            state = load(path)
            job = state.get("job") or {}
            if (
                job.get("id") != key
                or job["status"] not in PENDING
                or state["revision"] != job["edit"]["parent"]
            ):
                raise InterruptedError
            job.update(status=status, **extra)
            if status == "ready":
                (folder / key / "checked.step").replace(folder / key / "assembly.step")
                state["history"].append(job.copy())
                state["revision"] += 1
                state["offsets"] = updated(state["offsets"], job["edit"])
            save(path, state)
            return folder / key, state

    try:
        dest, s = stage("checking", pid=os.getpid())
        from ..solids import extents
        from ..step_instances import verify_instances

        source = s["source"]
        index = index_at(str(source_cache(source)), s["sha"])
        parts = bodies(source, index)
        items = index["items"]
        edit = s["job"]["edit"]
        offsets = updated(s["offsets"], edit)
        chosen = set(edit["members"])
        before = moved(parts, items, s["offsets"])
        after = moved(parts, items, offsets)
        for i, row in enumerate(items):
            if row["id"] in chosen:
                a, b = extents(before[i]), extents(after[i])
                if any(abs(b[j] - a[j] - edit["delta"][j % 3]) > 1e-4 for j in range(6)):
                    raise ValueError("Computed displacement did not match the arrow.")
        checks = collisions(items, before, after, offsets, chosen)
        stage("exporting", checks=checks, checked=time.time())
        with tempfile.TemporaryDirectory(dir=dest) as scratch:
            from pathlib import Path

            file = Path(scratch) / "assembly.step"
            args = write(file, items, parts, offsets)
            stage("reading")
            result = verify_instances(file, *args)
            if result["new_invalid_ids"]:
                raise ValueError("New invalid geometry in STEP readback. Original retained.")
            file.replace(dest / "checked.step")
            stage("ready", receipt=result, finished=time.time())
    except InterruptedError:
        return
    except Exception as exc:  # noqa: BLE001 - keep the active design on any kernel or IO failure
        try:
            stage("failed", error=str(exc)[:400], finished=time.time())
        except InterruptedError:
            return


if __name__ == "__main__":
    run(*sys.argv[1:])
