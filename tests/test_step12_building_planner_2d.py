"""Verification tests for AI BIM VISION Phase 3:
- Floor-wise Plinth vs. Carpet vs. Built-Up vs. FAR/Coverage separation (with unsorted floor list guard)
- Vastu-informed multi-floor room generator (Residential & Mixed-Use) & wall/column/stair/MEP synthesis
- Room editing geometry rebuild & revision history (save, reopen, edit without data loss)
- 2D CAD SVG (floor plan, front elevation, section A-A) & multi-layer AutoCAD DXF compatible with dxf_parser
- Flask /projects/<id>/floor-planner, /plan.svg & /export.dxf RBAC, CSRF, and relational DB persistence
"""

import io
from pathlib import Path
import re
import sys

import ezdxf
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import (  # noqa: E402
    BuildingElement,
    BuildingFloor,
    BuildingModelVersion,
    BuildingRoom,
    DesignFile,
    create_app,
    db,
)
from dxf_parser import parse_dxf_file  # noqa: E402
from design_studio.building_design import (  # noqa: E402
    apply_edited_rooms_to_model,
    calculate_building_area,
    compute_model_area_breakdown,
    generate_preliminary_design,
)
from design_studio.building_model import SetbackSpec, SiteSpec, create_empty_building_model  # noqa: E402
from design_studio.floor_plan import DXF_LAYERS, SUPPORTED_2D_VIEWS, export_2d_dxf, render_2d_svg  # noqa: E402
from design_studio.units import FT_TO_M  # noqa: E402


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
            "name": f"{username} G+2 Villa",
            "building_type": btype,
            "floors": "3",
            "location": "Guntur, AP",
            "built_up_area": "111.48",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    m = re.search(r"/projects/(\d+)", str(res.request.url))
    assert m
    return c, int(m.group(1))


def test_plinth_carpet_builtup_far_breakdown_unsorted_floors():
    # Intentionally place Ground Floor second in list to verify level/name ground resolution
    area_res = calculate_building_area(
        floors=[
            {"name": "First Floor", "level_index": 1, "plinth_area": 1100.0},
            {"name": "Ground Floor", "level_index": 0, "plinth_area": 1200.0},
            {"name": "Second Floor", "level_index": 2, "plinth_area": 1100.0},
        ],
        plot_area=2400.0,
        unit="sqft",
        max_far=2.0,
        max_coverage_pct=60.0,
    )
    assert area_res["ground_floor_footprint"] == 1200.0
    assert area_res["total_plinth_area"] == 3400.0
    assert area_res["total_built_up_area"] == 3400.0
    assert area_res["open_space"] == 1200.0
    assert area_res["ground_coverage_percent"] == 50.0
    assert area_res["achieved_far"] == round(3400.0 / 2400.0, 3)
    assert area_res["far_compliant"] is True
    assert area_res["coverage_compliant"] is True


