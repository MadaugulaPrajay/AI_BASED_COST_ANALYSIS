"""Canonical BuildingModel schema acting as single source of truth across 2D, 3D, BIM & BOQ.

Every design/visualization/estimation module reads and updates this validated JSON contract
instead of maintaining disconnected ad-hoc representations.
"""

from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import DESIGN_DISCLAIMER, DesignStudioValidationError, build_module_descriptor

MODULE_INFO = build_module_descriptor(
    name="building_model",
    phase=1,
    milestone="Shared BuildingModel schema & validation",
    status="active_schema",
    summary="Pydantic-validated canonical JSON schema unifying site, floors, rooms, structural elements, materials & assumptions.",
)


class SetbackSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    front_m: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    rear_m: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    left_m: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    right_m: Optional[float] = Field(default=None, ge=0.0, le=100.0)


class SiteSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plot_width_m: Optional[float] = Field(default=None, gt=0.0, le=5000.0)
    plot_length_m: Optional[float] = Field(default=None, gt=0.0, le=5000.0)
    plot_shape: Literal["rectangular", "square", "corner", "irregular"] = "rectangular"
    custom_plot_area_m2: Optional[float] = Field(default=None, gt=0.0, le=1_000_000.0)
    road_direction: str = Field(default="north", max_length=32)
    secondary_road_direction: Optional[str] = Field(default=None, max_length=32)
    road_width_m: Optional[float] = Field(default=None, gt=0.0, le=200.0)
    secondary_road_width_m: Optional[float] = Field(default=None, gt=0.0, le=200.0)
    display_unit: Literal["ft", "m"] = "ft"
    orientation: str = Field(default="unknown", max_length=32)
    site_slope: str = Field(default="flat", max_length=60)
    soil_bearing_kpa: Optional[float] = Field(default=None, gt=0.0, le=5000.0)
    groundwater_depth_m: Optional[float] = Field(default=None, ge=0.0, le=200.0)
    seepage_observed: bool = False
    seepage_notes: str = Field(default="", max_length=250)
    jurisdiction_authority: str = Field(default="", max_length=120)
    existing_utilities: str = Field(default="", max_length=250)
    setbacks: SetbackSpec = Field(default_factory=SetbackSpec)


class FloorSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level_index: int = Field(ge=-3, le=100)
    name: str = Field(min_length=1, max_length=60)
    elevation_m: float = Field(ge=-20.0, le=500.0)
    floor_height_m: float = Field(default=3.0, gt=1.8, le=15.0)
    slab_thickness_m: float = Field(default=0.15, ge=0.08, le=1.0)


class RoomSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    room_id: str = Field(min_length=1, max_length=40)
    floor_level: int = Field(ge=-3, le=100)
    name: str = Field(min_length=1, max_length=80)
    usage: str = Field(default="living", max_length=40)
    x_m: float = Field(ge=0.0, le=5000.0)
    y_m: float = Field(ge=0.0, le=5000.0)
    width_m: float = Field(gt=0.3, le=500.0)
    length_m: float = Field(gt=0.3, le=500.0)
    vastu_zone: str = Field(default="", max_length=32)
    is_enclosed: bool = True


class WallSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    wall_id: str = Field(min_length=1, max_length=40)
    floor_level: int = Field(ge=-3, le=100)
    x1_m: float = Field(ge=0.0, le=5000.0)
    y1_m: float = Field(ge=0.0, le=5000.0)
    x2_m: float = Field(ge=0.0, le=5000.0)
    y2_m: float = Field(ge=0.0, le=5000.0)
    thickness_m: float = Field(default=0.23, ge=0.05, le=1.5)
    height_m: float = Field(default=3.0, gt=0.5, le=15.0)
    kind: Literal["exterior", "interior", "parapet", "retaining"] = "exterior"


class ColumnSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    column_id: str = Field(min_length=1, max_length=40)
    floor_level: int = Field(ge=-3, le=100)
    x_m: float = Field(ge=0.0, le=5000.0)
    y_m: float = Field(ge=0.0, le=5000.0)
    width_m: float = Field(default=0.30, ge=0.15, le=3.0)
    depth_m: float = Field(default=0.45, ge=0.15, le=3.0)
    height_m: float = Field(default=3.0, gt=0.5, le=15.0)


class BeamSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    beam_id: str = Field(min_length=1, max_length=40)
    floor_level: int = Field(ge=-3, le=100)
    x1_m: float
    y1_m: float
    x2_m: float
    y2_m: float
    width_m: float = Field(default=0.23, ge=0.15, le=2.0)
    depth_m: float = Field(default=0.45, ge=0.20, le=3.0)


class SlabSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slab_id: str = Field(min_length=1, max_length=40)
    floor_level: int = Field(ge=-3, le=100)
    x_m: float = Field(ge=0.0, le=5000.0)
    y_m: float = Field(ge=0.0, le=5000.0)
    width_m: float = Field(gt=0.3, le=500.0)
    length_m: float = Field(gt=0.3, le=500.0)
    thickness_m: float = Field(default=0.15, ge=0.08, le=1.0)


class FootingSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    footing_id: str = Field(min_length=1, max_length=40)
    x_m: float = Field(ge=0.0, le=5000.0)
    y_m: float = Field(ge=0.0, le=5000.0)
    length_m: float = Field(gt=0.3, le=20.0)
    width_m: float = Field(gt=0.3, le=20.0)
    depth_m: float = Field(gt=0.1, le=5.0)
    excavation_depth_m: float = Field(default=1.5, gt=0.2, le=15.0)


class OpeningSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    opening_id: str = Field(min_length=1, max_length=40)
    wall_id: str = Field(min_length=1, max_length=40)
    floor_level: int = Field(ge=-3, le=100)
    kind: Literal["door", "window", "ventilator"] = "door"
    width_m: float = Field(gt=0.2, le=20.0)
    height_m: float = Field(gt=0.2, le=10.0)
    sill_height_m: float = Field(default=0.0, ge=0.0, le=5.0)
    offset_m: Optional[float] = Field(default=None, ge=0.0, le=500.0)
    swing_inward: bool = True


class StairSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stair_id: str = Field(min_length=1, max_length=40)
    floor_level: int = Field(ge=-3, le=100)
    x_m: float = Field(ge=0.0, le=5000.0)
    y_m: float = Field(ge=0.0, le=5000.0)
    width_m: float = Field(gt=0.5, le=50.0)
    length_m: float = Field(gt=0.5, le=50.0)
    risers: int = Field(default=17, ge=4, le=100)
    tread_m: float = Field(default=0.27, ge=0.2, le=0.5)
    riser_m: float = Field(default=0.175, ge=0.1, le=0.25)
    flight_direction: str = Field(default="N", max_length=8)


class ServicePointSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    point_id: str = Field(min_length=1, max_length=40)
    floor_level: int = Field(ge=-3, le=100)
    discipline: Literal["electrical", "plumbing", "drainage"]
    symbol: str = Field(min_length=1, max_length=32)
    x_m: float = Field(ge=0.0, le=5000.0)
    y_m: float = Field(ge=0.0, le=5000.0)
    label: str = Field(default="", max_length=60)


class MaterialSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str = Field(min_length=1, max_length=60)
    specification: str = Field(min_length=1, max_length=120)
    grade: str = Field(default="", max_length=40)


class AssumptionSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field_key: str = Field(min_length=1, max_length=80)
    note: str = Field(min_length=1, max_length=250)
    source: Literal["user_confirmed", "ai_inferred", "nbc_default"] = "nbc_default"
    approved: bool = False


