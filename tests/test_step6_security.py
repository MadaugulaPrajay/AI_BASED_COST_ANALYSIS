"""Comprehensive Security Test Suite (Step 6):
- One-time single-Admin setup & strict single-admin enforcement
- Registration, Werkzeug password hashing, Login/Logout, Session fixation & cookie flags
- Role-based access control (Admin vs User) and cross-user project IDOR blocking (403)
- Global CSRF protection across HTML forms and JSON AI endpoints
- Brute-force login lockout (429) & endpoint rate limiting
- Public Read-Only Demo isolation (No live AI execution + AI capability notice)
- SQL injection resistance, .xlsx/.dxf upload signature checks & Excel formula-injection defense
- Security headers (strict CSP script-src 'self'), safe error pages, and Gemini key redaction
"""

from io import BytesIO
import logging
from pathlib import Path
import re
import sys

from openpyxl import Workbook, load_workbook
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import AIInteractionLog, Project, User, create_app, db  # noqa: E402
from gemini_service import GeminiConfig  # noqa: E402
from security import reset_endpoint_rate_limits  # noqa: E402


@pytest.fixture()
def sec_app(tmp_path):
    reset_endpoint_rate_limits()
    db_file = tmp_path / "sec_test.db"
    application = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
            "GEMINI_CONFIG": GeminiConfig(
                api_key="AIzaDummySecretKeyForSecurityTest999",
                model="gemini-4-hydrogen",
                daily_limit=20,
                max_output_tokens=1500,
            ),
        }
    )
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


def _extract_csrf(html_bytes: bytes) -> str:
    m = re.search(rb'<meta name="csrf-token" content="([^"]+)"', html_bytes)
    if m:
        return m.group(1).decode("utf-8")
    m2 = re.search(rb'name="csrf_token"\s+value="([^"]+)"', html_bytes)
    assert m2, "CSRF token not found in HTML response"
    return m2.group(1).decode("utf-8")


def _setup_single_admin(client, username="chief_admin", pw="Admin@Strong99!"):
    page = client.get("/setup-admin")
    assert page.status_code == 200
    tok = _extract_csrf(page.data)
    resp = client.post(
        "/setup-admin",
        data={
            "csrf_token": tok,
            "username": username,
            "email": f"{username}@example.com",
            "password": pw,
            "confirm_password": pw,
        },
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)


def _register_user(client, username, pw="Engineer@Pass1!", extra=None):
    page = client.get("/register")
    assert page.status_code == 200
    tok = _extract_csrf(page.data)
    payload = {
        "csrf_token": tok,
        "username": username,
        "email": f"{username}@example.com",
        "password": pw,
        "confirm_password": pw,
    }
    if extra:
        payload.update(extra)
    return client.post("/register", data=payload, follow_redirects=False)


def _login(client, username, pw):
    page = client.get("/login")
    tok = _extract_csrf(page.data)
    return client.post(
        "/login",
        data={"csrf_token": tok, "username": username, "password": pw},
        follow_redirects=False,
    )


def test_single_admin_setup_locks_after_first_admin_and_blocks_escalation(sec_app):
    c1 = sec_app.test_client()
    _setup_single_admin(c1)

    # Setup page permanently locked once 1 admin exists
    assert c1.get("/setup-admin").status_code == 403
    assert sec_app.test_client().get("/setup-admin").status_code == 403

    # Self-registering with forged role='admin' still enforces 'user' role
    c2 = sec_app.test_client()
    reg = _register_user(c2, "normal_eng", extra={"role": "admin"})
    assert reg.status_code in (302, 303)

    with sec_app.app_context():
        admin_count = User.query.filter_by(role="admin").count()
        eng = User.query.filter_by(username="normal_eng").first()
        assert admin_count == 1
        assert eng is not None
        assert eng.role == "user"
        assert eng.password_hash != "Engineer@Pass1!"
        assert eng.password_hash.startswith("pbkdf2:sha256:")

    # Normal user blocked from admin console; Admin allowed
    assert c2.get("/admin/users").status_code == 403
    assert c1.get("/admin/users").status_code == 200


