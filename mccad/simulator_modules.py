"""Reviewed simulator adapters. Never accept package URLs, executable paths or code."""

from __future__ import annotations

import hashlib
import io
import json
import platform
import ssl
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.request import urlopen
from zipfile import ZipFile

from pydantic import Field

from .assembly_simulation import (
    DesignCase,
    PowerCase,
    ReplayCase,
    RollerCase,
    capabilities,
    simulate,
)
from .validation import Strict


@dataclass(frozen=True)
class Module:
    version: str
    purpose: str
    url: str
    sha256: str
    platforms: tuple[str, ...] = ()

    def supported(self):
        return not self.platforms or (
            platform.system() == "Darwin"
            and platform.machine() in self.platforms
            and sys.version_info[:2] == (3, 12)
            and sys.implementation.name == "cpython"
        )


MODULES = {
    "pymunk": Module(
        "7.4.0",
        "Planar pivoted lever approaching a rigid stop. Contact timing, not material failure.",
        "https://files.pythonhosted.org/packages/3c/22/2f9f43b582c0c79e76b5ab67c3a9e823ac736bea8c6f54ca7c21a983ce07/"
        "pymunk-7.4.0-cp312-cp312-macosx_11_0_arm64.whl",
        "41739661bf801ccb0114b4779447fb748e5d6c8fa2e18402d9e2c46dc55063f9",
        ("arm64",),
    ),
    "simpy": Module(
        "4.1.2",
        "Batch production through serial workstations. Cycle times and bottlenecks.",
        "https://files.pythonhosted.org/packages/ee/ed/07a1e054922c16b2c18ca3598771936c344d52337b8aaf0f1e3ed8b223dc/"
        "simpy-4.1.2-py3-none-any.whl",
        "43071f84b6512c9b4fcb33ef057f240ccb1d1f3b263f9b4f9229d072e310b372",
    ),
}


PYMUNK_NATIVE = "pymunk/_chipmunk.abi3.so"


def native_bridge(engine_root):
    # A version bump can never accidentally pair the new bindings with an old ABI.
    return engine_root / "solver-bridges" / MODULES["pymunk"].sha256 / PYMUNK_NATIVE


def extract_solver(wheel, engine, folder, runtime):
    members = [i for i in wheel.infolist() if i.filename.startswith(engine + "/")]
    if not members or sum(i.file_size for i in members) > 40_000_000:
        raise ValueError("Unexpected simulator archive")
    for item in members:
        if ".." in Path(item.filename).parts or "\\" in item.filename:
            raise ValueError("Invalid simulator member")
        if item.filename == PYMUNK_NATIVE and runtime is not None:
            # The hardened interpreter only loads code signed by our team. Use the
            # signed copy of this exact wheel's native library inside the app.
            bridge = native_bridge(runtime)
            if not bridge.is_file() or bridge.is_symlink():
                raise ValueError("Missing signed Pymunk library. Reinstall Outpace.")
            dest = Path(folder) / PYMUNK_NATIVE
            dest.parent.mkdir(exist_ok=True)
            dest.symlink_to(bridge)
        else:
            wheel.extract(item, folder)


class Lever(Strict):
    engine: Literal["pymunk"]
    effort_arm_mm: float = Field(gt=0, le=5000)
    contact_arm_mm: float = Field(gt=0, le=5000)
    gap_mm: float = Field(ge=0, le=5000)
    force_n: float = Field(gt=0, le=100000)
    mass_kg: float = Field(gt=0, le=10000)


class Line(Strict):
    engine: Literal["simpy"]
    units: int = Field(ge=1, le=1000)
    station_seconds: list[float] = Field(min_length=1, max_length=12)


class Simulation(Strict):
    case: Lever | Line = Field(discriminator="engine")
    allow_download: bool = False


def cache_dir():
    # Per-user installation, independent of project, app signature and Python environment.
    return Path.home() / "Library" / "Caches" / "Outpace" / "Simulators"


def cached(module):
    path = cache_dir() / (module.sha256 + ".whl")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 8_000_000:
        return None
    data = path.read_bytes()
    return data if hashlib.sha256(data).hexdigest() == module.sha256 else None


def catalog(automatic=False, include_research=False):
    return {
        "automatic_downloads": automatic,
        **(
            {"integration_guide": Path(__file__).with_name("simulators.md").read_text()}
            if include_research
            else {}
        ),
        "modules": [
            {
                "engine": key,
                "version": m.version,
                "supports": m.purpose,
                "available_on_host": m.supported(),
                "installed": cached(m) is not None,
            }
            for key, m in MODULES.items()
        ],
        "other_tools": {
            "preview_sweep": "CAD clearance using saved STEP and a specified motion",
            "motion_run": "Native mate travel and clearance",
            "thermal_run": "Supported thermal cases",
            "circuit_power_budget": "Supply and load sizing",
        },
        "limits": "Use the tools present in this session. Never send CAD or credentials to a package registry.",
    }


