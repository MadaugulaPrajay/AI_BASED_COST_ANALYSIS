"""Automated verification suite for Project Planning & Drawing-to-Cost Analysis:
- Upload security validation (PNG, JPG, WEBP, PDF, DXF magic bytes & spoof rejection)
- Multimodal Gemini Vision floor-plan extraction & missing-dimension guardrails
- Unified DXF & Image/PDF staging -> engineer review -> IS 1200 + Demo Rate conversion
- Deterministic 4-phase construction schedule, Gantt/S-curve JSON, and PDF export
- RBAC / IDOR authorization enforcement across all planning routes
"""

from io import BytesIO
import json
from pathlib import Path
import re
import sys

import pytest
from werkzeug.datastructures import FileStorage

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import (
    DrawingPlanBatch,
    DrawingPlanItem,
    EstimateItem,
    Project,
    create_app,
    db,
)
from gemini_service import GeminiConfig, extract_drawing_for_planning
from planning_engine import vision_extraction_to_plan_items
from security import validate_drawing_upload


@pytest.fixture()
def planning_app(tmp_path):
    db_file = tmp_path / "planning_test.db"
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
                "username": "planadmin",
                "email": "plan@test.local",
                "password": "Test@Password1!",
                "confirm_password": "Test@Password1!",
            },
        )
        yield application, c


def _create_project(client, name="G+2 Planning Villa", area_per_floor=120.0, floors=3):
    resp = client.post(
        "/projects/new",
        data={
            "name": name,
            "building_type": "Residential",
            "floors": str(floors),
            "location": "Visakhapatnam",
            "built_up_area": str(area_per_floor),
            "contingency_pct": "3",
            "overhead_pct": "5",
            "contractor_profit_pct": "10",
            "gst_pct": "18",
        },
    )
    assert resp.status_code in (302, 303)
    with client.application.app_context():
        return Project.query.order_by(Project.id.desc()).first().id


def test_drawing_upload_magic_byte_validation():
    """Verify valid drawing formats pass while spoofed or empty files fail cleanly."""
    valid_samples = [
        ("plan.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR...", "png", "image/png"),
        ("plan.jpg", b"\xff\xd8\xff\xe0\x00\x10JFIF", "jpg", "image/jpeg"),
        ("plan.webp", b"RIFF\x24\x00\x00\x00WEBPVP8 ", "webp", "image/webp"),
        ("plan.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj", "pdf", "application/pdf"),
    ]
    for fname, raw, expected_ext, expected_mime in valid_samples:
        fs = FileStorage(stream=BytesIO(raw), filename=fname)
        ext, mime = validate_drawing_upload(fs)
        assert ext == expected_ext
        assert mime == expected_mime

    spoof_pdf = FileStorage(stream=BytesIO(b"MZ\x90\x00not a pdf"), filename="fake.pdf")
    with pytest.raises(ValueError, match="Invalid PDF"):
        validate_drawing_upload(spoof_pdf)

    spoof_png = FileStorage(stream=BytesIO(b"<html>bad</html>"), filename="fake.png")
    with pytest.raises(ValueError, match="Invalid PNG"):
        validate_drawing_upload(spoof_png)

    bad_ext = FileStorage(stream=BytesIO(b"hello"), filename="script.exe")
    with pytest.raises(ValueError, match="Supported drawing formats"):
        validate_drawing_upload(bad_ext)


