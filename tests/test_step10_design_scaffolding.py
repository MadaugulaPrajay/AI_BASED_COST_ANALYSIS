"""Verification tests for Design Studio Phase 1 Scaffolding & Non-Destructive DB Migrations:
- Modular package imports and status registry (12 modules)
- Canonical BuildingModel validation, metrics, unknown preservation & approval gate
- Deterministic zoning/setback envelope validation
- Site photo magic-byte, extension, size & path-traversal security checks
- Non-destructive SQLite creation of all 9 Design Studio tables & project cascade hygiene
"""

import io
from pathlib import Path
import sqlite3
import sys

import pytest
from werkzeug.datastructures import FileStorage

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import (  # noqa: E402
    BuildingElement,
    BuildingFloor,
    BuildingMaterial,
    BuildingModelVersion,
    BuildingRoom,
    DesignAssumption,
    DesignFile,
    EstimateItem,
    Project,
    SiteSurvey,
    User,
    VisualizationJob,
    create_app,
    db,
)
from design_studio import (  # noqa: E402
    DesignStudioValidationError,
    build_safe_stored_filename,
    list_studio_modules_status,
    resolve_design_storage_dir,
    resolve_stored_file_path,
)
from design_studio.ai_video import build_construction_animation_timeline  # noqa: E402
from design_studio.ar_visualization import build_ar_viewer_manifest  # noqa: E402
from design_studio.bim_engine import export_ifc4_text  # noqa: E402
from design_studio.building_3d import export_glb_bytes  # noqa: E402
from design_studio.building_design import (  # noqa: E402
    ZoningRulesConfig,
    compute_allowable_envelope,
    generate_preliminary_design,
)
from design_studio.building_model import (  # noqa: E402
    AssumptionSpec,
    FloorSpec,
    RoomSpec,
    SlabSpec,
    WallSpec,
    compute_model_metrics,
    create_empty_building_model,
    validate_building_model,
)
from design_studio.building_services import compute_services_schedule  # noqa: E402
from design_studio.design_reports import build_design_report_payload  # noqa: E402
from design_studio.estimation_bridge import summarize_estimable_elements, sync_building_model_to_boq  # noqa: E402
from design_studio.floor_plan import render_2d_svg  # noqa: E402
from design_studio.rendering import create_render_job_spec  # noqa: E402
from design_studio.site_analysis import (  # noqa: E402
    analyze_site_survey,
    validate_site_photo_upload,
    validate_site_survey_inputs,
)
from design_studio.structural_analysis import run_preliminary_checks  # noqa: E402


def test_design_studio_module_registry_and_pending_phase_guards():
    modules = list_studio_modules_status()
    names = {m["name"] for m in modules}
    expected = {
        "units",
        "site_analysis",
        "vastu_engine",
        "building_design",
        "building_services",
        "floor_plan",
        "building_3d",
        "bim_engine",
        "structural_analysis",
        "rendering",
        "ar_visualization",
        "ai_video",
        "building_model",
        "design_reports",
        "estimation_bridge",
    }
    assert expected == names

    model = create_empty_building_model(project_type="Residential", building_type="G+2")
    with pytest.raises(DesignStudioValidationError):
        analyze_site_survey()
    with pytest.raises(DesignStudioValidationError):
        generate_preliminary_design(None)
    with pytest.raises(DesignStudioValidationError):
        render_2d_svg(model)
    with pytest.raises(DesignStudioValidationError):
        compute_services_schedule(population=0)
    with pytest.raises(DesignStudioValidationError):
        export_glb_bytes(model)
    with pytest.raises(DesignStudioValidationError):
        export_ifc4_text(model)
    with pytest.raises(DesignStudioValidationError):
        run_preliminary_checks(model)
    with pytest.raises(DesignStudioValidationError):
        sync_building_model_to_boq(
            db,
            None,
            model,
            EstimateItem=EstimateItem,
            MeasurementRow=None,
            BarBendingRow=None,
            apply_rate_template_fn=lambda *a, **kw: None,
            sync_item_fn=lambda *a, **kw: None,
        )
    with pytest.raises(DesignStudioValidationError):
        create_render_job_spec(model)
    with pytest.raises(DesignStudioValidationError):
        build_ar_viewer_manifest(0, 1)
    with pytest.raises(DesignStudioValidationError):
        build_construction_animation_timeline(model)
    model_no_floors = create_empty_building_model(project_type="Residential", building_type="G+2")
    with pytest.raises(DesignStudioValidationError):
        build_design_report_payload(model_no_floors)


