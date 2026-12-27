"""Verification tests for AI BIM VISION Phase 4:
- Water supply demand (Q = P * q), UGT Sump, OHT Tank, Wet Weight kN, Pump Duty HP/kW
- Electrical connected load, diversity demand kW/kVA, 1-phase vs 3-phase, earthing & backup
- Sanitary sewage return factor, blackwater/greywater split, IS 2470 septic sizing vs municipal sewer
- Stormwater roof runoff Rational Method Q = C*i*A/1000, downpipes, recharge pit & seepage isolation
- Flask /projects/<id>/services route persistence, BuildingModel sync & RBAC isolation
"""

import json
from pathlib import Path
import re
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import BuildingModelVersion, BuildingServicesPlan, SiteSurvey, create_app, db  # noqa: E402
from design_studio import DesignStudioValidationError  # noqa: E402
from design_studio.building_services import (  # noqa: E402
    calculate_connected_load,
    calculate_daily_water_demand,
    calculate_rainwater_runoff,
    calculate_sewage_flow,
    compute_services_schedule,
    derive_default_services_inputs,
)


def _csrf_token(html_txt: str) -> str:
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html_txt)
    assert m, "CSRF token missing"
    return m.group(1)


def _create_user_and_project(app_instance, username: str, email: str, btype: str = "Residential"):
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
            "name": f"{username} MEP G+2",
            "building_type": btype,
            "floors": "3",
            "location": "Vijayawada, AP",
            "built_up_area": "111.5",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    m = re.search(r"/projects/(\d+)", str(res.request.url))
    assert m
    return c, int(m.group(1))


def test_deterministic_mep_and_drainage_formulas_and_validation():
    w = calculate_daily_water_demand(15, 135)
    assert w["daily_demand_litres"] == 2025.0
    assert w["daily_demand_kl"] == 2.025

    el = calculate_connected_load(
        [
            {"name": "Lights", "quantity": 20, "watts_each": 15},
            {"name": "AC", "quantity": 3, "watts_each": 1800},
        ]
    )
    assert el["connected_load_watts"] == 5700.0
    assert el["connected_load_kw"] == 5.7

    sew = calculate_sewage_flow(15, 135, 0.80)
    assert sew["sewage_flow_litres_per_day"] == 1620.0

    # Rational Method: 120 m2 * 50 mm/hr * 0.85 / 1000 = 5.10 m3/hr
    rain = calculate_rainwater_runoff(120.0, 50.0, 0.85)
    assert rain["runoff_m3_per_hour"] == 5.1

    # Validation guards
    with pytest.raises(DesignStudioValidationError):
        calculate_daily_water_demand(0, 135)
    with pytest.raises(DesignStudioValidationError):
        calculate_sewage_flow(10, 135, 1.5)
    with pytest.raises(DesignStudioValidationError):
        calculate_rainwater_runoff(120.0, 50.0, 1.2)
    with pytest.raises(DesignStudioValidationError):
        calculate_connected_load([{"name": "Bad", "quantity": -1, "watts_each": 100}])


def test_integrated_services_septic_groundwater_and_seepage_separation():
    sched = compute_services_schedule(
        population=18,
        lpcd_rate=135.0,
        floors_count=3,
        floor_height_m=3.0,
        ugt_storage_days=1.5,
        oht_storage_days=0.75,
        lighting_points=24,
        fan_points=12,
        socket_6a_points=18,
        power_16a_points=6,
        ac_points=6,
        lift_kw=5.5,
        diversity_factor=0.60,
        power_factor=0.85,
        return_factor=0.80,
        wc_fixtures=6,
        sewage_mode="septic_tank",
        roof_area_sqm=120.0,
        open_area_sqm=103.0,
        rainfall_mm_per_hour=50.0,
        annual_rainfall_mm=900.0,
        runoff_coefficient=0.85,
        groundwater_depth_m=1.8,
        seepage_observed=True,
    )
    assert sched["water"]["daily_demand_litres"] == 2430.0
    assert sched["water"]["ugt_sump"]["capacity_litres"] == 3645.0
    assert sched["water"]["oht_tank"]["capacity_litres"] == 1822.5
    assert sched["water"]["pump_sizing"]["motor_kw"] >= 0.37
    assert sched["electrical"]["recommended_supply"].startswith("Three-Phase")
    assert sched["sewage"]["septic_sizing"] is not None
    assert sched["sewage"]["septic_sizing"]["liquid_capacity_m3"] >= 2.0
    assert any("shallow groundwater" in a.lower() for a in sched["sewage"]["alerts"])
    assert any("seepage" in a.lower() for a in sched["stormwater"]["seepage_advisories"])
    assert "sanitary sewage" in sched["sewage"]["separation_notice"].lower()
    assert len(derive_default_services_inputs(None)) >= 15


