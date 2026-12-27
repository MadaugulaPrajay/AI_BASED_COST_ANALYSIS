"""Phase 2 Active Module: Site/Plot Geometry, Setbacks, Corner Plots & Gemini Photo Observation.

Deterministic Python calculations handle all plot areas, perimeters, unit conversions,
setback envelopes, ground coverage, open space, and FAR/FSI checks across all 4 principal
road directions and all 4 corner-plot configurations.

Gemini Vision is strictly limited to observing visible site photo features and flagging
unknowns; it never invents plot measurements, boundary lines, soil SBC, or bylaws.
"""

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from . import (
    DESIGN_CATEGORIES,
    DesignStudioValidationError,
    build_module_descriptor,
)
from .building_design import ZoningRulesConfig, compute_allowable_envelope
from .units import from_meters, from_sqm, normalize_linear_unit, to_meters, to_sqm

MODULE_INFO = build_module_descriptor(
    name="site_analysis",
    phase=2,
    milestone="Plot geometry, setback envelope, corner plots & site photo observation",
    status="active",
    summary="Calculates dual-unit plot metrics, 8 road/corner configurations, setbacks, and site photo AI observations.",
)

ALLOWED_SITE_PHOTO_EXTS = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
MAX_SITE_PHOTO_BYTES = 8 * 1024 * 1024
MAX_SITE_PHOTOS_PER_SURVEY = 4
ALLOWED_DIRECTIONS = (
    "Unknown",
    "North",
    "North-East",
    "East",
    "South-East",
    "South",
    "South-West",
    "West",
    "North-West",
)

ROAD_CONFIGURATIONS: dict[str, dict[str, Any]] = {
    "north": {
        "label": "North-Facing Road",
        "is_corner": False,
        "road_boundaries": ("North",),
        "secondary_road": None,
        "note": "Primary street setback applies along the North boundary.",
    },
    "south": {
        "label": "South-Facing Road",
        "is_corner": False,
        "road_boundaries": ("South",),
        "secondary_road": None,
        "note": "Primary street setback applies along the South boundary.",
    },
    "east": {
        "label": "East-Facing Road",
        "is_corner": False,
        "road_boundaries": ("East",),
        "secondary_road": None,
        "note": "Primary street setback applies along the East boundary.",
    },
    "west": {
        "label": "West-Facing Road",
        "is_corner": False,
        "road_boundaries": ("West",),
        "secondary_road": None,
        "note": "Primary street setback applies along the West boundary.",
    },
    "northeast": {
        "label": "North-East Corner Plot (Two Roads)",
        "is_corner": True,
        "road_boundaries": ("North", "East"),
        "secondary_road": "East",
        "note": "Corner plot abutting North & East roads; verify dual road setbacks and corner sightline splay.",
    },
    "southeast": {
        "label": "South-East Corner Plot (Two Roads)",
        "is_corner": True,
        "road_boundaries": ("South", "East"),
        "secondary_road": "East",
        "note": "Corner plot abutting South & East roads; verify dual road setbacks and corner sightline splay.",
    },
    "northwest": {
        "label": "North-West Corner Plot (Two Roads)",
        "is_corner": True,
        "road_boundaries": ("North", "West"),
        "secondary_road": "West",
        "note": "Corner plot abutting North & West roads; verify dual road setbacks and corner sightline splay.",
    },
    "southwest": {
        "label": "South-West Corner Plot (Two Roads)",
        "is_corner": True,
        "road_boundaries": ("South", "West"),
        "secondary_road": "West",
        "note": "Corner plot abutting South & West roads; verify dual road setbacks and corner sightline splay.",
    },
}

ALLOWED_PLOT_SHAPES = ("rectangular", "square", "irregular")
ALLOWED_SITE_SLOPES = (
    "flat",
    "gentle_toward_north",
    "gentle_toward_east",
    "gentle_toward_south",
    "gentle_toward_west",
    "undulating_survey_required",
)


