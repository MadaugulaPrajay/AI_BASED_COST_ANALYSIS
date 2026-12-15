from io import BytesIO
from pathlib import Path
import sqlite3
import sys

from openpyxl import load_workbook
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import EstimateItem, MeasurementRow, Project, create_app, db  # noqa: E402
from quantity_engine import (  # noqa: E402
    ACTIVITIES,
    calculate_brick_masonry,
    calculate_doors_windows,
    calculate_earthwork_excavation,
    calculate_flooring,
    calculate_painting,
    calculate_pcc,
    calculate_plastering,
    calculate_rcc_beams,
    calculate_rcc_columns,
    calculate_rcc_footings,
    calculate_rcc_slabs,
    calculate_reinforcement,
    calculate_site_clearance,
)


@pytest.fixture()
def app_instance(tmp_path):
    db_path = tmp_path / "step2_test.db"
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


def test_all_13_activities_registered():
    assert len(ACTIVITIES) == 13


def test_site_clearance_and_earthwork_and_pcc_hand_calculations():
    sc = calculate_site_clearance(1, 12, 10, extra_margin=1.0)
    assert sc["net_quantity"] == 168.0
    assert sc["unit"] == "m2"

    # Standard pit excavation: 6 x 1.5 x 1.5 x 1.5 = 20.25 m3
    ew_std = calculate_earthwork_excavation("standard", nos=6, length=1.5, breadth=1.5, depth=1.5)
    assert ew_std["net_quantity"] == 20.25

    # Long-Wall / Short-Wall vs Centre-Line agreement on closed 12x10 C/C rectangle (width 0.9, depth 1.2)
    ew_lsw = calculate_earthwork_excavation(
        "long_short_wall",
        n_long=2,
        long_cc=12.0,
        n_short=2,
        short_cc=10.0,
        trench_width=0.9,
        depth=1.2,
    )
    ew_cl = calculate_earthwork_excavation(
        "centre_line",
        total_centre_length=44.0,
        t_junctions=0,
        trench_width=0.9,
        depth=1.2,
    )
    assert ew_lsw["net_quantity"] == 47.52
    assert ew_cl["net_quantity"] == 47.52

    # Centre-Line with 2 T-junctions: CL=54.0, net CL = 54.0 - 2*(0.5*0.9) = 53.1 => 53.1 * 0.9 * 1.2 = 57.348 m3
    ew_cl_tj = calculate_earthwork_excavation(
        "centre_line",
        total_centre_length=54.0,
        t_junctions=2,
        trench_width=0.9,
        depth=1.2,
    )
    assert ew_cl_tj["gross_quantity"] == 58.32
    assert ew_cl_tj["deduction_quantity"] == 0.972
    assert ew_cl_tj["net_quantity"] == 57.348

    # PCC bed
    pcc_std = calculate_pcc("standard", nos=6, length=1.7, breadth=1.7, thickness=0.15)
    assert pcc_std["net_quantity"] == 2.601
    pcc_cl = calculate_pcc("centre_line", total_centre_length=44.0, trench_width=0.9, thickness=0.15)
    assert pcc_cl["net_quantity"] == 5.94


