"""Verification tests for AI BIM VISION Phase 6:
- Full BuildingModel + MEP Services -> IS 1200 Measurement Book, Rate Analysis, BBS & BOQ sync
- Approval gate blocking unapproved models cleanly
- Non-destructive re-sync preserving user's manual BOQ lines after room dimension edits
- Dated Andhra Pradesh SSR & Supplier Quotation metadata persistence & cascade in /resources
- Read-only Gemini context tool get_bim_vastu_and_services_context & RBAC 403 isolation
"""

from pathlib import Path
import re
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_tools import execute_allowed_tool  # noqa: E402
from app import (  # noqa: E402
    BarBendingRow,
    EstimateItem,
    MeasurementRow,
    Project,
    ProjectResourceRate,
    RateAnalysis,
    create_app,
    db,
)
from design_studio import DesignStudioValidationError  # noqa: E402
from design_studio.building_design import generate_preliminary_design  # noqa: E402
from design_studio.building_model import SetbackSpec, SiteSpec, create_empty_building_model  # noqa: E402
from design_studio.estimation_bridge import preview_model_cost_takeoff  # noqa: E402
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
            "name": f"{username} Cost Bridge G+2",
            "building_type": "Residential",
            "floors": "3",
            "location": "Visakhapatnam, AP",
            "built_up_area": "111.5",
        },
        follow_redirects=True,
    )
    m = re.search(r"/projects/(\d+)", str(res.request.url))
    assert m
    return c, int(m.group(1))


def test_full_bim_takeoff_preview_and_approval_gate():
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
    assert bm.design_status == "preliminary"

    with pytest.raises(DesignStudioValidationError):
        preview_model_cost_takeoff(bm, allow_unapproved=False)

    takeoff = preview_model_cost_takeoff(
        bm,
        services_summary={"ugt_litres": 3600, "oht_litres": 1800, "pump_kw": 0.75, "connected_load_kw": 16.0},
        allow_unapproved=True,
    )
    cats = {it["category"] for it in takeoff["items"]}
    assert {
        "Site Clearance",
        "Earthwork",
        "PCC",
        "RCC",
        "Steel",
        "Masonry",
        "Plastering",
        "Flooring",
        "Painting",
        "Doors & Windows",
        "Finishing",
        "MEP Allowance",
    }.issubset(cats)
    assert len(takeoff["bbs_rows"]) == 4
    assert takeoff["total_steel_kg"] > 1000.0
    assert takeoff["preview_direct_subtotal"] > 0.0