def test_building_model_schema_metrics_and_bridge_approval_gate():
    model = create_empty_building_model(
        project_type="Residential",
        building_type="G+2",
        plot_width_m=10.0,
        plot_length_m=12.0,
        road_width_m=9.0,
        orientation="North",
    )
    assert any("soil bearing" in u.lower() for u in model.unknowns)

    model.floors = [FloorSpec(level_index=0, name="Ground Floor", elevation_m=0.0, floor_height_m=3.0)]
    model.rooms = [
        RoomSpec(room_id="R1", floor_level=0, name="Living Room", usage="living", x_m=1.5, y_m=3.0, width_m=4.5, length_m=5.0),
    ]
    model.walls = [
        WallSpec(wall_id="W1", floor_level=0, x1_m=1.5, y1_m=3.0, x2_m=6.0, y2_m=3.0),
    ]
    model.slabs = [
        SlabSpec(slab_id="S1", floor_level=0, x_m=1.5, y_m=3.0, width_m=7.0, length_m=7.0),
    ]
    model.assumptions = [
        AssumptionSpec(field_key="soil_bearing", note="Assumed medium soil 150 kN/m2 pending test", source="nbc_default", approved=False)
    ]

    metrics = compute_model_metrics(model)
    assert metrics["plot_area_m2"] == 120.0
    assert metrics["total_room_area_m2"] == 22.5
    assert metrics["total_slab_area_m2"] == 49.0
    assert metrics["unapproved_assumptions"] == 1

    # Unapproved model/assumptions cannot bypass engineer gate for BOQ sync
    bridge = summarize_estimable_elements(model)
    assert bridge["ready_for_boq_sync"] is False

    model.design_status = "approved"
    model.assumptions[0].approved = True
    assert summarize_estimable_elements(model)["ready_for_boq_sync"] is True

    # Undefined floor reference rejected strictly
    bad_payload = model.model_dump()
    bad_payload["rooms"].append(
        {"room_id": "R2", "floor_level": 9, "name": "Bad", "usage": "living", "x_m": 0, "y_m": 0, "width_m": 3, "length_m": 3}
    )
    with pytest.raises(DesignStudioValidationError):
        validate_building_model(bad_payload)


def test_zoning_envelope_calculation_and_invalid_plot_rejection():
    env = compute_allowable_envelope(
        plot_width_m=10.0,
        plot_length_m=15.0,
        rules=ZoningRulesConfig(
            front_setback_m=3.0,
            rear_setback_m=2.0,
            left_setback_m=1.5,
            right_setback_m=1.5,
            max_ground_coverage_pct=60.0,
            max_far=2.0,
        ),
        proposed_floors=3,
    )
    assert env["plot_area_m2"] == 150.0
    assert env["buildable_width_m"] == 7.0
    assert env["buildable_length_m"] == 10.0
    assert env["setback_footprint_m2"] == 70.0
    assert env["max_ground_coverage_m2"] == 70.0  # min(70.0 setback box, 90.0 coverage limit)
    assert env["max_total_bua_m2"] == 300.0

    with pytest.raises(DesignStudioValidationError):
        compute_allowable_envelope(3.0, 4.0)  # Setbacks exceed plot


def test_site_photo_upload_and_storage_security(tmp_path):
    valid_png = FileStorage(stream=io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 32), filename="../../site.png")
    ext, mime = validate_site_photo_upload(valid_png)
    assert (ext, mime) == ("png", "image/png")

    valid_jpg = FileStorage(stream=io.BytesIO(b"\xff\xd8\xff\xe0" + b"1" * 32), filename="plot.JPG")
    assert validate_site_photo_upload(valid_jpg) == ("jpg", "image/jpeg")

    fake_png = FileStorage(stream=io.BytesIO(b"<script>alert(1)</script>"), filename="evil.png")
    with pytest.raises(DesignStudioValidationError):
        validate_site_photo_upload(fake_png)

    bad_ext = FileStorage(stream=io.BytesIO(b"<svg></svg>"), filename="plan.svg")
    with pytest.raises(DesignStudioValidationError):
        validate_site_photo_upload(bad_ext)

    survey_ok = validate_site_survey_inputs(
        category="Commercial",
        plot_length_m=15.0,
        plot_width_m=12.0,
        road_width_m=12.0,
        north_direction="East",
        proposed_floors=4,
        intended_use="Retail + Office",
    )
    assert survey_ok["category"] == "Commercial"

    proj_dir = resolve_design_storage_dir(tmp_path, 7)
    assert proj_dir.exists()
    safe_name = build_safe_stored_filename("../../my plot!!.png", "png")
    assert "/" not in safe_name and ".." not in safe_name and safe_name.endswith(".png")

    with pytest.raises(DesignStudioValidationError):
        resolve_stored_file_path(tmp_path, "../../etc/passwd")


