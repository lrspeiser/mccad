"""Read the KiCad items Outpace uses and preserve unknown source text through placement edits."""

import json
import math
import re
from dataclasses import dataclass, field

TOKEN = re.compile(r'\s+|[()]|"(?:[^"\\]|\\.)*"|[^()"\s]+')
LAYERS = {"F.Cu", "B.Cu"}
ITEMS = {"gr_line", "gr_arc", "gr_rect", "gr_circle", "gr_poly"}


@dataclass
class Node:
    start: int
    end: int = 0
    tokens: list[str] = field(default_factory=list)
    children: list = field(default_factory=list)

    @property
    def kind(self):
        return self.tokens[0] if self.tokens else ""

    @property
    def args(self):
        return self.tokens[1:]

    def all(self, kind):
        return [node for node in self.children if node.kind == kind]

    def one(self, kind):
        return next((node for node in self.children if node.kind == kind), None)

    def value(self, kind, default=None):
        item = self.one(kind)
        return item.args[0] if item and item.args else default


def parse(text, expected):
    stack, roots = [], []
    cursor = 0
    for match in TOKEN.finditer(text):
        if match.start() != cursor:
            raise ValueError("Invalid KiCad token or quoted string")
        cursor = match.end()
        token = match.group()
        if token.isspace():
            continue
        if token == "(":
            node = Node(match.start())
            (stack[-1].children if stack else roots).append(node)
            stack.append(node)
            if len(stack) > 48:
                raise ValueError("KiCad expressions exceed the supported nesting")
        elif token == ")" and stack:
            stack.pop().end = cursor
        elif stack and token != ")":
            stack[-1].tokens.append(json.loads(token) if token.startswith('"') else token)
        else:
            raise ValueError("Unexpected token in KiCad file")
    if cursor != len(text) or stack or len(roots) != 1 or roots[0].kind != expected:
        raise ValueError(f"Expected one complete {expected} expression")
    return roots[0]


def numeric(values, count):
    if len(values) < count:
        raise ValueError("Missing KiCad coordinate")
    result = [float(value) for value in values[:count]]
    if any(not math.isfinite(x) or abs(x) > 100_000 for x in result):
        raise ValueError("Nonfinite or unbounded KiCad coordinate")
    return result


def xy(row, kind):
    node = row.one(kind)
    if not node:
        raise ValueError(f"Missing KiCad {kind} coordinate")
    return numeric(node.args, 2)


def rotate(point, angle):
    dx, dy = point
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return [c * dx + s * dy, -s * dx + c * dy]


def world(local, origin, angle):
    return [round(p + d, 7) for p, d in zip(origin, rotate(local, angle), strict=True)]


def identity(part):
    props = {p.args[0].casefold(): p.args[1] for p in part.all("property") if len(p.args) >= 2}
    for p in part.all("fp_text"):
        if len(p.args) >= 2:
            props.setdefault(p.args[0], p.args[1])
    return props.get("reference"), props.get("value", "")


