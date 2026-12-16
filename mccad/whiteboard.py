"""Third-angle whiteboard. Coordinates are drawing pixels, not measured millimeters."""

import math
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw, ImageFont

View = Literal["front", "side", "top"]
VIEWS = {"front": "Front     X / Z", "side": "Right side     Y / Z", "top": "Top     X / Y"}
COLORS = {"blue": "#115BE0", "red": "#E23A29", "green": "#00865F"}


def project(point, origin, target, depth, extent):
    u, v = point
    if origin == "front":
        x, y, z = u, depth, extent - v
    elif origin == "side":
        x, y, z = depth, u, extent - v
    else:
        x, y, z = u, extent - v, depth
    return {"front": [x, extent - z], "side": [y, extent - z], "top": [x, extent - y]}[target]


def projections(stroke, size):
    """Projected range of any in-plane path is a segment, including boxes and ellipses."""
    if stroke.tool in {"arrow", "text"}:
        return {}
    extent = size - 1
    d = stroke.depth if stroke.depth is not None else extent / 2
    result = {}
    for view in VIEWS:
        if view == stroke.view:
            continue
        points = [project(p, stroke.view, view, d, extent) for p in stroke.points]
        if stroke.tool == "line":
            if stroke.end_depth is not None:
                points[-1] = project(stroke.points[-1], stroke.view, view, stroke.end_depth, extent)
            result[view] = points
        else:
            result[view] = [min(points), max(points)]
    return result


def validate(request):
    linked = any(s.view for s in request.strokes)
    if linked and (request.width != request.height or request.width > 1024):
        raise ValueError("Use square 64–1024 pixel panels for the linked whiteboard")
    if not linked and not any(s.tool != "text" for s in request.strokes):
        raise ValueError("Draw something to annotate first")
    labels = 0
    for s in request.strokes:
        if linked != bool(s.view):
            raise ValueError("Choose a view for every whiteboard mark")
        count = len(s.points)
        if not (count == 1 if s.tool == "text" else count >= 2 if s.tool == "pen" else count == 2):
            raise ValueError(
                "Give a text note one position, a pen a path and other shapes two ends"
            )
        if s.label:
            labels += len(s.label)
        if s.tool == "text" and not (s.label or "").strip():
            raise ValueError("Enter the text for this note")
        if s.label_at and (
            not s.label or s.label_at[0] >= request.width or s.label_at[1] >= request.height
        ):
            raise ValueError("Place the label inside the view")
        if s.tool != "text" and all(p == s.points[0] for p in s.points):
            raise ValueError("Drag to make a line")
        if any(x >= request.width or y >= request.height for x, y in s.points):
            raise ValueError("Draw inside the canvas")
        if s.end_depth is not None and (s.tool != "line" or s.depth is None):
            raise ValueError("Only a line with an initial depth can have a separate end depth")
        for depth in (s.depth, s.end_depth):
            if depth is not None and (
                not linked or depth > request.width - 1 or s.tool in {"text", "arrow"}
            ):
                raise ValueError("Keep depth inside the board")
    if labels > 6000:
        raise ValueError("Shorten whiteboard labels to 6000 characters in total")
    return linked


def font(size):
    for p in (
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(p).is_file():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size=size)


def render(request, background, linked, shape):
    w, h = request.width, request.height
    header = 44 if linked else 0
    canvas = Image.new("RGB", (background.width, h + header), "#E5F0F1")
    faces = list(VIEWS) if linked else [None]
    for i, view in enumerate(faces):
        tile = background.crop((w * i, 0, w * (i + 1), h))
        draw = ImageDraw.Draw(tile)
        if linked:
            for s in request.strokes:
                line = projections(s, w).get(view)
                if not line:
                    continue
                (x, y), (u, v) = line
                distance = math.hypot(u - x, v - y)
                if distance < 1:
                    draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill="#718898")
                else:
                    for j in range(0, math.ceil(distance), 15):
                        ends = [
                            (x + (u - x) * f, y + (v - y) * f)
                            for f in (j / distance, min(1, (j + 8) / distance))
                        ]
                        draw.line(ends, fill="#859CA8", width=2)
        for s in request.strokes:
            if s.view != view or s.tool == "text":
                continue
            points = shape(s)
            if s.tool == "arrow":
                (x, y), (u, v) = points
                angle = math.atan2(v - y, u - x)
                for delta in (-0.52, 0.52):
                    points.extend(
                        [
                            (u - 24 * math.cos(angle + delta), v - 24 * math.sin(angle + delta)),
                            (u, v),
                        ]
                    )
            if request.viewed_run:
                draw.line(points, fill="white", width=7, joint="curve")
            draw.line(points, fill=COLORS[s.color], width=4, joint="curve")
        for s in request.strokes:
            if s.view != view or not s.label:
                continue
            x, y = s.points[-1]
            a, b = s.label_at or (x, y)
            textfont = font(max(12, min(26, w // 30)))
            lines = []
            for word in s.label.split():
                if lines and draw.textlength(lines[-1] + " " + word, font=textfont) < w * 0.62:
                    lines[-1] += " " + word
                else:
                    lines.append(word)
            label = "\n".join(lines)
            box = draw.multiline_textbbox((0, 0), label, font=textfont)
            a = max(4, min(a, w - box[2] - 10))
            b = max(4, min(b, h - box[3] - 10))
            color = COLORS[s.color]
            if s.tool != "text":
                draw.line((x, y, a, b), fill=color, width=2)
            draw.rounded_rectangle(
                (a - 3, b - 3, a + box[2] + 5, b + box[3] + 5),
                radius=5,
                fill="#FFFADE",
                outline=color,
            )
            draw.multiline_text((a, b), label, font=textfont, fill="#172B35")
        if linked:
            draw.rectangle((0, 0, w - 1, h - 1), outline="#BACED0", width=2)
            ImageDraw.Draw(canvas).text(
                (w * i + 12, 8), VIEWS[view], font=font(min(22, max(9, w // 10))), fill="#12424A"
            )
        canvas.paste(tile, (i * w, header))
    return canvas


def describe(data):
    if not any(r.get("view") or r.get("label") for r in data["strokes"]):
        return {}
    rows = []
    for i, r in enumerate(data["strokes"], 1):
        xs, ys = zip(*r["points"], strict=True)
        row = {
            key: r[key]
            for key in ("view", "tool", "label", "depth", "end_depth", "color")
            if r.get(key) is not None
        }
        row.update(mark=i, bounds=[min(xs), min(ys), max(xs), max(ys)])
        if r["tool"] in ("line", "arrow"):
            row["from"], row["to"] = r["points"]
        rows.append(row)
    return {
        "panel_pixels": [data["width"], data["height"]],
        "marks": rows,
        "layout": "front X/Z, right side Y/Z, top X/Y" if rows[0].get("view") else "flat",
        "coordinates": "pixels from upper left, up is positive Z (Y in top). Depth is the omitted positive world axis. Unset depth is unknown.",
    }
