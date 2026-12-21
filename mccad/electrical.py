"""Evidence-backed component survey and isolated routing of imported assemblies."""

import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from pydantic import Field, model_validator

from .assembly_edit import Digest, Handle, installed, revision, run_exchange
from .robot_systems import bounds
from .validation import Strict
from .wire_spec import Circuit, Network, Terminal, Travel, validate_schedule

# Only these public vendor documents are ever fetched. No assembly data in the requests.
WCP = "https://docs.wcproducts.com/welcome/"
SOURCES = {
    "NX-V3": (
        (
            "https://raw.githubusercontent.com/frc971/electrical/main/circuit-boards/Orin-NX-PCBs/"
            "Alex-Indicator-Adapter/NX-AdapterBoard-V3.csv"
        ),
        ("1824740000", "1760510000", "m20-7812045", "1-84952-5"),
        "Possible NX-AdapterBoard-V3 · J5 1824740000, J6 1760510000, J7 M20-7812045, J1/J3 1-84952-5. Confirm board revision.",
    ),
    "X60": (
        WCP
        + "electronics/kraken-x60/kraken-x60-+-talonfx/overview-and-features/wiring-and-modularity",
        ("#6-32", "#4-40", "ring terminal"),
        "Kraken X60 · #6-32 power and #4-40 CAN screw terminals, ring leads",
    ),
    "X44": (
        WCP + "frc-build-system/electronics-and-pneumatics/brushless-motors",
        ("x44", "power", "can", "terminal", "ring terminal"),
        "Kraken X44 · power and CAN screw terminals, ring leads",
    ),
    "PDP2": (
        "https://ctre.download/files/user-manual/PDP%202.0%20User%27s%20Guide.pdf",
        ("24", "lever", "wago"),
        "CTR PDP 2.0 · 24 lever-operated WAGO outputs",
    ),
}


def lookup(model, refresh):
    url, phrases, description = SOURCES[model]
    result = {
        "model": model,
        "reference": url,
        "interface": description,
        "evidence": "catalog only",
    }
    if not refresh:
        return result
    try:
        import io
        from html import unescape

        import httpx
        from pypdf import PdfReader

        data = bytearray()
        with httpx.stream(
            "GET", url, timeout=7, headers={"Accept": "text/markdown,text/html,application/pdf"}
        ) as response:
            response.raise_for_status()
            for block in response.iter_bytes():
                if len(data) + len(block) > 8_000_000:
                    raise ValueError("large document")
                data.extend(block)
        if url.endswith(".pdf"):
            text = " ".join(
                page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages[:16]
            )
        else:
            text = unescape(re.sub("<[^>]{1,4000}>", " ", data.decode(errors="replace")))
        text = " ".join(text.casefold().split())
        result["evidence"] = (
            "vendor wording matched"
            if all(p in text for p in phrases)
            else "catalog only · review document"
        )
    except Exception:  # noqa: BLE001 - an optional document failure must not discard local CAD
        result["evidence"] = "catalog only · vendor retrieval failed"
    return result


class LayoutOptions(Strict):
    action: Literal["survey", "route", "build", "schematic", "harness"] = "survey"
    networks: list[Network] = Field(default_factory=list, max_length=32)
    pins: list[Terminal] = Field(default_factory=list, max_length=320)
    nets: list[Circuit] = Field(default_factory=list, max_length=160)
    motions: list[Travel] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def schedule(self):
        return validate_schedule(self)

    refresh_catalog: bool = True
    power_od_mm: float = Field(default=8, ge=3, le=24)
    can_od_mm: float = Field(default=4, ge=2, le=15)
    clearance_mm: float = Field(default=2, ge=0.5, le=12)
    bend_mm: float = Field(default=18, ge=6, le=80)
    supports: bool = True
    include_can: bool = True


class AssemblyWiring(LayoutOptions):
    source: Digest | None = None
    base: Handle | None = None
    example: Literal["hinged-lamp"] | None = None

    @model_validator(mode="after")
    def one_input(self):
        if sum(x is not None for x in (self.source, self.base, self.example)) != 1:
            raise ValueError("Supply one STEP digest, signed revision or example")
        if self.example and (
            self.action not in ("schematic", "harness")
            or self.pins
            or self.nets
            or self.motions
            or self.networks
        ):
            raise ValueError("Use the self-contained example with schematic or harness alone")
        return self


