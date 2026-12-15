"""Local picture and pen input. The original remains in the project brief."""

import hashlib
import io
import json
from typing import Annotated, Literal

from PIL import Image, ImageDraw, ImageOps
from pydantic import Field, model_validator

from .api import worker
from .design_workflow import FileID, WorkflowProject, blob, workflow_read
from .packages import save
from .revisions import Custom, Key, Sha, Write
from .validation import Strict

Coordinate = Annotated[float, Field(ge=0, le=4096)]
Point = Annotated[list[Coordinate], Field(min_length=2, max_length=2)]
Stroke = Annotated[list[Point], Field(min_length=3, max_length=2048)]


class Drawing(Strict):
    """Pixel coordinates measured from the top left. Closed outer loop followed by cutouts."""

    width: int = Field(ge=16, le=4096)
    height: int = Field(ge=16, le=4096)
    loops: list[Stroke] = Field(min_length=1, max_length=17)


class PictureInput(Strict):
    attachment: FileID | None = None
    drawing: Drawing | None = None
    foreground: Literal["auto", "ink", "light", "dark", "alpha"] = "auto"
    threshold: int | None = Field(default=None, ge=1, le=254)
    keep_holes: bool = True

    @model_validator(mode="after")
    def choose_reference(self):
        if (self.attachment is None) == (self.drawing is None):
            raise ValueError("Choose one brief picture or a set of closed drawing loops")
        return self


