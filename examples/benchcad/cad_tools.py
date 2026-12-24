"""Opt-in local experiment. Never register code execution on the desktop or shared server."""

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from mcp.server.fastmcp import FastMCP, Image
from mcp.types import TextContent

HERE = Path(__file__).resolve().parent
CALLS = 24
SECONDS = 900


def execute(work, program):
    if sys.platform != "darwin" or sys.prefix == sys.base_prefix:
        raise RuntimeError("Use a dedicated macOS venv and sandbox-exec")
    argv = [
        "/usr/bin/sandbox-exec",
        "-D",
        "BASE=" + sys.base_prefix,
        "-D",
        "VENV=" + sys.prefix,
        "-D",
        "WORK=" + str(work.resolve()),
        "-f",
        str(HERE / "worker.sb"),
        sys.executable,
        "-IBu",
        "-c",
        "import resource,sys;resource.setrlimit(resource.RLIMIT_FSIZE,(134217728,134217728));sys.path.insert(0,'.');import sitecustomize;exec(compile(sys.stdin.read(),'<cad>','exec'))",
    ]
    with tempfile.TemporaryFile() as fp:
        run = subprocess.run(
            argv,
            cwd=work,
            env={
                "PATH": "/usr/bin:/bin",
                "HOME": str(work),
                "TMPDIR": str(work),
                "OPENBLAS_NUM_THREADS": "1",
                "OMP_NUM_THREADS": "1",
                "VECLIB_MAXIMUM_THREADS": "1",
            },
            input=program.encode(),
            stdout=fp,
            stderr=subprocess.STDOUT,
            timeout=75,
            check=False,
        )
        size = fp.tell()
        fp.seek(max(0, size - 13000))
        return run.returncode, fp.read().decode(errors="replace")


def safe_file(work, name, limit=30000000):
    p = work / name
    if (
        not p.resolve().is_relative_to(work.resolve())
        or not p.is_file()
        or p.stat().st_size > limit
    ):
        raise ValueError("Expected a regular trial file of limited size")
    return p


def save_attempt(work, dest, answer, assembly):
    dest.mkdir()
    (dest / "answer.py").write_text(answer)
    if assembly:
        for rel in [
            Path("submission/assembly/instances.json"),
            *[p.relative_to(work) for p in (work / "submission/parts").glob("*.step")],
        ]:
            p = safe_file(work, rel)
            (dest / rel.parent).mkdir(exist_ok=True, parents=True)
            shutil.copyfile(p, dest / rel)
    else:
        shutil.copyfile(safe_file(work, "final.step"), dest / "final.step")