def test_legacy_db_adds_design_studio_tables_and_cascades_cleanly(tmp_path):
    db_path = tmp_path / "pre_design_studio.db"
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
        "CREATE TABLE estimate_item (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, "
        "description VARCHAR(200) NOT NULL, category VARCHAR(80) NOT NULL, unit VARCHAR(20) NOT NULL, "
        "quantity FLOAT NOT NULL, rate FLOAT NOT NULL, amount FLOAT NOT NULL)"
    )
    conn.execute(
        'INSERT INTO "user" (id, username, email, password_hash, role, is_active) '
        "VALUES (1, 'owner1', 'owner1@test.local', 'pbkdf2:sha256:stub', 'admin', 1)"
    )
    conn.execute("INSERT INTO project (id, name, building_type, floors, built_up_area) VALUES (1, 'Existing G+2', 'Residential', 3, 120.0)")
    conn.execute("INSERT INTO estimate_item (id, project_id, description, category, unit, quantity, rate, amount) VALUES (1, 1, 'PCC', 'Concrete', 'm3', 10.0, 5000.0, 50000.0)")
    conn.commit()
    conn.close()

    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )

    with app.app_context():
        assert (tmp_path / "uploads" / "design_studio").is_dir()
        insp = db.inspect(db.engine)
        tables = set(insp.get_table_names())
        for tbl in (
            "site_survey",
            "building_model_version",
            "building_floor",
            "building_room",
            "building_element",
            "building_material",
            "design_assumption",
            "design_file",
            "visualization_job",
        ):
            assert tbl in tables

        # Existing legacy rows preserved intact
        proj = db.session.get(Project, 1)
        item = db.session.get(EstimateItem, 1)
        assert proj is not None and proj.name == "Existing G+2"
        assert item is not None and item.amount == 50000.0

        # Populate Design Studio entities linked to Project #1 & verify clean cascade delete
        survey = SiteSurvey(project_id=1, category="Residential", plot_length_m=15.0, plot_width_m=10.0)
        db.session.add(survey)
        db.session.flush()

        ver = BuildingModelVersion(project_id=1, site_survey_id=survey.id, created_by_user_id=1, version_num=1)
        db.session.add(ver)
        db.session.flush()

        fl = BuildingFloor(model_version_id=ver.id, level_index=0, name="Ground", area_m2=80.0)
        mat = BuildingMaterial(model_version_id=ver.id, name="M25 Concrete", concrete_grade="M25")
        db.session.add_all([fl, mat])
        db.session.flush()

        rm = BuildingRoom(model_version_id=ver.id, floor_id=fl.id, name="Hall", width_m=4.0, length_m=5.0, area_m2=20.0)
        el = BuildingElement(model_version_id=ver.id, floor_id=fl.id, element_type="slab", material_spec_id=mat.id, linked_boq_item_id=1)
        asmp = DesignAssumption(model_version_id=ver.id, field_key="soil_sbc", assumption_text="Pending soil report")
        dfile = DesignFile(project_id=1, model_version_id=ver.id, file_kind="glb", stored_path="project_1/test.glb")
        db.session.add_all([rm, el, asmp, dfile])
        db.session.flush()

        vjob = VisualizationJob(project_id=1, model_version_id=ver.id, job_kind="render", result_file_id=dfile.id)
        db.session.add(vjob)
        db.session.commit()

        # Deleting project must cascade cleanly under PRAGMA foreign_keys=ON
        db.session.delete(proj)
        db.session.commit()
        assert SiteSurvey.query.count() == 0
        assert BuildingModelVersion.query.count() == 0
        assert BuildingFloor.query.count() == 0
        assert BuildingRoom.query.count() == 0
        assert BuildingElement.query.count() == 0
        assert DesignFile.query.count() == 0
        assert VisualizationJob.query.count() == 0

        db.session.remove()
        db.engine.dispose()
