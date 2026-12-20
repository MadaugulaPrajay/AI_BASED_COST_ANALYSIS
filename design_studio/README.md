# BuildCost Design Studio (`design_studio/`)

Modular Building Design, BIM, 3D/AR Visualization, and Cost Integration layer built alongside BuildCost's existing Flask + SQLite + Gemini + IS 1200/2502 estimation system.

## Architecture Principle
**One canonical `BuildingModel` powers every view and calculation:**
1. Site photo upload & user-confirmed plot survey (`site_analysis.py`)
2. Parametric / AI preliminary architectural design & zoning envelope (`building_design.py`, `building_model.py`)
3. Deterministic 2D floor plans/elevations (`floor_plan.py`) & estimation bridge (`estimation_bridge.py` → existing `quantity_engine`, `MeasurementRow`, `EstimateItem`, `bbs_engine`)
4. Interactive 3D & glTF 2.0 `.glb` (`building_3d.py`)
5. BIM / IFC4 STEP export (`bim_engine.py`)
6. Preliminary structural checks (`structural_analysis.py`)
7. Preview rendering, AR (`rendering.py`, `ar_visualization.py`) & phased 3D animation (`ai_video.py`, `design_reports.py`)

## Security & Railway Constraints Preserved
- **Strict CSP (`script-src 'self'`):** Browser 3D/AR assets (`Three.js`, `@google/model-viewer`) will be self-hosted under `static/vendor/` rather than external CDNs.
- **Private Asset Storage:** Uploaded site photos and generated GLB/IFC/render files live under `$DATA_DIR/uploads/design_studio/project_<id>/` (outside `static/`), served strictly behind `@login_required` + project ownership verification.
- **Engineering Honesty:** AI never invents missing plot dimensions, soil bearing capacity, or structural approvals; assumptions and unknowns are persisted explicitly in SQLite (`design_assumption`, `building_model_version`).

## Current Status (Phase 1)
- Modular package scaffolding (`12` service modules + canonical Pydantic `BuildingModel` + upload/storage security + envelope validator) initialized cleanly.
- `9` non-destructive SQLite models added in `app.py` connected via `project_id` with full cascade hygiene.
- Zero existing estimation, BOQ, MB, Rate Analysis, BBS, DXF, Planning, Gemini, or Security routes modified.