def review(folder, assembly):
    """Use the actual Outpace OCCT geometry checks and three-view board."""
    import cadquery as cq
    import numpy as np

    from mccad.brief_worker import through_bores
    from mccad.solids import collisions, extents
    from mccad.step_board import raster

    if assembly:
        from envs.common.submission import assembly_of, parse

        sub = parse(folder / "submission")
        bodies = {part.name: part.obj.val() for part in assembly_of(sub).children}
    else:
        bodies = {
            "part": cq.Compound.makeCompound(
                cq.importers.importStep(str(folder / "final.step")).vals()
            )
        }
    all_bodies = cq.Compound.makeCompound(list(bodies.values()))
    bounds = extents(all_bodies)
    data = {
        "bounds_mm": [round(x, 4) for x in bounds],
        "valid": all_bodies.isValid(),
        "solids": len(all_bodies.Solids()),
        "volume_mm3": round(all_bodies.Volume(), 3),
    }
    if assembly:
        data.update(instances=len(bodies), issues=[f.reason for f in sub.failures][:6])
        bom = json.loads((folder.parent / "source" / "bom.json").read_text())
        from collections import Counter

        counts = Counter(i.part_id for i in sub.instances)
        data["missing_or_excess"] = {
            r["part_id"]: r["quantity"] - counts[r["part_id"]]
            for r in bom["items"]
            if counts[r["part_id"]] != r["quantity"]
        }
        if (folder.parent / "verify").is_file():
            from mccad.assembly_verifier import verify

            t0 = time.monotonic()
            checks = verify(bodies)
            checks["seconds"] = round(time.monotonic() - t0, 3)
            (folder / "verification.json").write_text(json.dumps(checks))
            data["independent_check"] = checks["summary"]
        else:
            try:
                hits = sorted(collisions(bodies), key=lambda r: -r["volume_mm3"])
                data.update(
                    overlap_count=len(hits),
                    largest_overlaps_mm3=[
                        [r["a"], r["b"], round(r["volume_mm3"], 4)] for r in hits[:25]
                    ],
                )
            except (RuntimeError, ValueError, OSError, KeyError, TypeError, ArithmeticError) as err:
                data["overlap_unknown"] = str(err)
    else:
        data.update(
            faces=len(all_bodies.Faces()),
            through_bores_uv_diameter={a: through_bores(all_bodies, a) for a in "xyz"},
        )
    from mccad.design_guard import annotate, proposal, screen

    flags = []
    if not assembly:
        try:
            result = screen(all_bodies)
            flags = result["issues"]
            data = {
                "issue_review": proposal(flags),
                "flagged": flags,
                "screen_scope": result["scope"],
                **data,
                "measured_sections": result["sections"],
                "partial": result["partial"],
            }
        except (ValueError, RuntimeError, ArithmeticError, TypeError, OSError) as exc:
            data["screen_unverified"] = str(exc)[:200]
    previous = sorted(folder.parent.glob("v*/checks.json"))
    if previous:
        prior = json.loads(previous[-1].read_text())
        data["previous_save"] = {
            "version": previous[-1].parent.name,
            "flags": len(prior.get("flagged", [])),
            "overlapping_pairs": prior.get("overlap_count"),
            "volume_mm3": prior.get("volume_mm3"),
        }
    (folder / "checks.json").write_text(json.dumps(data))

    def meshes():
        for shape in bodies.values():
            v, t = shape.tessellate(0.1, 0.18)
            if t:
                yield np.array([x.toTuple() for x in v]), np.array(t)

    board = raster(bounds, meshes())
    board.save(folder / "projection.png")
    annotate(board, bounds, flags).resize((1350, 450)).save(folder / "views.png")
    return data


def inspect_parts(source):
    import cadquery as cq

    from mccad.solids import extents

    rows = {}
    for part in sorted((source / "step_files").glob("*.step")):
        body = cq.Compound.makeCompound(cq.importers.importStep(str(part)).vals())
        circles = {
            tuple(round(x, 3) for x in (*edge.arcCenter().toTuple(), edge.radius()))
            for edge in body.Edges()
            if edge.geomType() == "CIRCLE"
        }
        rows[part.stem] = [
            [round(x, 3) for x in extents(body)],
            round(body.Volume(), 3),
            sorted(circles)[:12],
        ]
    return rows