class SiteObservationSchema(BaseModel):
    """Structured output contract for Phase 2 Gemini site photograph understanding."""

    visible_site_conditions: list[str] = Field(default_factory=list)
    vegetation_notes: list[str] = Field(default_factory=list)
    existing_structures: list[str] = Field(default_factory=list)
    visible_access_roads: list[str] = Field(default_factory=list)
    possible_obstacles: list[str] = Field(default_factory=list)
    neighbouring_buildings: list[str] = Field(default_factory=list)
    potential_constraints: list[str] = Field(default_factory=list)
    unknown_factors: list[str] = Field(default_factory=list)
    assumptions_notice: list[str] = Field(default_factory=list)
    confidence: Literal["low", "medium", "high"] = "low"


@dataclass
class Plot:
    """Deterministic plot calculator supporting cardinal & corner roads in ft or m."""

    length: float
    width: float
    unit: str = "ft"
    road_direction: str = "north"
    road_width: float = 30.0
    secondary_road_width: Optional[float] = None
    plot_shape: str = "rectangular"
    custom_area: Optional[float] = None

    def calculate(self) -> dict:
        if self.length <= 0 or self.width <= 0:
            raise DesignStudioValidationError("Plot dimensions must be positive.")
        unit_norm = normalize_linear_unit(self.unit)
        road_key = normalize_road_direction(self.road_direction)
        shape = (self.plot_shape or "rectangular").strip().lower()
        if shape not in ALLOWED_PLOT_SHAPES:
            raise DesignStudioValidationError(f"Plot shape must be one of: {', '.join(ALLOWED_PLOT_SHAPES)}.")
        if self.road_width <= 0:
            raise DesignStudioValidationError("Primary road width must be positive.")
        if self.secondary_road_width is not None and self.secondary_road_width <= 0:
            raise DesignStudioValidationError("Secondary road width must be positive.")

        area_unit = "sqft" if unit_norm == "ft" else "m2"
        if shape == "irregular":
            if self.custom_area is None or self.custom_area <= 0:
                raise DesignStudioValidationError(
                    "Irregular plots require a surveyed total plot area; AI cannot guess boundary geometry."
                )
            area_in_unit = float(self.custom_area)
        else:
            area_in_unit = float(self.length) * float(self.width)

        perimeter_in_unit = 2.0 * (float(self.length) + float(self.width))
        length_m = to_meters(self.length, unit_norm, "Plot length")
        width_m = to_meters(self.width, unit_norm, "Plot width")
        area_sqm = to_sqm(area_in_unit, area_unit, "Plot area")
        area_sqft = from_sqm(area_sqm, "sqft")
        perimeter_m = to_meters(perimeter_in_unit, unit_norm, "Plot perimeter")
        road_meta = ROAD_CONFIGURATIONS[road_key]

        return {
            "plot": asdict(self),
            "unit": unit_norm,
            "area_unit": area_unit,
            "area": round(area_in_unit, 3),
            "area_sqm": round(area_sqm, 3),
            "area_sqft": round(area_sqft, 2),
            "length_m": round(length_m, 3),
            "width_m": round(width_m, 3),
            "length_ft": round(from_meters(length_m, "ft"), 2),
            "width_ft": round(from_meters(width_m, "ft"), 2),
            "perimeter": round(perimeter_in_unit, 3),
            "perimeter_m": round(perimeter_m, 3),
            "road_direction": road_key,
            "road_label": road_meta["label"],
            "is_corner_plot": road_meta["is_corner"],
            "road_boundaries": list(road_meta["road_boundaries"]),
            "road_note": road_meta["note"],
            "status": "calculated",
        }


def normalize_road_direction(road_direction: str) -> str:
    cleaned = (road_direction or "").strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    if cleaned not in ROAD_CONFIGURATIONS:
        allowed = ", ".join(ROAD_CONFIGURATIONS.keys())
        raise DesignStudioValidationError(f"Unsupported road direction '{road_direction}'. Allowed: {allowed}.")
    return cleaned


