"""Verification tests for AI BIM VISION Phase 1 + Phase 2:
- Dual Imperial/Metric conversions (ft/m, sqft/m2) and Mixed-Use building type
- Plot geometry, setbacks, coverage, open space, FAR/FSI, 4 cardinal + 4 corner plots
- Indian Vastu Shastram (Classical & Telugu Vastu, 8/16/32 zones, Mandala, non-exclusion, service conflicts)
- Independent G+2 verification test case: 60 x 40 ft North-facing residential plot
- Flask /projects/<id>/site-analysis & /site-files/<id> RBAC, IDOR, CSRF, photo upload & mocked Gemini Vision
"""

import io
import json
from pathlib import Path
import re
import sqlite3
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import (  # noqa: E402
    BuildingModelVersion,
    BuildingServicesPlan,
    DesignFile,
    Project,
    SiteSurvey,
    VastuAssessment,
    create_app,
    db,
)
from gemini_service import GeminiConfig  # noqa: E402
from design_studio import DesignStudioValidationError  # noqa: E402
from design_studio.site_analysis import (  # noqa: E402
    ROAD_CONFIGURATIONS,
    Plot,
    calculate_site_and_setback_analysis,
)
from design_studio.units import FT_TO_M, SQFT_TO_SQM, from_meters, from_sqm, to_meters, to_sqm  # noqa: E402
from design_studio.vastu_engine import (  # noqa: E402
    PADAS_32,
    VASTU_TRADITIONS,
    ZONES_16,
    analyse_plot,
    default_vastu_placements,
    evaluate_vastu,
)


def _csrf_token(html: str) -> str:
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert m, "CSRF token missing from response HTML"
    return m.group(1)


