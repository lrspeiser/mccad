"""Install an explicitly pinned local asset. No server request can choose a path or URL."""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from .packages import sha
from .swerve_stock import SHA, STEP


def cache():
    return (
        Path(os.environ.get("MCCAD_WCP_DIR", str(Path.home() / ".cache/mccad"))).resolve()
        / f"wcp-1701-{SHA}.step"
    )


def verified():
    path = cache()
    if not path.is_file() or sha(path) != SHA:
        raise ValueError(
            "Missing or changed WCP-1701. Run python -m mccad.wcp on the server to install the pinned STEP."
        )
    return path


def install(source=None):
    target = cache()
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        path = Path(tmp) / "vendor.step"
        if source:
            path.write_bytes(Path(source).read_bytes())
        else:
            with httpx.stream("GET", STEP, timeout=90) as response, path.open("wb") as f:
                response.raise_for_status()
                for block in response.iter_bytes():
                    f.write(block)
                    if f.tell() > 80 * 1024**2:
                        raise ValueError("oversize WCP STEP")
        if sha(path) != SHA:
            raise ValueError(
                "WCP STEP changed. Review the new model and interfaces before pinning."
            )
        path.replace(target)
    return verified()


if __name__ == "__main__":
    print(install(*sys.argv[1:]))
