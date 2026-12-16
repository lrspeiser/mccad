"""Move already-signed modules from a staged Outpace engine into immutable ZIPs."""

import argparse
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

# Keep dependent native libraries at their wheel-relative paths. Metadata and
# licenses stay with the application so version discovery never needs a network.
PACKS = {
    "geometry": (
        "CAD geometry",
        ["cadquery", "cadquery_ocp", "cadquery_ocp_proxy", "OCP", "vtkmodules", "vtk.py", "casadi"],
    ),
    "gpu": ("Apple GPU", ["mlx"]),
    "vision": ("Computer vision", ["cv2"]),
    "physics": ("Physics simulation", ["mujoco", "mujoco_studio_wasm"]),
    "numerics": ("Numerical analysis", ["scipy"]),
    "meshing": ("Finite element meshing", ["gmsh.py", "lib"]),
}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def package(engine, release, tag):
    site = engine / "Python/lib/python3.12/site-packages"
    manifest = engine / "components.json"
    assert site.is_dir() and not manifest.exists() and engine.name == "Engine"
    release.mkdir(mode=0o700, parents=True, exist_ok=True)
    # CadQuery 2.8 uses Numba only as an optional speedup for the NURBS
    # helpers. LLVM emits unsigned executable pages, rejected by the hardened
    # Python runtime even on import. Run the same functions without JIT.
    nurbs = site / "cadquery/occ_impl/nurbs.py"
    code = nurbs.read_bytes()
    hook = b"from numba import njit as _njit"
    if code.count(hook) != 1:
        raise ValueError("Recheck CadQuery NURBS acceleration before packaging")
    nurbs.write_bytes(
        code.replace(
            hook,
            b"# Outpace hardened runtime: keep original Python functions.\ndef _njit(**options):\n    return lambda function: function",
        )
    )
    data = {}
    staged = [site / "numba", site / "llvmlite"]
    for name, (label, folders) in PACKS.items():
        filename = f"Outpace-{name}-macos-arm64.zip"
        target = release / filename
        records = {}
        with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED, compresslevel=4) as bundle:
            for folder in folders:
                root = site / folder
                if not root.exists() or root.is_symlink():
                    raise ValueError(f"Missing or linked module {root}")
                if folder == "lib" and any(
                    not file.name.startswith(("gmsh", "libgmsh")) for file in root.iterdir()
                ):
                    raise ValueError("Unexpected dependencies share the Gmsh folder")
                staged.append(root)
                paths = sorted(root.rglob("*")) if root.is_dir() else [root]
                for path in paths:
                    if path.is_symlink():
                        raise ValueError(f"Unexpected link in module {path}")
                    if path.is_dir() or "__pycache__" in path.parts:
                        continue
                    item = path.relative_to(site).as_posix()
                    info = zipfile.ZipInfo(item, (2026, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    mode = 0o755 if path.stat().st_mode & 0o111 else 0o644
                    info.external_attr = mode << 16
                    records[item] = [sha(path), path.stat().st_size, mode]
                    with path.open("rb") as source, bundle.open(info, "w") as out:
                        shutil.copyfileobj(source, out, 1024 * 1024)
        data[name] = {
            "label": label,
            "filename": filename,
            "sha256": sha(target),
            "size": target.stat().st_size,
            "files": records,
            "modules": [f.removesuffix(".py") for f in folders if f != "lib"],
        }
        print(name, len(records), target.stat().st_size, data[name]["sha256"], flush=True)
    manifest.write_text(
        json.dumps({"tag": tag, "packs": data}, separators=(",", ":"), sort_keys=True)
    )
    for root in staged:
        if root.is_dir():
            shutil.rmtree(root)
        else:
            root.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("engine", type=Path)
    parser.add_argument("release", type=Path)
    parser.add_argument("tag")
    args = parser.parse_args()
    package(args.engine, args.release, args.tag)
