"""Phase 8 Module Scaffold: Augmented Reality (<model-viewer> & WebXR) Integration."""

from . import DesignStudioPhasePendingError, build_module_descriptor

MODULE_INFO = build_module_descriptor(
    name="ar_visualization",
    phase=8,
    milestone="GLB Augmented Reality viewer with WebXR/desktop fallback",
    status="scaffolded",
    summary="Provides self-hosted model-viewer AR configuration (WebXR, Scene Viewer, Quick Look) and desktop 3D fallback.",
)

AR_ASSET_PATHS = ("static/vendor/model-viewer/model-viewer.min.js",)


def build_ar_viewer_manifest(project_id: int, model_version_id: int) -> dict:
    """Phase 8 entrypoint placeholder: build AR viewer manifest pointing to authorized GLB route."""
    raise DesignStudioPhasePendingError(
        MODULE_INFO.name, MODULE_INFO.phase, MODULE_INFO.milestone
    )
