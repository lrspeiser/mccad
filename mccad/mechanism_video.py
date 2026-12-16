"""Render measured surfaces at their STEP poses. Nothing moves except the camera."""

import math
from collections import Counter

import cv2 as cv
import numpy as np

from .assembly_assets import glb
from .assembly_edit import installed
from .experiments import upstream
from .imports import home
from .packages import save
from .roller_film import basis
from .video_frames import probe, writer
from .video_render import text

BG = (32, 21, 12)
FG = (249, 246, 234)
SOFT = (198, 175, 149)
LINE = (79, 58, 40)
GREEN = (187, 225, 46)
GOLD = (82, 187, 255)
BLUE = (250, 173, 85)
TITLES = {
    "parallel_path": "Curved row",
    "parallel_row": "Straight row",
    "coaxial_stack": "Coaxial stack",
    "shaft_in_bore": "Shaft inside bore",
    "sphere_ring": "Circular array",
}
FPS = 20


def assembly_context(source, groups, root):
    """All visible points and the anonymous GLB come from the imported triangulations."""
    doc = installed(source)
    lib = home(source) / "library"
    chosen = {k for g in groups for k in g["instances"]}
    meshes = {}
    selected = []
    other = []
    defs = {}
    rows = []
    point_budget = 1200000
    stride = max(
        1,
        math.ceil(
            sum(doc["definitions"][i["ref"]]["triangles"] for i in doc["instances"]) / point_budget
        ),
    )
    left = Counter(r["ref"] for r in doc["instances"])
    for r in doc["instances"]:
        ref = r["ref"]
        meta = doc["definitions"][ref]
        if not meta["triangles"]:
            if r["id"] in chosen:
                raise ValueError("Selected body has no display mesh")
            continue
        if ref not in meshes:
            with np.load(lib / (meta["library_ref"] + ".npz")) as z:
                meshes[ref] = z["v"][::stride].copy()
        t = np.array(r["matrix"])
        pts = meshes[ref] @ t[:3, :3].T + t[:3, 3]
        left[ref] -= 1
        if not left[ref]:
            del meshes[ref]
        if r["id"] in chosen:
            selected.append(pts)
            defs[ref] = {
                "library_ref": meta["library_ref"],
                "triangles": meta["triangles"],
                "rgba": [0.06, 0.75, 0.62, 1],
            }
            rows.append({"id": r["id"], "ref": ref, "matrix": r["matrix"], "names": ["candidate"]})
        else:
            other.append(pts)
    if len(rows) != len(chosen):
        raise ValueError("Selected bodies missing from import")
    glb(lib, {"instances": rows, "definitions": defs}, root / "assembly.glb")
    return [np.concatenate(seq) if seq else np.empty((0, 3)) for seq in (other, selected)]


def stage(title, sub, step, total):
    im = np.full((820, 1440, 3), BG, np.uint8)
    im[:90] = [43, 29, 17]
    im[90:92] = LINE
    im[735:737] = LINE
    im[126:702, 900:902] = LINE
    text(im, "Outpace", 38, 57, 33, FG, 176, True)
    text(im, "/    GEOMETRY   +   MECHANISMS", 222, 54, 21, GREEN, 480)
    text(im, "STEP     /     LABELS HIDDEN", 1040, 53, 21, SOFT, 370)
    text(im, title, 938, 178, 33, FG, 465, True)
    text(im, sub, 938, 227, 21, SOFT, 463)
    text(
        im,
        "Measured geometry only    /    No speeds or game piece supplied",
        38,
        785,
        21,
        SOFT,
        1100,
    )
    text(im, f"{step + 1:02}    /    {total:02}", 1260, 784, 20, GREEN, 140)
    return im


def stat(img, y, name, value, c=FG):
    text(img, name, 938, y, 20, SOFT, 459)
    text(img, value, 938, y + 41, 28, c, 460, True)


def context(pts, groups, summary):
    frame = stage("Assembly context", "X-ray view of CAD mesh vertices", 0, len(groups) + 1)
    stat(frame, 300, "Placed bodies", f"{summary['occurrences']:,}")
    stat(
        frame,
        408,
        "Highlighted bodies",
        str(len({v for g in groups for v in g["instances"]})),
        GREEN,
    )
    stat(frame, 516, "Selected geometric patterns", str(len(groups)))
    text(frame, "Motion and function are unverified.", 938, 667, 21, GOLD, 455)
    rot = basis(0.72, 0.5)[:2]
    total = np.vstack(pts) @ rot.T
    mid = (total.min(0) + total.max(0)) / 2
    scale = min(np.array([795, 545]) / np.maximum(np.ptp(total, axis=0), 1e-6))
    for a, color, r in zip(pts, [(141, 114, 90), GREEN], [1, 4], strict=True):
        pixels = np.int32(((a @ rot.T) - mid) * [scale, -scale] + [454, 415])
        mask = np.zeros(frame.shape[:2], np.uint8)
        mask[pixels[:, 1], pixels[:, 0]] = 255
        mask = cv.dilate(mask, np.ones((r, r), np.uint8))
        frame[mask > 0] = color
    return frame


