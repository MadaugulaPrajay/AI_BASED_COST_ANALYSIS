"""Modular Building Design, BIM, 3D/AR Visualization & Cost Integration package.

Phase 1 scaffolding: establishes shared contracts, validated BuildingModel schema,
secure upload/storage utilities (outside static/), and service boundaries for all
building-design submodules without modifying existing estimation or costing engines.
"""

from dataclasses import asdict, dataclass
from pathlib import Path
import re
import uuid

DESIGN_DISCLAIMER = (
    "Preliminary AI / Parametric Concept Only: Outputs from BuildCost Design Studio are for "
    "early-stage conceptual planning and cost budgeting. AI does not survey boundaries, verify soil "
    "bearing capacity, or approve structural designs. All dimensions, bylaws, and calculations require "
    "verification by a licensed architect and qualified structural engineer."
)

DESIGN_CATEGORIES = ("Residential", "Commercial", "Institutional", "Mixed-Use")
DESIGN_STATUSES = ("preliminary", "reviewed", "approved")
ASSUMPTION_SOURCES = ("user_confirmed", "ai_inferred", "nbc_default")

ALLOWED_VENDOR_ASSET_DIRS = ("static/vendor/three", "static/vendor/model-viewer")


class DesignStudioError(Exception):
    """Base error for Design Studio operations."""


class DesignStudioValidationError(DesignStudioError, ValueError):
    """Raised when user inputs, model geometry, or uploaded assets fail validation."""


class DesignStudioPhasePendingError(DesignStudioError, NotImplementedError):
    """Raised when invoking a future phase's full execution pipeline before implementation."""

    def __init__(self, module_name: str, phase: int, milestone: str):
        self.module_name = module_name
        self.phase = phase
        self.milestone = milestone
        super().__init__(
            f"Module '{module_name}' scaffolding is initialized (full execution scheduled for Phase {phase}: {milestone})."
        )


@dataclass(frozen=True)
class ModuleDescriptor:
    name: str
    phase: int
    milestone: str
    status: str
    summary: str

    def to_dict(self) -> dict:
        return asdict(self)


def build_module_descriptor(name: str, phase: int, milestone: str, summary: str, status: str = "scaffolded") -> ModuleDescriptor:
    return ModuleDescriptor(name=name, phase=phase, milestone=milestone, status=status, summary=summary)


def resolve_design_storage_dir(upload_root: Path | str, project_id: int) -> Path:
    """Resolve and create an isolated per-project directory strictly inside UPLOAD_DIR."""
    if not isinstance(project_id, int) or project_id <= 0:
        raise DesignStudioValidationError("Valid positive project_id is required for design storage.")
    base = Path(upload_root).resolve()
    studio_root = (base / "design_studio").resolve()
    target = (studio_root / f"project_{project_id}").resolve()
    if not target.is_relative_to(studio_root):
        raise DesignStudioValidationError("Unsafe storage path rejected.")
    target.mkdir(parents=True, exist_ok=True)
    return target


def build_safe_stored_filename(original_filename: str, forced_ext: str) -> str:
    """Generate a non-guessable UUID filename stripped of user path components."""
    ext = (forced_ext or "").strip().lower()
    if ext and not ext.startswith("."):
        ext = f".{ext}"
    stem = Path(original_filename or "asset").stem
    safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_")[:32] or "asset"
    return f"{safe_stem}_{uuid.uuid4().hex[:16]}{ext}"


def resolve_stored_file_path(upload_root: Path | str, relative_or_stored_path: str) -> Path:
    """Resolve an existing stored design artifact safely within UPLOAD_DIR/design_studio."""
    base = Path(upload_root).resolve()
    studio_root = (base / "design_studio").resolve()
    candidate = (studio_root / (relative_or_stored_path or "")).resolve()
    if not candidate.is_relative_to(studio_root) or candidate == studio_root:
        raise DesignStudioValidationError("Invalid design file path reference.")
    return candidate


def list_studio_modules_status() -> list[dict]:
    """Return registry metadata for all Building Design & Visualization modules."""
    from . import (
        ai_video,
        ar_visualization,
        bim_engine,
        building_3d,
        building_design,
        building_model,
        building_services,
        design_reports,
        estimation_bridge,
        floor_plan,
        rendering,
        site_analysis,
        structural_analysis,
        units,
        vastu_engine,
    )

    modules = [
        units.MODULE_INFO,
        building_model.MODULE_INFO,
        site_analysis.MODULE_INFO,
        vastu_engine.MODULE_INFO,
        building_design.MODULE_INFO,
        building_services.MODULE_INFO,
        floor_plan.MODULE_INFO,
        building_3d.MODULE_INFO,
        bim_engine.MODULE_INFO,
        structural_analysis.MODULE_INFO,
        rendering.MODULE_INFO,
        ar_visualization.MODULE_INFO,
        ai_video.MODULE_INFO,
        design_reports.MODULE_INFO,
        estimation_bridge.MODULE_INFO,
    ]
    return [m.to_dict() for m in sorted(modules, key=lambda item: (item.phase, item.name))]