def test_services_route_persistence_bm_sync_and_rbac(tmp_path):
    db_path = tmp_path / "phase4_services.db"
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )

    client_a, proj_a = _create_user_and_project(app, "mepadmin", "mep@test.local", btype="Mixed-Use")
    client_b, _proj_b = _create_user_and_project(app, "outsider", "out@test.local", btype="Residential")

    # Seed site seepage + generated floor plan revision so BuildingModelVersion updates live
    with app.app_context():
        db.session.add(
            SiteSurvey(
                project_id=proj_a,
                category="Mixed-Use",
                plot_length_m=18.288,
                plot_width_m=12.192,
                groundwater_depth_m=2.0,
                seepage_observed=True,
                site_slope="gentle_toward_north",
            )
        )
        db.session.commit()

    r_fp = client_a.get(f"/projects/{proj_a}/floor-planner")
    tok_fp = _csrf_token(r_fp.get_data(as_text=True))
    client_a.post(
        f"/projects/{proj_a}/floor-planner",
        data={"csrf_token": tok_fp, "action": "generate_layout", "unit": "ft"},
        follow_redirects=True,
    )

    r_srv = client_a.get(f"/projects/{proj_a}/services")
    assert r_srv.status_code == 200
    html_srv = r_srv.get_data(as_text=True)
    assert "Water, Electrical, Sewage &amp; Stormwater" in html_srv
    assert "Subsoil drain advisory active" in html_srv
    tok = _csrf_token(html_srv)

    r_post = client_a.post(
        f"/projects/{proj_a}/services",
        data={
            "csrf_token": tok,
            "occupancy_count": "18",
            "lpcd_rate": "135",
            "ugt_days": "1.5",
            "oht_days": "0.75",
            "water_source": "Municipal + Borewell",
            "lighting_points": "24",
            "fan_points": "12",
            "socket_6a_points": "18",
            "power_16a_points": "6",
            "ac_points": "6",
            "lift_kw": "5.5",
            "diversity_factor": "0.60",
            "power_factor": "0.85",
            "return_factor": "0.80",
            "wc_fixtures": "6",
            "sewage_mode": "septic_tank",
            "roof_area_sqm": "120",
            "open_area_sqm": "103",
            "rainfall_mm_per_hr": "50",
            "annual_rainfall_mm": "900",
            "runoff_coefficient": "0.85",
        },
        follow_redirects=True,
    )
    assert r_post.status_code == 200
    out = r_post.get_data(as_text=True)
    assert "2.43 kL/day" in out
    assert "5.100 m³/hr" in out
    assert "Septic Tank (IS 2470 Prelim)" in out

    with app.app_context():
        plans = BuildingServicesPlan.query.filter_by(project_id=proj_a).all()
        assert len(plans) == 1
        assert plans[0].occupancy_count == 18
        ver = BuildingModelVersion.query.filter_by(project_id=proj_a).order_by(BuildingModelVersion.id.desc()).first()
        bm_data = json.loads(ver.model_json)
        assert bm_data["services_summary"]["daily_water_kl"] == 2.43
        assert bm_data["services_summary"]["roof_runoff_m3_hr"] == 5.1

    assert client_b.get(f"/projects/{proj_a}/services").status_code == 403

    with app.app_context():
        db.session.remove()
        db.engine.dispose()
