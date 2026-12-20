"""Phase 5 Module Scaffold: Interactive 3D Building Geometry & glTF 2.0 (.glb) Exporter."""

from . import DesignStudioPhasePendingError, build_module_descriptor
from .building_model import BuildingModel

MODULE_INFO = build_module_descriptor(
    name="building_3d",
    phase=5,
    milestone="Interactive Three.js 3D building & .glb model export",
    status="scaffolded",
    summary="Extrudes BuildingModel floors, walls, columns, beams, slabs & openings into Three.js scenes and binary .glb.",
)

THREE_VIEWER_CSP_ASSETS = (
    "static/vendor/three/three.min.js",
    "static/vendor/three/OrbitControls.js",
)


def build_threejs_scene_manifest(model: BuildingModel) -> dict:
    """Phase 5 entrypoint placeholder: serialize element primitives for Three.js viewer."""
    raise DesignStudioPhasePendingError(
        MODULE_INFO.name, MODULE_INFO.phase, MODULE_INFO.milestone
    )


def export_glb_bytes(model: BuildingModel) -> bytes:
    """Phase 5 entrypoint placeholder: build binary glTF 2.0 (.glb) mesh for 3D & AR."""
    raise DesignStudioPhasePendingError(
        MODULE_INFO.name, MODULE_INFO.phase, MODULE_INFO.milestone
    )
