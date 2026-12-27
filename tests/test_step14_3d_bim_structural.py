"""Verification tests for AI BIM VISION Phase 5:
- 3D Building geometry manifest (floors, walls, columns, slabs, doors, windows, stepped stairs, OHT, themes)
- Binary glTF 2.0 (.glb) container header, JSON chunk schema & BIN chunk byte alignment
- ISO-10303-21 IFC4 STEP file export & BIM-vs-BOQ element quantity extraction
- Preliminary IS 456 / IS 875 / IS 1893 structural gravity, column, footing & seismic checks
- Flask /projects/<id>/studio-3d, /scene.json, /model.glb, /model.ifc routes & RBAC isolation
"""

import json
from pathlib import Path
import re
import struct
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import DesignFile, create_app, db  # noqa: E402
from design_studio.bim_engine import compare_bim_with_boq, export_ifc4_text, extract_bim_quantities  # noqa: E402
from design_studio.building_3d import (  # noqa: E402
    ARCHITECTURAL_COLOR_THEMES,
    build_threejs_scene_manifest,
    export_glb_bytes,
)
from design_studio.building_design import generate_preliminary_design  # noqa: E402
from design_studio.building_model import SetbackSpec, SiteSpec, create_empty_building_model  # noqa: E402
from design_studio.structural_analysis import run_preliminary_checks  # noqa: E402
from design_studio.units import FT_TO_M  # noqa: E402


def _csrf_token(html_txt: str) -> str:
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html_txt)
    assert m, "CSRF token missing"
    return m.group(1)


def _sample_g2_model():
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
    bm.services_summary = {"oht_weight_kn": 20.0}
    return bm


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
            "name": f"{username} 3D BIM Villa",
            "building_type": "Residential",
            "floors": "3",
            "location": "Kakinada, AP",
            "built_up_area": "111.5",
        },
        follow_redirects=True,
    )
    m = re.search(r"/projects/(\d+)", str(res.request.url))
    assert m
    return c, int(m.group(1))


def test_3d_scene_manifest_and_valid_binary_glb_container():
    bm = _sample_g2_model()
    for tkey in ARCHITECTURAL_COLOR_THEMES:
        manifest = build_threejs_scene_manifest(bm, theme=tkey)
        roles = {el["role"] for el in manifest["elements"]}
        assert {"plot", "plinth", "wall_ext", "wall_int", "column", "slab", "door", "window", "stair", "parapet", "oht", "footing"}.issubset(roles)

    glb = export_glb_bytes(bm, theme="terracotta_classic")
    magic, version, total_len = struct.unpack("<4sII", glb[:12])
    assert magic == b"glTF"
    assert version == 2
    assert total_len == len(glb)

    json_len, json_tag = struct.unpack("<I4s", glb[12:20])
    assert json_tag == b"JSON"
    assert json_len % 4 == 0
    gltf_doc = json.loads(glb[20 : 20 + json_len].decode("utf-8").strip())
    assert gltf_doc["asset"]["version"] == "2.0"
    assert len(gltf_doc["meshes"][0]["primitives"]) >= 8
    assert all("min" in acc and "max" in acc for acc in gltf_doc["accessors"] if acc["type"] == "VEC3" and "min" in acc)

    bin_header_pos = 20 + json_len
    bin_len, bin_tag = struct.unpack("<I4s", glb[bin_header_pos : bin_header_pos + 8])
    assert bin_tag == b"BIN\x00"
    assert bin_len % 4 == 0
    assert bin_header_pos + 8 + bin_len == len(glb)


