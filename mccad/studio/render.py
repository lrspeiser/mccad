"""Local Outpace worker for reproducible views of each actual CAD revision."""

import sys

import numpy as np

from ..exchange import transform
from ..kitbot.views import renderer
from .design import assembly
from .session import folder, state


def render(thread):
    directory = folder(thread)
    cache = {}
    for rev in state(thread)["revisions"]:
        target = directory / rev["path"]
        if (target / "iso.png").exists() and (target / "top.png").exists():
            continue
        actor, snap = renderer(target)
        bodies = []
        for name, shape, loc, colour in assembly(rev):
            key = (
                rev["parameters"]["vendor"]
                if name.startswith("module")
                else ("battery" if name == "battery-bay" else (name, rev["id"]))
            )
            if key not in cache:
                v, f = shape.tessellate(0.5, 0.6)
                cache[key] = np.asarray([p.toTuple() for p in v]), np.asarray(f)
            points, indices = cache[key]
            m = np.array(transform(loc))
            color = colour[1:] if name != "battery-bay" or rev["passed"] else "f1725d"
            if name.startswith("module"):
                # Separate the dark tire and lower castings from the instrumented motor stack.
                xyz = points @ m[:3, :3].T + m[:3, 3]
                mid = xyz[indices, 2].mean(1)
                for mask, c in [
                    (mid < 64, "43566c"),
                    ((mid >= 64) & (mid < 112), color),
                    (mid >= 112, "83dcd0"),
                ]:
                    if mask.any():
                        bodies.append(actor(xyz, indices[mask], c))
            else:
                bodies.append(actor(points @ m[:3, :3].T + m[:3, 3], indices, color))
        snap("top", bodies, (0, 0, 90), (0, -0.0001, 1), 795, 850, 850)
        snap("iso", bodies, (0, 0, 92), (0.72, -1.2, 1.08), 833, 1250, 940)


if __name__ == "__main__":
    if sys.argv[1] == "--catalog":
        from .catalog import generate

        generate(sys.argv[2])
    else:
        render(sys.argv[1])