def validate_site_photo_upload(file_storage) -> tuple[str, str]:
    """Validate uploaded empty-site photo (.jpg/.jpeg/.png/.webp) by extension, size & magic bytes."""
    if not file_storage or not file_storage.filename:
        raise DesignStudioValidationError("Select a site photograph (JPG, JPEG, PNG, or WEBP).")

    ext = Path(file_storage.filename).suffix.lower().strip()
    if ext not in ALLOWED_SITE_PHOTO_EXTS:
        raise DesignStudioValidationError("Only JPG, JPEG, PNG, and WEBP site photographs are permitted.")

    stream = file_storage.stream
    pos = stream.tell()
    header = stream.read(16)
    stream.seek(0, 2)
    size_bytes = stream.tell()
    stream.seek(pos)

    if size_bytes <= 0 or not header:
        raise DesignStudioValidationError("Uploaded site photograph is empty.")
    if size_bytes > MAX_SITE_PHOTO_BYTES:
        raise DesignStudioValidationError("Each site photograph must not exceed 8 MB.")

    if ext == ".png" and not header.startswith(b"\x89PNG\r\n\x1a\n"):
        raise DesignStudioValidationError("Invalid PNG file signature.")
    if ext in (".jpg", ".jpeg") and not header.startswith(b"\xff\xd8\xff"):
        raise DesignStudioValidationError("Invalid JPEG file signature.")
    if ext == ".webp" and not (header[:4] == b"RIFF" and header[8:12] == b"WEBP"):
        raise DesignStudioValidationError("Invalid WEBP file signature.")

    return ext.lstrip("."), ALLOWED_SITE_PHOTO_EXTS[ext]


def validate_site_survey_inputs(
    *,
    category: str,
    plot_length_m: float | None,
    plot_width_m: float | None,
    road_width_m: float | None,
    north_direction: str,
    proposed_floors: int,
    intended_use: str,
    road_direction: str = "north",
    plot_shape: str = "rectangular",
) -> dict:
    """Validate user-confirmed site survey parameters without fabricating omitted numbers."""
    cat = (category or "").strip()
    if cat not in DESIGN_CATEGORIES:
        raise DesignStudioValidationError(f"Building category must be one of: {', '.join(DESIGN_CATEGORIES)}.")

    for val, label in (
        (plot_length_m, "Plot length (m)"),
        (plot_width_m, "Plot width (m)"),
        (road_width_m, "Road width (m)"),
    ):
        if val is not None and (val <= 0 or val > 5000):
            raise DesignStudioValidationError(f"{label} must be greater than 0 and within 5000 m.")

    if not isinstance(proposed_floors, int) or proposed_floors < 1 or proposed_floors > 100:
        raise DesignStudioValidationError("Proposed floors must be an integer between 1 and 100.")

    direction = (north_direction or "Unknown").strip()
    if direction not in ALLOWED_DIRECTIONS:
        raise DesignStudioValidationError("Select a valid compass orientation for North direction.")

    road_key = normalize_road_direction(road_direction)
    shape = (plot_shape or "rectangular").strip().lower()
    if shape not in ALLOWED_PLOT_SHAPES:
        raise DesignStudioValidationError(f"Plot shape must be one of: {', '.join(ALLOWED_PLOT_SHAPES)}.")

    return {
        "category": cat,
        "plot_length_m": round(float(plot_length_m), 3) if plot_length_m is not None else None,
        "plot_width_m": round(float(plot_width_m), 3) if plot_width_m is not None else None,
        "road_width_m": round(float(road_width_m), 3) if road_width_m is not None else None,
        "road_direction": road_key,
        "plot_shape": shape,
        "north_direction": direction,
        "proposed_floors": proposed_floors,
        "intended_use": (intended_use or "").strip()[:160],
    }


