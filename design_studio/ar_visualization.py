"""Phase 7 Active Module: Augmented Reality (.glb / WebXR) Manifest & Fallback Config."""

from typing import Any, Optional

from . import DESIGN_DISCLAIMER, DesignStudioValidationError, build_module_descriptor

MODULE_INFO = build_module_descriptor(
    name="ar_visualization",
    phase=7,
    milestone="GLB Augmented Reality manifest with WebXR & desktop 3D fallback",
    status="active",
    summary="Configures 1:1 / tabletop GLB AR delivery for Android Scene Viewer, iOS Quick Look & desktop fallback.",
)

AR_ASSET_PATHS = ("static/vendor/model-viewer/model-viewer.min.js",)


def build_ar_viewer_manifest(
    project_id: int,
    model_version_id: int,
    *,
    glb_url: str = "",
    plot_width_m: Optional[float] = None,
    plot_length_m: Optional[float] = None,
) -> dict[str, Any]:
    """Build deterministic AR & desktop fallback viewer configuration for authorized GLB stream."""
    if not isinstance(project_id, int) or project_id <= 0:
        raise DesignStudioValidationError("Valid project_id is required for AR viewer manifest.")
    if not isinstance(model_version_id, int) or model_version_id < 0:
        raise DesignStudioValidationError("Valid model_version_id is required for AR viewer manifest.")

    resolved_glb = glb_url or f"/projects/{project_id}/studio-3d/model.glb"
    return {
        "project_id": project_id,
        "model_version_id": model_version_id,
        "glb_url": resolved_glb,
        "ar_supported_modes": ["webxr", "scene-viewer", "quick-look"],
        "scale_options": [
            {
                "mode": "tabletop",
                "label": "1:50 Presentation Tabletop Model",
                "scale": "0.02 0.02 0.02",
            },
            {
                "mode": "true_scale",
                "label": "1:1 Real-Site AR Placement (On Open Plot)",
                "scale": "1.0 1.0 1.0",
            },
        ],
        "site_footprint_hint": (
            f"{plot_width_m:.2f} × {plot_length_m:.2f} m"
            if plot_width_m and plot_length_m
            else "Confirmed plot size required for 1:1 site placement"
        ),
        "desktop_fallback": "Built-in CSP-safe 3D Canvas Orbit Viewer active when WebXR hardware is unavailable.",
        "disclaimer": DESIGN_DISCLAIMER,
    }