def band_points(b):
    a = np.array(b["axis"])
    n = np.eye(3)[np.argmin(abs(a))]
    u = np.cross(a, n)
    u /= np.linalg.norm(u)
    v = np.cross(a, u)
    phi = np.linspace(0, math.tau, 49)[:, None]
    circle = (u * np.cos(phi) + v * np.sin(phi)) * b["diameter_mm"] / 2
    offset = b["length_mm"] * a / 2
    return np.array([b["center"] + circle - offset, b["center"] + circle + offset])


def metric(values):
    a, b = min(values), max(values)
    return f"{a:.2f} mm" if b - a < 0.005 else f"{a:.2f} to {b:.2f} mm"


def profile(g, index, total, centers, v, w):
    """Dimension the space between successive analytic surfaces in an axial view."""
    m = g["measurements"]
    pts = centers @ np.stack([v, w]).T
    radii = np.array([s["diameter_mm"] / 2 for s in m["surfaces"]])
    lower = (pts - radii[:, None]).min(0)
    upper = (pts + radii[:, None]).max(0)
    scale = min(np.array([767, 360]) / np.maximum(upper - lower, 1e-7))
    px = np.int32((pts - (lower + upper) / 2) * [scale, -scale] + [450, 397])
    frame = stage("Along the axes", f"Candidate {g['id']}    /    Local gaps", index, total)
    text(frame, "End view    /    Equal scale in both directions", 40, 145, 20, SOFT, 800)
    for i, (p, radius) in enumerate(zip(px, radii, strict=True)):
        r = max(1, round(radius * scale))
        cv.circle(frame, p, r, [GREEN, BLUE][i % 2], -1, cv.LINE_AA)
        cv.circle(frame, p, r, FG, 2, cv.LINE_AA)
        if r >= 14:
            text(frame, str(i + 1), int(p[0] - 6), int(p[1] + 7), 20, BG, 2 * r)
    for i, gap in enumerate(m["gap_mm"]):
        a, b = px[i : i + 2]
        vec = (b - a) / np.linalg.norm(b - a)
        p = np.int32(a + vec * radii[i] * scale)
        q = np.int32(b - vec * radii[i + 1] * scale)
        cv.line(frame, p, q, GOLD, 2, cv.LINE_AA)
        cv.circle(frame, p, 4, GOLD, -1, cv.LINE_AA)
        cv.circle(frame, q, 4, GOLD, -1, cv.LINE_AA)
        text(frame, f"{i + 1}  -  {i + 2}", 940, 306 + 48 * i, 20, SOFT, 130)
        text(frame, f"{gap:.2f} mm", 1125, 306 + 48 * i, 26, FG, 262, True)
    text(frame, "Measured between adjacent bands.", 938, 671, 21, GOLD, 453)
    text(frame, "Index order does not imply a feed direction.", 40, 690, 21, SOFT, 780)
    return frame