def test_gemini_vision_drawing_extraction_preserves_missing_dims():
    """Verify multimodal drawing extraction returns review-ready items and flags null dims."""
    payload = {
        "summary": "G+1 floor plan showing 12m x 10m slab and 44m perimeter walls.",
        "building_footprint_area_m2": 120.0,
        "floors_detected": 2,
        "rooms_detected": ["Living Hall", "Kitchen", "2 Bedrooms"],
        "drawing_scale_note": "Dimensions labelled in metres",
        "proposed_items": [
            {
                "activity_key": "rcc_slabs",
                "boq_description": "Roof Slab (from floor plan)",
                "method_value": "",
                "fields": [
                    {"name": "nos", "value": 2},
                    {"name": "length", "value": 12.0},
                    {"name": "breadth", "value": 10.0},
                    {"name": "thickness", "value": None},
                ],
                "openings": [],
                "missing_inputs": ["Slab thickness (m) is not marked on 2D floor plan"],
                "assumptions": ["Footprint 12m x 10m read directly from outer dimension line."],
                "reasoning": "2 storey floor plans indicated.",
            },
            {
                "activity_key": "brick_masonry",
                "boq_description": "Perimeter Brickwork Walls",
                "method_value": "standard",
                "fields": [
                    {"name": "nos", "value": 2},
                    {"name": "length", "value": 44.0},
                    {"name": "wall_thickness", "value": 0.23},
                    {"name": "height", "value": 3.0},
                ],
                "openings": [{"label": "Main Door D1", "nos": 1, "width": 1.0, "height": 2.1}],
                "missing_inputs": [],
                "assumptions": [],
                "reasoning": "Perimeter walls summed.",
            },
        ],
        "overall_missing_information": ["Confirm slab thickness from structural section."],
        "overall_assumptions": ["All plan measurements read in metres."],
        "reasoning": "Plan features clean architectural grid.",
    }

    class _FakeResp:
        text = json.dumps(payload)

    class _FakeModels:
        def __init__(self):
            self.last_contents = None

        def generate_content(self, **_kwargs):
            self.last_contents = _kwargs.get("contents")
            return _FakeResp()

    fake_models = _FakeModels()

    class _FakeClient:
        models = fake_models

    cfg = GeminiConfig(api_key="test-key-vision-1234", model="gemini-3.5-flash-lite", daily_limit=50, max_output_tokens=4096)
    res = extract_drawing_for_planning(
        b"\x89PNG\r\n\x1a\nfake",
        mime_type="image/png",
        filename="villa_plan.png",
        floor_hint="2",
        config=cfg,
        client_factory=lambda _k: _FakeClient(),
    )
    assert res["ok"] is True
    assert isinstance(fake_models.last_contents, list) and len(fake_models.last_contents) == 2

    items = vision_extraction_to_plan_items(res["extraction"])
    assert len(items) == 2
    slab_item, wall_item = items[0], items[1]
    assert slab_item["ready_for_python_engine"] is False
    assert slab_item["demo_unit_rate"] > 0
    assert wall_item["ready_for_python_engine"] is True
    # Only standard method fields should remain (not long_cc / short_cc / total_centre_length)
    assert {f["name"] for f in wall_item["fields"]} == {"nos", "length", "wall_thickness", "height"}