def test_preliminary_layout_room_edits_svg_and_autocad_dxf_roundtrip(tmp_path):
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

    bm = generate_preliminary_design(
        base,
        program={
            "bedrooms_per_floor": 3,
            "bathrooms_per_floor": 2,
            "kitchen_per_floor": 1,
            "pooja_room": 1,
            "parking_spaces": 2,
            "balcony": 1,
            "lift_required": "1",
        },
        floor_height_m=3.0,
        slab_thickness_m=0.15,
    )
    assert len(bm.floors) == 3
    assert len(bm.rooms) >= 18
    assert len(bm.walls) >= 12
    assert len(bm.columns) >= 9
    assert len(bm.slabs) == 3
    assert len(bm.doors) >= 6
    assert len(bm.windows) >= 6
    assert len(bm.stairs) == 3
    assert any(sp.discipline == "electrical" for sp in bm.service_points)
    assert any(sp.discipline == "plumbing" for sp in bm.service_points)

    breakdown = compute_model_area_breakdown(bm, max_far=2.0, max_coverage_pct=60.0)
    assert breakdown["total_carpet_area"] < breakdown["total_plinth_area"]
    assert breakdown["total_built_up_area"] >= breakdown["total_plinth_area"]

    # Render all 3 2D CAD SVG views cleanly
    for v in SUPPORTED_2D_VIEWS:
        svg_out = render_2d_svg(bm, floor_level=0, view=v, show_services=True, unit="ft")
        assert "<svg" in svg_out and "</svg>" in svg_out
    plan_svg = render_2d_svg(bm, floor_level=0, view="floor_plan", show_services=True, unit="ft")
    assert "NORTH ORIENTATION" in plan_svg
    assert "Master Bedroom" in plan_svg
    assert "DB" in plan_svg and "RWP" in plan_svg

    # Edit room width & rebuild geometry deterministically
    f0_rooms = [r.model_dump() for r in bm.rooms if r.floor_level == 0]
    old_master_w = f0_rooms[0]["width_m"]
    f0_rooms[0]["width_m"] = round(old_master_w + 0.5, 3)
    bm_edited = apply_edited_rooms_to_model(bm, 0, f0_rooms)
    assert next(r for r in bm_edited.rooms if r.room_id == f0_rooms[0]["room_id"]).width_m == round(old_master_w + 0.5, 3)

    # Export multi-layer AutoCAD DXF and verify both ezdxf readability and BuildCost DXF parser compatibility
    dxf_bytes = export_2d_dxf(bm_edited, floor_level=0, unit="m")
    dxf_path = tmp_path / "phase3_plan.dxf"
    dxf_path.write_bytes(dxf_bytes)

    doc = ezdxf.read(io.StringIO(dxf_bytes.decode("utf-8")))
    layer_names = {layer.dxf.name for layer in doc.layers}
    assert set(DXF_LAYERS.keys()).issubset(layer_names)

    parsed = parse_dxf_file(dxf_path)
    roles_extracted = {item["role"] for item in parsed["extracted_items"]}
    assert {"WALL_EXT", "WALL_INT", "COLUMN", "DOOR", "WINDOW", "SLAB"}.issubset(roles_extracted)