def model_of(name):
    name = re.sub(r"\s*<\d+>$", "", name.strip()).lower()
    if re.search(
        r"\b(?:spacer|mount|adapter|kit|cover|shaft|bracket|guard|stand[- ]?off|screw|plate|dummy|tool|pinion|gear)\b",
        name,
    ):
        return None
    if m := re.search(r"\bkraken[ -]?x(44|60)\b", name):
        return "X" + m[1]
    if re.search(r"\b(?:pdp|power distribution panel)[ -]*2\.0\b", name):
        return "PDP2"
    return None


def survey(tree, refresh=False):
    """Group representations by named product, not every solid below that product."""
    grouped = {}
    other = {}
    for row in tree["instances"]:
        for depth, name in enumerate(row["names"][1:], 2):
            model = model_of(name)
            if model:
                key = (
                    row["id"]
                    if depth == len(row["names"])
                    else ".".join(row["parent"].split(".")[:depth])
                )
                grouped.setdefault((key, model), []).append(row)
                break
            if re.search(
                r"\b(?:breaker|orin|battery|pdh|pdp|roborio|radio|canivore|cancoder|imu|canrange|motor|camera|sensor|servo|controller|limelight|nx-adapterboard|power distribution)\b",
                name,
                re.IGNORECASE,
            ) and not re.search(r"spacer|mount|standoff|bracket|shield|cover", name, re.IGNORECASE):
                other.setdefault(name, row["id"])
    devices = []
    duplicates = []
    for (key, model), rows in grouped.items():
        box = bounds(rows)
        dupe = next(
            (a for a in devices if a["model"] == model and max(abs(box - a["bounds"])) < 0.02), None
        )
        if dupe:
            duplicates.append(
                {
                    "id": key,
                    "coincident_with": dupe["id"],
                    "reason": "same family and bounds within 0.02 mm · confirm count",
                }
            )
            continue
        devices.append(
            {
                "id": key,
                "model": model,
                "bounds": box.tolist(),
                "members": [r["id"] for r in rows],
                "group": rows[0]["names"][1],
            }
        )
    counts = Counter(a["model"] for a in devices)
    with ThreadPoolExecutor(max_workers=3) as pool:
        references = sorted(counts)
        if any("nx-adapterboard-v3" in label.casefold() for label in other):
            references.append("NX-V3")
        catalog = list(pool.map(lambda k: lookup(k, refresh), references))
    blockers = [
        "No confirmed terminal coordinates, pin map, polarity, channel assignments or adapter selection.",
        "No verified loads, conductor and protection ratings, bus topology, service loops or motion envelopes.",
        "Unlabeled and absent devices cannot be ruled out. Check the full electrical BOM and schematic.",
    ]
    if counts["PDP2"] != 1:
        blockers.insert(
            0, "Need exactly one recognized distribution panel to infer a power layout."
        )
    if duplicates:
        blockers.append("Review coincident device representations before assigning circuits.")
    if counts["PDP2"] and (counts["X44"] or counts["X60"]):
        blockers.append(
            "Motor corridors only. Battery, main breaker, controller, CAN trunk ends, sensors and computer feeds require a netlist."
        )
    return {
        "counts": dict(counts),
        "catalog": catalog,
        "devices": devices,
        "duplicates": duplicates,
        "unmatched": [{"label": name, "example": i} for name, i in list(other.items())[:40]],
        "unresolved": blockers,
        "verified_connections": 0,
        "release_ready": False,
    }


def wire_assembly(request: AssemblyWiring) -> dict[str, object]:
    """Survey installed STEP devices. Route/build estimate bundles. Schematic evaluates ordered pin nets and motion, harness also exports individual STEP wires, an SVG schematic and schedule. Supply pins and nets for any assembly or infer provisional motor pairs. Motions are independent sweeps in assembly coordinates. Example hinged-lamp needs no source. Review only."""
    if request.action != "survey":
        return run_exchange(request, "electrical")
    tree = installed(request.source) if request.source else revision(request.base)[1]
    return overview(survey(tree, request.refresh_catalog), tree["source"])


def overview(report, source):
    counts = report["counts"]
    motors = sum(counts.get(k, 0) for k in ("X44", "X60"))
    summary = f"{motors} motor candidates · {counts.get('PDP2', 0)} distribution panels · {len(report['duplicates'])} possible duplicates"
    return dict(summary=summary, source=source, **report)