def test_rcc_footings_columns_beams_slabs_and_reinforcement():
    # Rectangular footing
    f_rect = calculate_rcc_footings("rectangular", nos=6, length=1.5, breadth=1.5, depth=0.30)
    assert f_rect["net_quantity"] == 4.05

    # Sloped footing: pad 2x2x0.25 = 1.0 + frustum (0.35/3)*(4 + 0.25 + sqrt(1.0)) = 0.6125 => 1.6125 m3
    f_sloped = calculate_rcc_footings(
        "sloped",
        nos=1,
        length=2.0,
        breadth=2.0,
        depth=0.25,
        top_length=0.5,
        top_breadth=0.5,
        slope_depth=0.35,
    )
    assert f_sloped["net_quantity"] == 1.6125

    # Rectangular & circular columns
    c_rect = calculate_rcc_columns("rectangular", nos=12, breadth=0.30, depth=0.45, height=3.0)
    assert c_rect["net_quantity"] == 4.86
    c_circ = calculate_rcc_columns("circular", nos=4, diameter=0.40, height=3.0)
    assert c_circ["net_quantity"] == 1.508

    # Beams
    beams = calculate_rcc_beams(nos=8, clear_span=4.5, breadth=0.23, rib_depth=0.375)
    assert beams["net_quantity"] == 3.105

    # Slabs with cutout > 0.1 m2 deducted and sleeve <= 0.1 m2 ignored
    slabs = calculate_rcc_slabs(
        nos=3,
        length=12.0,
        breadth=10.0,
        thickness=0.125,
        cutouts=[
            {"label": "Staircase well", "nos": 3, "width": 2.5, "height": 2.0},
            {"label": "Plumbing sleeve", "nos": 1, "width": 0.2, "height": 0.2},
        ],
    )
    assert slabs["gross_quantity"] == 45.0
    assert slabs["deduction_quantity"] == 1.875
    assert slabs["net_quantity"] == 43.125

    # Reinforcement: 20 bars x 11.5 m x (12^2 / 162) = 204.4444 kg
    rebar = calculate_reinforcement("bar_length", nos=20, diameter_mm=12, bar_length_m=11.5)
    assert rebar["net_quantity"] == 204.4444
    rebar_ratio = calculate_reinforcement("steel_ratio", rcc_volume_m3=43.125, steel_kg_per_m3=110)
    assert rebar_ratio["net_quantity"] == 4743.75


def test_masonry_plastering_flooring_painting_and_doors_windows():
    # Brick masonry Centre-Line (44 x 0.23 x 3.0 = 30.36) minus D1 (1.0x2.1) & 4xW1 (1.5x1.2); small 0.3x0.3 ignored
    masonry = calculate_brick_masonry(
        "centre_line",
        total_centre_length=44.0,
        wall_thickness=0.23,
        height=3.0,
        openings=[
            {"label": "Door D1", "nos": 1, "width": 1.0, "height": 2.1},
            {"label": "Window W1", "nos": 4, "width": 1.5, "height": 1.2},
            {"label": "Ventilator V1", "nos": 1, "width": 0.3, "height": 0.3},
        ],
    )
    assert masonry["gross_quantity"] == 30.36
    assert masonry["deduction_quantity"] == 2.139  # 0.483 + 1.656
    assert masonry["net_quantity"] == 28.221

    # Half-brick partition wall in m2
    hb = calculate_brick_masonry(
        "half_brick",
        nos=2,
        length=4.0,
        height=3.0,
        openings=[{"label": "Door D2", "nos": 1, "width": 0.9, "height": 2.1}],
    )
    assert hb["unit"] == "m2"
    assert hb["net_quantity"] == 22.11

    # Plastering IS 1200 Part 12 three-tier rule
    plaster = calculate_plastering(
        wall_nos=1,
        wall_length=10.0,
        wall_height=3.0,
        faces=2,
        ceiling_nos=1,
        ceiling_length=5.0,
        ceiling_breadth=4.0,
        deduction_mode="is1200",
        reveal_width=0.23,
        openings=[
            {"label": "Small vent", "nos": 1, "width": 0.4, "height": 0.4},  # 0.16 <= 0.5 -> 0
            {"label": "Window W1", "nos": 1, "width": 1.5, "height": 1.2},   # 1.80 -> 1 face = 1.80
            {"label": "Main Gate", "nos": 1, "width": 2.2, "height": 2.0},   # 4.40 > 3.0 -> 2 faces = 8.80 + reveal 1.426
        ],
    )
    assert plaster["gross_quantity"] == 81.426
    assert plaster["deduction_quantity"] == 10.6
    assert plaster["net_quantity"] == 70.826

    # Flooring & skirting
    fl = calculate_flooring("floor_area", nos=3, length=12.0, breadth=10.0, deduct_area=2.0)
    assert fl["net_quantity"] == 358.0
    sk_m = calculate_flooring("skirting_m", nos=1, length=4.0, breadth=3.0, door_deduction_width=0.9)
    assert sk_m["unit"] == "m"
    assert sk_m["net_quantity"] == 13.1
    sk_m2 = calculate_flooring(
        "skirting_m2", nos=1, length=4.0, breadth=3.0, door_deduction_width=0.9, skirting_height=0.15
    )
    assert sk_m2["unit"] == "m2"
    assert sk_m2["net_quantity"] == 1.965

    # Painting joinery factor & wall surface
    paint_join = calculate_painting("joinery_factor", nos=4, length=1.0, height=2.1, factor=2.25)
    assert paint_join["net_quantity"] == 18.9
    paint_wall = calculate_painting(
        "wall_ceiling",
        nos=1,
        length=10.0,
        height=3.0,
        faces=1,
        deduction_mode="full_net",
        openings=[{"label": "D1", "nos": 1, "width": 1.0, "height": 2.1}],
    )
    assert paint_wall["net_quantity"] == 27.9

    # Doors & Windows: shutter area, count, timber frame
    dw_area = calculate_doors_windows("shutter_area", nos=4, width=1.0, height=2.1)
    assert dw_area["net_quantity"] == 8.4
    dw_cnt = calculate_doors_windows("count", nos=4)
    assert dw_cnt["unit"] == "no."
    assert dw_cnt["net_quantity"] == 4.0
    dw_frame = calculate_doors_windows(
        "timber_frame",
        nos=1,
        width=1.0,
        height=2.1,
        frame_width=0.10,
        frame_thickness=0.075,
        horn_allowance=0.15,
        include_sill=False,
    )
    assert dw_frame["unit"] == "m3"
    assert dw_frame["net_quantity"] == 0.0413