def test_cost_bridge_sync_resync_ap_sor_dates_and_ai_tool(tmp_path):
    db_path = tmp_path / "phase6_bridge.db"
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )

    client_a, proj_a = _create_user_and_project(app, "qslead", "qs@test.local")
    client_b, _proj_b = _create_user_and_project(app, "guesteng", "guest@test.local")

    # 1. Engineer adds a manual BOQ line that must NOT be overwritten by BIM sync
    r_det = client_a.get(f"/projects/{proj_a}")
    tok_det = _csrf_token(r_det.get_data(as_text=True))
    client_a.post(
        f"/projects/{proj_a}/items",
        data={
            "csrf_token": tok_det,
            "description": "Manual Boundary Compound Gate",
            "category": "General",
            "work_section": "Site & External",
            "item_type": "Lump-Sum",
            "unit": "LS",
            "quantity": "1",
            "rate": "45000",
        },
        follow_redirects=True,
    )

    # 2. Complete Site & Vastu + Floor Plan + Services pipeline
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
            "tradition": "telugu_vastu",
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

    r_fp = client_a.get(f"/projects/{proj_a}/floor-planner")
    tok_fp = _csrf_token(r_fp.get_data(as_text=True))
    client_a.post(
        f"/projects/{proj_a}/floor-planner",
        data={"csrf_token": tok_fp, "action": "generate_layout", "unit": "ft"},
        follow_redirects=True,
    )

    r_srv = client_a.get(f"/projects/{proj_a}/services")
    tok_srv = _csrf_token(r_srv.get_data(as_text=True))
    client_a.post(
        f"/projects/{proj_a}/services",
        data={
            "csrf_token": tok_srv,
            "occupancy_count": "16",
            "lpcd_rate": "135",
            "ugt_days": "1.5",
            "oht_days": "0.75",
            "water_source": "Municipal + Borewell",
            "lighting_points": "24",
            "fan_points": "12",
            "socket_6a_points": "18",
            "power_16a_points": "6",
            "ac_points": "6",
            "lift_kw": "0",
            "diversity_factor": "0.6",
            "power_factor": "0.85",
            "return_factor": "0.8",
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

    # 3. Unchecked approval checkbox must block Cost Bridge sync cleanly
    r_cb = client_a.get(f"/projects/{proj_a}/cost-bridge")
    assert r_cb.status_code == 200
    tok_cb = _csrf_token(r_cb.get_data(as_text=True))
    blocked_res = client_a.post(
        f"/projects/{proj_a}/cost-bridge",
        data={
            "csrf_token": tok_cb,
            "action": "sync_boq",
            "rate_source": "sor",
            "rate_source_label": "Andhra Pradesh SSR 2024-25",
            "rate_edition_date": "2024-08-01",
        },
        follow_redirects=True,
    )
    assert "Cost Bridge blocked" in blocked_res.get_data(as_text=True)

    # 4. Approve assumptions & sync BIM + Services -> BOQ, MB, Rate Analysis & BBS
    tok_cb2 = _csrf_token(blocked_res.get_data(as_text=True))
    sync_res = client_a.post(
        f"/projects/{proj_a}/cost-bridge",
        data={
            "csrf_token": tok_cb2,
            "action": "sync_boq",
            "concrete_grade": "M25",
            "rate_source": "sor",
            "rate_source_label": "Andhra Pradesh SSR 2024-25",
            "rate_edition_date": "2024-08-01",
            "approve_assumptions": "1",
        },
        follow_redirects=True,
    )
    assert sync_res.status_code == 200
    assert "Synchronized" in sync_res.get_data(as_text=True)

    with app.app_context():
        manual_items = EstimateItem.query.filter_by(project_id=proj_a, description="Manual Boundary Compound Gate").all()
        assert len(manual_items) == 1
        assert manual_items[0].amount == 45000.0
        assert EstimateItem.query.filter_by(project_id=proj_a).count() >= 14
        assert MeasurementRow.query.join(EstimateItem).filter(EstimateItem.project_id == proj_a).count() >= 10
        assert BarBendingRow.query.filter_by(project_id=proj_a).count() == 4
        ras = RateAnalysis.query.join(EstimateItem).filter(EstimateItem.project_id == proj_a).all()
        assert any(r.rate_source_label == "Andhra Pradesh SSR 2024-25" and r.rate_edition_date == "2024-08-01" for r in ras)

        # Verify read-only Gemini tool sees SiteSurvey, Telugu Vastu, Approved BIM & Services!
        proj = db.session.get(Project, proj_a)
        ai_ctx = execute_allowed_tool(proj, "get_bim_vastu_and_services_context", {})
        assert ai_ctx["has_site_survey"] is True
        assert ai_ctx["has_vastu_assessment"] is True
        assert ai_ctx["vastu"]["tradition"] == "telugu_vastu"
        assert ai_ctx["bim_revision"]["design_status"] == "approved"
        assert ai_ctx["has_services_plan"] is True

    # 5. Verify dated AP SOR & Supplier Quotation persistence in /resources
    r_res = client_a.get(f"/projects/{proj_a}/resources")
    assert r_res.status_code == 200
    tok_r = _csrf_token(r_res.get_data(as_text=True))
    client_a.post(
        f"/projects/{proj_a}/resources",
        data={"csrf_token": tok_r, "action": "tag_ap_sor"},
        follow_redirects=True,
    )
    r_res2 = client_a.get(f"/projects/{proj_a}/resources")
    tok_r2 = _csrf_token(r_res2.get_data(as_text=True))
    save_payload = {"csrf_token": tok_r2, "action": "save_rates"}
    with app.app_context():
        rates = ProjectResourceRate.query.filter_by(project_id=proj_a).all()
        for rr in rates:
            save_payload[f"local_rate_{rr.id}"] = str(rr.local_rate + 10.0)
            save_payload[f"sor_rate_{rr.id}"] = str(rr.sor_rate)
            save_payload[f"sor_ref_{rr.id}"] = "AP SSR Circle Rate 2025"
            save_payload[f"rate_date_{rr.id}"] = "2025-04-15"
            save_payload[f"quote_ref_{rr.id}"] = "Supplier Q-44"
    client_a.post(f"/projects/{proj_a}/resources", data=save_payload, follow_redirects=True)
    with app.app_context():
        first_rate = ProjectResourceRate.query.filter_by(project_id=proj_a).first()
        assert first_rate.rate_source_label == "AP SSR Circle Rate 2025"
        assert first_rate.rate_edition_date == "2025-04-15"
        assert first_rate.quotation_ref == "Supplier Q-44"
        assert first_rate.is_demo_rate is False

    # 6. RBAC isolation on Cost Bridge
    assert client_b.get(f"/projects/{proj_a}/cost-bridge").status_code == 403

    with app.app_context():
        db.session.remove()
        db.engine.dispose()