def wire_placement(pin, request):
    """Resolve only the open, unchanged STEP. Do not silently drop saved offsets."""
    from .imports import install
    from .studio import board

    def pinned_file():
        with board.board_lock(pin.thread) as directory:
            state = board.load(directory / "state.json")
            if not state or (state["sha"], state["revision"]) != (pin.sha, pin.revision):
                raise ValueError("The STEP revision changed. Reopen it and ask again.")
            if any(any(value != 0 for value in delta) for delta in state["offsets"].values()):
                raise ValueError(
                    "This layout has saved offsets. Export the moved STEP and open it before routing."
                )
            key = state["source"]
            return board.source_cache(key) / "source.step" if key == "kitbot" else board.custom(key)

    source = install(pinned_file(), expected_sha=pin.sha)
    result = wire_assembly(AssemblyWiring(source=source, **request.model_dump()))
    pinned_file()
    return result


def receipt(tool, data):
    fields = []

    def add(label, value):
        fields.append({"label": label[:140], "value": value[:480]})

    add(
        "Electrical review",
        "Check pin assignments, cable sizes, protection, bus topology, moving parts and retention before fabrication.",
    )
    if service := data.get("service"):
        paths = service["paths"]
        missing = sum(not p["pads"] for p in paths)
        tests = sum(p["accessible"] for p in paths)
        add("Repair access", f"{missing} paths without pads · {tests} clear slot probes. " + service["basis"])
        ready = [p for p in paths if p["accessible"] and p["status"] == "Try the fit"]
        ready.sort(key=lambda p: p["span_mm"] / max(0.001, p["before_mm"]))
        for trial in (paths[:1], ready[:1]):
            if trial:
                p = trial[0]
                add(p["cable"] + " · " + p["status"], p["action"] + " " + p["detail"])
    drawing = data.get("schematic")
    if drawing:
        add(
            "Pin schedule",
            f"{drawing['modeled']} of {drawing['total']} wires modeled. {drawing['declared']} follow declared assignments. ? means a candidate pin.",
        )
        for study in data.get("motion", []):
            frames = study["poses"]
            reach = {k for f in frames for k in f["short_mm"]}
            body = {k for f in frames for k in f["contacts"]}
            worst = max([v for f in frames for v in f["short_mm"].values()] or [0])
            add(
                study["name"] + " · sampled travel",
                f"{len(frames)} poses · {len(reach)} wires too short by up to {worst:.1f} mm · {len(body)} possible body contacts. "
                + study["basis"],
            )
    routes = data.get("routes", [])
    if routes:
        for kind in ("power", "CAN", "signal"):
            group = [r for r in routes if r["kind"] == kind]
            if not group:
                continue
            made = [r for r in group if "blocked" not in r]
            count = sum(bool(r.get("review")) for r in group)
            add(
                kind + " corridors",
                f"{len(made)} of {len(group)} modeled · {count} flagged · {sum(r['length_mm'] for r in made) / 1000:.2f} m before terminal leads and slack",
            )
        add(
            "Tie mounts",
            f"{len(data['mounts'])} pads on {len({m['cable'] for m in data['mounts']})} paths. Bonding, ties and remaining free spans need review.",
        )
    if data.get("fit") and data["fit"].get("sampled"):
        fit = data["fit"]
        add(
            "Static samples",
            f"{len(fit['contacts'])} wires with possible body contact · {len(fit['wire_contacts'])} with possible wire contact · {len(fit['unresolved'])} uncertain bodies.",
        )
    elif fit := data.get("fit"):
        add(
            "Static geometry",
            f"{fit['tested']} pairs tested · {len(fit['overlaps'])} overlaps · {len(fit['unresolved'])} unresolved pairs. Review the flagged paths.",
        )
    for item in data["catalog"]:
        add(item["model"], item["interface"] + " · " + item["evidence"])
    if data["unmatched"]:
        add("Needs identification", ", ".join(item["label"] for item in data["unmatched"]))
    for issue in data["unresolved"]:
        add("Open question", issue)
    for r in routes:
        add(
            r["name"] + " · " + r["source"] + " → " + r["target"],
            r.get("blocked")
            or f"{r['length_mm']:.0f} mm · {r['bends']} bends · "
            + (
                ", ".join(r.get("review", []))
                or ("declared terminals" if r.get("mapping") == "declared" else "provisional ends")
            ),
        )
    work = {
        "tool": tool,
        "title": "Electrical · cable layout" if routes else "Electrical · device survey",
        "topic": "electrical",
        "component": True,
        "summary": data["summary"],
        "fields": fields[:100],
        "limited": len(fields) > 100,
    }
    if drawing:
        work["title"] = "Electrical · schematic and motion"
        work["schematic"] = drawing["rows"]
    if re.fullmatch(r"[0-9a-f]{32}\.[0-9a-f]{64}", data.get("handle", "")):
        work["wiringSource"] = data["source"]
        work["wiringRun"] = data["handle"].split(".")[0]
    return work
