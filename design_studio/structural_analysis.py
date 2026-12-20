"""Phase 7 Module Scaffold: Preliminary Structural Gravity Load & Proportion Checks.

Strictly for early conceptual sizing checks against IS 456 / IS 875 / NBC references.
Never serves as structural design sign-off or substitutes for a licensed structural engineer.
"""

from . import DESIGN_DISCLAIMER, DesignStudioPhasePendingError, build_module_descriptor
from .building_model import BuildingModel

MODULE_INFO = build_module_descriptor(
    name="structural_analysis",
    phase=7,
    milestone="Preliminary structural load-path & sizing sanity checks",
    status="scaffolded",
    summary="Runs preliminary slab thickness, column tributary load, and footing bearing checks with non-certification notice.",
)

STRUCTURAL_WARNING = (
    "Preliminary Conceptual Sizing Check Only — NOT structural engineering design or approval. "
    "Soil SBC, seismic zone (IS 1893), wind loads (IS 875 Part 3), and reinforcement detailing (IS 456 / IS 13920) "
    "must be analyzed and stamped by a licensed structural engineer. "
    + DESIGN_DISCLAIMER
)


def run_preliminary_checks(model: BuildingModel) -> dict:
    """Phase 7 entrypoint placeholder: perform preliminary IS 456 / SBC adequacy checks."""
    raise DesignStudioPhasePendingError(
        MODULE_INFO.name, MODULE_INFO.phase, MODULE_INFO.milestone
    )