class ImagePart(PictureInput):
    """Per-component reference. Explicit positions avoid inferring occluded mates."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,23}$")
    origin_mm: list[float] = Field(min_length=3, max_length=3)
    mode: Literal["flat", "turned", "paired"] = "flat"
    width_mm: float = Field(ge=1, le=4000)
    thickness_mm: float | None = None
    density_kg_m3: float = Field(default=1200, gt=0, le=30000)
    front: PictureInput | None = None
    right: PictureInput | None = None


class ImageDesign(WorkflowProject, PictureInput):
    components: list[ImagePart] = Field(default_factory=list, max_length=8)
    mode: Literal["flat", "turned", "paired", "proposal", "assembly"] = "flat"
    front: PictureInput | None = Field(
        default=None,
        description="Front view of the same object as the top reference, sharing the same left edge and overall X span.",
    )
    right: PictureInput | None = Field(
        default=None,
        description="Right side, +Y across, Z up. Calibrated to the depth measured in the top view.",
    )
    proposal: Custom | None = Field(
        default=None,
        description="A complete agent-built custom.v1 product, checked against the supplied view.",
    )
    view: Literal["top", "front", "right"] = "top"
    width_mm: float | None = Field(
        default=None,
        ge=1,
        le=4000,
        description="Width of the visible object in the reference plane. Omit for a provisional scale.",
    )
    thickness_mm: float | None = Field(default=None, ge=0.05, le=1000, multiple_of=0.001)
    density_kg_m3: float = Field(default=1200, gt=0, le=30000)
    simplify_px: float = Field(default=1.7, ge=0.5, le=12)
    min_iou: float = Field(default=0.9, ge=0.7, le=1)
    min_wall_mm: float = Field(default=0.3, gt=0, le=100)

    @model_validator(mode="after")
    def compatible(self):
        if self.mode == "assembly":
            if (
                len({p.name for p in self.components}) != len(self.components)
                or len(self.components) < 2
            ):
                raise ValueError("Give each of 2–8 photographed parts a unique name")
        elif self.components:
            raise ValueError("Use assembly mode with component references")
        if self.right and not self.front:
            raise ValueError("A right reference requires aligned top and front views")
        if self.mode == "paired" and not self.front:
            raise ValueError("Provide both a top view and a front view")
        if self.front and (
            self.mode not in ("paired", "proposal", "assembly") or self.view != "top"
        ):
            raise ValueError(
                "Use paired mode or a top-view proposal with the additional front view"
            )
        if (self.mode == "proposal") != (self.proposal is not None):
            raise ValueError("Supply an editable graph for proposal mode only")
        if self.proposal and self.proposal.swerve:
            raise ValueError("Use an ordinary editable source for the image proposal")
        if self.thickness_mm is not None and self.mode != "flat":
            raise ValueError("Thickness applies to a flat extrusion")
        if self.mode not in ("proposal", "assembly") and self.view != "top":
            raise ValueError(
                "Choose a projection only when checking a proposal. Turned parts use the front automatically."
            )
        return self


class ImagePreview(ImageDesign):
    key: Key
    base: Sha | None = None


def picture(request):
    if drawing := request.drawing:
        from shapely.geometry import Polygon

        img = Image.new("L", (drawing.width, drawing.height), 0)
        polygons = []
        for i, loop in enumerate(drawing.loops):
            polygon = Polygon(loop)
            if not polygon.is_valid or polygon.area < 9:
                raise ValueError("Draw closed loops without crossings")
            if any(x >= drawing.width or y >= drawing.height for x, y in loop):
                raise ValueError("Keep the drawing within the canvas")
            if i and (
                not polygons[0].contains_properly(polygon)
                or any(p.intersects(polygon) for p in polygons[1:])
            ):
                raise ValueError("Draw each opening inside the outline, clear of other openings")
            polygons.append(polygon)
            ImageDraw.Draw(img).polygon([tuple(p) for p in loop], fill=0 if i else 255)
        return img
    state = workflow_read(WorkflowProject(project=request.project, branch=request.branch))
    row = next(
        (a for a in state["attachments"] if a["id"] == request.attachment and a["image_size"]), None
    )
    if not row:
        raise ValueError("Choose a PNG or JPEG in this project's brief")
    data = blob(row).read_bytes()
    if hashlib.sha256(data).hexdigest() != request.attachment:
        raise ValueError("The reference picture changed")
    with Image.open(io.BytesIO(data)) as original:
        if original.width * original.height > 30_000_000:
            raise ValueError("Use a smaller picture")
        return ImageOps.exif_transpose(original).convert("RGBA")


def extract(request):
    from .picture_trace import reconstruct

    if request.mode == "assembly":
        return reconstruct_product(request)
    img = picture(request)
    img.thumbnail((1280, 1280), Image.Resampling.LANCZOS)

    def extra(source):
        if source is None:
            return None
        front = request.model_copy(
            update={
                **source.model_dump(exclude={"drawing"}),
                "drawing": source.drawing,
                "right": None,
                "front": None,
            }
        )
        second = picture(front)
        second.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
        return front, second

    return reconstruct(request, img, extra(request.front), extra(request.right))


def reconstruct_product(request):
    graph = {"version": "model.v1", "unit": "mm", "features": {}, "parts": {}, "occurrences": {}}
    rules = {}
    evidence = {}
    for index, part in enumerate(request.components):
        item = ImageDesign(
            project=request.project,
            branch=request.branch,
            simplify_px=request.simplify_px,
            min_wall_mm=request.min_wall_mm,
            min_iou=request.min_iou,
            **part.model_dump(exclude={"name", "origin_mm"}),
        )
        source, trace, _ = extract(item)
        if not trace["dimensions_supplied"] or any(
            view.get("border_contact") or view.get("additional_regions")
            for view in (trace, trace.get("front", {}), trace.get("right", {}))
        ):
            raise ValueError(
                f"{part.name}: supply measured dimensions and isolate the complete part"
            )
        prefix = f"p{index}_"
        for key, op in source.graph["features"].items():
            graph["features"][prefix + key] = {
                k: (prefix + v if k in ("left", "right", "stock", "tool") else v)
                for k, v in op.items()
            }
        definition = source.graph["parts"]["product"]
        graph["parts"][part.name] = definition | {"body": prefix + definition["body"]}
        graph["occurrences"][part.name] = {"part": part.name, "origin": list(part.origin_mm)}
        if rule := source.profile_rules.get("product"):
            rules[part.name] = rule.model_dump() | {
                "outer": prefix + rule.outer,
                "cuts": {prefix + k: prefix + v for k, v in rule.cuts.items()},
                "through": [prefix + k for k in rule.through],
            }
        evidence[part.name] = {"trace": trace, "origin_mm": list(part.origin_mm)}
    proposed = Custom(kind="custom.v1", graph=graph, profile_rules=rules)
    check = request.model_copy(update={"mode": "proposal", "components": [], "proposal": proposed})
    source, report, masks = extract(check)
    report.update(mode="assembly", components=evidence)
    report["assumptions"] = [
        "Photographed components at declared translations. Assembly views check the combined silhouette. Hidden fits, attachment and scale still need confirmation."
    ]
    return source, report, masks


def image_trace(request: ImageDesign) -> dict[str, object]:
    """Trace an attached photo or closed pen loops. Use paired mode with a front reference to infer depth and height from aligned views. Add right to recover side profiles from a third photo. In assembly mode supply isolated component images, dimensions and origins plus an overall reference. Returns editable geometry and assumptions before building. Use image_to_cad to build and compare a STEP preview."""
    source, report, _ = extract(request)
    return {"source": source.model_dump(), "trace": report}


def prepare_image(request):
    source, report, mask = extract(request)
    return Write(
        project=request.project,
        branch=request.branch,
        base=request.base,
        key=request.key,
        source=source,
    ), (report, mask)


def check_picture(root, reference):
    report, mask = reference
    save(root, "image-trace.json", report)
    mask[0].save(root / "image-mask.png")
    if len(mask) > 1:
        mask[1].save(root / "front-mask.png")
    if len(mask) > 2:
        mask[2].save(root / "right-mask.png")
    worker("picture_check", root)
    return json.loads((root / "image-check.json").read_text())


def image_to_cad(request: ImagePreview) -> dict[str, object]:
    """Reconstruct an editable part or test an agent's multi-part proposal against an image. Reopen STEP and compare calibrated projected material and holes. Estimates require dimensions before commit."""
    from .change import preview

    command, reference = prepare_image(request)
    return preview(command, picture_reference=reference)