def serve(root, arm):
    mcp = FastMCP("Outpace CAD review" if arm == "outpace" else "CadQuery")
    source = root / "source"
    work = root / "work"
    assembly = (source / "bom.json").is_file()
    start = json.loads((root / "start.json").read_text())["clock"]
    calls = []
    # In the multi-client trial every client gets the same initial attachment via
    # MCP. Reading it is equivalent to the paired test's pre-attached --image.
    if (root / "attach-drawing").is_file():

        @mcp.tool(structured_output=False)
        def source_drawing():
            """Read the supplied full-resolution assembly drawing before solving."""
            if time.monotonic() - start > SECONDS:
                raise ValueError("Time limit reached.")
            image = Image(path=str(source / "drawing.png")).to_image_content()
            (root / "drawing-read").touch()
            if (root / "v00").is_dir():
                before = root / "v00"
                if not (before / "checks.json").exists():
                    review(before, True)
                report = json.loads((before / "checks.json").read_bytes())
                return [
                    image,
                    TextContent(
                        type="text",
                        text="Outpace independent check of proposal.json (mm). XZ / YZ / XY views. "
                        + json.dumps(report)[:7800],
                    ),
                    Image(path=str(before / "views.png")).to_image_content(),
                ]
            return [image]

    def record(name):
        elapsed = time.monotonic() - start
        if len(calls) >= CALLS or elapsed > SECONDS:
            raise ValueError("Time or call limit reached. End now.")
        calls.append({"name": name, "at": round(elapsed, 3)})
        (root / "calls.json").write_text(json.dumps(calls))
        return f"Call {len(calls)}/{CALLS}, {int(SECONDS - elapsed)}s remaining. "

    def run_python(
        code: str = "", save_answer: bool = False, show_png: str = "", revision_note: str = ""
    ):
        """Run Python in the CAD folder. Files persist. save_answer=true builds and submits code, replacing answer.py. With blank code it builds the existing answer.py. Running probes with save_answer=false does not submit. Set show_png to display one local PNG after running."""
        prefix = record("build" if save_answer else "probe")
        output = []
        for name in ("tools.py", "sitecustomize.py"):
            (work / name).unlink(missing_ok=True)
            shutil.copyfile(source / name, work / name)
        if save_answer:
            if not code:
                code = safe_file(work, "answer.py", 300000).read_text()
            (work / "answer.py").unlink(missing_ok=True)
            (work / "answer.py").write_text(code)
            if (work / "submission").exists():
                shutil.rmtree(work / "submission")
            (work / "final.step").unlink(missing_ok=True)
            program = code + "\nimport tools as _tools\n_tools.finish(globals())"
        else:
            program = code
        rc, log = execute(work, program)
        msg = prefix + f"Exit {rc}. " + log
        if save_answer and not rc:
            dest = root / f"v{len(calls):02d}"
            save_attempt(work, dest, code, assembly)
            if revision_note and arm == "outpace":
                (dest / "decision.txt").write_text(revision_note[:1800])
            (root / "latest").write_text(dest.name)
            (dest / "elapsed").write_text(str(time.monotonic() - start))
            msg += "\nSaved this answer. It can be revised."
            if arm == "outpace":
                try:
                    msg += (
                        "\nOutpace STEP review (mm, mm³). XZ / YZ / XY views. "
                        + json.dumps(review(dest, assembly))[:5800]
                    )
                    output.append(Image(path=str(dest / "views.png")).to_image_content())
                except (
                    RuntimeError,
                    ValueError,
                    OSError,
                    KeyError,
                    TypeError,
                    ArithmeticError,
                ) as err:
                    msg += "\nOutpace review incomplete: " + str(err)
        if show_png:
            if not show_png.lower().endswith(".png"):
                raise ValueError("Request a PNG")
            output.append(Image(path=str(safe_file(work, show_png, 10000000))).to_image_content())
        return [TextContent(type="text", text=msg), *output]

    if arm == "stock":

        def stock_call(code: str = "", save_answer: bool = False, show_png: str = ""):
            return run_python(code, save_answer, show_png)

        stock_call.__doc__ = run_python.__doc__
        mcp.tool(name="run_python", structured_output=False)(stock_call)
    else:
        run_python.__doc__ += (
            " Optional revision_note records the evidence, tradeoff or correction when saving."
        )
        mcp.tool(structured_output=False)(run_python)

        @mcp.tool(structured_output=False)
        def compare_drawing(page: str, crop: list[int], view: str, flip: bool = False):
            """Overlay latest saved STEP on a tight orthographic view. page is a supplied drawing PNG filename, crop = [left,top,right,bottom] in that file's pixels. Choose XZ, YZ or XY. flip mirrors horizontally."""
            from PIL import Image as PILImage

            from mccad.design_guard import compare_view

            msg = record("compare_drawing")
            if (
                page not in {f.name for f in source.glob("drawing*.png")}
                or not (root / "latest").is_file()
            ):
                raise ValueError("Save a model first and select one of the staged drawing PNGs")
            version = root / (root / "latest").read_text()
            with (
                PILImage.open(version / "projection.png") as board,
                PILImage.open(source / page) as drawing,
            ):
                overlay, stats = compare_view(board, drawing, crop, view, flip)
            target = version / f"overlay-{len(calls):02d}.png"
            overlay.save(target)
            target.with_suffix(".json").write_text(json.dumps(dict(stats, page=page)))
            return [
                TextContent(type="text", text=msg + json.dumps(stats)),
                Image(path=str(target)).to_image_content(),
            ]

    if arm == "outpace" and assembly:

        @mcp.tool()
        def inspect_cad() -> str:
            """Inspect supplied STEPs with Outpace. Each row is [bounds xmin ymin zmin xmax ymax zmax, volume, up to 12 circular edges [x,y,z,radius]]."""
            return record("inspect_cad") + json.dumps(inspect_parts(source))

    mcp.run()


if __name__ == "__main__":
    serve(Path(sys.argv[1]).resolve(), sys.argv[2])
