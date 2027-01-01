import json
from pathlib import Path
import sys

from google.genai import errors as genai_errors
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_tools import execute_allowed_tool  # noqa: E402
from app import AIInteractionLog, EstimateItem, MeasurementRow, Project, create_app, db  # noqa: E402
from gemini_service import (  # noqa: E402
    ENGINEERING_WARNING,
    GeminiConfig,
    ask_construction_assistant,
    extract_building_requirements,
)


@pytest.fixture()
def app_factory(tmp_path):
    def _make(gemini_cfg: GeminiConfig, client_factory=None, db_name="step4_test.db"):
        db_path = tmp_path / db_name
        return create_app(
            {
                "TESTING": True,
                "WTF_CSRF_ENABLED": False,
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
                "UPLOAD_DIR": tmp_path / "uploads",
                "SECRET_KEY": "test-secret",
                "GEMINI_CONFIG": gemini_cfg,
                "GEMINI_CLIENT_FACTORY": client_factory,
            }
        )

    return _make


def _authed_client(application):
    c = application.test_client()
    with application.app_context():
        from app import User
        has_admin = User.query.filter_by(role="admin").count() > 0
    if not has_admin:
        c.post(
            "/setup-admin",
            data={
                "username": "testadmin",
                "email": "admin@test.local",
                "password": "Test@Password1!",
                "confirm_password": "Test@Password1!",
            },
        )
    else:
        c.post("/login", data={"username": "testadmin", "password": "Test@Password1!"})
    return c