def model(root):
    thickness = float(root.one("general").value("thickness", 0)) if root.one("general") else 0
    if not 0.1 <= thickness <= 25:
        raise ValueError("Board thickness is missing or outside 0.1–25 mm")
    nets = {row.args[0]: row.args[1] for row in root.all("net") if len(row.args) == 2}

    def net(row):
        link = row.one("net")
        if not link or not link.args or link.args == ["0"]:
            return None
        return link.args[-1] if len(link.args) == 2 else nets.get(link.args[0], link.args[0])

    components, drills, edges = {}, [], []
    for part in root.all("footprint"):
        ref, value = identity(part)
        if not ref or ref in components or not re.fullmatch(r"[a-zA-Z0-9_.+-]{1,48}", ref):
            raise ValueError("PCB footprints need distinct references")
        position = xy(part, "at")
        at = part.one("at")
        angle = numeric(at.args[2:], 1)[0] if len(at.args) > 2 else 0.0
        layer = part.value("layer")
        if layer not in LAYERS:
            raise ValueError(f"Unsupported footprint layer for {ref}")
        pads = []
        for pad in part.all("pad"):
            if len(pad.args) < 3:
                raise ValueError(f"Malformed pad on {ref}")
            number, pad_type, shape = pad.args[:3]
            local = xy(pad, "at")
            center = world(local, position, angle)
            row = {
                "pin": number,
                "type": pad_type,
                "shape": shape,
                "at_mm": center,
                "net": net(pad),
            }
            pads.append(row)
            hole = pad.one("drill")
            if hole:
                oval = hole.args and hole.args[0] == "oval"
                sizes = numeric(hole.args[1:] if oval else hole.args, 2 if oval else 1)
                if min(sizes) <= 0:
                    raise ValueError(f"Invalid drill on {ref}")
                orientation = pad.one("at").args[2:]
                pad_angle = numeric(orientation, 1)[0] if orientation else angle
                shifted = (
                    world(xy(hole, "offset"), center, pad_angle) if hole.one("offset") else center
                )
                drills.append(
                    {
                        "ref": ref,
                        "pin": number,
                        "at_mm": shifted,
                        "size_mm": sizes,
                        "angle_deg": pad_angle,
                        "plated": pad_type != "np_thru_hole",
                    }
                )
        components[ref] = {
            "ref": ref,
            "library": part.args[0],
            "value": value,
            "at_mm": position,
            "angle_deg": angle,
            "layer": layer,
            "pads": pads,
            "has_model_reference": bool(part.one("model")),
        }
        if (attributes := part.one("attr")) and "exclude_from_bom" in attributes.args:
            components[ref]["exclude_from_bom"] = True
    for hole in root.all("via"):
        layers = hole.one("layers")
        # Blind and buried vias are copper structures and do not drill through the whole board.
        if not layers or set(layers.args) != LAYERS:
            continue
        size = numeric(hole.one("drill").args, 1)
        if size[0] <= 0:
            raise ValueError("Invalid through-via drill")
        drills.append(
            {
                "ref": "via",
                "pin": "",
                "at_mm": xy(hole, "at"),
                "size_mm": size,
                "angle_deg": 0.0,
                "plated": True,
            }
        )
    for row in root.children:
        if row.value("layer") != "Edge.Cuts":
            continue
        if row.kind not in ITEMS:
            raise ValueError(f"Unsupported Edge.Cuts item: {row.kind}")
        if row.kind == "gr_poly":
            points = [numeric(pt.args, 2) for pt in row.one("pts").all("xy")]
        else:
            fields = (
                ("center", "end")
                if row.kind == "gr_circle"
                else ("start", "mid", "end")
                if row.kind == "gr_arc"
                else ("start", "end")
            )
            points = [xy(row, key) for key in fields]
        edges.append({"kind": row.kind, "points": points})
    if not edges or len(edges) > 4000 or len(components) > 1500 or len(drills) > 5000:
        raise ValueError(
            "Board needs a closed outline and must be within the supported geometry budget"
        )
    tracks = [
        {
            "start": xy(row, "start"),
            "end": xy(row, "end"),
            "net": net(row),
            "layer": row.value("layer"),
            "width_mm": float(row.value("width", 0)),
        }
        for row in root.all("segment")
    ]
    return {
        "version": root.value("version"),
        "thickness_mm": thickness,
        "outline": edges,
        "drills": drills,
        "components": components,
        "segments": tracks,
        "nets": sorted(
            set(nets.values())
            | {pad["net"] for row in components.values() for pad in row["pads"] if pad["net"]}
        ),
    }


def connectivity(board):
    return {
        ref: sorted((pad["pin"], pad["net"] or "") for pad in row["pads"])
        for ref, row in board["components"].items()
    }


def move_footprint(text, root, board, ref, position):
    component = board["components"].get(ref)
    if not component or component["layer"] != "F.Cu":
        raise ValueError("Select a front-side footprint for translation")
    footprint = next(row for row in root.all("footprint") if identity(row)[0] == ref)
    if "locked" in footprint.args or footprint.one("locked"):
        raise ValueError(f"Footprint {ref} is locked")
    if (
        root.all("arc")
        or root.all("zone")
        or root.all("via")
        or root.all("group")
        or any(pad["type"] != "smd" for pad in component["pads"])
    ):
        raise ValueError(
            "Translation requires a front-side SMD footprint on a board with simple straight traces"
        )
    delta = [target - old for target, old in zip(position, component["at_mm"], strict=True)]
    if math.hypot(*delta) < 1e-6:
        raise ValueError("Choose a changed footprint position")

    def coord_row(node, coords):
        tail = " " + " ".join(node.args[2:]) if len(node.args) > 2 else ""
        return node.start, node.end, f"({node.kind} {coords[0]:.7f} {coords[1]:.7f}{tail})"

    edits = [coord_row(footprint.one("at"), position)]
    attached, net_pads = set(), {}
    for pad in component["pads"]:
        if pad["net"]:
            net_pads.setdefault(pad["net"], []).append(pad)
    for track, node in zip(board["segments"], root.all("segment"), strict=True):
        for key in ("start", "end"):
            match = [
                pad
                for pad in net_pads.get(track["net"], [])
                if math.dist(pad["at_mm"], track[key]) < 1e-5
            ]
            if len(match) > 1:
                raise ValueError(f"Ambiguous trace endpoint at {ref}")
            if match:
                edits.append(
                    coord_row(
                        node.one(key), [a + b for a, b in zip(track[key], delta, strict=True)]
                    )
                )
                attached.add(match[0]["pin"])
    routed = {track["net"] for track in board["segments"]}
    if any(pad["pin"] not in attached for net in routed & net_pads.keys() for pad in net_pads[net]):
        raise ValueError(
            "Routed pads require explicit trace endpoints at their centers before translation"
        )
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text, len(edits) - 1
