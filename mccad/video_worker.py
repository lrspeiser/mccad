"""Process video in a time-limited engine worker, with signed artifacts on success."""

import json
import sys
from pathlib import Path

from .packages import save
from .video import VideoInspect, VideoTrack, path


def run(root, kind):
    try:
        import cv2 as cv
    except ImportError as exc:
        raise ValueError("Install Outpace's tracking extra") from exc
    from .video_frames import inspect, probe

    cv.setNumThreads(1)
    cv.setRNGSeed(23)

    def data(key):
        return json.loads((root / (key + ".json")).read_bytes())

    cfg = (VideoInspect if kind == "inspect" else VideoTrack).model_validate(data("request"))
    p = path(cfg.clip)
    if kind == "replay":
        from .video_render import render

        summary = render(
            root, p, cfg, data("info"), data("observations"), data("diagnosis"), data("edit")
        )
    else:
        info = probe(p, cfg.long_edge)
        if kind == "inspect":
            summary = inspect(root, p, info, cfg)
        else:
            from .video_events import diagnose
            from .video_events import summary as digest
            from .video_tracks import measure

            records = measure(p, info, cfg)
            result = diagnose(cfg, info, records)
            if cfg.cad:
                from .video_cad import check

                result["cad"] = check(cfg.cad, records, info, root)
            save(root, "diagnosis.json", result)
            save(root, "info.json", info)
            (root / "observations.json").write_text(
                json.dumps(records, separators=(",", ":"), allow_nan=False)
            )
            summary = digest(result) | {"info": info}
    save(root, "summary.json", summary)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        run(folder, sys.argv[2])
    except ValueError as exc:
        save(folder, "invalid.json", {"detail": str(exc)})
