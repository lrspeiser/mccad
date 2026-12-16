"""Compile one offline report from completed turns, never from model claims."""

import base64
import csv
import json
import sys
from pathlib import Path


def get(p, default=None):
    return json.loads(p.read_text()) if p.exists() else default


def mm(n):
    return f"{n:.2f}".rstrip("0").rstrip(".")


def cost(u):
    if not u:
        return None
    assert u.get("cache_write_input_tokens", 0) == 0
    return (
        8 * (u["input_tokens"] - u["cached_input_tokens"])
        + 0.4 * u["cached_input_tokens"]
        + 40 * u["output_tokens"]
    ) / 1e6


def geometry(p):
    info = get(p / "geometry.json", {})
    info["meshes"] = get(p / "mesh.json", [])
    im = p / "poster.png"
    if im.exists():
        info["poster"] = "data:image/png;base64," + base64.b64encode(im.read_bytes()).decode()
    return info


def report(p, ref, asm):
    info = geometry(p)
    meta = get(p / "result.json", {})
    s = get(p / "evaluation/grade.json", {})
    usage = meta.get("usage") or {}
    saved = sorted(p.glob("v*/elapsed"))
    calls = get(p / "calls.json", [])
    info.update(
        seconds=meta.get("seconds"),
        calls=len(calls),
        saves=len(saved),
        first=float(saved[0].read_text()) if saved else None,
        **usage,
        cost=cost(usage),
        reply=meta.get("reply"),
        timed_out=meta.get("timeout"),
        score=100 * s["score"] if s.get("score") is not None else None,
        build_calls=sum(c["name"] == "build" for c in calls),
        review_s=float((p / "evaluation/seconds").read_text())
        if (p / "evaluation/seconds").exists()
        else None,
    )
    if not info.get("dims"):
        if s.get("error"):
            info["note"] = s["error"]
        return info
    info["path"] = str(p / "evaluation/model.step")
    info["answer_time"] = float((p / meta["answer"] / "elapsed").read_text())
    info["revisions"] = [{"id": f.parent.name, "seconds": float(f.read_text())} for f in saved]
    if p.name == "outpace":
        history = []
        for save in saved:
            folder = save.parent
            checks = get(folder / "checks.json", {})
            entry = folder / "decision.txt"
            history.append(
                {
                    "id": folder.name,
                    "seconds": float(save.read_text()),
                    "decision": entry.read_text() if entry.exists() else "",
                    "report": str(folder / "checks.json") if checks else "",
                    "views": str(folder / "views.png") if (folder / "views.png").exists() else "",
                    "flags": len(checks.get("flagged", [])),
                    "overlaps": checks.get("overlap_count"),
                    "overlays": [str(f) for f in sorted(folder.glob("overlay-*.png"))],
                }
            )
        info["history"] = history
    detail = []
    dims = info["aligned_dims"]
    detail.append("Aligned dimensions   " + " × ".join(map(mm, dims)) + " mm")
    detail.append(
        f"Reimport   {info['solids']} solids, {info['faces']} faces, "
        + ("valid" if info["valid"] else "invalid")
    )
    if asm:
        o = info["offsets"]
        a = s["asm_v1_detail"]
        rotations = get(p / "orientation.json", [])
        if rotations:
            top = sorted(rotations, key=lambda r: -r["gap"])
            info["max_gap"] = top[0]["gap"]
            detail.append(
                "Largest sampled part surface offsets   "
                + ", ".join(f"{r['model']}  {r['gap']:.4f} mm" for r in top[:3])
            )
        far = sum(v["mm"] > 1 for v in o)
        worst = o[0]
        info.update(
            more_than_1mm=far,
            max_center_error=worst["mm"],
            body_overlap=a["iou_full"],
            worst_part=worst["model"],
        )
        note = f"{len(o) - far}/{ref['instances']} centers within 1 mm. "
        if far:
            note += f"Largest offset {mm(worst['mm'])} mm on {worst['model'].split('_i')[0].replace('part_', 'part ')}."
        elif s["score"] < 0.999999:
            note += f"Full assembly overlap {100 * a['iou_full']:.2f}%. Check rotations and small offsets."
        else:
            note += "Full placement score."
        detail.append(
            f"{a['n_types']} of {a['n_bom_types']} part types scored. Overall voxel overlap {100 * a['iou_full']:.3f}%."
        )
        detail.append(f"Supplied part files identical   {'yes' if info['same_files'] else 'no'}")
        detail.append(
            "Overlapping pairs above 0.01 mm³   "
            + str(len(info["overlaps"]) if "overlaps" in info else "unresolved")
            + f"  ·  reference {len(ref.get('overlaps', []))}"
        )
        detail.append(
            "Largest paired center offsets   "
            + ", ".join(v["model"] + " " + mm(v["mm"]) + " mm" for v in o[:5])
        )
        detail.append(
            "Placement score by included part type\n"
            + "   ·   ".join(f"{i[5:]}  {v * 100:.1f}" for i, v in sorted(info["by_type"]))
        )
        if info.get("overlaps"):
            detail.append(
                "Largest intersections\n"
                + "\n".join(
                    f"{x['a']} × {x['b']}   {mm(x['mm3'])} mm³" for x in info["overlaps"][:4]
                )
            )
    else:
        err = max(abs(a - b) for a, b in zip(dims, ref["dims"]))
        info["max_span_error"] = err
        info["body_overlap"] = s.get("iou24")
        info["topology"] = s.get("topology")
        checks = get(p / "surface.json", [])
        if checks:
            worst = max(checks, key=lambda r: r["gap"])
            info["max_gap"] = worst["gap"]
            info["point"] = worst["point"]
            detail.append(
                f"Largest confirmed gap among sampled surface points   {worst['gap']:.4f} mm"
            )
        note = (
            "Surface match within scoring tolerance."
            if s.get("identical")
            else f"Volume {info['volume_error']:+.2f}% vs reference."
        )
        if err > 0.01:
            note += f" Largest span error {mm(err)} mm."
        else:
            note += " All spans within 0.01 mm."
        detail.append(
            f"Volume   {info['mm3']:,.2f} mm³ vs {ref['mm3']:,.2f} mm³ ({info['volume_error']:+.4f}%)"
        )
        detail.append(
            f"Aligned voxel overlap   {100 * s.get('iou24', 0):.3f}%   ·   Topology score {100 * s.get('topology', 0):.2f}"
        )
        if "topology_candidate" in s:
            ref_top = s["topology_reference"]
            t = s["topology_candidate"]
            detail.append(f"Components / tunnels / cavities   {t} vs reference {ref_top}")
            if t[1] != ref_top[1]:
                note += f" {t[1]} tunnels vs {ref_top[1]}."
        if "distance_max_mm" in (s.get("surface_identity") or {}):
            detail.append(
                f"BenchCAD surface distance, normalized check   {s['surface_identity']['distance_max_mm']:.5f} mm"
            )
    detail.append(
        f"{len(saved)} successful saves in {info['build_calls']} build calls, {len(calls)} CAD calls total."
    )
    detail.append(
        "Successful export times   "
        + ", ".join(f"{item['seconds']:.1f} s" for item in info["revisions"])
    )
    detail.append(f"Independent scoring after the turn   {info['review_s'] or 0:.1f} s")
    if usage:
        detail.append(
            f"Tokens   {usage['input_tokens'] - usage['cached_input_tokens']:,} uncached input, {usage['cached_input_tokens']:,} cached, {usage['output_tokens']:,} output"
        )
    if info["timed_out"]:
        detail.append("Reached the wall limit. No final usage from the model.")
    audit = get(Path("audit.json"), [])
    event = next((a for a in audit if a["case"] == p.parent.name and a["arm"] == p.name), None)
    if event:
        info["tool_errors"] = event["tool_errors"]
        if event["tool_errors"]:
            detail.append(
                f"Failed MCP calls within the time budget   {event['tool_errors']}. A final STEP was saved."
            )
    info.update(note=note, detail="\n".join(detail))
    return info


