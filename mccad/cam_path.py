"""Generate the canonical straight moves consumed by simulation and postprocessing."""

from math import ceil

from .cam_inputs import PlungeBore

MAX_MOVES = 480


def program_moves(setup):
    current = setup.start_mm
    stock_top = setup.stock.max_mm[2]
    safety_z = setup.safety_height_mm
    radius = setup.tool.diameter_mm / 2
    moves = []

    def move(to, mode, operation):
        nonlocal current
        point = [round(value, 6) for value in to]
        if not any(a != b for a, b in zip(current, point, strict=True)):
            return
        if len(moves) == MAX_MOVES:
            raise ValueError(f"Setup exceeds the {MAX_MOVES}-move simulation limit")
        moves.append(
            {
                "index": len(moves) + 1,
                "operation": operation,
                "from_mm": current,
                "to_mm": point,
                "mode": mode,
            }
        )
        current = point

    def approach(x, y, op):
        move([x, current[1], safety_z], "rapid", op)
        move([x, y, safety_z], "rapid", op)

    for operation in setup.operations:
        if isinstance(operation, PlungeBore):
            x0, y0 = operation.center_mm
            raster_y = []
        else:
            x0, y0 = (round(v + radius, 6) for v in operation.min_mm)
            x1, y1 = (round(v - radius, 6) for v in operation.max_mm)
            intervals = ceil((y1 - y0) / operation.stepover_mm)
            raster_y = [
                y0 + (y1 - y0) * i / intervals for i in range(1, min(intervals, MAX_MOVES + 1))
            ]
        layers = ceil((stock_top - operation.bottom_z_mm - 1e-9) / operation.stepdown_mm)
        if layers > MAX_MOVES:
            raise ValueError(f"Operation {operation.id} exceeds the simulation depth budget")
        for layer in range(1, layers + 1):
            z = max(operation.bottom_z_mm, stock_top - operation.stepdown_mm * layer)
            approach(x0, y0, operation.id)
            move([x0, y0, z], "plunge", operation.id)
            if not isinstance(operation, PlungeBore):
                for x, y in ((x1, y0), (x1, y1), (x0, y1), (x0, y0)):
                    move([x, y, z], "feed", operation.id)
                for i, y in enumerate(raster_y):
                    move([current[0], y, z], "feed", operation.id)
                    move([x1 if i % 2 == 0 else x0, y, z], "feed", operation.id)
            move([current[0], current[1], safety_z], "rapid", operation.id)
    approach(*setup.start_mm[:2], "return_to_start")
    return moves
