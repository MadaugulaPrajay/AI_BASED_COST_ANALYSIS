from io import BytesIO
from pathlib import Path
import sqlite3
import sys

from openpyxl import Workbook, load_workbook
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import EstimateItem, Project, create_app, db  # noqa: E402
from calculations import (  # noqa: E402
    calculate_project_totals,
    calculate_total_built_up_area,
    compute_item_quantity,
    format_measurement_breakdown,
    safe_float,
    safe_int,
    safe_percentage,
)


@pytest.fixture()
def app_instance(tmp_path):
    db_path = tmp_path / "test_construction.db"
    upload_dir = tmp_path / "uploads"
    application = create_app(
        {
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_DIR": upload_dir,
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


def test_built_up_area_and_cost_per_sqm_calculation(app_instance):
    assert calculate_total_built_up_area(120.0, 3) == 360.0

    with app_instance.app_context():
        project = Project(
            name="G+2 Demo Building",
            building_type="Residential",
            floors=3,
            location="Visakhapatnam",
            built_up_area=120.0,
            total_built_up_area=360.0,
            contingency_pct=3.0,
            overhead_pct=5.0,
            contractor_profit_pct=10.0,
            gst_pct=18.0,
        )
        db.session.add(project)
        db.session.flush()

        # Measured: 1,000,000 | Provisional: 150,000 | Lump-Sum: 50,000 => Subtotal = 1,200,000
        db.session.add(
            EstimateItem(
                project_id=project.id,
                description="RCC Superstructure",
                category="RCC",
                item_type="Measured",
                unit="m3",
                quantity=100.0,
                rate=10000.0,
                amount=1_000_000.0,
            )
        )
        db.session.add(
            EstimateItem(
                project_id=project.id,
                description="Electrical provisional allowance",
                category="MEP Allowance",
                item_type="Provisional",
                unit="LS",
                quantity=1.0,
                rate=150_000.0,
                amount=150_000.0,
            )
        )
        db.session.add(
            EstimateItem(
                project_id=project.id,
                description="Temporary site water & power",
                category="General",
                item_type="Lump-Sum",
                unit="LS",
                quantity=1.0,
                rate=50_000.0,
                amount=50_000.0,
            )
        )
        db.session.commit()

        totals = calculate_project_totals(project)
        assert totals["area_per_floor"] == 120.0
        assert totals["total_built_up_area"] == 360.0
        assert totals["measured_total"] == 1_000_000.0
        assert totals["provisional_total"] == 150_000.0
        assert totals["lump_sum_total"] == 50_000.0
        assert totals["subtotal"] == 1_200_000.0
        assert totals["contingency"] == 36_000.0
        assert totals["overheads"] == 60_000.0
        assert totals["contractor_profit"] == 120_000.0
        assert totals["pre_tax_total"] == 1_416_000.0
        assert totals["gst_amount"] == 254_880.0
        assert totals["grand_total"] == 1_670_880.0
        # 1,670,880 / 360 m2 = 4,641.33 INR/m2 (NOT 1,670,880 / 120)
        assert totals["cost_per_sqm"] == round(1_670_880.0 / 360.0, 2)


def test_zero_built_up_area_cost_per_sqm_safe(app_instance):
    with app_instance.app_context():
        project = Project(name="Plot Boundary Wall", floors=1, built_up_area=0.0, total_built_up_area=0.0)
        db.session.add(project)
        db.session.flush()
        db.session.add(
            EstimateItem(
                project_id=project.id,
                description="Boundary masonry",
                category="Masonry",
                item_type="Measured",
                unit="m3",
                quantity=10.0,
                rate=5000.0,
                amount=50_000.0,
            )
        )
        db.session.commit()
        totals = calculate_project_totals(project)
        assert totals["total_built_up_area"] == 0.0
        assert totals["cost_per_sqm"] == 0.0


def test_measurement_breakdown_computation():
    # 3D wall masonry: 2 walls x 12 m x 0.23 m x 3.0 m = 16.56 m3
    qty, nos, length, breadth, depth = compute_item_quantity(
        "Measured", direct_quantity="", nos="2", length="12", breadth="0.23", depth="3"
    )
    assert qty == 16.56
    assert (nos, length, breadth, depth) == (2.0, 12.0, 0.23, 3.0)

    # 2D flooring area: 12 m x 10 m = 120 m2
    qty_2d, nos_2d, l_2d, b_2d, d_2d = compute_item_quantity(
        "Measured", direct_quantity="", nos="", length="12", breadth="10", depth=""
    )
    assert qty_2d == 120.0
    assert (nos_2d, l_2d, b_2d, d_2d) == (None, 12.0, 10.0, None)

    # Lump-Sum clears dimensions and defaults blank quantity to 1
    qty_ls, n_ls, l_ls, b_ls, d_ls = compute_item_quantity(
        "Lump-Sum", direct_quantity="", nos="5", length="2", breadth="", depth=""
    )
    assert qty_ls == 1.0
    assert (n_ls, l_ls, b_ls, d_ls) == (None, None, None, None)

    # Millimeter-level dimensions (125 mm slab, 12 mm plaster) retain exact precision
    assert format_measurement_breakdown(3, 12, 10, 0.125) == "3 × 12 × 10 × 0.125"
    assert format_measurement_breakdown(1, 10, 3, 0.012) == "1 × 10 × 3 × 0.012"


def test_input_validation_helpers():
    with pytest.raises(ValueError, match="non-negative"):
        safe_float("-5", "Quantity")
    with pytest.raises(ValueError, match="finite"):
        safe_float("nan", "Rate")
    with pytest.raises(ValueError, match="finite"):
        safe_float("inf", "Rate")
    with pytest.raises(ValueError, match="whole number"):
        safe_int("2.5", "Number of floors")
    with pytest.raises(ValueError, match="at least 1"):
        safe_int("0", "Number of floors", min_value=1)
    with pytest.raises(ValueError, match="not exceed 100"):
        safe_percentage("120", "GST (%)")


def test_project_and_item_crud_and_settings_routes(client, app_instance):
    # Create project
    resp = client.post(
        "/projects/new",
        data={
            "name": "G+2 Residential Test",
            "building_type": "Residential",
            "floors": "3",
            "location": "Hyderabad",
            "built_up_area": "120",
            "contingency_pct": "3",
            "overhead_pct": "5",
            "contractor_profit_pct": "10",
            "gst_pct": "18",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"360.00 m" in resp.data

    with app_instance.app_context():
        project = Project.query.first()
        assert project is not None
        assert project.total_built_up_area == 360.0
        pid = project.id

    # Add Measured item using No x L x B x D breakdown
    resp = client.post(
        f"/projects/{pid}/items",
        data={
            "description": "Long walls brickwork",
            "item_type": "Measured",
            "category": "Masonry",
            "unit": "m3",
            "nos": "2",
            "length": "12",
            "breadth": "0.23",
            "depth": "3",
            "quantity": "999",  # server must recompute from dimensions
            "rate": "6000",
            "measurement_notes": "Ground floor",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"16.560" in resp.data

    # Add Provisional item
    resp = client.post(
        f"/projects/{pid}/items",
        data={
            "description": "Plumbing allowance",
            "item_type": "Provisional",
            "category": "MEP Allowance",
            "unit": "LS",
            "quantity": "1",
            "rate": "50000",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200

    # Update project settings (GST to 12%, profit to 8%)
    resp = client.post(
        f"/projects/{pid}/settings",
        data={
            "contingency_pct": "3",
            "overhead_pct": "5",
            "contractor_profit_pct": "8",
            "gst_pct": "12",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    with app_instance.app_context():
        project = db.session.get(Project, pid)
        assert project.contractor_profit_pct == 8.0
        assert project.gst_pct == 12.0
        item_id = project.items[0].id

    # Edit item to Lump-Sum
    resp = client.post(
        f"/items/{item_id}/edit",
        data={
            "description": "Long walls brickwork revised",
            "item_type": "Measured",
            "category": "Masonry",
            "unit": "m3",
            "nos": "2",
            "length": "12",
            "breadth": "0.23",
            "depth": "3.2",
            "quantity": "",
            "rate": "6200",
            "measurement_notes": "Updated height",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Long walls brickwork revised" in resp.data

    # Edit project floors -> 4 floors => 480 m2 total
    resp = client.post(
        f"/projects/{pid}/edit",
        data={
            "name": "G+3 Residential Revised",
            "building_type": "Residential",
            "floors": "4",
            "location": "Hyderabad",
            "built_up_area": "120",
            "contingency_pct": "3",
            "overhead_pct": "5",
            "contractor_profit_pct": "8",
            "gst_pct": "12",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"480.00 m" in resp.data

    # Delete project and verify cascade delete of items
    resp = client.post(f"/projects/{pid}/delete", follow_redirects=True)
    assert resp.status_code == 200
    with app_instance.app_context():
        assert Project.query.count() == 0
        assert EstimateItem.query.count() == 0


def test_invalid_inputs_preserve_existing_data_and_show_errors(client, app_instance):
    # Invalid floors (decimal) on create
    resp = client.post(
        "/projects/new",
        data={
            "name": "Bad Floors",
            "building_type": "Residential",
            "floors": "2.5",
            "built_up_area": "100",
            "contingency_pct": "3",
            "overhead_pct": "5",
            "contractor_profit_pct": "10",
            "gst_pct": "18",
        },
    )
    assert resp.status_code == 200
    assert b"Number of floors must be a whole number." in resp.data
    with app_instance.app_context():
        assert Project.query.count() == 0

    # Create valid project, then test invalid settings update
    client.post(
        "/projects/new",
        data={
            "name": "Valid Project",
            "building_type": "Residential",
            "floors": "3",
            "built_up_area": "120",
            "contingency_pct": "3",
            "overhead_pct": "5",
            "contractor_profit_pct": "10",
            "gst_pct": "18",
        },
    )
    with app_instance.app_context():
        pid = Project.query.first().id

    resp = client.post(
        f"/projects/{pid}/settings",
        data={
            "contingency_pct": "-1",
            "overhead_pct": "5",
            "contractor_profit_pct": "10",
            "gst_pct": "18",
        },
        follow_redirects=True,
    )
    assert b"Contingency (%) must be a non-negative number." in resp.data
    with app_instance.app_context():
        assert db.session.get(Project, pid).contingency_pct == 3.0


def test_excel_import_sample_template_extended_columns_and_validation(client, app_instance):
    client.post(
        "/projects/new",
        data={
            "name": "Excel Import Project",
            "building_type": "Residential",
            "floors": "3",
            "built_up_area": "120",
            "contingency_pct": "3",
            "overhead_pct": "5",
            "contractor_profit_pct": "10",
            "gst_pct": "18",
        },
    )
    with app_instance.app_context():
        pid = Project.query.first().id

    # 1. Import supplied 5-column sample_measurements.xlsx
    sample_xlsx = PROJECT_ROOT / "static" / "sample_measurements.xlsx"
    with sample_xlsx.open("rb") as f:
        resp = client.post(
            f"/projects/{pid}/import",
            data={"measurement_file": (f, "sample_measurements.xlsx")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
    assert resp.status_code == 200
    assert b"Imported 5 estimate item(s)." in resp.data

    # 2. Import extended sheet with Item Type and breakdown dimensions
    wb = Workbook()
    ws = wb.active
    ws.append(["Description", "Item Type", "Category", "Unit", "Nos", "Length", "Breadth", "Depth", "Quantity", "Rate"])
    ws.append(["PCC Footings", "Measured", "PCC", "m3", 6, 1.5, 1.5, 0.15, None, 6500])
    ws.append(["Electrical provisional", "Provisional", "MEP Allowance", "LS", None, None, None, None, 1, 75000])
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    resp = client.post(
        f"/projects/{pid}/import",
        data={"measurement_file": (buf, "extended.xlsx")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Imported 2 estimate item(s)." in resp.data

    with app_instance.app_context():
        items = EstimateItem.query.filter_by(project_id=pid).all()
        assert len(items) == 7
        pcc = next(i for i in items if i.description == "PCC Footings")
        assert pcc.quantity == round(6 * 1.5 * 1.5 * 0.15, 4)
        assert pcc.amount == round(pcc.quantity * 6500, 2)

    # 3. Reject workbook with bad row 3 and ensure atomic rollback (count stays 7)
    bad_wb = Workbook()
    bad_ws = bad_wb.active
    bad_ws.append(["Description", "Category", "Unit", "Quantity", "Rate"])
    bad_ws.append(["Good item", "General", "m3", 2, 1000])
    bad_ws.append(["Bad negative rate", "General", "m3", 2, -500])
    bad_buf = BytesIO()
    bad_wb.save(bad_buf)
    bad_buf.seek(0)
    resp = client.post(
        f"/projects/{pid}/import",
        data={"measurement_file": (bad_buf, "bad.xlsx")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Row 3: Rate must be a non-negative number." in resp.data
    with app_instance.app_context():
        assert EstimateItem.query.filter_by(project_id=pid).count() == 7


def test_legacy_sqlite_migration_preserves_existing_data(tmp_path):
    legacy_db = tmp_path / "legacy_construction.db"
    conn = sqlite3.connect(legacy_db)
    conn.execute(
        """
        CREATE TABLE project (
            id INTEGER PRIMARY KEY,
            name VARCHAR(160) NOT NULL,
            building_type VARCHAR(80),
            floors INTEGER,
            location VARCHAR(160),
            built_up_area FLOAT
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
            unit VARCHAR(30),
            quantity FLOAT NOT NULL,
            rate FLOAT NOT NULL,
            amount FLOAT NOT NULL,
            FOREIGN KEY(project_id) REFERENCES project(id)
        )
        """
    )
    conn.execute(
        "INSERT INTO project (id, name, building_type, floors, location, built_up_area) "
        "VALUES (1, 'Legacy G+2 House', 'Residential', 3, 'Vijayawada', 120.0)"
    )
    conn.execute(
        "INSERT INTO estimate_item (id, project_id, description, category, unit, quantity, rate, amount) "
        "VALUES (1, 1, 'Earthwork excavation', 'Earthwork', 'm3', 18.5, 350.0, 6475.0)"
    )
    conn.commit()
    conn.close()

    migrated_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{legacy_db}",
            "UPLOAD_DIR": tmp_path / "uploads",
        }
    )
    try:
        with migrated_app.app_context():
            project = db.session.get(Project, 1)
            assert project is not None
            assert project.name == "Legacy G+2 House"
            assert project.total_built_up_area == 360.0
            assert len(project.items) == 1
            assert project.items[0].item_type == "Measured"
            assert project.items[0].amount == 6475.0

            totals = calculate_project_totals(project)
            # Legacy 3% contingency + 5% overheads, 0% profit, 0% GST => 6475 * 1.08 = 6993.0
            assert totals["grand_total"] == 6993.0
            assert totals["cost_per_sqm"] == round(6993.0 / 360.0, 2)
    finally:
        with migrated_app.app_context():
            db.session.remove()
            db.engine.dispose()


def test_exports_and_forecast_routes(client, app_instance):
    client.post(
        "/projects/new",
        data={
            "name": "Export Check Building",
            "building_type": "Residential",
            "floors": "3",
            "location": "Guntur",
            "built_up_area": "120",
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
            "description": "RCC Slab",
            "item_type": "Measured",
            "category": "RCC",
            "unit": "m3",
            "nos": "3",
            "length": "12",
            "breadth": "10",
            "depth": "0.125",
            "quantity": "",
            "rate": "8000",
        },
    )

    # Excel export
    xlsx_resp = client.get(f"/projects/{pid}/export.xlsx")
    assert xlsx_resp.status_code == 200
    wb = load_workbook(BytesIO(xlsx_resp.data))
    ws = wb.active
    assert ws["A6"].value == "Total built-up area (m2)"
    assert float(ws["B6"].value) == 360.0
    sheet_values = [row for row in ws.iter_rows(values_only=True)]
    flat_text = " ".join(str(v) for row in sheet_values for v in row if v is not None)
    assert "RCC Slab" in flat_text
    assert "3 × 12 × 10 × 0.125" in flat_text
    assert "GST (18.00%)" in flat_text

    # PDF export
    pdf_resp = client.get(f"/projects/{pid}/export.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.data.startswith(b"%PDF")

    # Forecast scenario view
    forecast_resp = client.get(f"/projects/{pid}/forecast")
    assert forecast_resp.status_code == 200
    assert b"360.00 m" in forecast_resp.data
    assert b"Rates increase by 10%" in forecast_resp.data
