"""Stage the pinned Pymunk native library and its license for the Mac signing pass."""

import io
import sys
from pathlib import Path
from zipfile import ZipFile

from mccad.simulator_modules import MODULES, PYMUNK_NATIVE, cached, download, native_bridge


def stage(engine):
    module = MODULES["pymunk"]
    bridge = native_bridge(engine)
    license_file = engine / "licenses" / "pymunk.txt"
    with ZipFile(io.BytesIO(cached(module) or download(module))) as archive:
        binary = archive.read(PYMUNK_NATIVE)
        license_text = archive.read(f"pymunk-{module.version}.dist-info/licenses/LICENSE.txt")
    bridge.parent.mkdir(parents=True, exist_ok=True)
    bridge.write_bytes(binary)
    license_file.parent.mkdir(exist_ok=True)
    license_file.write_bytes(license_text)


if __name__ == "__main__":
    stage(Path(sys.argv[1]))
