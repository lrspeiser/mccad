"""Bounded study worker. Kernel and image libraries are optional in serving processes."""

import sys
from pathlib import Path

from .dynamic_studies import DYNAMIC_TYPES
from .experiments import _TYPES
from .packages import save


def run(root, kind):
    if kind not in {"drive-redesign", "material-identify"}:
        try:
            import cv2 as cv
        except ImportError as exc:
            raise ValueError("Install the tracking extra") from exc
        cv.setNumThreads(1)
        cv.setRNGSeed(43)
    if kind == "guide-observe":
        from .guide_observation import observe as handler
    elif kind == "guide-study":
        from .guide_trials import study as handler
    elif kind == "video-rig":
        from .rig_tracking import track as handler
    elif kind == "video-signals":
        from .signal_review import sync as handler
    elif kind == "material-identify":
        from .contact_model import identify as handler
    elif kind == "transfer-3d":
        from .spatial_transfer import compare as handler
    elif kind == "transfer-redesign":
        from .spatial_transfer import optimize as handler
    elif kind == "drive-redesign":
        from .drive_trade import search as handler
    elif kind == "stereo-reconstruct":
        from .multiview import reconstruct as handler
    cfg = (_TYPES | DYNAMIC_TYPES)[kind].model_validate_json((root / "input.json").read_bytes())
    save(root, "summary.json", handler(cfg, root))


if __name__ == "__main__":
    target = Path(sys.argv[1])
    try:
        run(target, sys.argv[2])
    except ValueError as exc:
        save(target, "invalid.json", {"detail": str(exc)})