def main(initial):
    annotations = get(Path("notes.json"), {})
    rows = []
    flat = []
    for p in sorted(Path("runs").glob("T?-case*")):
        asm = p.name.startswith("T2")
        n = int(p.name[-3:])
        key = ("A" if asm else "P") + f"{n:02d}"
        ref = geometry(p / "reference")
        ref["note"] = (
            f"{len(ref.get('overlaps', []))} overlapping pairs above 0.01 mm³ in the reference."
            if asm
            else "Baseline geometry at the original scale. Compare the openings and internal features."
        )
        text = annotations.get(key, {})
        ref["drawing"] = str(
            Path("public")
            / ("task2" if asm else "task1")
            / "cases"
            / p.name[3:]
            / "input/drawing.pdf"
        )
        title = (
            ("Assembly " if asm else "Part ")
            + str(n)
            + "  ·  "
            + text.get(
                "name", f"{ref['instances']} pieces" if asm else f"{mm(max(ref['dims']))} mm"
            )
        )
        row = {
            "id": key,
            "title": title,
            "asm": asm,
            "reference": ref,
            "find": text.get("find", ""),
        }
        if not asm and text.get("section"):
            from detail import detail as make_section

            row["section"] = make_section(p, text["section"])
        for arm in ("stock", "outpace"):
            a = report(p / arm, ref, asm)
            if arm in text:
                a["note"] = text[arm]
            row[arm] = a
            flat.append(
                dict(
                    case=p.name,
                    workflow=arm,
                    **{
                        k: a.get(k)
                        for k in [
                            "score",
                            "first",
                            "answer_time",
                            "max_gap",
                            "seconds",
                            "cost",
                            "saves",
                            "calls",
                            "build_calls",
                            "input_tokens",
                            "cached_input_tokens",
                            "output_tokens",
                            "reasoning_output_tokens",
                            "review_s",
                            "timed_out",
                            "tool_errors",
                            "valid",
                            "body_overlap",
                            "max_span_error",
                            "volume_error",
                            "more_than_1mm",
                            "max_center_error",
                            "worst_part",
                            "note",
                        ]
                    },
                )
            )
        rows.append(row)
    with Path("measurements.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(flat[0]))
        writer.writeheader()
        writer.writerows(flat)
    payload = json.dumps(
        {
            "rows": rows,
            "canary": Path("public/task1/CANARY.txt").read_text().strip(),
            "initial": initial,
        },
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).replace("<", r"\u003c")
    template = Path(__file__).with_name("report.html").read_text()
    Path("Comparison.html").write_text(
        template.replace("__BUNDLE__", Path("viewer.min.js").read_text()).replace(
            "__DATA__", payload
        )
    )


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "P05")