def calculate_site_and_setback_analysis(
    *,
    length: float,
    width: float,
    unit: str = "ft",
    road_direction: str = "north",
    road_width: float = 30.0,
    secondary_road_width: Optional[float] = None,
    plot_shape: str = "rectangular",
    custom_area: Optional[float] = None,
    front_setback: float = 5.0,
    rear_setback: float = 5.0,
    left_setback: float = 4.0,
    right_setback: float = 4.0,
    setback_unit: Optional[str] = None,
    proposed_floors: int = 3,
    max_ground_coverage_pct: float = 60.0,
    max_far: float = 2.0,
    proposed_ground_footprint: Optional[float] = None,
    soil_bearing_kpa: Optional[float] = None,
    groundwater_depth_m: Optional[float] = None,
    seepage_observed: bool = False,
    site_slope: str = "flat",
    jurisdiction_authority: str = "",
) -> dict:
    """Compute complete plot metrics, buildable envelope, coverage, open space, and site flags."""
    unit_norm = normalize_linear_unit(unit)
    sb_unit = normalize_linear_unit(setback_unit or unit_norm)

    plot_res = Plot(
        length=length,
        width=width,
        unit=unit_norm,
        road_direction=road_direction,
        road_width=road_width,
        secondary_road_width=secondary_road_width,
        plot_shape=plot_shape,
        custom_area=custom_area,
    ).calculate()

    if proposed_floors < 1 or proposed_floors > 100:
        raise DesignStudioValidationError("Proposed floors must be between 1 and 100.")
    if not 5.0 <= float(max_ground_coverage_pct) <= 100.0:
        raise DesignStudioValidationError("Max permissible ground coverage (%) must be between 5 and 100.")
    if not 0.1 <= float(max_far) <= 20.0:
        raise DesignStudioValidationError("Max permissible FAR/FSI must be between 0.1 and 20.0.")

    front_m = to_meters(front_setback, sb_unit, "Front setback", allow_zero=True)
    rear_m = to_meters(rear_setback, sb_unit, "Rear setback", allow_zero=True)
    left_m = to_meters(left_setback, sb_unit, "Left setback", allow_zero=True)
    right_m = to_meters(right_setback, sb_unit, "Right setback", allow_zero=True)

    width_m = plot_res["width_m"]
    length_m = plot_res["length_m"]

    env = compute_allowable_envelope(
        plot_width_m=width_m,
        plot_length_m=length_m,
        rules=ZoningRulesConfig(
            front_setback_m=front_m,
            rear_setback_m=rear_m,
            left_setback_m=left_m,
            right_setback_m=right_m,
            max_ground_coverage_pct=float(max_ground_coverage_pct),
            max_far=float(max_far),
            authority_note=jurisdiction_authority or ZoningRulesConfig.authority_note,
        ),
        proposed_floors=proposed_floors,
        plot_area_override_m2=plot_res["area_sqm"],
    )

    if proposed_ground_footprint is not None:
        area_u = "sqft" if unit_norm == "ft" else "m2"
        proposed_ground_m2 = to_sqm(proposed_ground_footprint, area_u, "Proposed ground plinth area")
    else:
        proposed_ground_m2 = env["max_ground_coverage_m2"]

    plot_area_m2 = plot_res["area_sqm"]
    ground_coverage_pct = round((proposed_ground_m2 / plot_area_m2) * 100.0, 2)
    open_space_m2 = round(max(0.0, plot_area_m2 - proposed_ground_m2), 3)
    open_space_pct = round(max(0.0, 100.0 - ground_coverage_pct), 2)

    warnings: list[str] = []
    if proposed_ground_m2 > env["setback_footprint_m2"] + 0.01:
        warnings.append(
            f"Proposed ground plinth ({proposed_ground_m2:.2f} m2) exceeds net setback box ({env['setback_footprint_m2']:.2f} m2)."
        )
    if ground_coverage_pct > float(max_ground_coverage_pct) + 0.01:
        warnings.append(
            f"Proposed ground coverage ({ground_coverage_pct:.2f}%) exceeds configured limit ({float(max_ground_coverage_pct):.1f}%)."
        )
    if plot_res["is_corner_plot"] and min(left_m, right_m) < min(front_m, 1.5):
        warnings.append(
            "Corner plot detected: verify secondary road setback & corner chamfer splay under local bylaws."
        )
    if seepage_observed:
        warnings.append(
            "Site seepage observed: plan perimeter subsoil/surface drainage separately from sanitary sewage and waterproof substructure."
        )
    if groundwater_depth_m is not None and groundwater_depth_m <= 2.5:
        warnings.append(
            f"Shallow groundwater noted ({groundwater_depth_m:.2f} m): check dewatering, uplift, and septic tank setback rules."
        )
    if soil_bearing_kpa is None:
        warnings.append("Safe Bearing Capacity (SBC) missing: geotechnical borehole investigation required before footing design.")
    if plot_shape == "irregular":
        warnings.append("Irregular boundary shape: setback envelope box is bounding-rectangle only; overlay CAD survey boundary.")

    return {
        "plot": plot_res,
        "setbacks_m": {
            "front": round(front_m, 3),
            "rear": round(rear_m, 3),
            "left": round(left_m, 3),
            "right": round(right_m, 3),
        },
        "setbacks_ft": {
            "front": round(from_meters(front_m, "ft", allow_zero=True), 2),
            "rear": round(from_meters(rear_m, "ft", allow_zero=True), 2),
            "left": round(from_meters(left_m, "ft", allow_zero=True), 2),
            "right": round(from_meters(right_m, "ft", allow_zero=True), 2),
        },
        "envelope": {
            **env,
            "buildable_width_ft": round(from_meters(env["buildable_width_m"], "ft"), 2),
            "buildable_length_ft": round(from_meters(env["buildable_length_m"], "ft"), 2),
            "setback_footprint_sqft": round(from_sqm(env["setback_footprint_m2"], "sqft"), 2),
            "max_ground_coverage_sqft": round(from_sqm(env["max_ground_coverage_m2"], "sqft"), 2),
            "max_total_bua_sqft": round(from_sqm(env["max_total_bua_m2"], "sqft"), 2),
            "proposed_ground_plinth_m2": round(proposed_ground_m2, 3),
            "proposed_ground_plinth_sqft": round(from_sqm(proposed_ground_m2, "sqft"), 2),
            "ground_coverage_pct": ground_coverage_pct,
            "open_space_m2": open_space_m2,
            "open_space_sqft": round(from_sqm(open_space_m2, "sqft", allow_zero=True), 2),
            "open_space_pct": open_space_pct,
        },
        "site_conditions": {
            "slope": site_slope,
            "soil_bearing_kpa": soil_bearing_kpa,
            "groundwater_depth_m": groundwater_depth_m,
            "seepage_observed": bool(seepage_observed),
            "jurisdiction_authority": jurisdiction_authority or "Local Municipal / NBC Guidelines (Verify Locally)",
        },
        "warnings": warnings,
        "regulatory_notice": (
            "Computed area, coverage, and setback metrics are preliminary feasibility figures based on user inputs. "
            "Permissible FAR/FSI, TDR, parking, and municipal approvals must be verified against local development bylaws."
        ),
    }