def view(g, index, total):
    m = g["measurements"]
    bands = m.get("surfaces", [])
    balls = m.get("spheres", [])
    kind = g["kind"]
    n = len(g["instances"])
    frame = stage(TITLES[kind], f"Candidate {g['id']}    /    {n} bodies", index, total)
    if balls:
        stat(frame, 298, "Sphere diameter", f"{m['diameter_mm']:.3f} mm", GREEN)
        stat(frame, 408, "Pitch circle", f"{m['pitch_diameter_mm']:.2f} mm")
        stat(frame, 518, "Possible interpretation", "Bearing race")
        note = "A ring alone does not prove rotation."
    elif kind == "shaft_in_bore":
        stat(
            frame,
            298,
            "Shaft  /  bore",
            f"{m['shaft_diameter_mm']:.3f}  /  {m['bore_diameter_mm']:.3f} mm",
            GREEN,
        )
        stat(frame, 408, "Diametral gap", f"{m['diametral_clearance_mm']:.4f} mm")
        stat(frame, 518, "Axial overlap", f"{m['overlap_mm']:.2f} mm")
        note = "Gold outlines the bore. Fit is local."
    else:
        stat(frame, 298, "Outside diameter", metric([r["diameter_mm"] for r in bands]), GREEN)
        stat(frame, 408, "Cylindrical span", metric([r["length_mm"] for r in bands]))
        stat(frame, 518, "Adjacent surface gaps", metric(m["gap_mm"]))
        note = "Contact and movement are unknown."
        if "matched_both_ends" in g:
            note = f"Fits at both ends on {g['matched_both_ends']} of {n} bodies."
    text(frame, note, 938, 667, 21, GOLD, 458)
    text(frame, "Analytic surfaces    /    Camera orbit", 40, 143, 19, SOFT, 809)
    text(
        frame,
        "Possible roller bank"
        if g.get("hypothesis") == "supported_roller_bank"
        else "Geometry match",
        40,
        692,
        23,
        GREEN,
        760,
    )
    rings = [band_points(r) for r in bands]
    centers = np.asarray([r["center"] for r in (balls or bands)])
    cloud = centers if balls else np.vstack(rings).reshape(-1, 3)
    mid = (cloud.max(0) + cloud.min(0)) / 2
    axis = np.array(m["axis"] if balls else bands[0]["axis"])
    v = centers[-1] - centers[0]
    if balls or kind in {"coaxial_stack", "shaft_in_bore"}:
        v = np.eye(3)[np.argmin(abs(axis))]
    v = v - (v @ axis) * axis
    v /= np.linalg.norm(v)
    w = np.cross(axis, v)
    local = np.stack([axis, v, w]) if not balls else np.stack([v, w, axis])
    for tick in range(FPS * 6):
        progress = tick / (FPS * 6 - 1)
        az = 0.55 * math.cos(progress * math.pi)
        el = 0.65 + 0.48 * math.sin(progress * math.pi)
        rot = basis(az, el) @ local
        proj = (cloud - mid) @ rot.T
        margin = m["diameter_mm"] if balls else 0
        scale = min(np.array([789, 472]) / np.maximum(np.ptp(proj[:, :2], axis=0) + margin, 1e-7))
        center = (proj[:, :2].max(0) + proj[:, :2].min(0)) / 2

        def screen(x, rot=rot, center=center, scale=scale):
            return np.int32((((x - mid) @ rot[:2].T) - center) * [scale, -scale] + [450, 410])

        im = frame.copy()
        order = np.argsort((centers - mid) @ rot[2])
        if balls:
            p = screen(centers)
            size = max(1, round(m["diameter_mm"] * scale / 2))
            for i in order:
                cv.circle(im, p[i], size, GREEN, -1, cv.LINE_AA)
                cv.circle(im, p[i], size, FG, 1, cv.LINE_AA)
        else:
            if kind == "shaft_in_bore":
                order = [0, 1]
            for i in order:
                pair = screen(rings[i])
                if not bands[i]["external"]:
                    for edge in pair:
                        cv.polylines(im, [edge], True, GOLD, 2, cv.LINE_AA)
                    for k in (0, 12, 24, 36):
                        cv.line(im, pair[0, k], pair[1, k], GOLD, 1, cv.LINE_AA)
                    continue
                color = np.array([GREEN, BLUE][i % 2])
                hull = cv.convexHull(pair.reshape(-1, 2))
                cv.fillConvexPoly(im, hull, tuple(map(int, 0.47 * color)), cv.LINE_AA)
                for j in range(48):
                    segment = rings[i][0, j : j + 2].mean(0) - rings[i][0, :-1].mean(0)
                    normal = segment / np.linalg.norm(segment)
                    if normal @ rot[2] < 0:
                        continue
                    s = 0.58 + 0.42 * max(0, normal @ (rot[2] * 0.6 + rot[1] * 0.8))
                    quad = np.array([pair[0, j], pair[0, j + 1], pair[1, j + 1], pair[1, j]])
                    cv.fillConvexPoly(im, quad, tuple(map(int, s * color)), cv.LINE_AA)
                face = pair[int(np.dot(rot[2], bands[i]["axis"]) > 0)]
                cv.fillConvexPoly(im, face, tuple(map(int, 0.55 * color)), cv.LINE_AA)
                cv.polylines(im, [hull], True, BG, 2, cv.LINE_AA)
                cv.polylines(im, [face], True, FG, 1, cv.LINE_AA)
        yield im
    if kind in {"parallel_row", "parallel_path"} and n <= 8:
        end = profile(g, index, total, centers, v, w)
        for _ in range(FPS * 4):
            yield end


def movie(cfg, root):
    meta, read = upstream(cfg.handle, {"mechanism-recognition"})
    all_groups = read("mechanisms.json")
    if max(cfg.groups) >= len(all_groups) or min(cfg.groups) < 0:
        raise ValueError("Candidate ID outside this recognition run")
    groups = [all_groups[i] for i in cfg.groups]
    if sum(len(g["instances"]) for g in groups) > 1200:
        raise ValueError("Choose at most 1200 bodies per film")
    summary = meta["summary"]
    pts = assembly_context(summary["source"], groups, root)
    first = context(pts, groups, summary)
    save(root, "selection.json", groups)
    save(
        root,
        "provenance.json",
        {"title": "Mechanism review " + ", ".join(str(i) for i in cfg.groups)},
    )
    out = root / "mechanisms.mp4"
    with writer(out, 1440, 820, FPS) as stream:
        for _ in range(3 * FPS):
            stream.write(first.tobytes())
        for i, g in enumerate(groups):
            for frame in view(g, i + 1, len(groups) + 1):
                stream.write(frame.tobytes())
    return {
        "source": summary["source"],
        "groups": cfg.groups,
        "film": probe(out, 1440),
        "scope": "Static CAD surfaces. Camera motion only. No throughput or fit validation.",
    }
