"""Phase 2 Module Scaffold: Empty-Site Photograph Upload & AI Site Understanding.

Handles strict image upload validation (magic bytes, extension, size limits),
site survey input validation, and structured site observation contracts.
Never invents missing plot dimensions, soil bearing capacity, or boundary surveys.
"""

from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field

from . import (
    DESIGN_CATEGORIES,
    DesignStudioPhasePendingError,
    DesignStudioValidationError,
    build_module_descriptor,
)

MODULE_INFO = build_module_descriptor(
    name="site_analysis",
    phase=2,
    milestone="Empty-site photograph upload & Gemini site observation",
    status="scaffolded",
    summary="Validates JPG/JPEG/PNG/WEBP site photos and survey metadata; extracts visible observations vs. unknowns.",
)

ALLOWED_SITE_PHOTO_EXTS = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
MAX_SITE_PHOTO_BYTES = 8 * 1024 * 1024
MAX_SITE_PHOTOS_PER_SURVEY = 4
ALLOWED_DIRECTIONS = ("Unknown", "North", "North-East", "East", "South-East", "South", "South-West", "West", "North-West")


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

    return {
        "category": cat,
        "plot_length_m": round(float(plot_length_m), 3) if plot_length_m is not None else None,
        "plot_width_m": round(float(plot_width_m), 3) if plot_width_m is not None else None,
        "road_width_m": round(float(road_width_m), 3) if road_width_m is not None else None,
        "north_direction": direction,
        "proposed_floors": proposed_floors,
        "intended_use": (intended_use or "").strip()[:160],
    }


def analyze_site_survey(*_args, **_kwargs) -> SiteObservationSchema:
    """Phase 2 entrypoint placeholder: invoke Gemini multimodal site observation."""
    raise DesignStudioPhasePendingError(
        MODULE_INFO.name, MODULE_INFO.phase, MODULE_INFO.milestone
    )
