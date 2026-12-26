"""Scoped Outpace MCP tools. Only the current turn may append CAD. Marked moves isolate the local writer from the reviewer."""

import sys
from typing import Literal

from mcp.server.fastmcp import FastMCP

from .design import Edit, base, interface, parts, revise, source
from .exports import request
from .session import current, record, state


def inspect(model, query, part, skip):
    index = source(model)
    bodies = parts(model)
    rows = index["items"]
    sub = [
        r
        for r in rows
        if (not part or r["id"] == part)
        and query.lower() in (r["name"] + " " + r["id"] + " " + " ".join(r["parents"])).lower()
    ]
    bounds = [round((min if j < 3 else max)(r["box"][j] for r in rows), 4) for j in range(6)]
    result = {
        "source": model,
        "sha256": index["sha256"],
        "occurrences": len(rows),
        "bounds": bounds,
        "matches": len(sub),
        "units": "mm",
        "items": [
            [r["id"], r["name"][:80], *[round(v, 3) for v in r["box"]]]
            for r in sub[skip : skip + 28]
        ],
    }
    if part and sub:
        shape = bodies[rows.index(sub[0])]
        result["volume_mm3"] = round(shape.Volume(), 2)
        result["placement"] = sub[0]["matrix"]
        result["parent"] = sub[0]["parents"]
        circles = set()
        for e in shape.Edges():
            if e.geomType() == "CIRCLE":
                circles.add(tuple(round(v, 3) for v in (*e.arcCenter().toTuple(), e.radius())))
        result["circular_edges_xyz_radius"] = sorted(circles)[:70]
    if model == "kitbot":
        result["instructions"] = (
            "Frame around drive set 1.231. Original ground from tread occurrences. Use original coordinates for inspection only."
        )
        result["drive_reference"] = base()
        result["battery_group"] = "1.231.28 including all original bracket hardware"
    else:
        result["interface"] = interface(model)
    return result


def server_for(thread, token, mode="model"):
    turn = current(state(thread), token)
    move = turn.get("preview", {}).get("move")
    server = FastMCP("mccad")

    if mode == "apply":
        if not move:
            raise ValueError("No marked edit to apply")

        @server.tool()
        def apply_marked_move() -> dict[str, object]:
            """Build the immutable translation for this stroke once."""
            if state(thread)["active"] != turn["preview"]["parent"]:
                raise ValueError("Design changed. Mark the current revision again.")
            result = record(
                thread,
                token,
                "revise_design",
                {"edit": move["patch"], "actor": "local"},
                lambda: revise(
                    thread,
                    token,
                    Edit(**move["patch"]),
                    f"Marked battery · {move['mm']:g} mm {move['direction']}",
                ),
            )
            if result.get("passed"):
                from .exports import launch

                record(
                    thread,
                    token,
                    "export_design",
                    {"actor": "local"},
                    lambda: request(thread, token),
                )
                launch(thread)
            return result

        return server

    @server.tool()
    def inspect_cad(
        model: Literal["kitbot", "x2i", "x2", "rev"] = "kitbot",
        query: str = "",
        part: str = "",
        skip: int = 0,
    ) -> dict[str, object]:
        """Open actual cached STEP data. Search by partial name or occurrence, page in groups of 28. Items show ID, name, xyz min and max in original mm. Exact part ID adds physical B-rep measurements. x2i and x2 are WCP. rev is REV MAXSwerve."""
        return record(
            thread,
            token,
            "inspect_cad",
            {"model": model, "query": query, "part": part, "skip": skip},
            lambda: inspect(model, query, part, skip),
        )

    @server.tool()
    def revise_design(edit: Edit, why: str) -> dict[str, object]:
        """Build and check a replacement KitBot swerve frame. Patch any subset. First call must name a vendor (x2i, x2 or rev) and inherits original width, depth and battery. All values in mm. Centered frame, XY is horizontal, Z up from ground. Battery coordinates are case center XY and underside Z. Wall is tube thickness. corner_cutback is the distance in mm each tube end is set back from the theoretical outer corner, 0 means a continuous butt joint frame. A positive cutback creates an open corner joined by the module. Leave material around all mounting holes. For a vendor change reset cutback if necessary. Preserve the full 1.231.28 tray group. Check 8 mm vertical removal corridor and frame interface. Creates a new CAD iteration. Does not attach the superstructure or design battery supports."""
        return record(
            thread,
            token,
            "revise_design",
            {"edit": edit.model_dump(exclude_none=True), "why": why[:600]},
            lambda: revise(thread, token, edit, why[:600]),
        )

    @server.tool()
    def verify_mounts() -> dict[str, object]:
        """Run the exact module versus rail collision check on the active revision. Returns [corner,rail,occurrence,overlap cubic mm] and settings."""
        from .design import audit

        if move:
            from .move import review

            return record(thread, token, "verify_mounts", {}, lambda: review(thread, token))

        return record(thread, token, "verify_mounts", {}, lambda: audit(thread, token))

    @server.tool()
    def export_design() -> dict[str, object]:
        """Queue the passing revision for background STEP export and readback of the real modules, drilled frame and battery group. Call once. Report the queued status and finish your response immediately. The user gets a file when verified."""
        return record(thread, token, "export_design", {}, lambda: request(thread, token))

    if move:
        server.remove_tool("revise_design")
        server.remove_tool("export_design")
    return server


if __name__ == "__main__":
    server_for(*sys.argv[1:]).run(transport="stdio")