def test_floor_planner_routes_revisions_and_rbac(tmp_path):
    db_path = tmp_path / "phase3_routes.db"
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )

    client_a, proj_a = _create_user_and_project(app, "archuser", "arch@test.local", btype="Mixed-Use")
    client_b, _proj_b = _create_user_and_project(app, "othereng", "other@test.local", btype="Residential")

    r_get = client_a.get(f"/projects/{proj_a}/floor-planner")
    assert r_get.status_code == 200
    tok = _csrf_token(r_get.get_data(as_text=True))

    # Generate Revision v1
    r_gen = client_a.post(
        f"/projects/{proj_a}/floor-planner",
        data={
            "csrf_token": tok,
            "action": "generate_layout",
            "unit": "ft",
            "floor_height_m": "3.0",
            "slab_thickness_m": "0.15",
            "ext_wall_m": "0.23",
            "int_wall_m": "0.115",
            "target_ground_footprint": "1200",
            "bedrooms_per_floor": "3",
            "bathrooms_per_floor": "2",
            "kitchen_per_floor": "1",
        },
        follow_redirects=True,
    )
    assert r_gen.status_code == 200
    html_v1 = r_gen.get_data(as_text=True)
    assert "v1 (PRELIMINARY)" in html_v1
    assert "Ground Plinth" in html_v1
    assert "Net Usable Carpet Area" in html_v1

    with app.app_context():
        v1 = BuildingModelVersion.query.filter_by(project_id=proj_a, version_num=1).one()
        v1_id = v1.id
        assert BuildingFloor.query.filter_by(model_version_id=v1_id).count() == 3
        assert BuildingRoom.query.filter_by(model_version_id=v1_id).count() > 0
        assert BuildingElement.query.filter_by(model_version_id=v1_id, element_type="wall").count() > 0
        rooms_f0 = BuildingRoom.query.filter_by(model_version_id=v1_id).all()
        assert len(rooms_f0) > 0

    # Edit a room dimension on Floor 0 -> saves non-destructive Revision v2!
    r_v1_page = client_a.get(f"/projects/{proj_a}/floor-planner?version_id={v1_id}&unit=m&floor=0")
    html_f = r_v1_page.get_data(as_text=True)
    tok = _csrf_token(html_f)
    r_ids = re.findall(r'name="room_id\[\]" value="([^"]+)"', html_f)
    r_names = re.findall(r'name="room_name\[\]" value="([^"]+)"', html_f)
    r_usages = re.findall(r'name="room_usage\[\]" value="([^"]+)"', html_f)
    r_zones = re.findall(r'name="room_zone\[\]" value="([^"]*)"', html_f)
    r_xs = re.findall(r'name="room_x\[\]" value="([^"]+)"', html_f)
    r_ys = re.findall(r'name="room_y\[\]" value="([^"]+)"', html_f)
    r_ws = re.findall(r'name="room_width\[\]" value="([^"]+)"', html_f)
    r_ls = re.findall(r'name="room_length\[\]" value="([^"]+)"', html_f)
    assert len(r_ids) >= 3

    r_names[0] = "Edited Flagship Space"
    r_ws[0] = f"{float(r_ws[0]) + 0.60:.2f}"
    r_edit = client_a.post(
        f"/projects/{proj_a}/floor-planner",
        data={
            "csrf_token": tok,
            "action": "save_edited_rooms",
            "active_floor_level": "0",
            "edit_unit": "m",
            "unit": "m",
            "room_id[]": r_ids,
            "room_name[]": r_names,
            "room_usage[]": r_usages,
            "room_zone[]": r_zones,
            "room_x[]": r_xs,
            "room_y[]": r_ys,
            "room_width[]": r_ws,
            "room_length[]": r_ls,
            "room_enclosed[]": ["1"] * len(r_ids),
        },
        follow_redirects=True,
    )
    assert r_edit.status_code == 200
    assert "v2 (REVIEWED)" in r_edit.get_data(as_text=True)
    assert "Edited Flagship Space" in r_edit.get_data(as_text=True)

    # Reopen Revision v1 cleanly (verify v1 untouched)
    r_reopen = client_a.get(f"/projects/{proj_a}/floor-planner?version_id={v1_id}")
    assert "v1 (PRELIMINARY)" in r_reopen.get_data(as_text=True)
    assert "Edited Flagship Space" not in r_reopen.get_data(as_text=True)

    # SVG + AutoCAD DXF endpoint downloads
    svg_resp = client_a.get(f"/projects/{proj_a}/floor-planner/plan.svg?floor=0&view=floor_plan&unit=ft&services=1")
    assert svg_resp.status_code == 200
    assert "image/svg+xml" in svg_resp.content_type
    assert "<svg" in svg_resp.get_data(as_text=True)

    dxf_resp = client_a.get(f"/projects/{proj_a}/floor-planner/export.dxf?floor=0&unit=m")
    assert dxf_resp.status_code == 200
    doc = ezdxf.read(io.StringIO(dxf_resp.get_data(as_text=True)))
    assert "WALL_EXT" in {l.dxf.name for l in doc.layers}

    with app.app_context():
        assert BuildingModelVersion.query.filter_by(project_id=proj_a).count() == 2
        assert DesignFile.query.filter_by(project_id=proj_a, file_kind="dxf").count() == 1

    # RBAC isolation check
    assert client_b.get(f"/projects/{proj_a}/floor-planner").status_code == 403
    assert client_b.get(f"/projects/{proj_a}/floor-planner/plan.svg").status_code == 403
    assert client_b.get(f"/projects/{proj_a}/floor-planner/export.dxf").status_code == 403

    with app.app_context():
        db.session.remove()
        db.engine.dispose()