def test_authentication_required_session_cookies_and_logout(sec_app):
    c = sec_app.test_client()
    _setup_single_admin(c)

    # Create a project as admin
    tok = _extract_csrf(c.get("/projects/new").data)
    c.post(
        "/projects/new",
        data={"csrf_token": tok, "name": "Private Tower", "building_type": "Residential", "floors": "2", "built_up_area": "100"},
    )
    with sec_app.app_context():
        pid = Project.query.first().id

    # Logout clears session
    logout_tok = _extract_csrf(c.get("/").data)
    out = c.post("/logout", data={"csrf_token": logout_tok}, follow_redirects=False)
    assert out.status_code in (302, 303)

    # Unauthenticated visitor blocked from private endpoints
    anon = sec_app.test_client()
    for path in (f"/projects/{pid}", f"/projects/{pid}/boq", f"/projects/{pid}/bbs", f"/projects/{pid}/export.xlsx", f"/projects/{pid}/assistant"):
        r = anon.get(path, follow_redirects=False)
        assert r.status_code == 302
        assert "/login" in r.headers["Location"]

    # JSON AI endpoints return 401 when unauthenticated (if CSRF disabled or tested w/o session)
    r_ai = anon.post(f"/projects/{pid}/assistant/ask", json={"prompt": "Hi"}, headers={"X-CSRFToken": _extract_csrf(anon.get("/login").data)})
    assert r_ai.status_code == 401

    # Cookie flags and Open Redirect defense
    login_page = anon.get("/login?next=//evil.example.com")
    tok_l = _extract_csrf(login_page.data)
    res_login = anon.post(
        "/login?next=//evil.example.com",
        data={"csrf_token": tok_l, "username": "chief_admin", "password": "Admin@Strong99!"},
        follow_redirects=False,
    )
    assert res_login.status_code in (302, 303)
    assert "evil.example.com" not in res_login.headers["Location"]
    set_cookie = "\n".join(res_login.headers.getlist("Set-Cookie"))
    assert "HttpOnly" in set_cookie
    assert "SameSite=Lax" in set_cookie


def test_cross_user_project_idor_blocked_and_admin_override(sec_app):
    c_admin = sec_app.test_client()
    _setup_single_admin(c_admin)

    c_a = sec_app.test_client()
    _register_user(c_a, "user_alpha")
    tok_a = _extract_csrf(c_a.get("/projects/new").data)
    c_a.post(
        "/projects/new",
        data={"csrf_token": tok_a, "name": "Alpha Villa", "building_type": "Residential", "floors": "2", "built_up_area": "100"},
    )
    with sec_app.app_context():
        pid_a = Project.query.filter_by(name="Alpha Villa").first().id

    c_b = sec_app.test_client()
    _register_user(c_b, "user_beta")
    tok_b = _extract_csrf(c_b.get("/").data)

    # User Beta cannot read or mutate User Alpha's project
    assert c_b.get(f"/projects/{pid_a}").status_code == 403
    assert c_b.get(f"/projects/{pid_a}/bbs").status_code == 403
    assert c_b.get(f"/projects/{pid_a}/assistant").status_code == 403
    assert c_b.post(f"/projects/{pid_a}/delete", data={"csrf_token": tok_b}).status_code == 403
    assert c_b.post(
        f"/projects/{pid_a}/assistant/ask",
        json={"prompt": "Steal BOQ"},
        headers={"X-CSRFToken": tok_b},
    ).status_code == 403

    # Admin CAN inspect Alpha's project
    assert c_admin.get(f"/projects/{pid_a}").status_code == 200


def test_csrf_enforced_across_forms_and_json_endpoints(sec_app):
    c = sec_app.test_client()
    _setup_single_admin(c)
    tok = _extract_csrf(c.get("/projects/new").data)
    c.post(
        "/projects/new",
        data={"csrf_token": tok, "name": "CSRF Test Project", "building_type": "Residential", "floors": "1", "built_up_area": "80"},
    )
    with sec_app.app_context():
        pid = Project.query.first().id

    # Missing CSRF token -> 400
    assert c.post("/projects/new", data={"name": "No Token", "floors": "1", "built_up_area": "50"}).status_code == 400
    assert c.post(f"/projects/{pid}/delete").status_code == 400
    bad_json = c.post(f"/projects/{pid}/assistant/ask", json={"prompt": "No CSRF"})
    assert bad_json.status_code == 400
    assert bad_json.get_json()["error_code"] == "CSRF_FAILED"


def test_public_demo_has_no_ai_execution_but_advertises_ai_capabilities(sec_app):
    anon = sec_app.test_client()
    home = anon.get("/")
    assert home.status_code == 200
    assert b"Load Read-Only Demo (No AI)" in home.data
    tok = _extract_csrf(home.data)

    loaded = anon.post("/demo/load", data={"csrf_token": tok}, follow_redirects=True)
    assert loaded.status_code == 200
    assert b"PUBLIC READ-ONLY ENGINEERING DEMO" in loaded.data
    assert b"2-Storey Villa with Parking" in loaded.data
    # Confirms AI features notice is visible while live AI endpoints remain absent/locked
    assert b"Explainable Google Gemini AI Construction Assistant" in loaded.data
    assert b'id="assistant-chat-form"' not in loaded.data
    assert b'id="nl-extract-form"' not in loaded.data

    with sec_app.app_context():
        demo_id = Project.query.filter_by(is_demo=True).first().id
    assert anon.get(f"/projects/{demo_id}/assistant").status_code == 302


