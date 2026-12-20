"""Phase 8 Module Scaffold: Architectural Material Presets & Preview Rendering Contract."""

from . import DesignStudioPhasePendingError, build_module_descriptor
from .building_model import BuildingModel

MODULE_INFO = build_module_descriptor(
    name="rendering",
    phase=8,
    milestone="Material presets, browser PBR snapshots & external render hook",
    status="scaffolded",
    summary="Defines exterior/interior camera viewpoints and material palettes; coordinates optional external render jobs.",
)

RENDER_PRESETS = ("daylight_exterior", "golden_hour_exterior", "cutaway_interior", "axonometric_bim")


def create_render_job_spec(model: BuildingModel, *, preset: str = "daylight_exterior") -> dict:
    """Phase 8 entrypoint placeholder: create rendering job specification."""
    raise DesignStudioPhasePendingError(
        MODULE_INFO.name, MODULE_INFO.phase, MODULE_INFO.milestone
    )
