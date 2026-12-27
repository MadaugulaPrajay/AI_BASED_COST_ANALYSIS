"""Phase 3 Module Scaffold: AI Architectural Design & Configurable Zoning/NBC Rules.

Provides deterministic setback/FAR/ground-coverage envelope calculations from
user-confirmed plot survey parameters and defines the Phase 3 AI layout generation contract.
"""

from dataclasses import dataclass

from . import DesignStudioPhasePendingError, DesignStudioValidationError, build_module_descriptor
from .building_model import BuildingModel

MODULE_INFO = build_module_descriptor(
    name="building_design",
    phase=3,
    milestone="AI architectural concept generation & NBC/bylaw rules",
    status="scaffolded",
    summary="Computes allowable setback footprint/FAR and synthesizes editable preliminary BuildingModel layouts.",
)


@dataclass(frozen=True)
class ZoningRulesConfig:
    """Authority-configurable site development rules (never treated as municipal approval)."""

    front_setback_m: float = 3.0
    rear_setback_m: float = 2.0
    left_setback_m: float = 1.5
    right_setback_m: float = 1.5
    max_ground_coverage_pct: float = 60.0
    max_far: float = 2.0
    authority_note: str = "Configurable local municipal / NBC guideline parameters (verify locally)."


def compute_allowable_envelope(
    plot_width_m: float,
    plot_length_m: float,
    rules: ZoningRulesConfig | None = None,
    proposed_floors: int = 1,
    plot_area_override_m2: float | None = None,
) -> dict:
    """Compute buildable envelope dimensions after setbacks and allowable FAR area."""
    if plot_width_m <= 0 or plot_length_m <= 0:
        raise DesignStudioValidationError("Confirmed plot width and length (> 0 m) are required.")
    if proposed_floors < 1:
        raise DesignStudioValidationError("Proposed floors must be >= 1.")

    cfg = rules or ZoningRulesConfig()
    net_width = round(plot_width_m - (cfg.left_setback_m + cfg.right_setback_m), 4)
    net_length = round(plot_length_m - (cfg.front_setback_m + cfg.rear_setback_m), 4)
    if net_width <= 0 or net_length <= 0:
        raise DesignStudioValidationError(
            "Plot setbacks exceed confirmed plot dimensions; adjust setbacks or verify plot size."
        )

    plot_area = round(float(plot_area_override_m2), 4) if plot_area_override_m2 else round(plot_width_m * plot_length_m, 4)
    setback_footprint = round(min(net_width * net_length, plot_area), 4)
    coverage_cap = round(plot_area * (cfg.max_ground_coverage_pct / 100.0), 4)
    max_ground_footprint = min(setback_footprint, coverage_cap)
    max_total_bua = round(plot_area * cfg.max_far, 4)
    per_floor_far_cap = round(max_total_bua / proposed_floors, 4)

    return {
        "plot_area_m2": plot_area,
        "buildable_width_m": net_width,
        "buildable_length_m": net_length,
        "setback_footprint_m2": setback_footprint,
        "max_ground_coverage_m2": round(max_ground_footprint, 4),
        "max_total_bua_m2": max_total_bua,
        "recommended_max_floor_area_m2": round(min(max_ground_footprint, per_floor_far_cap), 4),
    }


def generate_preliminary_design(*_args, **_kwargs) -> BuildingModel:
    """Phase 3 entrypoint placeholder: synthesize BuildingModel from SiteSurvey."""
    raise DesignStudioPhasePendingError(
        MODULE_INFO.name, MODULE_INFO.phase, MODULE_INFO.milestone
    )
