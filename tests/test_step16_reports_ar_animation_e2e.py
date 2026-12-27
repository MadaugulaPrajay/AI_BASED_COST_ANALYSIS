"""End-to-End Validation Tests for AI BIM VISION Phase 7:
- Rendering presets, AR GLB/WebXR fallback manifest, 4-phase 3D construction timeline
- Complete G+2 Residential Test Scenario (60 x 40 ft North-facing, 30 ft road):
  Site & Vastu -> 2D Planner & AutoCAD DXF -> Water/Electrical/Sewage/Stormwater ->
  3D GLB & IFC4 + Structural Checks -> BIM Cost Bridge (BOQ/MB/BBS/Rate Analysis) ->
  Visualization Jobs, Master A4 PDF Report (with embedded vector plan) & 7-sheet Excel Workbook
- RBAC 403 isolation across Visualization, PDF, and Excel routes
"""

from io import BytesIO
from pathlib import Path
import re
import sys

from openpyxl import load_workbook
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import DesignFile, EstimateItem, VisualizationJob, create_app, db  # noqa: E402
from design_studio import DesignStudioValidationError  # noqa: E402
from design_studio.ai_video import build_construction_animation_timeline  # noqa: E402
from design_studio.ar_visualization import build_ar_viewer_manifest  # noqa: E402
from design_studio.building_design import generate_preliminary_design  # noqa: E402
from design_studio.building_model import SetbackSpec, SiteSpec, create_empty_building_model  # noqa: E402
from design_studio.design_reports import (  # noqa: E402
    build_design_report_payload,
    render_ai_bim_excel_bytes,
    render_ai_bim_pdf_bytes,
)
from design_studio.rendering import RENDER_PRESETS, create_render_job_spec  # noqa: E402
from design_studio.units import FT_TO_M  # noqa: E402


def _csrf_token(html_txt: str) -> str:
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html_txt)
    assert m, "CSRF token missing"
    return m.group(1)


def _create_user_and_project(app_instance, username: str, email: str):
    c = app_instance.test_client()
    r = c.get("/setup-admin")
    if r.status_code == 200 and "setup-admin" in str(r.request.url):
        tok = _csrf_token(r.get_data(as_text=True))
        c.post(
            "/setup-admin",
            data={
                "csrf_token": tok,
                "username": username,
                "email": email,
                "password": "Strong@Password99",
                "confirm_password": "Strong@Password99",
            },
            follow_redirects=True,
        )
    else:
        r2 = c.get("/register")
        tok = _csrf_token(r2.get_data(as_text=True))
        c.post(
            "/register",
            data={
                "csrf_token": tok,
                "username": username,
                "email": email,
                "password": "Strong@Password99",
                "confirm_password": "Strong@Password99",
            },
            follow_redirects=True,
        )
    nf = c.get("/projects/new")
    tok = _csrf_token(nf.get_data(as_text=True))
    res = c.post(
        "/projects/new",
        data={
            "csrf_token": tok,
            "name": f"{username} E2E G+2 60x40",
            "building_type": "Residential",
            "floors": "3",
            "location": "Amaravati, Andhra Pradesh",
            "built_up_area": "111.5",
        },
        follow_redirects=True,
    )
    m = re.search(r"/projects/(\d+)", str(res.request.url))
    assert m
    return c, int(m.group(1))


