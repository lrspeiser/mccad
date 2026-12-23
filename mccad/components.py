"""First-use libraries for the signed Mac distribution. No pip or executable installer."""

import hashlib
import importlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from importlib.machinery import PathFinder
from pathlib import Path

MANIFEST = Path(__file__).resolve().parent.parent / "components.json"
GITHUB = "https://github.com/lrspeiser/outpace/releases/download"
loader = None


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def valid(directory, spec):
    """Verify all loadable bytes, including native dependencies, on first use per process."""
    if directory.is_symlink() or not directory.is_dir():
        return False
    files = spec["files"]
    count = 0
    for item in directory.rglob("*"):
        if item.is_symlink():
            return False
        if item.is_dir():
            continue
        key = item.relative_to(directory).as_posix()
        meta = item.stat()
        if key not in files or not stat.S_ISREG(meta.st_mode):
            return False
        digest, size, _ = files[key]
        if meta.st_size != size or checksum(item) != digest:
            return False
        count += 1
    return count == len(files)


def unpack(archive, directory, spec):
    if archive.stat().st_size != spec["size"] or checksum(archive) != spec["sha256"]:
        raise ValueError("Download failed the signed app's checksum check")
    with zipfile.ZipFile(archive) as package:
        if sorted(package.namelist()) != sorted(spec["files"]):
            raise ValueError("Unexpected library contents")
        for member in package.infolist():
            key = member.filename
            target = directory / key
            _, size, mode = spec["files"][key]
            if (
                key.startswith("/")
                or ".." in Path(key).parts
                or "\\" in key
                or member.file_size != size
                or stat.S_ISLNK(member.external_attr >> 16)
            ):
                raise ValueError("Unsafe library member")
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with package.open(member) as source, target.open("xb") as dest:
                shutil.copyfileobj(source, dest, 1024 * 1024)
            target.chmod(mode)
    if not valid(directory, spec):
        raise ValueError("Extracted library failed integrity verification")


def download(url, archive, size):
    # curl uses the Mac trust store. Do not load a user's curl configuration.
    result = subprocess.run(
        [
            "/usr/bin/curl",
            "--disable",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--max-redirs",
            "5",
            "--retry",
            "2",
            "--connect-timeout",
            "12",
            "--max-time",
            "600",
            "--max-filesize",
            str(size),
            "--output",
            str(archive),
            url,
        ],
        stderr=subprocess.PIPE,
        text=True,
        timeout=660,
        check=False,
    )
    if result.returncode:
        raise OSError(
            f"GitHub download failed (curl {result.returncode}). Check the connection and available disk space"
        )


class LibraryLoader:
    def __init__(self, manifest, cache):
        self.cache = cache
        self.tag = manifest["tag"]
        self.packs = manifest["packs"]
        self.roots = {root: key for key, pack in self.packs.items() for root in pack["modules"]}
        self.loaded = set()

    def directory(self, key):
        return self.cache / self.packs[key]["sha256"]

    def ensure(self, key):
        import fcntl

        dest = self.directory(key)
        if key in self.loaded:
            return dest
        spec = self.packs[key]
        self.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.cache / (dest.name + ".lock")).open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if key in self.loaded:
                return dest
            if not valid(dest, spec):
                if dest.is_symlink():
                    raise RuntimeError("Invalid component cache directory")
                with tempfile.TemporaryDirectory(dir=self.cache, prefix=".install-") as temp:
                    folder = Path(temp)
                    archive = folder / "download.zip"
                    stage = folder / "package"
                    label = spec["label"]
                    progress = folder / "progress.json"
                    progress.write_text(
                        json.dumps({"label": label, "size": spec["size"], "started": time.time()})
                    )
                    try:
                        download(f"{GITHUB}/{self.tag}/{spec['filename']}", archive, spec["size"])
                        unpack(archive, stage, spec)
                        if dest.exists():
                            dest.rename(folder / "invalid")
                        stage.rename(dest)
                    except (
                        ValueError,
                        OSError,
                        zipfile.BadZipFile,
                        subprocess.SubprocessError,
                    ) as exc:
                        raise RuntimeError(
                            f"Could not install {label}. {exc}. Retry the operation or use Outpace Libraries."
                        ) from exc
            # Validate the entire directory before adding it to the search path.
            if str(dest) not in sys.path:
                sys.path.append(str(dest))
            self.loaded.add(key)
            return dest

    def find_spec(self, fullname, path=None, target=None):
        # Nested imports and OpenCV's second-stage extension lookup belong to
        # Python's normal package resolution.
        key = self.roots.get(fullname)
        if path is not None or key is None or key in self.loaded:
            return None
        folder = self.ensure(key)
        # Keep lazy imports working after a prefetch by this same process.
        importlib.invalidate_caches()
        return PathFinder.find_spec(fullname, [str(folder)], target)


def activate():
    global loader
    if not MANIFEST.is_file() or loader is not None:
        return
    cache = Path(
        os.environ.get(
            "OUTPACE_COMPONENT_CACHE", Path.home() / "Library/Application Support/McCAD/Components"
        )
    )
    loader = LibraryLoader(json.loads(MANIFEST.read_bytes()), cache)
    sys.meta_path.insert(0, loader)


def libraries(install: str | None = None):
    if loader is None:
        return {"mode": "bundled_or_development", "components": []}
    if install:
        if install not in loader.packs:
            raise ValueError("Unknown Outpace library")
        loader.ensure(install)
    return {
        "mode": "first_use",
        "release": loader.tag,
        "components": [
            {
                "id": key,
                "name": spec["label"],
                "download_bytes": spec["size"],
                "installed_bytes": sum(row[1] for row in spec["files"].values()),
                "sha256": spec["sha256"],
                "cached": loader.directory(key).is_dir(),
            }
            for key, spec in loader.packs.items()
        ],
    }


if __name__ == "__main__":
    raise SystemExit("Use the Outpace library manager")