class BuildingModel(BaseModel):
    """Canonical data contract shared across Design Studio & Cost Estimation."""

    model_config = ConfigDict(extra="forbid")
    schema_version: str = "1.1"
    project_type: Literal["Residential", "Commercial", "Institutional", "Mixed-Use"] = "Residential"
    building_type: str = Field(default="G+2", min_length=1, max_length=40)
    units: Literal["meters"] = "meters"
    site: SiteSpec = Field(default_factory=SiteSpec)
    program: dict = Field(default_factory=dict)
    vastu: dict = Field(default_factory=dict)
    services_summary: dict = Field(default_factory=dict)
    floors: list[FloorSpec] = Field(default_factory=list)
    rooms: list[RoomSpec] = Field(default_factory=list)
    walls: list[WallSpec] = Field(default_factory=list)
    columns: list[ColumnSpec] = Field(default_factory=list)
    beams: list[BeamSpec] = Field(default_factory=list)
    slabs: list[SlabSpec] = Field(default_factory=list)
    footings: list[FootingSpec] = Field(default_factory=list)
    doors: list[OpeningSpec] = Field(default_factory=list)
    windows: list[OpeningSpec] = Field(default_factory=list)
    stairs: list[StairSpec] = Field(default_factory=list)
    service_points: list[ServicePointSpec] = Field(default_factory=list)
    materials: list[MaterialSpec] = Field(default_factory=list)
    assumptions: list[AssumptionSpec] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    design_status: Literal["preliminary", "reviewed", "approved"] = "preliminary"
    engineering_disclaimer: str = DESIGN_DISCLAIMER

    @model_validator(mode="after")
    def _ensure_consistent_levels(self):
        defined_levels = {f.level_index for f in self.floors}
        if defined_levels:
            for coll_name in ("rooms", "walls", "columns", "beams", "slabs", "stairs", "service_points"):
                for item in getattr(self, coll_name):
                    if item.floor_level not in defined_levels:
                        raise ValueError(
                            f"{coll_name} references undefined floor_level={item.floor_level}."
                        )
        return self


def create_empty_building_model(
    *,
    project_type: str = "Residential",
    building_type: str = "G+2",
    plot_width_m: Optional[float] = None,
    plot_length_m: Optional[float] = None,
    road_width_m: Optional[float] = None,
    orientation: str = "unknown",
) -> BuildingModel:
    """Create a validated initial BuildingModel preserving unknowns explicitly."""
    unknowns: list[str] = []
    if plot_width_m is None or plot_length_m is None:
        unknowns.append("Verified plot dimensions (length & width) must be confirmed from survey.")
    if road_width_m is None:
        unknowns.append("Abutting road width required for setback and FAR checks.")
    unknowns.append("Geotechnical soil bearing capacity requires site investigation.")

    try:
        return BuildingModel(
            project_type=project_type,
            building_type=building_type,
            site=SiteSpec(
                plot_width_m=plot_width_m,
                plot_length_m=plot_length_m,
                road_width_m=road_width_m,
                orientation=(orientation or "unknown").strip()[:32],
            ),
            unknowns=unknowns,
        )
    except ValidationError as exc:
        raise DesignStudioValidationError(f"Invalid BuildingModel parameters: {exc.errors()[0]['msg']}") from exc


def validate_building_model(payload: dict) -> BuildingModel:
    """Validate and normalize an incoming dict payload into BuildingModel."""
    if not isinstance(payload, dict):
        raise DesignStudioValidationError("BuildingModel payload must be a JSON object.")
    try:
        return BuildingModel.model_validate(payload)
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(x) for x in first.get("loc", []))
        raise DesignStudioValidationError(f"BuildingModel error at '{loc}': {first['msg']}") from exc


def compute_model_metrics(model: BuildingModel) -> dict:
    """Compute deterministic summary metrics directly from canonical BuildingModel data."""
    room_area = round(sum(r.width_m * r.length_m for r in model.rooms), 4)
    slab_area = round(sum(s.width_m * s.length_m for s in model.slabs), 4)
    plot_area = None
    far_achieved = None
    if model.site.plot_width_m and model.site.plot_length_m:
        plot_area = round(model.site.plot_width_m * model.site.plot_length_m, 4)
        built_area = slab_area if slab_area > 0 else room_area
        if plot_area > 0 and built_area > 0:
            far_achieved = round(built_area / plot_area, 4)

    return {
        "floor_count": len(model.floors),
        "room_count": len(model.rooms),
        "total_room_area_m2": room_area,
        "total_slab_area_m2": slab_area,
        "plot_area_m2": plot_area,
        "achieved_far": far_achieved,
        "wall_count": len(model.walls),
        "column_count": len(model.columns),
        "beam_count": len(model.beams),
        "footing_count": len(model.footings),
        "opening_count": len(model.doors) + len(model.windows),
        "stair_count": len(model.stairs),
        "service_point_count": len(model.service_points),
        "unapproved_assumptions": sum(1 for a in model.assumptions if not a.approved),
        "unknown_count": len(model.unknowns),
    }
