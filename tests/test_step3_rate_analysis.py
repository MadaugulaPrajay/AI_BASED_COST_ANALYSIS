from io import BytesIO
from pathlib import Path
import sqlite3
import sys

from openpyxl import load_workbook
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import (  # noqa: E402
    EstimateItem,
    MeasurementRow,
    Project,
    ProjectResourceRate,
    RateAnalysis,
    RateAnalysisComponent,
    create_app,
    db,
)
from rate_engine import (  # noqa: E402
    DEMO_CATALOG_BY_KEY,
    RATE_TEMPLATES,
    aggregate_project_resources,
    compute_dual_rate_analysis,
)


@pytest.fixture()
def app_instance(tmp_path):
    db_path = tmp_path / "step3_test.db"
    application = create_app(
        {
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_DIR": tmp_path / "uploads",
            "SECRET_KEY": "test-secret",
        }
    )
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture()
def client(app_instance):
    c = app_instance.test_client()
    c.post(
        "/setup-admin",
        data={
            "username": "testadmin",
            "email": "admin@test.local",
            "password": "Test@Password1!",
            "confirm_password": "Test@Password1!",
        },
    )
    return c


def test_rate_analysis_math_wastage_indirects_overheads_profit_and_tax():
    components = [
        {
            "resource_key": "cement_bags",
            "resource_name": "Cement",
            "resource_type": "Material",
            "unit": "bag",
            "base_coefficient": 8.0,
            "wastage_pct": 2.0,
            "local_rate": 400.0,
            "sor_rate": 380.0,
            "formula_note": "8.0 bags + 2% wastage",
        },
        {
            "resource_key": "sand_m3",
            "resource_name": "Sand",
            "resource_type": "Material",
            "unit": "m3",
            "base_coefficient": 0.42,
            "wastage_pct": 5.0,
            "local_rate": 1800.0,
            "sor_rate": 1650.0,
        },
        {
            "resource_key": "aggregate_m3",
            "resource_name": "Coarse Aggregate",
            "resource_type": "Material",
            "unit": "m3",
            "base_coefficient": 0.84,
            "wastage_pct": 5.0,
            "local_rate": 1600.0,
            "sor_rate": 1500.0,
        },
        {
            "resource_key": "mason_day",
            "resource_name": "Mason",
            "resource_type": "Labour",
            "unit": "day",
            "base_coefficient": 0.25,
            "wastage_pct": 0.0,
            "local_rate": 900.0,
            "sor_rate": 850.0,
        },
        {
            "resource_key": "helper_day",
            "resource_name": "Helper",
            "resource_type": "Labour",
            "unit": "day",
            "base_coefficient": 2.0,
            "wastage_pct": 0.0,
            "local_rate": 600.0,
            "sor_rate": 550.0,
        },
        {
            "resource_key": "concrete_mixer_hr",
            "resource_name": "Concrete Mixer",
            "resource_type": "Equipment",
            "unit": "hr",
            "base_coefficient": 0.45,
            "wastage_pct": 0.0,
            "local_rate": 400.0,
            "sor_rate": 360.0,
        },
    ]

    dual = compute_dual_rate_analysis(
        components,
        rate_source="local",
        transport_pct=2.0,
        other_charges_pct=1.5,
        overhead_pct=5.0,
        profit_pct=10.0,
        tax_pct=18.0,
    )
    local = dual["local"]
    # Materials: 8.16*400 (3264.00) + 0.441*1800 (793.80) + 0.882*1600 (1411.20) = 5469.00
    assert local["material_cost"] == 5469.00
    # Labour: 0.25*900 (225.00) + 2.0*600 (1200.00) = 1425.00
    assert local["labour_cost"] == 1425.00
    # Equipment: 0.45*400 = 180.00
    assert local["equipment_cost"] == 180.00
    assert local["direct_cost"] == 7074.00
    assert local["transport_cost"] == 109.38  # 2% of 5469.00
    assert local["other_charges"] == 106.11   # 1.5% of 7074.00
    assert local["base_with_charges"] == 7289.49
    assert local["overheads"] == 364.47       # 5% of 7289.49
    assert local["contractor_profit"] == 728.95  # 10% of 7289.49
    assert local["pre_tax_rate"] == 8382.91
    assert local["tax_amount"] == 1508.92     # 18% of 8382.91
    assert local["computed_unit_rate"] == 9891.83
    assert dual["active"]["computed_unit_rate"] == 9891.83
    assert dual["sor"]["computed_unit_rate"] < dual["local"]["computed_unit_rate"]


