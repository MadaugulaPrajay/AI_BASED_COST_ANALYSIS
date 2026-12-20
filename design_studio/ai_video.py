"""Phase 9 Module Scaffold: 4-Phase 3D Construction Animation & AI Video Orchestration."""

from . import DesignStudioPhasePendingError, build_module_descriptor
from .building_model import BuildingModel

MODULE_INFO = build_module_descriptor(
    name="ai_video",
    phase=9,
    milestone="Phase-by-phase 3D construction animation & external video API hook",
    status="scaffolded",
    summary="Generates deterministic 4-phase 3D build timeline aligned with planning_engine and tracks optional AI video jobs.",
)

JOB_STATES = ("queued", "running", "completed", "failed")


def build_construction_animation_timeline(model: BuildingModel, phase_schedule: list[dict] | None = None) -> dict:
    """Phase 9 entrypoint placeholder: map BuildingModel elements to phased 3D construction sequence."""
    raise DesignStudioPhasePendingError(
        MODULE_INFO.name, MODULE_INFO.phase, MODULE_INFO.milestone
    )