def analyze_site_photos_with_gemini(
    photo_blobs: list[tuple[bytes, str, str]],
    survey_summary: str = "",
    *,
    usage_count_today: int = 0,
    config=None,
    client_factory: Optional[Callable[[str], object]] = None,
) -> dict:
    """Invoke Gemini Vision to observe visible features in empty-site photos without inventing measurements."""
    if not photo_blobs:
        return {
            "ok": False,
            "error_code": "NO_PHOTOS",
            "message": "Attach at least one empty-site photo (JPG/PNG/WEBP) for visual site analysis.",
        }

    from google.genai import types
    from gemini_service import (
        ENGINEERING_WARNING,
        _generate_with_resilience,
        _map_api_error,
        _strip_json_fences,
        create_gemini_client,
        load_gemini_config,
    )

    cfg = config or load_gemini_config()
    if not cfg.is_configured:
        return {
            "ok": False,
            "model": cfg.model,
            "error_code": "MISSING_API_KEY",
            "message": "GEMINI_API_KEY is not configured; deterministic plot and Vastu calculations remain fully functional.",
        }
    if usage_count_today >= cfg.daily_limit:
        return {
            "ok": False,
            "model": cfg.model,
            "error_code": "USAGE_LIMIT_EXCEEDED",
            "message": f"Daily Gemini usage limit ({cfg.daily_limit}) reached.",
        }

    system_instruction = (
        "You are a civil engineering site inspector reviewing photographs of an empty construction plot.\n"
        "STRICT RULES:\n"
        "1. Report ONLY visually observable features (access road, trees/vegetation, neighbouring structures, utility poles, debris, standing water/seepage).\n"
        "2. NEVER estimate plot length/width, soil bearing capacity, property boundary coordinates, or structural approval from photos.\n"
        "3. Always list property boundary survey, geotechnical soil test, and underground utilities in unknown_factors unless clearly evidenced.\n"
        "4. Return strict JSON matching SiteObservationSchema."
    )
    parts: list[Any] = [
        f"Empty construction site context provided by engineer: {survey_summary or 'Site photo review requested.'}"
    ]
    for data_bytes, mime_type, _fname in photo_blobs[:MAX_SITE_PHOTOS_PER_SURVEY]:
        parts.append(types.Part.from_bytes(data=data_bytes, mime_type=mime_type))

    factory = client_factory or create_gemini_client
    try:
        client = factory(cfg.api_key)
        gen_config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=SiteObservationSchema,
            max_output_tokens=cfg.max_output_tokens,
            temperature=0.1,
        )
        response, active_model = _generate_with_resilience(client, cfg, parts, gen_config)
        raw_text = _strip_json_fences(getattr(response, "text", None) or "")
        if not raw_text:
            return {
                "ok": False,
                "model": active_model,
                "error_code": "EMPTY_RESPONSE",
                "message": "Gemini Vision returned an empty site observation payload.",
            }
        parsed = SiteObservationSchema.model_validate_json(raw_text)
        return {
            "ok": True,
            "model": active_model,
            "observations": parsed.model_dump(),
            "engineering_warning": ENGINEERING_WARNING,
        }
    except ValidationError as exc:
        return {
            "ok": False,
            "model": cfg.model,
            "error_code": "INVALID_AI_RESPONSE",
            "message": f"Invalid site observation JSON from Gemini: {exc.errors()[0]['msg']}",
        }
    except Exception as exc:
        return _map_api_error(exc, cfg)


def analyze_site_survey(*_args, **_kwargs) -> SiteObservationSchema:
    """Compatibility helper: call analyze_site_photos_with_gemini when photos are supplied."""
    photo_blobs = _kwargs.get("photo_blobs")
    if not photo_blobs:
        raise DesignStudioValidationError(
            "Pass photo_blobs=(bytes, mime, filename) or use calculate_site_and_setback_analysis() for plot math."
        )
    res = analyze_site_photos_with_gemini(
        photo_blobs,
        survey_summary=_kwargs.get("survey_summary", ""),
        usage_count_today=_kwargs.get("usage_count_today", 0),
        config=_kwargs.get("config"),
        client_factory=_kwargs.get("client_factory"),
    )
    if not res.get("ok"):
        raise DesignStudioValidationError(res.get("message") or "Site photo analysis failed.")
    return SiteObservationSchema.model_validate(res["observations"])