def test_render_ar_animation_and_direct_report_generators():
    base = create_empty_building_model(
        project_type="Residential",
        building_type="G+2",
        plot_width_m=round(40.0 * FT_TO_M, 3),
        plot_length_m=round(60.0 * FT_TO_M, 3),
        road_width_m=round(30.0 * FT_TO_M, 3),
        orientation="North",
    )
    base.site = SiteSpec(
        plot_width_m=round(40.0 * FT_TO_M, 3),
        plot_length_m=round(60.0 * FT_TO_M, 3),
        road_direction="north",
        road_width_m=round(30.0 * FT_TO_M, 3),
        orientation="North",
        setbacks=SetbackSpec(front_m=1.524, rear_m=1.524, left_m=1.219, right_m=1.219),
    )
    bm = generate_preliminary_design(base, floor_height_m=3.0, slab_thickness_m=0.15)

    for p in RENDER_PRESETS:
        spec = create_render_job_spec(bm, preset=p, theme="modern_sandstone")
        assert spec["preset"] == p
    with pytest.raises(DesignStudioValidationError):
        create_render_job_spec(bm, preset="invalid_preset")

    ar = build_ar_viewer_manifest(1, 2, plot_width_m=bm.site.plot_width_m, plot_length_m=bm.site.plot_length_m)
    assert "webxr" in ar["ar_supported_modes"]
    assert ar["glb_url"] == "/projects/1/studio-3d/model.glb"

    tl = build_construction_animation_timeline(bm)
    assert len(tl["stages"]) == 4
    assert tl["stages"][-1]["progress_pct"] == 100
    assert tl["total_duration_days"] > 0

    payload = build_design_report_payload(bm, project_name="Unit E2E Villa", location="Amaravati")
    pdf_bytes = render_ai_bim_pdf_bytes(bm, payload)
    assert pdf_bytes[:5] == b"%PDF-"
    assert len(pdf_bytes) > 2500

    xlsx_bytes = render_ai_bim_excel_bytes(bm, payload)
    wb = load_workbook(BytesIO(xlsx_bytes))
    assert wb.sheetnames == [
        "Overview & Site",
        "Vastu Assessment",
        "Plinth Carpet & Rooms",
        "Building Services (MEP)",
        "BIM & Structural",
        "BOQ Items",
        "Assumptions & Limits",
    ]


