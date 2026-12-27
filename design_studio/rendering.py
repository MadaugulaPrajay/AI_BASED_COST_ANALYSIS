"""Phase 7 Active Module: Architectural Render Presets & Visualization Job Specifier."""

from typing import Any

from . import DESIGN_DISCLAIMER, DesignStudioValidationError, build_module_descriptor
from .building_3d import ARCHITECTURAL_COLOR_THEMES
from .building_model import BuildingModel

MODULE_INFO = build_module_descriptor(
    name="rendering",
    phase=7,
    milestone="Material presets, browser PBR snapshots & render job specs",
    status="active",
    summary="Configures exterior/interior lighting viewpoints, material themes & snapshot render jobs.",
)

RENDER_PRESETS = ("daylight_exterior", "golden_hour_exterior", "cutaway_interior", "axonometric_bim")

RENDER_PRESET_DETAILS: dict[str, dict[str, Any]] = {
    "daylight_exterior": {
        "label": "Daylight Architectural Exterior",
        "yaw": 0.72,
        "pitch": 0.38,
        "zoom": 1.05,
        "cutaway": False,
        "sky_top": "#dbeefe",
        "sky_bottom": "#f7fbff",
        "sun_light": [0.55, 0.78, 0.32],
    },
    "golden_hour_exterior": {
        "label": "Golden Hour Sunset Render",
        "yaw": -0.68,
        "pitch": 0.32,
        "zoom": 1.12,
        "cutaway": False,
        "sky_top": "#fde2c4",
        "sky_bottom": "#fef6ec",
        "sun_light": [-0.72, 0.45, 0.52],
    },
    "cutaway_interior": {
        "label": "Interior Cutaway Walkthrough View",
        "yaw": 0.65,
        "pitch": 0.80,
        "zoom": 1.35,
        "cutaway": True,
        "sky_top": "#e6f1fa",
        "sky_bottom": "#f8fafc",
        "sun_light": [0.35, 0.88, 0.32],
    },
    "axonometric_bim": {
        "label": "Axonometric BIM Structural Massing",
        "yaw": 0.785,
        "pitch": 0.62,
        "zoom": 0.98,
        "cutaway": False,
        "sky_top": "#e2e8f0",
        "sky_bottom": "#f8fafc",
        "sun_light": [0.45, 0.75, 0.48],
    },
}


def create_render_job_spec(
    model: BuildingModel,
    *,
    preset: str = "daylight_exterior",
    theme: str = "modern_sandstone",
) -> dict[str, Any]:
    """Build deterministic architectural rendering specification for canvas capture or external API."""
    if not model or not model.floors or (not model.rooms and not model.slabs):
        raise DesignStudioValidationError("Generate a 2D/3D building model before configuring render jobs.")
    if preset not in RENDER_PRESETS:
        raise DesignStudioValidationError(f"Render preset must be one of: {', '.join(RENDER_PRESETS)}.")

    theme_key = theme if theme in ARCHITECTURAL_COLOR_THEMES else "modern_sandstone"
    cfg = RENDER_PRESET_DETAILS[preset]
    return {
        "preset": preset,
        "preset_label": cfg["label"],
        "theme": theme_key,
        "theme_label": ARCHITECTURAL_COLOR_THEMES[theme_key]["label"],
        "camera": {
            "yaw": cfg["yaw"],
            "pitch": cfg["pitch"],
            "zoom": cfg["zoom"],
            "cutaway_roof": cfg["cutaway"],
            "sky_top": cfg["sky_top"],
            "sky_bottom": cfg["sky_bottom"],
            "sun_light": cfg["sun_light"],
        },
        "element_counts": {
            "floors": len(model.floors),
            "rooms": len(model.rooms),
            "walls": len(model.walls),
        },
        "prompt_summary": (
            f"{cfg['label']} of {model.project_type} {model.building_type} ({len(model.floors)} floors) "
            f"in {ARCHITECTURAL_COLOR_THEMES[theme_key]['label']}."
        ),
        "disclaimer": DESIGN_DISCLAIMER,
    }
