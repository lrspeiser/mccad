"""Install an explicitly pinned local asset. No server request can choose a path or URL."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from .packages import sha
from .swerve_stock import catalog


def cache(module="x2"):
    snapshot = catalog(module)
    model = "1702" if module == "x2i" else "1701"
    return (
        Path(os.environ.get("MCCAD_WCP_DIR", str(Path.home() / ".cache/mccad"))).resolve()
        / f"wcp-{model}-{snapshot['sha256']}.step"
    )


def verified(module="x2"):
    path = cache(module)
    if not path.is_file() or sha(path) != catalog(module)["sha256"]:
        raise ValueError(
            f"Missing or changed WCP {module} STEP. Run python -m mccad.wcp --module {module}."
        )
    return path


def install(source=None, module="x2"):
    snapshot = catalog(module)
    target = cache(module)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        path = Path(tmp) / "vendor.step"
        if source:
            path.write_bytes(Path(source).read_bytes())
        else:
            with httpx.stream("GET", snapshot["cad"], timeout=90) as response, path.open("wb") as f:
                response.raise_for_status()
                for block in response.iter_bytes():
                    f.write(block)
                    if f.tell() > 80 * 1024**2:
                        raise ValueError("oversize WCP STEP")
        if sha(path) != snapshot["sha256"]:
            raise ValueError(
                "WCP STEP changed. Review the new model and interfaces before pinning."
            )
        path.replace(target)
    return verified(module)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Install a pinned WCP tube-mount module STEP.")
    parser.add_argument("--module", choices=["x2", "x2i"], default="x2")
    parser.add_argument("source", nargs="?")
    args = parser.parse_args()
    print(install(args.source, args.module))