def test_ifc4_export_bim_quantities_and_preliminary_structural_checks():
    bm = _sample_g2_model()
    bim_ext = extract_bim_quantities(bm)
    q = bim_ext["quantities"]
    assert q["gross_wall_area_m2"] > q["net_plaster_masonry_area_m2"]
    assert q["opening_deduction_area_m2"] == round(q["doors_area_m2"] + q["windows_area_m2"], 3)
    assert q["total_rcc_vol_m3"] > q["slab_concrete_vol_m3"]

    boq_cmp = compare_bim_with_boq(bm, [])
    assert len(boq_cmp) == 4
    assert boq_cmp[0]["delta"] == boq_cmp[0]["bim_qty"]

    ifc_txt = export_ifc4_text(bm, project_name="G+2 Test Residence")
    assert ifc_txt.startswith("ISO-10303-21;")
    assert "FILE_SCHEMA(('IFC4'));" in ifc_txt
    for entity in ("IFCPROJECT(", "IFCSITE(", "IFCBUILDING(", "IFCBUILDINGSTOREY(", "IFCSPACE(", "IFCWALL(", "IFCCOLUMN(", "IFCSLAB(", "IFCDOOR(", "IFCWINDOW(", "IFCSTAIR("):
        assert entity in ifc_txt
    assert ifc_txt.strip().endswith("END-ISO-10303-21;")

    # Structural check with missing SBC -> explicitly flags assumed SBC
    s_default = run_preliminary_checks(bm)
    assert s_default["inputs"]["sbc_assumed"] is True
    assert any("assumed only for preliminary sizing" in a.lower() for a in s_default["advisories"])
    assert any("oht" in a.lower() for a in s_default["advisories"])

    # Structural check with confirmed SBC = 200 kPa
    s_conf = run_preliminary_checks(bm, soil_sbc_kpa=200.0, concrete_grade="M25", steel_grade="Fe500D", seismic_zone="III")
    assert s_conf["inputs"]["sbc_assumed"] is False
    assert s_conf["column_check"]["utilization_pct"] > 0
    assert s_conf["gravity_loads_kn"]["total_factored_load"] == round(1.5 * s_conf["gravity_loads_kn"]["total_service_load"], 2)


def test_studio_3d_routes_glb_ifc_and_rbac(tmp_path):
    db_path = tmp_path / "phase5_3d_bim.db"
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )

    client_a, proj_a = _create_user_and_project(app, "bimowner", "bim@test.local")
    client_b, _proj_b = _create_user_and_project(app, "intruder", "intruder@test.local")

    # Generate floor plan first so 3D / IFC populate cleanly
    r_fp = client_a.get(f"/projects/{proj_a}/floor-planner")
    tok_fp = _csrf_token(r_fp.get_data(as_text=True))
    client_a.post(
        f"/projects/{proj_a}/floor-planner",
        data={"csrf_token": tok_fp, "action": "generate_layout", "unit": "ft"},
        follow_redirects=True,
    )

    r_3d = client_a.get(f"/projects/{proj_a}/studio-3d")
    assert r_3d.status_code == 200
    body_3d = r_3d.get_data(as_text=True)
    assert "3D BIM &amp; Structural Studio" in body_3d
    assert "studio-3d-canvas" in body_3d
    assert "Download 3D .GLB" in body_3d
    assert "Export IFC4 BIM" in body_3d

    # Recalculate structural checks with user SBC
    tok_s = _csrf_token(body_3d)
    r_post = client_a.post(
        f"/projects/{proj_a}/studio-3d",
        data={
            "csrf_token": tok_s,
            "concrete_grade": "M30",
            "steel_grade": "Fe500D",
            "seismic_zone": "IV",
            "soil_sbc_kpa": "210",
            "live_load_kn_m2": "2.5",
        },
        follow_redirects=True,
    )
    assert r_post.status_code == 200
    assert "SBC: 210.0 kPa" in r_post.get_data(as_text=True)
    assert "Zone IV" in r_post.get_data(as_text=True)

    # Scene JSON, binary .glb, and IFC4 STEP endpoints
    scene_res = client_a.get(f"/projects/{proj_a}/studio-3d/scene.json?theme=coastal_slate")
    assert scene_res.status_code == 200
    assert scene_res.get_json()["theme"] == "coastal_slate"

    glb_res = client_a.get(f"/projects/{proj_a}/studio-3d/model.glb?theme=brick_heritage")
    assert glb_res.status_code == 200
    assert glb_res.data[:4] == b"glTF"

    ifc_res = client_a.get(f"/projects/{proj_a}/studio-3d/model.ifc")
    assert ifc_res.status_code == 200
    assert "FILE_SCHEMA(('IFC4'));" in ifc_res.get_data(as_text=True)

    with app.app_context():
        assert DesignFile.query.filter_by(project_id=proj_a, file_kind="glb").count() == 1
        assert DesignFile.query.filter_by(project_id=proj_a, file_kind="ifc").count() == 1

    # RBAC isolation check
    assert client_b.get(f"/projects/{proj_a}/studio-3d").status_code == 403
    assert client_b.get(f"/projects/{proj_a}/studio-3d/scene.json").status_code == 403
    assert client_b.get(f"/projects/{proj_a}/studio-3d/model.glb").status_code == 403
    assert client_b.get(f"/projects/{proj_a}/studio-3d/model.ifc").status_code == 403

    with app.app_context():
        db.session.remove()
        db.engine.dispose()