def test_complete_e2e_60x40_north_g2_pipeline_and_reports(tmp_path):
    db_path = tmp_path / "phase7_e2e.db"
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )

    client_a, proj_a = _create_user_and_project(app, "e2eadmin", "e2e@test.local")
    client_b, _proj_b = _create_user_and_project(app, "viewer", "viewer@test.local")

    # Step 1: 60 x 40 ft North-facing plot & Telugu/Classical Vastu
    r_sa = client_a.get(f"/projects/{proj_a}/site-analysis")
    tok_sa = _csrf_token(r_sa.get_data(as_text=True))
    client_a.post(
        f"/projects/{proj_a}/site-analysis",
        data={
            "csrf_token": tok_sa,
            "display_unit": "ft",
            "category": "Residential",
            "plot_length": "60",
            "plot_width": "40",
            "plot_shape": "rectangular",
            "road_direction": "north",
            "road_width": "30",
            "north_direction": "North",
            "proposed_floors": "3",
            "front_setback": "5",
            "rear_setback": "5",
            "left_setback": "4",
            "right_setback": "4",
            "max_ground_coverage_pct": "60",
            "max_far": "2.0",
            "proposed_ground_footprint": "1200",
            "soil_bearing_kpa": "180",
            "tradition": "classical_indian",
            "zone_resolution": "16",
            "entrance_zone": "north",
            "kitchen_zone": "southeast",
            "master_bedroom_zone": "southwest",
            "bedrooms_zone": "northwest",
            "pooja_zone": "northeast",
            "toilets_zone": "northwest",
            "staircase_zone": "south",
            "ugt_zone": "northeast",
            "oht_zone": "southwest",
            "septic_zone": "northwest",
        },
        follow_redirects=True,
    )

    # Step 2: 2D Floor Plan generation & DXF export
    r_fp = client_a.get(f"/projects/{proj_a}/floor-planner")
    tok_fp = _csrf_token(r_fp.get_data(as_text=True))
    client_a.post(
        f"/projects/{proj_a}/floor-planner",
        data={"csrf_token": tok_fp, "action": "generate_layout", "unit": "ft"},
        follow_redirects=True,
    )
    assert client_a.get(f"/projects/{proj_a}/floor-planner/export.dxf").status_code == 200

    # Step 3: Building Services (Water, Electrical, Sewage & Stormwater)
    r_srv = client_a.get(f"/projects/{proj_a}/services")
    tok_srv = _csrf_token(r_srv.get_data(as_text=True))
    client_a.post(
        f"/projects/{proj_a}/services",
        data={
            "csrf_token": tok_srv,
            "occupancy_count": "18",
            "lpcd_rate": "135",
            "ugt_days": "1.5",
            "oht_days": "0.75",
            "water_source": "Municipal Connection",
            "lighting_points": "24",
            "fan_points": "12",
            "socket_6a_points": "18",
            "power_16a_points": "6",
            "ac_points": "6",
            "lift_kw": "0",
            "diversity_factor": "0.60",
            "power_factor": "0.85",
            "return_factor": "0.80",
            "wc_fixtures": "6",
            "sewage_mode": "municipal_sewer",
            "roof_area_sqm": "111.5",
            "open_area_sqm": "111.5",
            "rainfall_mm_per_hr": "50",
            "annual_rainfall_mm": "900",
            "runoff_coefficient": "0.85",
        },
        follow_redirects=True,
    )

    # Step 4: 3D GLB, IFC4 & Cost Bridge BOQ Sync
    assert client_a.get(f"/projects/{proj_a}/studio-3d/model.glb").status_code == 200
    assert client_a.get(f"/projects/{proj_a}/studio-3d/model.ifc").status_code == 200

    r_cb = client_a.get(f"/projects/{proj_a}/cost-bridge")
    tok_cb = _csrf_token(r_cb.get_data(as_text=True))
    client_a.post(
        f"/projects/{proj_a}/cost-bridge",
        data={
            "csrf_token": tok_cb,
            "action": "sync_boq",
            "approve_assumptions": "1",
            "rate_source": "local",
            "rate_source_label": "AP Benchmark Verification",
            "rate_edition_date": "2025-01-10",
        },
        follow_redirects=True,
    )

    # Step 5: Visualization Jobs + Master PDF & 7-Sheet Excel Exports
    r_vis = client_a.get(f"/projects/{proj_a}/visualization")
    assert r_vis.status_code == 200
    vis_html = r_vis.get_data(as_text=True)
    assert "3D Rendering Presets &amp; 4-Phase Construction Animation Player" in vis_html
    assert "Augmented Reality (.glb / WebXR)" in vis_html
    tok_v = _csrf_token(vis_html)

    r_vj1 = client_a.post(
        f"/projects/{proj_a}/visualization",
        data={"csrf_token": tok_v, "action": "create_render_job", "preset": "golden_hour_exterior", "theme": "terracotta_classic"},
        follow_redirects=True,
    )
    assert r_vj1.status_code == 200
    assert "Golden Hour Sunset Render" in r_vj1.get_data(as_text=True)

    tok_v2 = _csrf_token(r_vj1.get_data(as_text=True))
    r_vj2 = client_a.post(
        f"/projects/{proj_a}/visualization",
        data={"csrf_token": tok_v2, "action": "create_anim_job"},
        follow_redirects=True,
    )
    assert r_vj2.status_code == 200

    pdf_res = client_a.get(f"/projects/{proj_a}/ai-bim-report.pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.data[:5] == b"%PDF-"

    xlsx_res = client_a.get(f"/projects/{proj_a}/ai-bim-report.xlsx")
    assert xlsx_res.status_code == 200
    wb = load_workbook(BytesIO(xlsx_res.data))
    assert len(wb.sheetnames) == 7
    assert wb["BOQ Items"].max_row >= 14

    with app.app_context():
        assert VisualizationJob.query.filter_by(project_id=proj_a).count() == 2
        assert DesignFile.query.filter_by(project_id=proj_a, file_kind="design_pdf").count() == 1
        assert EstimateItem.query.filter_by(project_id=proj_a).count() >= 14

    # RBAC isolation check
    assert client_b.get(f"/projects/{proj_a}/visualization").status_code == 403
    assert client_b.get(f"/projects/{proj_a}/ai-bim-report.pdf").status_code == 403
    assert client_b.get(f"/projects/{proj_a}/ai-bim-report.xlsx").status_code == 403

    with app.app_context():
        db.session.remove()
        db.engine.dispose()
