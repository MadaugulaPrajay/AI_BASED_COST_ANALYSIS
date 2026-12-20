"""Integration Bridge connecting canonical BuildingModel geometry to existing Python Cost Engines.

Maps approved walls, columns, beams, slabs, footings, and openings into inputs for
existing quantity_engine, bbs_engine, EstimateItem, and MeasurementRow tables without duplicating DB logic.
"""

from . import DesignStudioPhasePendingError, build_module_descriptor
from .building_model import BuildingModel, compute_model_metrics

MODULE_INFO = build_module_descriptor(
    name="estimation_bridge",
    phase=4,
    milestone="BuildingModel to IS 1200 BOQ, MB & BBS bridge",
    status="scaffolded",
    summary="Translates approved BuildingModel walls, slabs, columns, beams & openings into MeasurementRow/EstimateItem takeoff.",
)


def summarize_estimable_elements(model: BuildingModel) -> dict:
    """Inspect how many model components can map into existing IS 1200 activities."""
    metrics = compute_model_metrics(model)
    return {
        "model_metrics": metrics,
        "activity_targets": {
            "earthwork_excavation": metrics["footing_count"],
            "rcc_footings": metrics["footing_count"],
            "rcc_columns": metrics["column_count"],
            "rcc_beams": metrics["beam_count"],
            "rcc_slabs": len(model.slabs),
            "brick_masonry": metrics["wall_count"],
            "doors_windows": metrics["opening_count"],
        },
        "ready_for_boq_sync": (
            model.design_status == "approved"
            and metrics["unapproved_assumptions"] == 0
            and (metrics["wall_count"] + len(model.slabs) + metrics["column_count"]) > 0
        ),
    }


def sync_building_model_to_boq(*_args, **_kwargs) -> dict:
    """Phase 4 entrypoint placeholder: sync approved BuildingModel -> EstimateItem & MeasurementRow."""
    raise DesignStudioPhasePendingError(
        MODULE_INFO.name, MODULE_INFO.phase, MODULE_INFO.milestone
    )
