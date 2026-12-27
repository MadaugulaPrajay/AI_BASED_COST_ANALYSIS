"""Phase 7 Active Module: 4-Phase 3D Construction Animation & Job Timeline."""

from typing import Any, Optional

from . import DESIGN_DISCLAIMER, DesignStudioValidationError, build_module_descriptor
from .building_model import BuildingModel

MODULE_INFO = build_module_descriptor(
    name="ai_video",
    phase=7,
    milestone="4-phase 3D construction animation & video job orchestrator",
    status="active",
    summary="Maps BuildingModel elements to a 4-stage 3D build sequence and manages optional video jobs.",
)

JOB_STATES = ("queued", "running", "completed", "failed")


def build_construction_animation_timeline(
    model: BuildingModel,
    phase_schedule: Optional[list[dict]] = None,
) -> dict[str, Any]:
    """Map BuildingModel roles deterministically into 4 sequential 3D construction stages."""
    if not model or not model.floors or (not model.rooms and not model.slabs):
        raise DesignStudioValidationError("Generate a multi-floor BuildingModel before creating construction animation.")

    sched_map = {int(p.get("phase_no", idx + 1)): p for idx, p in enumerate(phase_schedule or [])}

    stages = [
        {
            "stage": 1,
            "code": "P1",
            "title": sched_map.get(1, {}).get("name", "Stage 1: Site Clearance, Footings & Plinth"),
            "roles": ["plot", "footing", "plinth"],
            "progress_pct": 25,
            "duration_days": sched_map.get(1, {}).get("duration_days", 18),
            "narration": "Clear vegetation, excavate isolated footing trenches, pour lean PCC, RCC footings & plinth masonry.",
        },
        {
            "stage": 2,
            "code": "P2",
            "title": sched_map.get(2, {}).get("name", "Stage 2: RCC Columns, Slabs & Masonry Framing"),
            "roles": ["column", "slab", "wall_ext", "wall_int"],
            "progress_pct": 65,
            "duration_days": sched_map.get(2, {}).get("duration_days", 42),
            "narration": "Erect floor-by-floor RCC column cages, cast floor slabs, and build exterior 230mm & internal 115mm walls.",
        },
        {
            "stage": 3,
            "code": "P3",
            "title": sched_map.get(3, {}).get("name", "Stage 3: Staircases, Doors, Windows & MEP Rough-In"),
            "roles": ["stair", "door", "window"],
            "progress_pct": 85,
            "duration_days": sched_map.get(3, {}).get("duration_days", 20),
            "narration": "Install staircase flights, timber doors, glazed windows, concealed electrical conduits & SWR plumbing stacks.",
        },
        {
            "stage": 4,
            "code": "P4",
            "title": sched_map.get(4, {}).get("name", "Stage 4: Terrace Parapet, OHT & Finishing"),
            "roles": ["parapet", "oht"],
            "progress_pct": 100,
            "duration_days": sched_map.get(4, {}).get("duration_days", 16),
            "narration": "Complete roof waterproofing, terrace parapet wall, overhead water tank, plastering, flooring & exterior finish.",
        },
    ]

    total_days = sum(int(s["duration_days"]) for s in stages)
    return {
        "schema": "ai_bim_animation_v1",
        "project_type": model.project_type,
        "building_type": model.building_type,
        "floors_count": len(model.floors),
        "total_duration_days": total_days,
        "stages": stages,
        "ai_video_prompt_summary": (
            f"Time-lapse 3D architectural construction sequence for {len(model.floors)}-floor "
            f"{model.project_type} ({model.building_type}) building across {len(stages)} stages."
        ),
        "disclaimer": DESIGN_DISCLAIMER,
    }