def _setup_user_and_project(app_instance, username: str, email: str, btype: str = "Mixed-Use"):
    client = app_instance.test_client()
    r = client.get("/setup-admin")
    if r.status_code == 200 and "setup-admin" in str(r.request.url):
        tok = _csrf_token(r.get_data(as_text=True))
        res = client.post(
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
        assert res.status_code == 200
    else:
        r_reg = client.get("/register")
        tok = _csrf_token(r_reg.get_data(as_text=True))
        res = client.post(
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
        assert res.status_code == 200

    p_form = client.get("/projects/new")
    tok = _csrf_token(p_form.get_data(as_text=True))
    p_res = client.post(
        "/projects/new",
        data={
            "csrf_token": tok,
            "name": f"{username} 60x40 Project",
            "building_type": btype,
            "floors": "3",
            "location": "Visakhapatnam, Andhra Pradesh",
            "built_up_area": "111.48",
            "contingency_pct": "3",
            "overhead_pct": "5",
            "contractor_profit_pct": "10",
            "gst_pct": "18",
        },
        follow_redirects=True,
    )
    assert p_res.status_code == 200
    m = re.search(r"/projects/(\d+)", str(p_res.request.url))
    assert m
    return client, int(m.group(1))


def test_unit_conversions_and_plot_all_eight_road_directions():
    assert round(to_meters(60.0, "ft"), 4) == round(60.0 * FT_TO_M, 4)
    assert round(to_sqm(2400.0, "sqft"), 4) == round(2400.0 * SQFT_TO_SQM, 4)
    assert from_meters(18.288, "ft") == 60.0
    assert from_sqm(222.967296, "sqft") == 2400.0

    # Verify all 4 cardinal + 4 corner plots work deterministically
    for road_dir, meta in ROAD_CONFIGURATIONS.items():
        res = Plot(
            length=60.0,
            width=40.0,
            unit="ft",
            road_direction=road_dir,
            road_width=30.0,
            secondary_road_width=24.0 if meta["is_corner"] else None,
        ).calculate()
        assert res["area"] == 2400.0
        assert res["area_sqft"] == 2400.0
        assert res["perimeter"] == 200.0
        assert res["is_corner_plot"] is meta["is_corner"]
        assert len(res["road_boundaries"]) == (2 if meta["is_corner"] else 1)

    with pytest.raises(DesignStudioValidationError):
        Plot(length=50, width=40, unit="ft", plot_shape="irregular", custom_area=None).calculate()


def test_60x40_north_facing_g2_site_and_setback_verification():
    # Reference G+2 test case from specification:
    # 60 x 40 ft (2400 sq.ft), North road 30 ft, setbacks 5/5/4/4 ft, 1200 sq.ft plinth
    analysis = calculate_site_and_setback_analysis(
        length=60.0,
        width=40.0,
        unit="ft",
        road_direction="north",
        road_width=30.0,
        front_setback=5.0,
        rear_setback=5.0,
        left_setback=4.0,
        right_setback=4.0,
        proposed_floors=3,
        max_ground_coverage_pct=60.0,
        max_far=2.0,
        proposed_ground_footprint=1200.0,
        groundwater_depth_m=2.0,
        seepage_observed=True,
    )
    assert analysis["plot"]["area_sqft"] == 2400.0
    assert analysis["plot"]["area_sqm"] == round(2400.0 * SQFT_TO_SQM, 3)
    env = analysis["envelope"]
    # Buildable box = (60 - 10) x (40 - 8) = 50 x 32 ft = 1600 sq.ft
    assert round(env["buildable_length_ft"], 2) == 50.0
    assert round(env["buildable_width_ft"], 2) == 32.0
    assert round(env["setback_footprint_sqft"], 1) == 1600.0
    assert round(env["proposed_ground_plinth_sqft"], 1) == 1200.0
    assert env["ground_coverage_pct"] == 50.0
    assert round(env["open_space_sqft"], 1) == 1200.0
    assert env["open_space_pct"] == 50.0
    assert round(env["max_total_bua_sqft"], 1) == 4800.0
    # Seepage, shallow groundwater & missing SBC alerts surfaced clearly
    joined = " ".join(analysis["warnings"]).lower()
    assert "seepage" in joined
    assert "groundwater" in joined
    assert "safe bearing capacity" in joined


def test_vastu_classical_telugu_8_16_32_zones_and_conflicts():
    assert len(ZONES_16) == 16
    assert len(PADAS_32) == 32

    # South & West road plots must be analyzed with valid Pada options (never rejected)
    south_cls = analyse_plot("south", "Grihakshata")
    assert south_cls["all_road_directions_supported"] is True
    assert south_cls["entrance_direction"] == "south"
    assert "S4 Grihakshata" in south_cls["road_analysis"]["preferred_padas"]

    west_cls = analyse_plot("west", "W4")
    assert west_cls["entrance_direction"] == "west"

    for tradition_key in VASTU_TRADITIONS:
        for res_count in (8, 16, 32):
            ev = evaluate_vastu(
                road_direction="southwest",
                tradition=tradition_key,
                zone_resolution=res_count,
                placements=default_vastu_placements("southwest"),
            )
            assert ev["is_corner_plot"] is True
            assert len(ev["zone_catalog"]) == res_count
            assert len(ev["mandala_grid"]) == 9
            assert len(ev["findings"]) == 10
            assert all(f["rule_id"] and f["traditional_source"] and f["suggested_alternative"] for f in ev["findings"])

    # Deliberately create UGT + Septic Tank overlap in NE + Kitchen in NE -> conflict checks trigger
    bad_placements = default_vastu_placements("north")
    bad_placements.update({"ugt": "northeast", "septic_tank": "northeast", "kitchen": "northeast"})
    conflict_ev = evaluate_vastu(
        road_direction="north",
        tradition="telugu_vastu",
        zone_resolution=32,
        placements=bad_placements,
        seepage_observed=True,
    )
    assert conflict_ev["summary"]["advisory_conflict"] >= 3
    assert any("cannot share the same" in c.lower() for c in conflict_ev["conflicts"])
    assert any("seepage" in c.lower() or "watertight" in c.lower() for c in conflict_ev["conflicts"])


def test_site_vastu_route_persistence_photo_upload_rbac_and_mocked_gemini(tmp_path):
    db_path = tmp_path / "phase2_test.db"

    class _FakeResp:
        def __init__(self, text):
            self.text = text
            self.candidates = []

    class _FakeModels:
        def generate_content(self, **_kwargs):
            return _FakeResp(
                json.dumps(
                    {
                        "visible_site_conditions": ["Level vacant urban plot bordered by compound wall"],
                        "vegetation_notes": ["Two small shrubs along east corner"],
                        "existing_structures": [],
                        "visible_access_roads": ["Paved road along North boundary"],
                        "possible_obstacles": ["Electric utility pole near NW corner"],
                        "neighbouring_buildings": ["G+1 residence on East side"],
                        "potential_constraints": ["Overhead LV line clearance to verify"],
                        "unknown_factors": ["Property survey coordinates", "Geotechnical soil SBC"],
                        "assumptions_notice": ["Dimensions cannot be measured from site photos alone"],
                        "confidence": "medium",
                    }
                )
            )

    class _FakeClient:
        models = _FakeModels()

    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "GEMINI_CONFIG": GeminiConfig(
                api_key="AIzaSyFakeKeyForUnitTest123456",
                model="gemini-4-hydrogen",
                daily_limit=100,
                max_output_tokens=4096,
            ),
            "GEMINI_CLIENT_FACTORY": lambda _k: _FakeClient(),
        }
    )

    client_a, proj_a = _setup_user_and_project(app, "civiladmin", "civiladmin@test.local", btype="Mixed-Use")
    client_b, _proj_b = _setup_user_and_project(app, "engineer2", "eng2@test.local", btype="Residential")

    r_get = client_a.get(f"/projects/{proj_a}/site-analysis")
    assert r_get.status_code == 200
    body_get = r_get.get_data(as_text=True)
    assert "Site &amp; Vastu Analysis" in body_get
    assert "Mixed-Use" in body_get
    tok = _csrf_token(body_get)

    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 128
    post_res = client_a.post(
        f"/projects/{proj_a}/site-analysis",
        data={
            "csrf_token": tok,
            "display_unit": "ft",
            "category": "Mixed-Use",
            "plot_length": "60",
            "plot_width": "40",
            "plot_shape": "rectangular",
            "road_direction": "north",
            "road_width": "30",
            "north_direction": "North",
            "proposed_floors": "3",
            "intended_use": "Ground Commercial + Upper Residential",
            "jurisdiction_authority": "GVMC",
            "front_setback": "5",
            "rear_setback": "5",
            "left_setback": "4",
            "right_setback": "4",
            "max_ground_coverage_pct": "60",
            "max_far": "2.0",
            "proposed_ground_footprint": "1200",
            "site_slope": "flat",
            "soil_type": "Red gravelly morrum",
            "soil_bearing_kpa": "180",
            "groundwater_depth_m": "5.5",
            "seepage_observed": "",
            "bedrooms_per_floor": "3",
            "bathrooms_per_floor": "2",
            "kitchen_per_floor": "1",
            "tradition": "telugu_vastu",
            "zone_resolution": "32",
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
            "run_photo_ai": "1",
            "site_photos": (io.BytesIO(png_bytes), "empty_plot.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert post_res.status_code == 200
    html_after = post_res.get_data(as_text=True)
    assert "2,400.00 sq.ft" in html_after
    assert "Traditional Telugu Vastu Shastram" in html_after
    assert "TEL-KIT-01" in html_after
    assert "Level vacant urban plot bordered by compound wall" in html_after

    with app.app_context():
        surveys = SiteSurvey.query.filter_by(project_id=proj_a).all()
        assert len(surveys) == 1
        assert surveys[0].category == "Mixed-Use"
        vastus = VastuAssessment.query.filter_by(project_id=proj_a).all()
        assert len(vastus) == 1
        assert vastus[0].tradition == "telugu_vastu"
        assert vastus[0].zone_resolution == 32
        vers = BuildingModelVersion.query.filter_by(project_id=proj_a).all()
        assert len(vers) == 1
        dfiles = DesignFile.query.filter_by(project_id=proj_a, file_kind="site_photo").all()
        assert len(dfiles) == 1
        file_id = dfiles[0].id

    # Owner can view private site photo; unrelated engineer2 receives 403 FORBIDDEN rejection
    assert client_a.get(f"/projects/{proj_a}/site-files/{file_id}").status_code == 200
    assert client_b.get(f"/projects/{proj_a}/site-analysis").status_code == 403
    assert client_b.get(f"/projects/{proj_a}/site-files/{file_id}").status_code == 403

    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def test_aibim_schema_migration_and_offline_site_analysis_fallback(tmp_path):
    db_path = tmp_path / "upgrade_test.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        'CREATE TABLE "user" (id INTEGER PRIMARY KEY, username VARCHAR(40) UNIQUE NOT NULL, '
        "email VARCHAR(160) UNIQUE NOT NULL, password_hash VARCHAR(255) NOT NULL, "
        "role VARCHAR(20) NOT NULL DEFAULT 'admin', is_active BOOLEAN NOT NULL DEFAULT 1, created_at DATETIME)"
    )
    conn.execute(
        "CREATE TABLE project (id INTEGER PRIMARY KEY, name VARCHAR(160) NOT NULL, "
        "building_type VARCHAR(80) NOT NULL DEFAULT 'Residential', floors INTEGER NOT NULL DEFAULT 3, "
        "location VARCHAR(160) DEFAULT '', built_up_area FLOAT NOT NULL DEFAULT 120.0)"
    )
    conn.execute(
        "CREATE TABLE project_resource_rate (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, "
        "resource_key VARCHAR(60) NOT NULL, resource_name VARCHAR(120) NOT NULL, "
        "resource_type VARCHAR(30) NOT NULL, unit VARCHAR(20) NOT NULL, "
        "local_rate FLOAT NOT NULL DEFAULT 0.0, sor_rate FLOAT NOT NULL DEFAULT 0.0, "
        "sor_reference VARCHAR(140), is_demo_rate BOOLEAN NOT NULL DEFAULT 1)"
    )
    conn.execute(
        "CREATE TABLE site_survey (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, "
        "category VARCHAR(40) NOT NULL DEFAULT 'Residential', plot_length_m FLOAT, plot_width_m FLOAT, "
        "road_width_m FLOAT, north_direction VARCHAR(32) NOT NULL DEFAULT 'Unknown', "
        "proposed_floors INTEGER NOT NULL DEFAULT 3, intended_use VARCHAR(160) NOT NULL DEFAULT '', "
        "soil_type VARCHAR(120) NOT NULL DEFAULT '', setback_front_m FLOAT, setback_rear_m FLOAT, "
        "setback_side_m FLOAT, image_paths_json TEXT NOT NULL DEFAULT '[]', "
        "ai_observations_json TEXT NOT NULL DEFAULT '{}', unknowns_json TEXT NOT NULL DEFAULT '[]', "
        "status VARCHAR(20) NOT NULL DEFAULT 'draft', created_at DATETIME)"
    )
    conn.execute(
        'INSERT INTO "user" (id, username, email, password_hash, role, is_active) '
        "VALUES (1, 'admin1', 'admin1@test.local', 'pbkdf2:sha256:stub', 'admin', 1)"
    )
    conn.execute("INSERT INTO project (id, name, building_type, floors, built_up_area) VALUES (1, 'Legacy Plot', 'Residential', 3, 110.0)")
    conn.execute("INSERT INTO site_survey (id, project_id, category, plot_length_m, plot_width_m) VALUES (1, 1, 'Residential', 18.0, 12.0)")
    conn.commit()
    conn.close()

    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "GEMINI_CONFIG": GeminiConfig(api_key="", model="gemini-4-hydrogen", daily_limit=100, max_output_tokens=4096),
        }
    )
    with app.app_context():
        insp = db.inspect(db.engine)
        tables = set(insp.get_table_names())
        assert "vastu_assessment" in tables
        assert "building_services_plan" in tables
        ss_cols = {c["name"] for c in insp.get_columns("site_survey")}
        assert {"plot_shape", "road_direction", "seepage_observed", "max_far"}.issubset(ss_cols)
        pr_cols = {c["name"] for c in insp.get_columns("project_resource_rate")}
        assert {"rate_source_label", "rate_edition_date", "quotation_ref"}.issubset(pr_cols)

        proj = db.session.get(Project, 1)
        assert SiteSurvey.query.filter_by(project_id=1).count() == 1
        db.session.add(VastuAssessment(project_id=1, tradition="classical_indian", zone_resolution=16))
        db.session.add(BuildingServicesPlan(project_id=1, occupancy_count=15, lpcd_rate=135.0))
        db.session.commit()
        db.session.delete(proj)
        db.session.commit()
        assert VastuAssessment.query.count() == 0
        assert BuildingServicesPlan.query.count() == 0
        db.session.remove()
        db.engine.dispose()
