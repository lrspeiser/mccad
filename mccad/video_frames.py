"""Decode registered containers on an upright, presentation-time sample grid."""

import json
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path

import cv2 as cv
import numpy as np


def executable(name):
    for folder in [
        Path(__file__).resolve().parents[1] / "bin",
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
    ]:
        if (folder / name).is_file():
            return str(folder / name)
    if found := shutil.which(name):
        return found
    raise ValueError(f"Install {name} to process footage")


def source(p):
    # Force the local MOV demuxer. Do not resolve external tracks or playlists.
    return [
        "-protocol_whitelist",
        "file",
        "-f",
        "mov",
        "-enable_drefs",
        "0",
        "-use_absolute_path",
        "0",
        "-i",
        str(p),
    ]


def probe(p, edge):
    cmd = [
        executable("ffprobe"),
        "-v",
        "error",
        "-select_streams",
        "V:0",
        "-show_entries",
        "stream=codec_name,width,height,avg_frame_rate,duration,nb_frames,sample_aspect_ratio:stream_side_data=rotation",
        "-of",
        "json",
        *source(p),
    ]
    res = subprocess.run(cmd, check=False, capture_output=True, timeout=35)
    if res.returncode or not (tracks := json.loads(res.stdout).get("streams")):
        raise ValueError("Unreadable MOV or MP4 video stream")
    stream = tracks[0]
    x, y = stream["width"], stream["height"]
    if (
        min(x, y) < 32
        or x * y > 17000000
        or max(x, y) > 8192
        or stream["codec_name"] not in ["h264", "hevc", "vp9", "av1", "mpeg4", "prores", "mjpeg"]
    ):
        raise ValueError("Unsupported video dimensions or codec")
    if stream.get("sample_aspect_ratio", "1:1") not in ("1:1", "N/A", "0:1"):
        raise ValueError("Use square pixel footage")
    duration = float(stream.get("duration", 0))
    if not 0 < duration <= 3600:
        raise ValueError("Supply a finite clip up to an hour")
    rotation = next((s["rotation"] for s in stream.get("side_data_list", []) if "rotation" in s), 0)
    if rotation % 90:
        raise ValueError("Normalize non-orthogonal rotation before analysis")
    if rotation % 180:
        x, y = y, x
    scale = min(edge / max(x, y), 1.0)
    return {
        "width": 2 * int(x * scale / 2),
        "height": 2 * int(y * scale / 2),
        "duration_s": duration,
        "orientation_deg": rotation,
        "source_rate": stream.get("avg_frame_rate"),
        "codec": stream["codec_name"],
    }


def decoder(p, info, begin, duration, fps):
    w, h = info["width"], info["height"]
    cmd = [
        executable("ffmpeg"),
        "-nostdin",
        "-v",
        "error",
        "-threads",
        "3",
        "-filter_threads",
        "2",
        "-ss",
        str(begin),
        *source(p),
        "-map",
        "0:V:0",
        "-an",
        "-t",
        str(duration),
    ]
    return cmd + [
        "-vf",
        f"fps={fps}:start_time=0,scale={w}:{h},setsar=1",
        "-pix_fmt",
        "bgr24",
        "-f",
        "rawvideo",
        "pipe:1",
    ]


def frames(p, info, begin, duration, fps):
    cmd = decoder(p, info, begin, duration, fps)
    w, h = info["width"], info["height"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            while raw := proc.stdout.read(w * h * 3):
                if len(raw) != w * h * 3:
                    raise ValueError("Incomplete frame")
                yield np.frombuffer(raw, np.uint8).reshape(h, w, 3)
            if proc.wait():
                raise ValueError("Decoder failed")
        finally:
            if proc.poll() is None:
                proc.kill()


def still(p, info, t):
    if t >= info["duration_s"]:
        raise ValueError("Reference outside clip")
    cmd = decoder(p, info, t, 1, 30)
    cmd[cmd.index("-vf") + 1] = f"scale={info['width']}:{info['height']}"
    cmd[-1:] = ["-frames:v", "1", "pipe:1"]
    r = subprocess.run(cmd, check=False, capture_output=True, timeout=40)
    if r.returncode or len(r.stdout) != info["width"] * info["height"] * 3:
        raise ValueError("No frame at requested time")
    return np.frombuffer(r.stdout, np.uint8).reshape(info["height"], info["width"], 3)


def inspect(root, p, info, cfg):
    times = cfg.times_s or [i * info["duration_s"] / 12 for i in range(12)]
    tiles = []
    for i, t in enumerate(times):
        im = still(p, info, t)
        if not cv.imwrite(str(root / f"frame-{i:02d}.jpg"), im):
            raise ValueError("Cannot store frame")
        thumb = cv.resize(
            im, (250, round(250 * im.shape[0] / im.shape[1])), interpolation=cv.INTER_AREA
        )
        if len(thumb) > 430:
            thumb = cv.resize(thumb, (round(430 * thumb.shape[1] / len(thumb)), 430))
        cv.rectangle(thumb, (0, 0), (120, 22), (35, 26, 18), -1)
        cv.putText(thumb, f"{i:02d}   {t:.2f}s", (5, 16), 0, 0.43, (242, 255, 255), 1, cv.LINE_AA)
        tiles.append(thumb)
    cols = min(len(tiles), 4)
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    if not cv.imwrite(
        str(root / "sheet.jpg"),
        np.vstack([np.hstack(tiles[i : i + cols]) for i in range(0, len(tiles), cols)]),
    ):
        raise ValueError("Cannot store sheet")
    return info | {
        "times_s": times,
        "coordinates": "Upright inspection frame, origin upper left. Use the full frames for setup, not the sheet pixels.",
    }


@contextmanager
def writer(p, w, h, fps):
    cmd = [
        executable("ffmpeg"),
        "-v",
        "error",
        "-nostdin",
        "-f",
        "rawvideo",
        "-s",
        f"{w}x{h}",
        "-pix_fmt",
        "bgr24",
        "-r",
        str(fps),
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "22",
        "-maxrate",
        "3M",
        "-bufsize",
        "6M",
        "-threads",
        "3",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-y",
        str(p),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            yield proc.stdin
        finally:
            proc.stdin.close()
        if proc.wait():
            raise ValueError("Could not encode review movie")