def _seed_g2_project(application) -> tuple[int, int]:
    client = _authed_client(application)
    client.post(
        "/projects/new",
        data={
            "name": "G+2 Gemini Test Project",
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
    with application.app_context():
        pid = Project.query.first().id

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
    with application.app_context():
        item_id = EstimateItem.query.first().id

    client.post(
        f"/items/{item_id}/rate-analysis",
        data={"action": "apply_template", "template_key": "rcc_m20", "rate_source": "local"},
    )
    return pid, item_id


def test_allowlisted_tools_block_arbitrary_sql_and_return_verified_data(app_factory):
    cfg = GeminiConfig(api_key="test-key-123456", model="gemini-4-hydrogen", daily_limit=50, max_output_tokens=1500)
    app_inst = app_factory(cfg)
    try:
        pid, item_id = _seed_g2_project(app_inst)
        with app_inst.app_context():
            project = db.session.get(Project, pid)

            blocked = execute_allowed_tool(project, "execute_sql", {"query": "DROP TABLE project;"})
            assert "not in the allowlisted" in blocked["error"]

            pinfo = execute_allowed_tool(project, "get_project_info")
            assert pinfo["total_built_up_area_m2"] == 360.0

            boq = execute_allowed_tool(project, "get_boq_summary")
            assert len(boq["items"]) == 1
            assert boq["items"][0]["quantity"] == 45.0

            mb = execute_allowed_tool(project, "get_measurement_breakdown", {"item_id": item_id})
            assert len(mb["items"][0]["measurement_rows"]) == 1

            mat = execute_allowed_tool(project, "get_material_and_labour_requirements")
            cement = next(m for m in mat["materials"] if m["resource_key"] == "cement_bags")
            assert cement["total_quantity"] == round(45.0 * 8.07 * 1.02, 4)

            comp = execute_allowed_tool(project, "compare_local_vs_sor_rates")
            assert comp["boq_local_total"] > comp["boq_sor_total"]

            prev = execute_allowed_tool(
                project,
                "preview_quantity_calculation",
                {"activity_key": "rcc_beams", "params": {"nos": 4, "clear_span": 5, "breadth": 0.23, "rib_depth": 0.4}},
            )
            assert prev["net_quantity"] == 1.84
    finally:
        with app_inst.app_context():
            db.session.remove()
            db.engine.dispose()


def test_function_calling_loop_explainability_and_no_secret_in_html(app_factory):
    secret = "AIzaTestKeyShouldNeverAppearInHtml999"

    class _FakeFC:
        def __init__(self, name, args):
            self.name = name
            self.args = args

    class _FakeCandidate:
        def __init__(self, content):
            self.content = content

    class _FakeResp1:
        function_calls = [_FakeFC("get_boq_summary", {}), _FakeFC("get_material_and_labour_requirements", {})]
        candidates = [_FakeCandidate(type("C", (), {"role": "model", "parts": []})())]
        text = ""

    class _FakeResp2:
        function_calls = []
        candidates = []
        text = json.dumps(
            {
                "answer": "RCC Slabs G+2 (45.000 m3) requires 370.413 bags of cement.",
                "information_used": ["Verified SQLite BOQ"],
                "assumptions_made": ["Demonstration resource rates used."],
                "reasoning": "Queried BOQ summary and aggregated cement coefficients.",
                "missing_information_and_uncertainty": ["Reinforcement steel BOQ item not yet added."],
            }
        )

    class _FakeModels:
        def __init__(self):
            self.calls = 0

        def generate_content(self, **_kwargs):
            self.calls += 1
            return _FakeResp1() if self.calls == 1 else _FakeResp2()

    class _FakeClient:
        def __init__(self):
            self.models = _FakeModels()

    cfg = GeminiConfig(api_key=secret, model="gemini-4-hydrogen", daily_limit=2, max_output_tokens=1500)
    app_inst = app_factory(cfg, client_factory=lambda _k: _FakeClient())
    try:
        pid, _ = _seed_g2_project(app_inst)
        client = _authed_client(app_inst)

        # Verify page renders without exposing the API key
        page = client.get(f"/projects/{pid}/assistant")
        assert page.status_code == 200
        assert secret.encode() not in page.data
        assert b"Gemini Connected" in page.data

        # Ask question -> triggers 2-round function calling loop and saves AIInteractionLog
        ask_resp = client.post(
            f"/projects/{pid}/assistant/ask",
            json={"prompt": "What are my cement requirements and top cost driver?", "mode": "cost_analysis"},
        )
        assert ask_resp.status_code == 200
        payload = ask_resp.get_json()
        assert payload["ok"] is True
        assert payload["usage_today"] == 1
        assert len(payload["tools_called"]) == 2
        assert "get_boq_summary()" in payload["reply"]["information_used"]
        assert payload["reply"]["engineering_warning"] == ENGINEERING_WARNING
        assert secret not in json.dumps(payload)

        # Second request succeeds (usage 2 / 2)
        ask_resp2 = client.post(
            f"/projects/{pid}/assistant/ask",
            json={"prompt": "Summarize cost risks.", "mode": "summary"},
        )
        assert ask_resp2.status_code == 200

        # Clearing chat hides logs from view WITHOUT resetting daily quota
        client.post(f"/projects/{pid}/assistant/clear")
        with app_inst.app_context():
            assert AIInteractionLog.query.filter_by(project_id=pid, visible_in_chat=True).count() == 0
            assert AIInteractionLog.query.filter_by(project_id=pid).count() == 2

        # Third request hits daily limit -> 429
        ask_resp3 = client.post(
            f"/projects/{pid}/assistant/ask",
            json={"prompt": "One more query", "mode": "chat"},
        )
        assert ask_resp3.status_code == 429
        assert ask_resp3.get_json()["error_code"] == "USAGE_LIMIT_EXCEEDED"
    finally:
        with app_inst.app_context():
            db.session.remove()
            db.engine.dispose()


def test_missing_invalid_key_api_errors_and_malformed_ai_responses(app_factory):
    # 1. Missing API key
    missing_cfg = GeminiConfig(api_key="", model="gemini-4-hydrogen", daily_limit=50, max_output_tokens=1500)
    app_missing = app_factory(missing_cfg, db_name="missing.db")
    try:
        pid, _ = _seed_g2_project(app_missing)
        resp = _authed_client(app_missing).post(f"/projects/{pid}/assistant/ask", json={"prompt": "Hi"})
        assert resp.status_code == 503
        assert resp.get_json()["error_code"] == "MISSING_API_KEY"
    finally:
        with app_missing.app_context():
            db.session.remove()
            db.engine.dispose()

    # 2. Invalid key (401) & API failure (500) & invalid extraction JSON
    secret = "AIzaFakeSecretShouldBeRedacted123"
    valid_cfg = GeminiConfig(api_key=secret, model="gemini-4-hydrogen", daily_limit=50, max_output_tokens=1500)

    def auth_err_factory(_k):
        raise genai_errors.ClientError(401, {"error": {"message": f"Bad key {secret}"}}, None)

    app_auth = app_factory(valid_cfg, client_factory=auth_err_factory, db_name="auth.db")
    try:
        pid, _ = _seed_g2_project(app_auth)
        r = _authed_client(app_auth).post(f"/projects/{pid}/assistant/ask", json={"prompt": "Explain BOQ"})
        assert r.status_code == 503
        body = r.get_json()
        assert body["error_code"] == "INVALID_API_KEY_OR_AUTH"
        assert secret not in body["message"]
    finally:
        with app_auth.app_context():
            db.session.remove()
            db.engine.dispose()

    # 3. Malformed AI JSON in extraction + plain narrative fallback in chat
    class _BrokenJsonClient:
        class models:
            @staticmethod
            def generate_content(**_kwargs):
                return type("R", (), {"text": "NOT VALID JSON AT ALL", "function_calls": []})()

    ext_res = extract_building_requirements(
        "230mm brick walls 12x10m",
        config=valid_cfg,
        client_factory=lambda _k: _BrokenJsonClient(),
    )
    assert ext_res["ok"] is False
    assert ext_res["error_code"] == "INVALID_AI_RESPONSE"

    # 4. Transient 503 on primary model falls back cleanly to fallback_model
    class _FallbackClient:
        class models:
            @staticmethod
            def generate_content(model=None, **_kwargs):
                if model == "gemini-4-hydrogen":
                    raise genai_errors.ServerError(503, {"error": {"message": "High demand"}}, None)
                return type("R", (), {"text": "Fallback response ok", "function_calls": []})()

    app_fb = app_factory(valid_cfg, client_factory=lambda _k: _FallbackClient(), db_name="fallback.db")
    try:
        pid, _ = _seed_g2_project(app_fb)
        with app_fb.app_context():
            project = db.session.get(Project, pid)
            fb_res = ask_construction_assistant(
                project,
                "Check BOQ",
                config=valid_cfg,
                client_factory=lambda _k: _FallbackClient(),
            )
            assert fb_res["ok"] is True
            assert fb_res["model"] == "gemini-3.5-flash-lite"
    finally:
        with app_fb.app_context():
            db.session.remove()
            db.engine.dispose()

    # 5. Coerce list reasoning / string assumptions and recover truncated JSON cleanly
    class _FlexJsonClient:
        class models:
            @staticmethod
            def generate_content(**_kwargs):
                return type(
                    "R",
                    (),
                    {
                        "text": json.dumps(
                            {
                                "answer": "Flexible answer ok.",
                                "information_used": "Single string source",
                                "assumptions_made": "Single assumption",
                                "reasoning": ["Step 1", "Step 2"],
                                "missing_information_and_uncertainty": [],
                            }
                        ),
                        "function_calls": [],
                    },
                )()

    app_flex = app_factory(valid_cfg, client_factory=lambda _k: _FlexJsonClient(), db_name="flex.db")
    try:
        pid, _ = _seed_g2_project(app_flex)
        with app_flex.app_context():
            project = db.session.get(Project, pid)
            flex_res = ask_construction_assistant(
                project,
                "Check flexibility",
                config=valid_cfg,
                client_factory=lambda _k: _FlexJsonClient(),
            )
            assert flex_res["ok"] is True
            assert flex_res["reply"]["reasoning"] == "Step 1 Step 2"
            assert flex_res["reply"]["assumptions_made"] == ["Single assumption"]
    finally:
        with app_flex.app_context():
            db.session.remove()
            db.engine.dispose()

    app_plain = app_factory(valid_cfg, client_factory=lambda _k: _BrokenJsonClient(), db_name="plain.db")
    try:
        pid, _ = _seed_g2_project(app_plain)
        with app_plain.app_context():
            project = db.session.get(Project, pid)
            chat_res = ask_construction_assistant(
                project,
                "Explain PCC",
                config=valid_cfg,
                client_factory=lambda _k: _BrokenJsonClient(),
            )
            assert chat_res["ok"] is True
            assert chat_res["reply"]["answer"] == "NOT VALID JSON AT ALL"
            assert chat_res["reply"]["engineering_warning"] == ENGINEERING_WARNING
    finally:
        with app_plain.app_context():
            db.session.remove()
            db.engine.dispose()


def test_nl_extraction_missing_dimension_detection_and_approval_flow(app_factory):
    # Gemini extracts brick_masonry with MISSING wall_thickness (must not invent it!)
    extracted_json = json.dumps(
        {
            "summary": "Brick masonry perimeter walls with 1 door opening; wall thickness was omitted.",
            "proposed_items": [
                {
                    "activity_key": "brick_masonry",
                    "boq_description": "Brickwork perimeter walls",
                    "method_value": "centre_line",
                    "fields": [
                        {"name": "total_centre_length", "value": 44.0},
                        {"name": "height", "value": 3.0},
                        {"name": "wall_thickness", "value": None},
                    ],
                    "openings": [{"label": "Door D1", "nos": 1, "width": 1.0, "height": 2.1}],
                    "missing_inputs": ["Wall thickness (m) was not specified."],
                    "assumptions": ["Closed rectangular perimeter loop (0 T-junctions)."],
                    "reasoning": "Identified centre-line masonry with 1 door deduction.",
                }
            ],
            "overall_missing_information": ["Wall thickness (m) missing."],
            "overall_assumptions": ["No T-junctions assumed unless specified."],
            "reasoning": "Mapped dimensions strictly without assuming thickness.",
        }
    )

    class _ExtractClient:
        class models:
            @staticmethod
            def generate_content(**_kwargs):
                return type("R", (), {"text": extracted_json})()

    cfg = GeminiConfig(api_key="test-key-123456", model="gemini-4-hydrogen", daily_limit=50, max_output_tokens=1500)
    app_inst = app_factory(cfg, client_factory=lambda _k: _ExtractClient())
    try:
        pid, _ = _seed_g2_project(app_inst)
        client = _authed_client(app_inst)

        # 1. Extract returns preview with missing_inputs and does NOT touch BOQ
        ext_resp = client.post(
            f"/projects/{pid}/assistant/extract",
            json={"description": "Brick masonry for 44m centre-line perimeter, 3m high, with 1 door 1x2.1m"},
        )
        assert ext_resp.status_code == 200
        ext_data = ext_resp.get_json()["extraction"]
        item_spec = ext_data["proposed_items"][0]
        assert item_spec["ready_for_python_engine"] is False
        assert any("Wall thickness" in m for m in item_spec["missing_inputs"])
        with app_inst.app_context():
            assert EstimateItem.query.filter_by(project_id=pid).count() == 1  # only the seeded slab

        # 2. Attempting to approve without filling wall_thickness is blocked by Python engine
        blocked_approve = client.post(
            f"/projects/{pid}/assistant/approve",
            data={
                "activity": "brick_masonry",
                "boq_description": "Brickwork perimeter walls",
                "method": "centre_line",
                "total_centre_length": "44",
                "height": "3.0",
                "wall_thickness": "",
                "rate": "6200",
            },
            follow_redirects=True,
        )
        assert b"Approval blocked" in blocked_approve.data
        with app_inst.app_context():
            assert EstimateItem.query.filter_by(project_id=pid).count() == 1

        # 3. Engineer fills wall_thickness=0.23 and approves -> Python IS 1200 engine calculates & saves
        ok_approve = client.post(
            f"/projects/{pid}/assistant/approve",
            data={
                "activity": "brick_masonry",
                "boq_description": "Brickwork perimeter walls",
                "method": "centre_line",
                "total_centre_length": "44",
                "t_junctions": "0",
                "cross_junctions": "0",
                "wall_thickness": "0.23",
                "height": "3.0",
                "opening_label[]": ["Door D1"],
                "opening_nos[]": ["1"],
                "opening_width[]": ["1.0"],
                "opening_height[]": ["2.1"],
                "rate": "6200",
            },
            follow_redirects=True,
        )
        assert ok_approve.status_code == 200
        assert b"29.877 m3" in ok_approve.data  # 30.360 - 0.483 = 29.877 m3
        with app_inst.app_context():
            saved = EstimateItem.query.filter_by(project_id=pid, description="Brickwork perimeter walls").first()
            assert saved is not None
            assert saved.quantity == 29.877
            assert saved.amount == round(29.877 * 6200, 2)
            assert MeasurementRow.query.filter_by(item_id=saved.id).count() == 2
    finally:
        with app_inst.app_context():
            db.session.remove()
            db.engine.dispose()


def test_demo_project_with_parking_pool_and_chat_with_ai_navigation(app_factory):
    cfg = GeminiConfig(api_key="test-key-123456", model="gemini-4-hydrogen", daily_limit=50, max_output_tokens=4096)
    app_inst = app_factory(cfg, db_name="demo_nav.db")
    try:
        client = _authed_client(app_inst)

        # Before projects exist, /assistant redirects cleanly to dashboard with helpful flash
        no_proj = client.get("/assistant", follow_redirects=True)
        assert no_proj.status_code == 200
        assert b"Chat with AI" in no_proj.data

        # Load demo 2-storey + parking + swimming pool project
        demo_resp = client.post("/projects/demo", follow_redirects=True)
        assert demo_resp.status_code == 200
        assert b"2-Storey Villa with Parking" in demo_resp.data
        assert b"Swimming Pool" in demo_resp.data
        assert b"Chat with AI" in demo_resp.data

        with app_inst.app_context():
            proj = Project.query.first()
            assert proj.floors == 2
            assert proj.total_built_up_area == 240.0
            assert len(proj.items) == 17

        # /assistant now redirects straight to the project's AI Assistant page
        ai_resp = client.get("/assistant", follow_redirects=True)
        assert ai_resp.status_code == 200
        assert b"Gemini Assistant" in ai_resp.data
    finally:
        with app_inst.app_context():
            db.session.remove()
            db.engine.dispose()


def test_multi_item_inline_and_batch_approval_persistence_and_rbac(app_factory):
    """Ensure approving one item preserves remaining cards and batch approval calculates all valid items."""
    multi_json = json.dumps(
        {
            "summary": "Site clearance, excavation, PCC and masonry package.",
            "proposed_items": [
                {
                    "activity_key": "site_clearance",
                    "boq_description": "Site clearance 25x20",
                    "method_value": "",
                    "fields": [
                        {"name": "nos", "value": 1},
                        {"name": "length", "value": 25.0},
                        {"name": "breadth", "value": 20.0},
                        {"name": "extra_margin", "value": None},
                    ],
                    "openings": [],
                    "missing_inputs": ["extra_margin"],
                    "assumptions": ["Default extra_margin=0 used."],
                    "reasoning": "From plot area.",
                },
                {
                    "activity_key": "earthwork_excavation",
                    "boq_description": "Earthwork for 20 footings",
                    "method_value": "standard",
                    "fields": [
                        {"name": "nos", "value": 20},
                        {"name": "length", "value": 2.4},
                        {"name": "breadth", "value": 2.4},
                        {"name": "depth", "value": 1.8},
                    ],
                    "openings": [],
                    "missing_inputs": [],
                    "assumptions": [],
                    "reasoning": "20 footing pits.",
                },
                {
                    "activity_key": "pcc",
                    "boq_description": "PCC below footings",
                    "method_value": "standard",
                    "fields": [
                        {"name": "nos", "value": 20},
                        {"name": "length", "value": 2.2},
                        {"name": "breadth", "value": 2.2},
                        {"name": "thickness", "value": 0.1},
                    ],
                    "openings": [],
                    "missing_inputs": [],
                    "assumptions": [],
                    "reasoning": "100mm PCC pad.",
                },
                {
                    "activity_key": "brick_masonry",
                    "boq_description": "Brickwork missing thickness",
                    "method_value": "standard",
                    "fields": [
                        {"name": "nos", "value": 1},
                        {"name": "length", "value": 40.0},
                        {"name": "height", "value": 3.0},
                        {"name": "wall_thickness", "value": None},
                    ],
                    "openings": [],
                    "missing_inputs": ["wall_thickness"],
                    "assumptions": [],
                    "reasoning": "Wall thickness omitted.",
                },
            ],
            "overall_missing_information": ["Brick wall thickness missing."],
            "overall_assumptions": ["Rates supplied by engineer."],
            "reasoning": "Multi-stage takeoff.",
        }
    )

    class _MultiClient:
        class models:
            @staticmethod
            def generate_content(**_kwargs):
                return type("R", (), {"text": multi_json})()

    cfg = GeminiConfig(api_key="test-key-123456", model="gemini-4-hydrogen", daily_limit=50, max_output_tokens=4096)
    app_inst = app_factory(cfg, client_factory=lambda _k: _MultiClient(), db_name="multi_batch.db")
    try:
        pid, _ = _seed_g2_project(app_inst)
        client = _authed_client(app_inst)

        # 1. Extract and check defaulted extra_margin does NOT trigger false missing warning on site_clearance
        r_ext = client.post(
            f"/projects/{pid}/assistant/extract",
            json={"description": "Clear 25x20 site, excavate 20 pits 2.4x2.4x1.8, PCC 20x2.2x2.2x0.1, brick wall 40x3m"},
        )
        assert r_ext.status_code == 200
        ext_body = r_ext.get_json()
        extract_log_id = ext_body["extract_log_id"]
        items = ext_body["extraction"]["proposed_items"]
        assert len(items) == 4
        assert items[0]["ready_for_python_engine"] is True
        assert items[0]["missing_inputs"] == []
        assert items[3]["ready_for_python_engine"] is False

        # 2. Inline JSON approval of item 0 stays inline and persists approval on extract_log
        r_one = client.post(
            f"/projects/{pid}/assistant/approve",
            json={
                "extract_log_id": extract_log_id,
                "card_index": 0,
                "activity": "site_clearance",
                "boq_description": "Site clearance 25x20",
                "rate": "25",
                "nos": "1",
                "length": "25",
                "breadth": "20",
                "extra_margin": "0",
            },
        )
        assert r_one.status_code == 200
        one_json = r_one.get_json()
        assert one_json["ok"] is True
        assert one_json["item"]["quantity"] == 500.0
        assert one_json["items_count"] == 2

        # Duplicate inline approval of already-approved card 0 is blocked cleanly
        r_dup = client.post(
            f"/projects/{pid}/assistant/approve",
            json={
                "extract_log_id": extract_log_id,
                "card_index": 0,
                "activity": "site_clearance",
                "boq_description": "Site clearance 25x20",
                "rate": "25",
                "nos": "1",
                "length": "25",
                "breadth": "20",
                "extra_margin": "0",
            },
        )
        assert r_dup.status_code == 400
        assert r_dup.get_json()["ok"] is False

        # 3. Reloading /assistant keeps the extraction state & remaining cards alive
        r_page = client.get(f"/projects/{pid}/assistant")
        assert r_page.status_code == 200
        assert b"Earthwork for 20 footings" in r_page.data
        assert b"PCC below footings" in r_page.data

        # 4. Batch approve-all saves valid items 1 & 2 even while incomplete item 3 fails validation cleanly
        r_all = client.post(
            f"/projects/{pid}/assistant/approve-all",
            json={
                "extract_log_id": extract_log_id,
                "items": [
                    {
                        "card_index": 1,
                        "activity": "earthwork_excavation",
                        "boq_description": "Earthwork for 20 footings",
                        "rate": "350",
                        "method": "standard",
                        "nos": "20",
                        "length": "2.4",
                        "breadth": "2.4",
                        "depth": "1.8",
                    },
                    {
                        "card_index": 2,
                        "activity": "pcc",
                        "boq_description": "PCC below footings",
                        "rate": "5500",
                        "method": "standard",
                        "nos": "20",
                        "length": "2.2",
                        "breadth": "2.2",
                        "thickness": "0.1",
                    },
                    {
                        "card_index": 3,
                        "activity": "brick_masonry",
                        "boq_description": "Brickwork missing thickness",
                        "rate": "6500",
                        "method": "standard",
                        "nos": "1",
                        "length": "40",
                        "height": "3",
                        "wall_thickness": "",
                    },
                ],
            },
        )
        assert r_all.status_code == 200
        all_json = r_all.get_json()
        assert all_json["approved_count"] == 2
        assert all_json["failed_count"] == 1
        assert all_json["items_count"] == 4  # 1 seeded + 3 approved

        with app_inst.app_context():
            ew = EstimateItem.query.filter_by(project_id=pid, description="Earthwork for 20 footings").first()
            pcc = EstimateItem.query.filter_by(project_id=pid, description="PCC below footings").first()
            assert ew is not None and ew.quantity == 207.36
            assert pcc is not None and pcc.quantity == 9.68
            assert EstimateItem.query.filter_by(project_id=pid, description="Brickwork missing thickness").first() is None

        # 5. Dismiss extraction panel leaves BOQ items intact
        r_dis = client.post(
            f"/projects/{pid}/assistant/dismiss-extraction",
            json={"extract_log_id": extract_log_id},
        )
        assert r_dis.status_code == 200
        r_page2 = client.get(f"/projects/{pid}/assistant")
        assert b"Earthwork for 20 footings" not in r_page2.data

        # 6. Cross-user RBAC protection on approve-all & dismiss-extraction
        c2 = app_inst.test_client()
        c2.post(
            "/register",
            data={
                "username": "othereng",
                "email": "other@test.local",
                "password": "Other@Password9",
                "confirm_password": "Other@Password9",
            },
        )
        assert c2.post(f"/projects/{pid}/assistant/approve-all", json={"items": []}).status_code == 403
        assert c2.post(f"/projects/{pid}/assistant/dismiss-extraction", json={}).status_code == 403
    finally:
        with app_inst.app_context():
            db.session.remove()
            db.engine.dispose()