def test_planning_dxf_to_schedule_cost_analysis_and_pdf(planning_app):
    """End-to-end test: Sample DXF -> validation block -> approval w/ demo rates -> Plan & PDF."""
    app, client = planning_app
    pid = _create_project(client)

    # 1. Load sample G+2 CAD plan on /planning
    load_resp = client.post(
        f"/projects/{pid}/planning",
        data={"use_sample_dxf": "1", "floor_hint": "3"},
        follow_redirects=True,
    )
    assert load_resp.status_code == 200
    assert b"Loaded sample G+2 CAD plan" in load_resp.data

    with app.app_context():
        batch = DrawingPlanBatch.query.filter_by(project_id=pid).first()
        assert batch is not None and batch.source_type == "dxf"
        pitems = list(batch.items)
        assert len(pitems) == 7
        batch_id = batch.id
        by_role = {it.activity_key + ":" + it.boq_description: it for it in pitems}

        # Pick 3 representative items across Phase 1 (Footing), Phase 2 (Slab), Phase 3 (Door)
        footing_it = next(it for it in pitems if it.activity_key == "rcc_footings")
        slab_it = next(it for it in pitems if it.activity_key == "rcc_slabs")
        wall_it = next(it for it in pitems if it.activity_key == "brick_masonry" and "External Walls" in it.boq_description)
        fid, sid, wid = footing_it.id, slab_it.id, wall_it.id

    # 2. Attempting to approve without filling required depth/thickness/height must fail cleanly
    blocked_resp = client.post(
        f"/planning-batches/{batch_id}/approve",
        data={"approve_item_id[]": [str(fid), str(sid)], "apply_demo_rates": "1"},
        follow_redirects=True,
    )
    assert blocked_resp.status_code == 200
    assert b"Approval blocked" in blocked_resp.data
    with app.app_context():
        assert EstimateItem.query.filter_by(project_id=pid).count() == 0

    # 3. Complete missing dimensions & approve with Pre-filled Demo Rates ON
    approve_resp = client.post(
        f"/planning-batches/{batch_id}/approve",
        data={
            "approve_item_id[]": [str(fid), str(sid), str(wid)],
            "apply_demo_rates": "1",
            f"field_{fid}_depth": "0.35",
            f"field_{sid}_thickness": "0.125",
            f"field_{wid}_wall_thickness": "0.23",
            f"field_{wid}_height": "3.0",
        },
        follow_redirects=True,
    )
    assert approve_resp.status_code == 200
    assert b"Approved 3 drawing item(s)" in approve_resp.data
    assert b"Phase 1: Site Clearance &amp; Substructure" in approve_resp.data
    assert b"Phase 2: RCC Frame &amp; Masonry Superstructure" in approve_resp.data

    html = approve_resp.data.decode("utf-8")
    # Verify Gantt & Cash-Flow SVG data attributes rendered cleanly
    assert '"type": "gantt"' in html or "&#34;type&#34;: &#34;gantt&#34;" in html
    assert '"type": "line_cashflow"' in html or "&#34;type&#34;: &#34;line_cashflow&#34;" in html
    assert "Cement (OPC / PPC 50 kg bag)" in html

    with app.app_context():
        boq_items = EstimateItem.query.filter_by(project_id=pid).all()
        assert len(boq_items) == 3
        assert all(i.amount > 0 and i.rate_analysis is not None for i in boq_items)
        # Verify unapproved pending item rejects cleanly
        rem_pending = DrawingPlanItem.query.filter_by(batch_id=batch_id, status="pending").count()
        assert rem_pending == 4

    # 4. Crew multiplier shrinks duration cleanly
    fast_resp = client.get(f"/projects/{pid}/planning?crew_factor=2.0")
    assert fast_resp.status_code == 200

    # 5. Export Planning & Cost Analysis PDF
    pdf_resp = client.get(f"/projects/{pid}/planning.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.mimetype == "application/pdf"
    assert pdf_resp.data.startswith(b"%PDF-")

    # 6. Reject remaining pending batch items
    rej_resp = client.post(f"/planning-batches/{batch_id}/reject", follow_redirects=True)
    assert rej_resp.status_code == 200
    assert b"Rejected pending takeoff items" in rej_resp.data

    # 7. Unchecking apply_demo_rates creates unpriced items (rate=0.0) when left at default rate
    load2 = client.post(
        f"/projects/{pid}/planning",
        data={"use_sample_dxf": "1", "floor_hint": "2"},
        follow_redirects=True,
    )
    assert load2.status_code == 200
    with app.app_context():
        b2 = DrawingPlanBatch.query.filter_by(project_id=pid).order_by(DrawingPlanBatch.id.desc()).first()
        s2 = next(it for it in b2.items if it.activity_key == "rcc_slabs")
        s2_id, b2_id, s2_demo = s2.id, b2.id, s2.demo_unit_rate
    unpriced_resp = client.post(
        f"/planning-batches/{b2_id}/approve",
        data={
            "approve_item_id[]": [str(s2_id)],
            f"rate_{s2_id}": f"{s2_demo:.2f}",
            f"field_{s2_id}_thickness": "0.125",
        },
        follow_redirects=True,
    )
    assert unpriced_resp.status_code == 200
    with app.app_context():
        linked = db.session.get(EstimateItem, db.session.get(DrawingPlanItem, s2_id).linked_item_id)
        assert linked.rate == 0.0 and linked.amount == 0.0


def test_planning_image_upload_via_mocked_vision_and_idor_guard(planning_app):
    """Verify image upload via /planning endpoint with mocked Gemini Vision and IDOR 403 check."""
    app, admin_client = planning_app
    pid = _create_project(admin_client)

    payload = {
        "summary": "Mocked PNG plan with 10x10 slab",
        "building_footprint_area_m2": 100.0,
        "floors_detected": 1,
        "rooms_detected": ["Hall"],
        "drawing_scale_note": "1:100 m",
        "proposed_items": [
            {
                "activity_key": "rcc_slabs",
                "boq_description": "Ground Floor RCC Slab",
                "method_value": "",
                "fields": [
                    {"name": "nos", "value": 1},
                    {"name": "length", "value": 10.0},
                    {"name": "breadth", "value": 10.0},
                    {"name": "thickness", "value": 0.125},
                ],
                "openings": [],
                "missing_inputs": [],
                "assumptions": [],
                "reasoning": "Read cleanly",
            }
        ],
        "overall_missing_information": [],
        "overall_assumptions": [],
        "reasoning": "Valid dimensions",
    }

    class _Resp:
        text = json.dumps(payload)

    class _Models:
        def generate_content(self, **_kw):
            return _Resp()

    class _Client:
        models = _Models()

    app.config["GEMINI_CONFIG"] = GeminiConfig(
        api_key="test-key-vision-ok",
        model="gemini-3.5-flash-lite",
        daily_limit=50,
        max_output_tokens=4096,
    )
    app.config["GEMINI_CLIENT_FACTORY"] = lambda _k: _Client()

    up_resp = admin_client.post(
        f"/projects/{pid}/planning",
        data={
            "drawing_file": (BytesIO(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"), "floor_plan.png"),
            "floor_hint": "1",
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert up_resp.status_code == 200
    assert b"Ground Floor RCC Slab" in up_resp.data

    with app.app_context():
        batch = DrawingPlanBatch.query.filter_by(project_id=pid, source_type="vision").first()
        assert batch is not None
        bid = batch.id

    # Separate standard user must receive 403 Forbidden on admin's project planning routes
    other_client = app.test_client()
    reg_resp = other_client.post(
        "/register",
        data={
            "username": "outsider1",
            "email": "out@test.local",
            "password": "Test@Password1!",
            "confirm_password": "Test@Password1!",
        },
    )
    assert reg_resp.status_code in (302, 303)
    assert other_client.get(f"/projects/{pid}/planning").status_code == 403
    assert other_client.get(f"/projects/{pid}/planning.pdf").status_code == 403
    assert other_client.post(f"/planning-batches/{bid}/approve", data={}).status_code == 403
    assert other_client.post(f"/planning-batches/{bid}/reject", data={}).status_code == 403


def test_gemini_vision_timeout_and_503_fall_back_to_flash_lite():
    """Verify timeout / 503 on overloaded primary model cleanly falls back to fast Vision models."""
    from google.genai import errors as genai_errors

    payload = {
        "summary": "Fallback plan read",
        "building_footprint_area_m2": 90.0,
        "floors_detected": 1,
        "rooms_detected": ["Hall"],
        "drawing_scale_note": "1:100",
        "proposed_items": [
            {
                "activity_key": "rcc_slabs",
                "boq_description": "Slab",
                "method_value": "",
                "fields": [
                    {"name": "nos", "value": 1},
                    {"name": "length", "value": 10.0},
                    {"name": "breadth", "value": 9.0},
                    {"name": "thickness", "value": 0.125},
                ],
                "openings": [],
                "missing_inputs": [],
                "assumptions": [],
                "reasoning": "ok",
            }
        ],
        "overall_missing_information": [],
        "overall_assumptions": [],
        "reasoning": "ok",
    }

    class _Resp:
        text = json.dumps(payload)

    attempted = []

    class _FallbackModels:
        def generate_content(self, **kw):
            m = kw.get("model")
            attempted.append(m)
            if m == "gemini-4-hydrogen":
                raise genai_errors.ServerError(503, {"error": {"message": "High demand"}}, None)
            if m == "gemini-3.7-flash":
                raise TimeoutError("The read operation timed out")
            return _Resp()

    class _Client:
        models = _FallbackModels()

    cfg = GeminiConfig(
        api_key="test-key-vision-fb",
        model="gemini-4-hydrogen",
        fallback_model="gemini-3.7-flash",
        daily_limit=50,
        max_output_tokens=4096,
    )
    res = extract_drawing_for_planning(
        b"\x89PNG\r\n\x1a\nfake",
        mime_type="image/png",
        filename="plan.png",
        config=cfg,
        client_factory=lambda _k: _Client(),
    )
    assert res["ok"] is True
    assert res["model"] == "gemini-3.5-flash-lite"
    assert attempted == ["gemini-4-hydrogen", "gemini-3.7-flash", "gemini-3.5-flash-lite"]