def test_never_invents_missing_dimensions():
    with pytest.raises(ValueError, match="Plot / clearance length is required"):
        calculate_site_clearance(1, "", 10)
    with pytest.raises(ValueError, match="Excavation depth is required"):
        calculate_earthwork_excavation("standard", nos=1, length=5, breadth=1, depth="")
    with pytest.raises(ValueError, match="exceed wall/trench width"):
        calculate_brick_masonry(
            "long_short_wall",
            n_long=2,
            long_cc=12.0,
            n_short=2,
            short_cc=0.20,
            wall_thickness=0.23,
            height=3.0,
        )
    with pytest.raises(ValueError, match="exceed gross quantity"):
        calculate_flooring("floor_area", nos=1, length=2.0, breadth=2.0, deduct_area=10.0)


def test_quantity_engine_and_measurement_book_routes_and_exports(client, app_instance):
    # Create G+2 project
    client.post(
        "/projects/new",
        data={
            "name": "G+2 MB Verification",
            "building_type": "Residential",
            "floors": "3",
            "location": "Vijayawada",
            "built_up_area": "120",
            "contingency_pct": "3",
            "overhead_pct": "5",
            "contractor_profit_pct": "10",
            "gst_pct": "18",
        },
    )
    with app_instance.app_context():
        pid = Project.query.first().id

    # Preview Brick Masonry via Estimator
    preview_resp = client.post(
        f"/projects/{pid}/estimator",
        data={
            "activity": "brick_masonry",
            "action": "preview",
            "method": "centre_line",
            "total_centre_length": "44",
            "t_junctions": "0",
            "cross_junctions": "0",
            "wall_thickness": "0.23",
            "height": "3.0",
            "opening_label[]": ["Door D1", "Window W1"],
            "opening_nos[]": ["1", "4"],
            "opening_width[]": ["1.0", "1.5"],
            "opening_height[]": ["2.1", "1.2"],
            "rate": "6200",
        },
    )
    assert preview_resp.status_code == 200
    assert b"28.221 m3" in preview_resp.data
    assert b'value="Door D1"' in preview_resp.data
    assert b'value="Window W1"' in preview_resp.data

    # Save to Measurement Book + BOQ
    save_resp = client.post(
        f"/projects/{pid}/estimator",
        data={
            "activity": "brick_masonry",
            "action": "save",
            "boq_description": "Brickwork Ground Floor",
            "method": "centre_line",
            "total_centre_length": "44",
            "t_junctions": "0",
            "cross_junctions": "0",
            "wall_thickness": "0.23",
            "height": "3.0",
            "opening_label[]": ["Door D1", "Window W1"],
            "opening_nos[]": ["1", "4"],
            "opening_width[]": ["1.0", "1.5"],
            "opening_height[]": ["2.1", "1.2"],
            "rate": "6200",
        },
        follow_redirects=True,
    )
    assert save_resp.status_code == 200
    assert b"28.221 m3" in save_resp.data

    with app_instance.app_context():
        item = EstimateItem.query.filter_by(project_id=pid).first()
        assert item is not None
        assert item.quantity == 28.221
        assert item.amount == round(28.221 * 6200, 2)
        assert item.measurement_method == "Measurement Book"
        assert len(item.measurement_rows) == 3
        item_id = item.id

    # Add a manual Measurement Book deduction row (lintel deduction: 1 x 1.2 x 0.23 x 0.15 = 0.0414 m3)
    add_mb = client.post(
        f"/items/{item_id}/measurements/add",
        data={
            "sub_description": "Deduct lintel over D1",
            "row_sign": "deduct",
            "nos": "1",
            "length": "1.2",
            "breadth": "0.23",
            "depth": "0.15",
            "multiplier": "1",
            "method": "Deduction",
            "is_rule": "IS 1200 (Part 3): RCC lintels deducted from brickwork",
        },
        follow_redirects=True,
    )
    assert add_mb.status_code == 200
    with app_instance.app_context():
        item = db.session.get(EstimateItem, item_id)
        assert item.quantity == round(28.221 - 0.0414, 4)
        assert len(item.measurement_rows) == 4
        lintel_row_id = item.measurement_rows[-1].id

    # Delete lintel deduction row and verify BOQ reverts to 28.221
    del_mb = client.post(f"/measurements/{lintel_row_id}/delete", follow_redirects=True)
    assert del_mb.status_code == 200
    with app_instance.app_context():
        item = db.session.get(EstimateItem, item_id)
        assert item.quantity == 28.221
        assert len(item.measurement_rows) == 3

    # Export Excel and verify Sheet 2 ('Measurement Book') contains rows & IS rules
    xlsx_resp = client.get(f"/projects/{pid}/export.xlsx")
    assert xlsx_resp.status_code == 200
    wb = load_workbook(BytesIO(xlsx_resp.data))
    assert "Measurement Book" in wb.sheetnames
    mb_ws = wb["Measurement Book"]
    mb_text = " ".join(str(v) for row in mb_ws.iter_rows(values_only=True) for v in row if v is not None)
    assert "Brickwork Ground Floor" in mb_text
    assert "Deduct opening: Door D1" in mb_text

    # Export PDF and verify MB breakdown included cleanly
    pdf_resp = client.get(f"/projects/{pid}/export.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.data.startswith(b"%PDF")


def test_step1_to_step2_sqlite_migration(tmp_path):
    legacy_db = tmp_path / "step1_db.sqlite"
    conn = sqlite3.connect(legacy_db)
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
            quantity FLOAT NOT NULL,
            rate FLOAT NOT NULL,
            amount FLOAT NOT NULL,
            FOREIGN KEY(project_id) REFERENCES project(id)
        )
        """
    )
    conn.execute(
        "INSERT INTO project VALUES (1, 'Step 1 Project', 'Residential', 3, 'Hyd', 120.0, 360.0, 3.0, 5.0, 10.0, 18.0)"
    )
    conn.execute(
        "INSERT INTO estimate_item VALUES (1, 1, 'Existing PCC', 'PCC', 'Measured', 'm3', 1, 10, 1, 0.15, '', 1.5, 6500, 9750)"
    )
    conn.commit()
    conn.close()

    migrated = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{legacy_db}",
            "UPLOAD_DIR": tmp_path / "uploads",
        }
    )
    try:
        with migrated.app_context():
            item = db.session.get(EstimateItem, 1)
            assert item is not None
            assert item.measurement_method == "Direct / Single"
            assert item.quantity == 1.5
            assert MeasurementRow.query.count() == 0
    finally:
        with migrated.app_context():
            db.session.remove()
            db.engine.dispose()