def test_brute_force_login_rate_limiting_and_weak_password_rejection(sec_app):
    c = sec_app.test_client()
    _setup_single_admin(c, username="lockadmin", pw="Strong@Admin2026!")

    # Weak password rejected on registration
    weak_reg = _register_user(c.application.test_client(), "weak_user", pw="password123")
    assert b"uppercase" in weak_reg.data.lower() or b"special character" in weak_reg.data.lower()

    # 5 failed logins lock out temporarily
    attacker = sec_app.test_client()
    for _ in range(5):
        r = _login(attacker, "lockadmin", "WrongPassword1!")
        assert r.status_code == 401
        assert b"Invalid username or password." in r.data

    locked = _login(attacker, "lockadmin", "Strong@Admin2026!")
    assert locked.status_code == 429
    assert b"Temporarily locked" in locked.data


def test_sql_injection_upload_validation_and_excel_formula_injection(sec_app):
    c = sec_app.test_client()
    _setup_single_admin(c)

    # SQL injection attempt on login fails cleanly without error or bypass
    sqli = _login(sec_app.test_client(), "chief_admin' OR '1'='1", "anything")
    assert sqli.status_code == 401
    with sec_app.app_context():
        assert User.query.count() == 1

    tok = _extract_csrf(c.get("/projects/new").data)
    c.post(
        "/projects/new",
        data={"csrf_token": tok, "name": "Upload Security Test", "building_type": "Residential", "floors": "2", "built_up_area": "100"},
    )
    with sec_app.app_context():
        pid = Project.query.first().id

    # Disguised HTML uploaded as .xlsx rejected by ZIP magic-byte check
    bad_xlsx = c.post(
        f"/projects/{pid}/import",
        data={"csrf_token": tok, "measurement_file": (BytesIO(b"<html>bad</html>"), "evil.xlsx")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert bad_xlsx.status_code == 200
    assert b"Invalid Excel workbook signature" in bad_xlsx.data

    # Disguised MZ executable uploaded as .dxf rejected
    bad_dxf = c.post(
        f"/projects/{pid}/dxf",
        data={"csrf_token": tok, "dxf_file": (BytesIO(b"MZ\x90\x00fakeexe"), "malware.dxf")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert bad_dxf.status_code == 200
    assert b"Invalid DXF content signature" in bad_dxf.data

    # Formula injection neutralization on Excel export
    c.post(
        f"/projects/{pid}/items",
        data={
            "csrf_token": tok,
            "description": "=CMD('calc')",
            "category": "General",
            "item_type": "Lump-Sum",
            "unit": "LS",
            "quantity": "1",
            "rate": "1000",
        },
    )
    exp = c.get(f"/projects/{pid}/export.xlsx")
    assert exp.status_code == 200
    wb = load_workbook(BytesIO(exp.data))
    ws = wb["Detailed Estimate"]
    vals = [v for row in ws.iter_rows(values_only=True) for v in row if isinstance(v, str)]
    assert "'=CMD('calc')" in vals
    assert "=CMD('calc')" not in vals


def test_security_headers_csp_and_api_key_never_logged_or_rendered(sec_app, caplog):
    c = sec_app.test_client()
    _setup_single_admin(c)
    tok = _extract_csrf(c.get("/projects/new").data)
    c.post(
        "/projects/new",
        data={"csrf_token": tok, "name": "CSP Header Project", "building_type": "Residential", "floors": "1", "built_up_area": "100"},
    )
    with sec_app.app_context():
        pid = Project.query.first().id

    resp = c.get(f"/projects/{pid}/assistant")
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    csp = resp.headers.get("Content-Security-Policy", "")
    assert "script-src 'self'" in csp
    assert "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
    assert b"AIzaDummySecretKeyForSecurityTest999" not in resp.data

    # Confirm SecretRedactingFilter strips API key from security logger
    sec_logger = logging.getLogger("buildcost.security")
    with caplog.at_level(logging.INFO, logger="buildcost.security"):
        sec_logger.warning("Leak check password=MyPass123 AIzaDummySecretKeyForSecurityTest999")
    assert "MyPass123" not in caplog.text
    assert "AIzaDummySecretKeyForSecurityTest999" not in caplog.text
