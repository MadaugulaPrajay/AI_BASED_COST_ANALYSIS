"""Automated verification suite for Steps 4, 5, and 6 plus G+2 residential verification:
- Step 4: Bar Bending Schedule (IS 2502 / SP 34) & Structured BOQ / Abstract Estimate
- Step 5: AutoCAD DXF Drawing Extraction (ezdxf) & Engineer Review Gate
- Step 6: Explainable ML Cost Forecasting (scikit-learn) & Benchmark Dataset Disclosure
- Migration & End-to-End G+2 Residential (12m x 10m x 3 floors = 360 m2) Verification
"""

from io import BytesIO
from pathlib import Path
import sqlite3
import sys

import ezdxf
from openpyxl import load_workbook
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import (
    BarBendingRow,
    DxfImportBatch,
    EstimateItem,
    MeasurementRow,
    Project,
    create_app,
    db,
    project_totals,
)
from bbs_engine import build_abstract_estimate, calculate_bbs_bar, summarize_bbs
from dxf_parser import create_sample_dxf, parse_dxf_file
from forecasting_engine import get_trained_forecast_suite, predict_project_cost
from quantity_engine import calculate_brick_masonry, calculate_earthwork_excavation, calculate_pcc, calculate_rcc_slabs


@pytest.fixture()
def client(tmp_path):
    db_file = tmp_path / "step5_test.db"
    application = create_app(
        {
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )
    with application.app_context():
        c = application.test_client()
        c.post(
            "/setup-admin",
            data={
                "username": "testadmin",
                "email": "admin@test.local",
                "password": "Test@Password1!",
                "confirm_password": "Test@Password1!",
            },
        )
        yield c


def _create_project(client, name="G+2 Verification", area_per_floor=120.0, floors=3):
    resp = client.post(
        "/projects/new",
        data={
            "name": name,
            "building_type": "Residential",
            "floors": str(floors),
            "location": "Bengaluru",
            "built_up_area": str(area_per_floor),
            "contingency_pct": "3",
            "overhead_pct": "5",
            "contractor_profit_pct": "10",
            "gst_pct": "18",
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    with client.application.app_context():
        return Project.query.order_by(Project.id.desc()).first().id


# ==============================================================================
# STEP 4 TESTS: BAR BENDING SCHEDULE (IS 2502 / SP 34) & STRUCTURED BOQ
# ==============================================================================


def test_bbs_footing_mesh_hand_calculation():
    """Verify IS 2502 footing bar cutting length, spacing count, and d^2/162 weight."""
    res = calculate_bbs_bar(
        bar_mark="F1 Bottom X-Mesh",
        member_type="Footing",
        shape="straight_or_u_bar",
        diameter_mm=12,
        member_count=6,
        cover_mm=50,
        member_length=1.50,
        cover_ends=2,
        end_leg_1=0.15,
        end_leg_2=0.15,
        bends_90=2,
        dist_length_m=1.50,
        spacing_mm=150,
        deduct_cover_from_dist=True,
    )
    # Cut length = (1.50 - 2*0.05) + 0.15 + 0.15 - 2*(2*0.012) = 1.652 m
    # Effective dist = 1.50 - 0.10 = 1.40 m -> floor(1400/150) + 1 = 10 bars/member
    # Total = 6 * 10 = 60 bars; total_len = 99.12 m; w = 144/162 = 0.8889 kg/m -> 88.108 kg
    assert res["cutting_length_m"] == pytest.approx(1.652, abs=1e-4)
    assert res["bars_per_member"] == 10
    assert res["total_bars"] == 60
    assert res["total_length_m"] == pytest.approx(99.12, abs=1e-3)
    assert res["unit_weight_kg_per_m"] == pytest.approx(0.8889, abs=1e-4)
    assert res["total_weight_kg"] == pytest.approx(88.108, abs=1e-2)


def test_bbs_rectangular_stirrup_hand_calculation():
    """Verify closed stirrup cutting length with 135-deg hooks and 90+135 bend deductions."""
    res = calculate_bbs_bar(
        bar_mark="C1 Lateral Ties",
        member_type="Column",
        shape="rectangular_stirrup",
        diameter_mm=8,
        member_count=6,
        cover_mm=40,
        member_width=0.30,
        member_depth=0.45,
        n_hooks=2,
        hook_d_factor=10.0,
        bends_90=3,
        bends_135=2,
        bars_per_member=20,
    )
    # Core = (0.30-0.08)=0.22, (0.45-0.08)=0.37 -> perim = 2*(0.22+0.37) = 1.18 m
    # + hooks = 2*10*0.008 = 0.160 m; - bends = (3*2 + 2*3)*0.008 = 0.096 m -> 1.244 m
    assert res["cutting_length_m"] == pytest.approx(1.244, abs=1e-4)
    assert res["total_bars"] == 120
    assert res["total_length_m"] == pytest.approx(149.28, abs=1e-3)
    assert res["total_weight_kg"] == pytest.approx(round(149.28 * 0.3951, 3), abs=1e-2)


def test_bbs_cranked_slab_bar_calculation():
    """Verify 45-degree cranked slab bar addition (0.42 * crank_depth)."""
    res = calculate_bbs_bar(
        bar_mark="S1 Cranked Main",
        member_type="Slab",
        shape="cranked_slab_bar",
        diameter_mm=10,
        member_count=1,
        cover_mm=20,
        member_length=4.0,
        cover_ends=2,
        crank_count=1,
        crank_depth_mm=80,
        bends_45=2,
        dist_length_m=5.0,
        spacing_mm=150,
        deduct_cover_from_dist=True,
    )
    # 3.96 + 0.42*0.08 - 2*1*0.010 = 3.96 + 0.0336 - 0.020 = 3.9736 m
    # eff dist = 4.96 m -> floor(4960/150)+1 = 34 bars
    assert res["cutting_length_m"] == pytest.approx(3.9736, abs=1e-4)
    assert res["bars_per_member"] == 34


def test_bbs_routes_sync_and_exports(client):
    """Test BBS creation, deletion, BOQ sync, BBS Excel/PDF, and 4 vs 5 worksheet export."""
    pid = _create_project(client)

    # Without BBS entries, main project export.xlsx retains exact 4 worksheets
    exp4 = client.get(f"/projects/{pid}/export.xlsx")
    assert exp4.status_code == 200
    wb4 = load_workbook(BytesIO(exp4.data))
    assert wb4.sheetnames == ["Detailed Estimate", "Measurement Book", "Rate Analysis", "Resource Statement"]

    # Add valid BBS row
    resp = client.post(
        f"/projects/{pid}/bbs",
        data={
            "bar_mark": "F1 Mesh X",
            "member_type": "Footing",
            "shape": "straight_or_u_bar",
            "diameter_mm": "12",
            "member_count": "6",
            "cover_mm": "50",
            "member_length": "1.50",
            "cover_ends": "2",
            "end_leg_1": "0.15",
            "end_leg_2": "0.15",
            "bends_90": "2",
            "dist_length_m": "1.50",
            "spacing_mm": "150",
            "deduct_cover_from_dist": "1",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"F1 Mesh X" in resp.data
    assert b"88.108 kg" in resp.data

    # Sync BBS steel weight to BOQ & Measurement Book
    sync_resp = client.post(
        f"/projects/{pid}/bbs/sync-boq",
        data={"steel_rate": "74"},
        follow_redirects=True,
    )
    assert sync_resp.status_code == 200
    assert b"Reinforcement Steel (from Bar Bending Schedule)" in sync_resp.data

    with client.application.app_context():
        item = EstimateItem.query.filter_by(project_id=pid, category="Steel").first()
        assert item is not None
        assert item.quantity == pytest.approx(88.108, abs=1e-2)
        assert item.rate == pytest.approx(74.0, abs=1e-2)
        assert item.work_section == "Superstructure"
        bbs_row_id = BarBendingRow.query.filter_by(project_id=pid).first().id

    # Main workbook now includes 5th Bar Bending Schedule sheet
    exp5 = client.get(f"/projects/{pid}/export.xlsx")
    wb5 = load_workbook(BytesIO(exp5.data))
    assert "Bar Bending Schedule" in wb5.sheetnames

    # Standalone BBS Excel & PDF downloads
    bbs_xlsx = client.get(f"/projects/{pid}/bbs.xlsx")
    assert bbs_xlsx.status_code == 200
    wb_bbs = load_workbook(BytesIO(bbs_xlsx.data))
    assert wb_bbs.active.title == "Bar Bending Schedule"

    bbs_pdf = client.get(f"/projects/{pid}/bbs.pdf")
    assert bbs_pdf.status_code == 200
    assert bbs_pdf.data.startswith(b"%PDF")

    # Delete BBS row and confirm main export returns to 4 sheets
    del_resp = client.post(f"/bbs/{bbs_row_id}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    exp_back = client.get(f"/projects/{pid}/export.xlsx")
    wb_back = load_workbook(BytesIO(exp_back.data))
    assert wb_back.sheetnames == ["Detailed Estimate", "Measurement Book", "Rate Analysis", "Resource Statement"]


def test_structured_boq_substructure_superstructure_separation(client):
    """Verify Substructure, Superstructure, Site & External, and MEP & Provisional totals."""
    pid = _create_project(client)
    items_data = [
        ("Site Clearance", "Earthwork", "Site & External", "Measured", "m2", "150", "30"),
        ("Excavation in Soil", "Earthwork", "Substructure", "Measured", "m3", "40", "250"),
        ("RCC Columns", "RCC", "Superstructure", "Measured", "m3", "10", "6500"),
        ("Electrical Conduits", "MEP Allowance", "MEP & Provisional", "Provisional", "LS", "1", "50000"),
    ]
    for desc, cat, ws, itype, unit, qty, rate in items_data:
        client.post(
            f"/projects/{pid}/items",
            data={
                "description": desc,
                "category": cat,
                "work_section": ws,
                "item_type": itype,
                "unit": unit,
                "quantity": qty,
                "rate": rate,
            },
            follow_redirects=False,
        )

    with client.application.app_context():
        proj = db.session.get(Project, pid)
        totals = project_totals(proj)
        abstract = build_abstract_estimate(proj, totals)
        assert abstract["site_external_total"] == pytest.approx(4500.0, abs=1e-2)
        assert abstract["substructure_total"] == pytest.approx(10000.0, abs=1e-2)
        assert abstract["superstructure_total"] == pytest.approx(65000.0, abs=1e-2)
        assert abstract["mep_provisional_total"] == pytest.approx(50000.0, abs=1e-2)

    boq_resp = client.get(f"/projects/{pid}/boq")
    assert boq_resp.status_code == 200
    assert b"Substructure" in boq_resp.data
    assert b"Superstructure" in boq_resp.data


# ==============================================================================
# STEP 5 TESTS: AUTOCAD DXF INTEGRATION (ezdxf)
# ==============================================================================


def test_dxf_parser_sample_plan_and_warnings(tmp_path):
    """Verify sample DXF extraction plus unitless, unsupported entity, and custom layer mapping."""
    sample_path = create_sample_dxf(tmp_path / "sample.dxf")
    parsed = parse_dxf_file(sample_path)
    assert parsed["insunits_code"] == 6
    assert parsed["unit_label"] == "Meters"
    assert parsed["scale_to_m"] == 1.0

    by_role = {row["role"]: row for row in parsed["extracted_items"]}
    assert by_role["WALL_EXT"]["entity_count"] == 1
    assert by_role["WALL_EXT"]["total_length_m"] == pytest.approx(44.0, abs=1e-3)
    assert by_role["WALL_INT"]["total_length_m"] == pytest.approx(10.0, abs=1e-3)
    assert by_role["SLAB"]["total_area_m2"] == pytest.approx(120.0, abs=1e-3)
    assert by_role["COLUMN"]["entity_count"] == 6
    assert by_role["COLUMN"]["avg_length_m"] == pytest.approx(0.45, abs=1e-3)
    assert by_role["COLUMN"]["avg_width_m"] == pytest.approx(0.30, abs=1e-3)
    assert by_role["FOOTING"]["entity_count"] == 6
    assert by_role["DOOR"]["entity_count"] == 1
    assert by_role["WINDOW"]["entity_count"] == 4

    # Custom layers + unitless DXF ($INSUNITS=0) + unsupported SPLINE entity
    custom_dxf = tmp_path / "custom_unitless.dxf"
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 0
    msp = doc.modelspace()
    msp.add_line((0, 0), (10, 0), dxfattribs={"layer": "A-WALL-MAIN"})
    msp.add_circle((5, 5), 1.0, dxfattribs={"layer": "UNMAPPED_MISC"})
    msp.add_spline([(0, 0), (2, 1), (4, 0)], dxfattribs={"layer": "A-WALL-MAIN"})
    doc.saveas(str(custom_dxf))

    parsed_custom = parse_dxf_file(custom_dxf, layer_mapping={"WALL_EXT": "A-WALL-MAIN"})
    warnings_text = " | ".join(parsed_custom["warnings"])
    assert "Unitless" in warnings_text
    assert "SPLINE (1)" in warnings_text
    assert "UNMAPPED_MISC" in warnings_text
    c_roles = {row["role"]: row for row in parsed_custom["extracted_items"]}
    assert c_roles["WALL_EXT"]["total_length_m"] == pytest.approx(10.0, abs=1e-3)


def test_dxf_upload_review_approve_reject_workflow(client, tmp_path):
    """Verify DXF quantities do NOT alter BOQ until explicitly approved by the engineer."""
    pid = _create_project(client)

    dl = client.get(f"/projects/{pid}/dxf/sample.dxf")
    assert dl.status_code == 200

    dxf_bytes = BytesIO(dl.data)
    upload_resp = client.post(
        f"/projects/{pid}/dxf",
        data={
            "dxf_file": (dxf_bytes, "plan_floor.dxf"),
            "layer_WALL_EXT": "WALL_EXT",
            "layer_WALL_INT": "WALL_INT",
            "layer_COLUMN": "COLUMN",
            "layer_FOOTING": "FOOTING",
            "layer_DOOR": "DOOR",
            "layer_WINDOW": "WINDOW",
            "layer_SLAB": "SLAB",
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert upload_resp.status_code == 200
    assert b"Extracted 7 layer group(s)" in upload_resp.data

    with client.application.app_context():
        assert EstimateItem.query.filter_by(project_id=pid).count() == 0
        batch = DxfImportBatch.query.filter_by(project_id=pid).first()
        items_by_role = {x.role: x for x in batch.items}
        wall_ext_id = items_by_role["WALL_EXT"].id
        door_id = items_by_role["DOOR"].id

    # Reject DOOR -> BOQ still untouched
    rej = client.post(f"/dxf-items/{door_id}/reject", follow_redirects=True)
    assert rej.status_code == 200
    assert b"Rejected DXF extraction" in rej.data
    with client.application.app_context():
        assert EstimateItem.query.filter_by(project_id=pid).count() == 0

    # Approve WALL_EXT with engineer-supplied wall thickness (0.23m) & height (3.0m) -> 44 * 0.23 * 3.0 = 30.36 m3
    app_resp = client.post(
        f"/dxf-items/{wall_ext_id}/approve",
        data={
            "boq_description": "External Brick Walls (DXF)",
            "work_section": "Superstructure",
            "rate": "6200",
            "activity": "brick_masonry",
            "method": "standard",
            "nos": "1",
            "length": "44.0",
            "wall_thickness": "0.23",
            "height": "3.0",
        },
        follow_redirects=True,
    )
    assert app_resp.status_code == 200
    assert b"Approved DXF layer" in app_resp.data

    with client.application.app_context():
        boq_item = EstimateItem.query.filter_by(project_id=pid).first()
        assert boq_item is not None
        assert boq_item.quantity == pytest.approx(30.36, abs=1e-2)
        assert boq_item.work_section == "Superstructure"
        assert MeasurementRow.query.filter_by(item_id=boq_item.id).count() == 1


# ==============================================================================
# STEP 6 TESTS: EXPLAINABLE ML COST FORECASTING & SCHEMA MIGRATION
# ==============================================================================


def test_ml_forecasting_holdout_metrics_and_sensitivity():
    """Verify 80/20 split model training, hold-out metrics, disclosure, and sensitivity monotonicity."""
    suite = get_trained_forecast_suite()
    assert suite.train_count == 192
    assert suite.test_count == 48
    names = {m["model_name"] for m in suite.metrics}
    assert names == {"Ridge Regression", "Random Forest", "Gradient Boosting"}
    best = next(m for m in suite.metrics if m["model_name"] == suite.best_model_name)
    assert best["test_r2"] > 0.85
    assert best["test_mae"] > 0 and best["test_rmse"] >= best["test_mae"]

    pred = predict_project_cost(
        total_built_up_area_m2=360.0,
        floors=3,
        location_cost_index=1.0,
        foundation_type="Isolated Footing",
        finish_grade="Standard",
        cement_price_index=1.0,
        steel_price_index=1.0,
        model_name="Ridge Regression",
        boq_grand_total=7_000_000.0,
    )
    assert pred["lower_bound"] < pred["predicted_total"] < pred["upper_bound"]
    assert pred["predicted_cost_per_sqm"] == pytest.approx(pred["predicted_total"] / 360.0, abs=0.05)
    assert len(pred["factors"]) == 6
    assert "normative benchmark" in pred["disclosure"].lower()
    assert "not private" in pred["disclosure"].lower()

    sens_by_pct = {r["pct_change"]: r for r in pred["material_sensitivity"]}
    assert sens_by_pct[20]["cement_only_total"] > sens_by_pct[-15]["cement_only_total"]
    assert sens_by_pct[20]["steel_only_total"] > sens_by_pct[-15]["steel_only_total"]

    # Monotonic sensitivity holds for Gradient Boosting on small residences too
    small_gb = predict_project_cost(
        total_built_up_area_m2=120.0,
        floors=1,
        model_name="Gradient Boosting",
    )
    gb_sens = {r["pct_change"]: r for r in small_gb["material_sensitivity"]}
    assert gb_sens[-15]["cement_only_total"] <= gb_sens[0]["cement_only_total"] <= gb_sens[20]["cement_only_total"]
    assert gb_sens[-15]["steel_only_total"] <= gb_sens[0]["steel_only_total"] <= gb_sens[20]["steel_only_total"]
    assert small_gb["extrapolation_warning"] == ""

    # Tree models warn clearly when inputs exceed the 55-1,200 m2 training bounds
    large_gb = predict_project_cost(total_built_up_area_m2=2500.0, floors=4, model_name="Gradient Boosting")
    assert "exceed the" in large_gb["extrapolation_warning"]
    large_ridge = predict_project_cost(total_built_up_area_m2=2500.0, floors=4, model_name="Ridge Regression")
    assert large_ridge["extrapolation_warning"] == ""


def test_ml_forecast_route_get_and_post(client):
    """Verify /projects/<id>/forecast renders model comparisons and accepts sensitivity inputs."""
    pid = _create_project(client)
    resp = client.get(f"/projects/{pid}/forecast")
    assert resp.status_code == 200
    assert b"Prototype Benchmark Dataset Notice" in resp.data
    assert b"Gradient Boosting" in resp.data

    post_resp = client.post(
        f"/projects/{pid}/forecast",
        data={
            "total_built_up_area_m2": "360.75",
            "floors": "3",
            "location_cost_index": "1.10",
            "foundation_type": "Raft / Mat",
            "finish_grade": "Premium",
            "model_name": "Gradient Boosting",
            "cement_price_index": "1.15",
            "steel_price_index": "1.10",
        },
    )
    assert post_resp.status_code == 200
    assert b"Raft / Mat" in post_resp.data
    assert b"Premium" in post_resp.data
    assert b"ML cost benchmark updated using Gradient Boosting" in post_resp.data
    assert b"step=\"0.01\"" in post_resp.data

    # Tall buildings (51-200 floors) align with project_form bounds and handle validation fallback safely
    tall_pid = _create_project(client, name="High-Rise 60F", area_per_floor=200.0, floors=60)
    tall_resp = client.post(
        f"/projects/{tall_pid}/forecast",
        data={
            "total_built_up_area_m2": "5",
            "floors": "60",
            "location_cost_index": "1.00",
            "foundation_type": "Pile Foundation",
            "finish_grade": "Standard",
            "model_name": "",
            "cement_price_index": "1.00",
            "steel_price_index": "1.00",
        },
    )
    assert tall_resp.status_code == 200
    assert b"must be at least 10.0" in tall_resp.data


def test_step3_sqlite_schema_migration_preserves_existing_data(tmp_path):
    """Ensure ensure_schema() cleanly upgrades pre-Step-4 SQLite databases without losing projects/items."""
    legacy_db = tmp_path / "legacy_step3.db"
    conn = sqlite3.connect(legacy_db)
    conn.executescript(
        """
        CREATE TABLE project (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name VARCHAR(160) NOT NULL,
            building_type VARCHAR(80) NOT NULL DEFAULT 'Residential',
            floors INTEGER NOT NULL DEFAULT 1,
            location VARCHAR(160) DEFAULT '',
            built_up_area FLOAT DEFAULT 0.0,
            total_built_up_area FLOAT DEFAULT 0.0,
            contingency_pct FLOAT DEFAULT 3.0,
            overhead_pct FLOAT DEFAULT 5.0,
            contractor_profit_pct FLOAT DEFAULT 10.0,
            gst_pct FLOAT DEFAULT 18.0,
            created_at DATETIME
        );
        CREATE TABLE estimate_item (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            description VARCHAR(200) NOT NULL,
            category VARCHAR(80) NOT NULL DEFAULT 'General',
            item_type VARCHAR(30) NOT NULL DEFAULT 'Measured',
            unit VARCHAR(30) NOT NULL DEFAULT 'm3',
            nos FLOAT, length FLOAT, breadth FLOAT, depth FLOAT,
            measurement_notes VARCHAR(250) DEFAULT '',
            measurement_method VARCHAR(60) DEFAULT 'Direct / Single',
            formula_summary VARCHAR(250) DEFAULT '',
            quantity FLOAT NOT NULL DEFAULT 0.0,
            rate FLOAT NOT NULL DEFAULT 0.0,
            amount FLOAT NOT NULL DEFAULT 0.0
        );
        INSERT INTO project (id, name, floors, built_up_area, total_built_up_area)
        VALUES (1, 'Legacy G+2', 3, 120.0, 360.0);
        INSERT INTO estimate_item (project_id, description, category, item_type, unit, quantity, rate, amount)
        VALUES (1, 'Excavation in Soil', 'Earthwork', 'Measured', 'm3', 47.52, 250.0, 11880.0);
        """
    )
    conn.commit()
    conn.close()

    migrated_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{legacy_db}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )
    with migrated_app.app_context():
        proj = db.session.get(Project, 1)
        assert proj is not None and proj.name == "Legacy G+2"
        item = EstimateItem.query.filter_by(project_id=1).first()
        assert item is not None
        assert item.work_section == "Substructure"
        assert item.amount == pytest.approx(11880.0, abs=1e-2)


# ==============================================================================
# END-TO-END G+2 RESIDENTIAL VERIFICATION (12m x 10m x 3 floors = 360 m2)
# ==============================================================================


def test_end_to_end_g2_residential_verification(client):
    """Independent hand vs engine check for G+2 Residential (12m x 10m x 3 floors = 360 m2)."""
    pid = _create_project(client, name="G+2 Standard Benchmark", area_per_floor=120.0, floors=3)

    # 1) Earthwork excavation (Centre-line): Lc = 44 + 10 - 2*0.45 = 49.10 m;
    # Wait: width=0.90m, 2 T-junctions -> L_net = 54 - 2*(0.90/2) = 53.10 m? Wait Lc=44+10=54m; ded = 2*0.45 = 0.90 -> 53.10m
    exc = calculate_earthwork_excavation(
        "centre_line",
        total_centre_length=54.0,
        trench_width=0.90,
        depth=1.20,
        t_junctions=2,
        cross_junctions=0,
    )
    # 53.10 * 0.90 * 1.20 = 57.348 m3
    assert exc["net_quantity"] == pytest.approx(57.348, abs=1e-3)

    # 2) PCC 1:4:8 bed under strip trench (0.90 x 0.15)
    pcc = calculate_pcc(
        "centre_line",
        total_centre_length=54.0,
        trench_width=0.90,
        thickness=0.15,
        t_junctions=2,
        cross_junctions=0,
    )
    assert pcc["net_quantity"] == pytest.approx(53.10 * 0.90 * 0.15, abs=1e-3)

    # 3) Brick masonry for 3 floors (gross perimeter = 44m, H=3.0m, t=0.23m, less 1 door 1.0x2.1 + 4 windows 1.5x1.2)
    masonry = calculate_brick_masonry(
        "standard",
        nos=3,
        length=44.0,
        wall_thickness=0.23,
        height=3.0,
        openings=[
            {"label": "Doors", "nos": 3, "width": 1.0, "height": 2.1, "thickness": 0.23},
            {"label": "Windows", "nos": 12, "width": 1.5, "height": 1.2, "thickness": 0.23},
        ],
    )
    expected_gross = 3 * 44.0 * 0.23 * 3.0  # 91.08 m3
    expected_ded = (3 * 1.0 * 2.1 * 0.23) + (12 * 1.5 * 1.2 * 0.23)  # 1.449 + 4.968 = 6.417 m3
    assert masonry["net_quantity"] == pytest.approx(expected_gross - expected_ded, abs=1e-3)

    # 4) RCC Slabs for 3 levels (12m x 10m x 0.125m minus staircase opening 3.5m x 2.0m)
    slabs = calculate_rcc_slabs(
        nos=3,
        length=12.0,
        breadth=10.0,
        thickness=0.125,
        cutouts=[{"label": "Stair Cutout", "nos": 3, "width": 3.5, "height": 2.0}],
    )
    # Gross = 3*12*10*0.125 = 45.0 m3; ded = 3*3.5*2.0*0.125 = 2.625 m3 -> net = 42.375 m3
    assert slabs["net_quantity"] == pytest.approx(42.375, abs=1e-3)

    # Verify DB storage, totals, Structured BOQ, and ML Comparison together
    with client.application.app_context():
        proj = db.session.get(Project, pid)
        assert proj.total_built_up_area == pytest.approx(360.0, abs=1e-2)
        for sec, res, rate in [
            ("Substructure", exc, 260.0),
            ("Substructure", pcc, 4800.0),
            ("Superstructure", masonry, 6200.0),
            ("Superstructure", slabs, 6800.0),
        ]:
            it = EstimateItem(
                project_id=pid,
                description=res["activity_name"],
                category=res["category"],
                work_section=sec,
                item_type="Measured",
                unit=res["unit"],
                quantity=res["net_quantity"],
                rate=rate,
                amount=round(res["net_quantity"] * rate, 2),
            )
            db.session.add(it)
        db.session.commit()

        totals = project_totals(proj)
        assert totals["grand_total"] > 0
        abstract = build_abstract_estimate(proj, totals)
        assert round(abstract["substructure_total"] + abstract["superstructure_total"], 2) == pytest.approx(
            totals["subtotal"], abs=0.05
        )