def download(module):
    import certifi

    with urlopen(
        module.url, context=ssl.create_default_context(cafile=certifi.where()), timeout=20
    ) as r:
        if r.geturl() != module.url:
            raise ValueError("Unexpected simulator download destination")
        data = r.read(8_000_001)
    if len(data) > 8_000_000 or hashlib.sha256(data).hexdigest() != module.sha256:
        raise ValueError("Simulator integrity check failed. Nothing installed.")
    return data


def run_case(case, allow_download=False):
    module = MODULES[case.engine]
    if not module.supported():
        raise ValueError("No reviewed build of this module for this platform and Python version.")
    if isinstance(case, Line) and any(not 0 < value <= 86400 for value in case.station_seconds):
        raise ValueError("Use positive station times of at most a day in seconds")
    if isinstance(case, Lever) and (
        case.gap_mm >= case.contact_arm_mm or case.contact_arm_mm > case.effort_arm_mm
    ):
        raise ValueError("Use a gap shorter than the tip arm and a tip within the effort arm")
    data = cached(module)
    fresh = data is None
    if fresh:
        if not allow_download:
            raise ValueError(
                "Enable Allow verified simulator downloads in the Projects menu and retry."
            )
        data = download(module)
    # Re-verify the cached wheel on every invocation. Extract in a private temporary
    # directory rather than modifying the bundled interpreter or trusting a mutable plugin path.
    with tempfile.TemporaryDirectory(prefix="outpace-solver-") as folder:
        with ZipFile(io.BytesIO(data)) as wheel:
            root = Path(__file__).resolve().parent.parent
            packaged = Path(sys.prefix).resolve() == root / "Python"
            extract_solver(wheel, case.engine, folder, root if packaged else None)
        try:
            process = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(Path(__file__).with_name("simulator_worker.py").resolve()),
                ],
                cwd=folder,
                env={"HOME": folder, "TMPDIR": folder, "LANG": "en_US.UTF-8"},
                input=case.model_dump_json(),
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except subprocess.TimeoutExpired as e:
            raise ValueError("Simulator exceeded the 15 second time limit") from e
        if process.returncode:
            raise ValueError(f"{case.engine} could not run on this host. No results verified.")
        result = json.loads(process.stdout)
    if fresh:
        root = cache_dir()
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as f:
            f.write(data)
        temp = Path(f.name)
        try:
            temp.replace(root / (module.sha256 + ".whl"))
        finally:
            temp.unlink(missing_ok=True)
    return {
        "summary": result.pop("summary"),
        "engine": case.engine,
        "version": module.version,
        "installation": "downloaded and verified" if fresh else "verified local cache",
        "inputs": case.model_dump(exclude={"engine"}),
        **result,
    }


def register(server, context):
    @server.tool()
    def simulator_catalog(include_research: bool = False) -> dict[str, object]:
        """List reviewed local simulation modules, their limits and download permission. Set include_research for the wider simulator inventory and integration guide."""
        result = catalog(context.allow_simulator_download, include_research)
        if context.placement:
            result["power_inputs"] = (
                "Use Projects → Attach test data for 4–16 independent CSV recordings with the same columns "
                "or supported binary logs. For protected loads, source characterization or voltage prediction "
                "ask which run must stay unseen if the user has not specified it. See the guide for CSV format."
            )
        result["modules"].extend(capabilities(context.placement))
        return result

    @server.tool()
    def run_simulator(
        case: Lever | Line | RollerCase | ReplayCase | PowerCase | DesignCase,
    ) -> dict[str, object]:
        """Run a reviewed solver locally with numeric inputs. Download only with the user's setting.
        Pymunk applies constant torque to a uniform pivoted lever. SimPy uses serial single-server
        stations with unlimited waiting room. State input assumptions. Neither verifies CAD directly.
        For multiple recordings use power_design with reserve as the requested run ID string.
        Exclude it from ALL fitting. The same call simulates alternatives and checks performance limits.
        When offered by the catalog, roller_contact, maple_motor and battery_sag take just engine. They use the
        open STEP profile and attached local data. Results with evidence automatically appear in STEP
        chat with a button to open the plots. Run each fixed case once per comparison.
        Never supply paths, packages or commands."""
        if isinstance(case, (RollerCase, ReplayCase, PowerCase, DesignCase)):
            return simulate(context, case)
        return run_case(case, context.allow_simulator_download)