def test_all_rate_templates_reference_valid_catalog_keys():
    assert len(RATE_TEMPLATES) >= 13
    for key, tpl in RATE_TEMPLATES.items():
        assert tpl["components"], f"Template {key} has no components"
        for spec in tpl["components"]:
            assert spec["resource_key"] in DEMO_CATALOG_BY_KEY


def test_end_to_end_mb_rate_analysis_boq_and_resource_aggregation(client, app_instance):
    # 1. Create G+2 project
    client.post(
        "/projects/new",
        data={
            "name": "G+2 Rate Analysis Building",
            "building_type": "Residential",
            "floors": "3",
            "location": "Visakhapatnam",
            "built_up_area": "120",
            "contingency_pct": "3",
            "overhead_pct": "5",
            "contractor_profit_pct": "10",
            "gst_pct": "18",
        },
    )
    with app_instance.app_context():
        pid = Project.query.first().id

    # 2. Generate BOQ items using Step 2 Quantity Engine:
    #    - RCC Slabs: 3 x 12 x 10 x 0.125 = 45.0 m3
    client.post(
        f"/projects/{pid}/estimator",
        data={
            "activity": "rcc_slabs",
            "action": "save",
            "boq_description": "RCC Slabs G+2",
            "nos": "3",
            "length": "12",
            "breadth": "10",
            "thickness": "0.125",
            "rate": "0",
        },
    )
    #    - Reinforcement: 45 m3 x 100 kg/m3 = 4,500 kg
    client.post(
        f"/projects/{pid}/estimator",
        data={
            "activity": "reinforcement",
            "action": "save",
            "boq_description": "Reinforcement Steel",
            "mode": "steel_ratio",
            "rcc_volume_m3": "45",
            "steel_kg_per_m3": "100",
            "rate": "0",
        },
    )
    #    - Brick Masonry: 20 m x 0.23 x 3.0 = 13.8 m3
    client.post(
        f"/projects/{pid}/estimator",
        data={
            "activity": "brick_masonry",
            "action": "save",
            "boq_description": "Brickwork 230mm",
            "method": "standard",
            "nos": "1",
            "length": "20",
            "wall_thickness": "0.23",
            "height": "3.0",
            "rate": "0",
        },
    )

    with app_instance.app_context():
        items = EstimateItem.query.filter_by(project_id=pid).order_by(EstimateItem.id).all()
        assert [i.quantity for i in items] == [45.0, 4500.0, 13.8]
        slab_id, steel_id, brick_id = [i.id for i in items]

    # 3. Apply standard Rate Analysis templates to all 3 items
    client.post(
        f"/items/{slab_id}/rate-analysis",
        data={"action": "apply_template", "template_key": "rcc_m20", "rate_source": "local"},
    )
    client.post(
        f"/items/{steel_id}/rate-analysis",
        data={"action": "apply_template", "template_key": "reinforcement", "rate_source": "local"},
    )
    client.post(
        f"/items/{brick_id}/rate-analysis",
        data={"action": "apply_template", "template_key": "brick_masonry_cm16", "rate_source": "local"},
    )

    with app_instance.app_context():
        project = db.session.get(Project, pid)
        agg = aggregate_project_resources(project.items)
        by_key = {r["resource_key"]: r for r in agg["resources"]}

        # Verify Cement bags across 45 m3 RCC (8.07 * 1.02 = 8.2314) + 13.8 m3 Brickwork (1.24 * 1.02 = 1.2648)
        expected_cement = round(45.0 * 8.2314 + 13.8 * 1.2648, 4)
        assert by_key["cement_bags"]["total_quantity"] == expected_cement

        # Verify Steel kg & tonnes: 4500 kg * 1.05 (5% wastage) = 4725.0 kg = 4.7250 tonnes
        assert by_key["steel_kg"]["total_quantity"] == 4725.0
        assert by_key["steel_kg"]["tonnes"] == 4.725

        # Verify Bricks: 13.8 * (500 * 1.05 = 525) = 7245.0 nos.
        assert by_key["bricks_nos"]["total_quantity"] == 7245.0

        # Verify Labour trades present (Mason, Helper, Bar Bender)
        assert by_key["mason_day"]["total_quantity"] == round(45.0 * 0.25 + 13.8 * 0.75, 4)
        assert by_key["bar_bender_day"]["total_quantity"] == round(4500.0 * 0.01, 4)

        # Verify BOQ rates synced automatically
        slab_item = db.session.get(EstimateItem, slab_id)
        assert slab_item.rate == slab_item.rate_analysis.computed_unit_rate
        assert slab_item.rate > 0
        old_slab_rate = slab_item.rate

    # 4. Update Cement local market rate on /projects/<id>/resources (400 -> 450)
    resp_get = client.get(f"/projects/{pid}/resources")
    assert resp_get.status_code == 200
    assert b"Demo Rate" in resp_get.data

    with app_instance.app_context():
        resources = ProjectResourceRate.query.filter_by(project_id=pid).all()
        post_data = {"action": "save_rates"}
        for res in resources:
            post_data[f"local_rate_{res.id}"] = "450" if res.resource_key == "cement_bags" else str(res.local_rate)
            post_data[f"sor_rate_{res.id}"] = str(res.sor_rate)
            post_data[f"sor_ref_{res.id}"] = "Local Market Quote Dec 2026" if res.resource_key == "cement_bags" else res.sor_reference

    resp_save = client.post(f"/projects/{pid}/resources", data=post_data, follow_redirects=True)
    assert resp_save.status_code == 200
    assert b"User Entered" in resp_save.data

    with app_instance.app_context():
        slab_item = db.session.get(EstimateItem, slab_id)
        assert slab_item.rate > old_slab_rate

    # 5. Switch all items to SOR rates and verify BOQ updates
    client.post(f"/projects/{pid}/resources", data={"action": "switch_sor"}, follow_redirects=True)
    with app_instance.app_context():
        slab_item = db.session.get(EstimateItem, slab_id)
        assert slab_item.rate_analysis.rate_source == "sor"
        assert slab_item.rate == slab_item.rate_analysis.computed_unit_rate

    # 6. Add a Measurement Book deduction to RCC Slab (deduct 1.875 m3 stair cutout -> 43.125 m3)
    client.post(
        f"/items/{slab_id}/measurements/add",
        data={
            "sub_description": "Staircase cutout",
            "row_sign": "deduct",
            "nos": "3",
            "length": "2.5",
            "breadth": "2.0",
            "depth": "0.125",
            "multiplier": "1",
        },
    )
    with app_instance.app_context():
        slab_item = db.session.get(EstimateItem, slab_id)
        assert slab_item.quantity == 43.125
        assert slab_item.amount == round(43.125 * slab_item.rate, 2)
        agg2 = aggregate_project_resources(db.session.get(Project, pid).items)
        by_key2 = {r["resource_key"]: r for r in agg2["resources"]}
        assert by_key2["cement_bags"]["total_quantity"] < expected_cement

    # 7. Export Excel (4 sheets) and PDF
    xlsx_resp = client.get(f"/projects/{pid}/export.xlsx")
    assert xlsx_resp.status_code == 200
    wb = load_workbook(BytesIO(xlsx_resp.data))
    assert wb.sheetnames == ["Detailed Estimate", "Measurement Book", "Rate Analysis", "Resource Statement"]
    res_text = " ".join(
        str(v) for row in wb["Resource Statement"].iter_rows(values_only=True) for v in row if v is not None
    )
    assert "4.725" in res_text  # Steel in tonnes
    assert "Cement" in res_text

    pdf_resp = client.get(f"/projects/{pid}/export.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.data.startswith(b"%PDF")


def test_add_and_delete_custom_rate_component(client, app_instance):
    client.post(
        "/projects/new",
        data={
            "name": "Custom RA Project",
            "building_type": "Residential",
            "floors": "1",
            "built_up_area": "100",
            "contingency_pct": "3",
            "overhead_pct": "5",
            "contractor_profit_pct": "10",
            "gst_pct": "18",
        },
    )
    with app_instance.app_context():
        pid = Project.query.first().id

    client.post(
        f"/projects/{pid}/items",
        data={
            "description": "Waterproofed PCC",
            "item_type": "Measured",
            "category": "PCC",
            "unit": "m3",
            "quantity": "10",
            "rate": "0",
        },
    )
    with app_instance.app_context():
        item_id = EstimateItem.query.first().id

    client.post(
        f"/items/{item_id}/rate-analysis",
        data={"action": "apply_template", "template_key": "pcc_m10", "rate_source": "local"},
    )
    with app_instance.app_context():
        base_rate = db.session.get(EstimateItem, item_id).rate

    # Add custom waterproofing admixture: 2 L/m3 @ ₹250/L (+2% tpt & +1.5% other => 500 + 10 + 7.5 = 517.50)
    client.post(
        f"/items/{item_id}/rate-analysis",
        data={
            "action": "add_component",
            "catalog_resource_key": "__custom__",
            "custom_name": "Integral Waterproofing Admixture",
            "custom_type": "Material",
            "custom_unit": "L",
            "base_coefficient": "2.0",
            "wastage_pct": "0",
            "comp_local_rate": "250",
            "comp_sor_rate": "240",
            "formula_note": "2 L/m3 dosage",
        },
    )
    with app_instance.app_context():
        item = db.session.get(EstimateItem, item_id)
        assert item.rate > base_rate
        custom_comp = next(c for c in item.rate_analysis.components if "Waterproofing" in c.resource_name)
        comp_id = custom_comp.id

    client.post(f"/rate-components/{comp_id}/delete")
    with app_instance.app_context():
        assert db.session.get(EstimateItem, item_id).rate == base_rate


def test_step2_to_step3_sqlite_migration(tmp_path):
    step2_db = tmp_path / "step2_db.sqlite"
    conn = sqlite3.connect(step2_db)
    conn.execute(
        """
        CREATE TABLE project (
            id INTEGER PRIMARY KEY,
            name VARCHAR(160) NOT NULL,
            building_type VARCHAR(80),
            floors INTEGER,
            location VARCHAR(160),
            built_up_area FLOAT,
            total_built_up_area FLOAT,
            contingency_pct FLOAT,
            overhead_pct FLOAT,
            contractor_profit_pct FLOAT,
            gst_pct FLOAT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE estimate_item (
            id INTEGER PRIMARY KEY,
            project_id INTEGER NOT NULL,
            description VARCHAR(200) NOT NULL,
            category VARCHAR(80),
            item_type VARCHAR(30),
            unit VARCHAR(30),
            nos FLOAT,
            length FLOAT,
            breadth FLOAT,
            depth FLOAT,
            measurement_notes VARCHAR(250),
            measurement_method VARCHAR(60),
            formula_summary VARCHAR(300),
            quantity FLOAT NOT NULL,
            rate FLOAT NOT NULL,
            amount FLOAT NOT NULL,
            FOREIGN KEY(project_id) REFERENCES project(id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE measurement_row (
            id INTEGER PRIMARY KEY,
            item_id INTEGER NOT NULL,
            sub_description VARCHAR(200) NOT NULL,
            method VARCHAR(60),
            is_deduction BOOLEAN,
            nos FLOAT,
            length FLOAT,
            breadth FLOAT,
            depth FLOAT,
            multiplier FLOAT,
            formula_display VARCHAR(240),
            computed_quantity FLOAT NOT NULL,
            unit VARCHAR(30),
            is_rule VARCHAR(200),
            FOREIGN KEY(item_id) REFERENCES estimate_item(id)
        )
        """
    )
    conn.execute(
        "INSERT INTO project VALUES (1, 'Step 2 Project', 'Residential', 3, 'Guntur', 120.0, 360.0, 3.0, 5.0, 10.0, 18.0)"
    )
    conn.execute(
        "INSERT INTO estimate_item VALUES (1, 1, 'RCC Footings', 'RCC', 'Measured', 'm3', NULL, NULL, NULL, NULL, '', 'Measurement Book', '1 MB row(s) = 4.050 m3', 4.05, 7800.0, 31590.0)"
    )
    conn.execute(
        "INSERT INTO measurement_row VALUES (1, 1, 'Pad footings', 'Standard (L×B×D)', 0, 6, 1.5, 1.5, 0.3, 1.0, '6 × 1.5 × 1.5 × 0.3 = 4.050 m3', 4.05, 'm3', 'IS 1200 Part 2')"
    )
    conn.commit()
    conn.close()

    migrated = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{step2_db}",
            "UPLOAD_DIR": tmp_path / "uploads",
        }
    )
    try:
        with migrated.app_context():
            item = db.session.get(EstimateItem, 1)
            assert item is not None
            assert item.quantity == 4.05
            assert len(item.measurement_rows) == 1
            assert RateAnalysis.query.count() == 0
            assert RateAnalysisComponent.query.count() == 0
            assert ProjectResourceRate.query.count() == 0
    finally:
        with migrated.app_context():
            db.session.remove()
            db.engine.dispose()
