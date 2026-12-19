"""Verification tests for Stage 7 Viva & Security Polish:
- Change password route (/account/password) + session refresh + weak/mismatch validation
- Persistent SQLite SecurityEvent audit log & /admin/users viewer
- Persistent SQLite RateLimitBucket throttling across endpoints
- Verification Report Engine (9 G+2 manual-vs-software checks + project audit + PDF export)
- CSP-safe local SVG chart JSON data rendered on BOQ, Resources, Forecast, and Demo pages
"""

from pathlib import Path
import re
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import Project, SecurityEvent, create_app, db  # noqa: E402
from verification_engine import run_g2_benchmark_cross_check  # noqa: E402


@pytest.fixture()
def viva_app(tmp_path):
    db_file = tmp_path / "viva_test.db"
    application = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


def _csrf(html_bytes: bytes) -> str:
    m = re.search(rb'<meta name="csrf-token" content="([^"]+)"', html_bytes)
    assert m
    return m.group(1).decode("utf-8")


def _setup_and_login_admin(app_inst):
    c = app_inst.test_client()
    tok = _csrf(c.get("/setup-admin").data)
    r = c.post(
        "/setup-admin",
        data={
            "csrf_token": tok,
            "username": "viva_admin",
            "email": "viva@example.com",
            "password": "Admin@Password1!",
            "confirm_password": "Admin@Password1!",
        },
        follow_redirects=False,
    )
    assert r.status_code in (302, 303)
    return c


def test_change_password_and_security_audit_log_viewer(viva_app):
    c = _setup_and_login_admin(viva_app)

    # Reject wrong current password
    tok = _csrf(c.get("/account/password").data)
    bad = c.post(
        "/account/password",
        data={
            "csrf_token": tok,
            "current_password": "Wrong@Password9!",
            "new_password": "New@Password2026!",
            "confirm_password": "New@Password2026!",
        },
        follow_redirects=True,
    )
    assert b"Current password is incorrect." in bad.data

    # Reject weak new password
    weak = c.post(
        "/account/password",
        data={
            "csrf_token": _csrf(bad.data),
            "current_password": "Admin@Password1!",
            "new_password": "weak",
            "confirm_password": "weak",
        },
        follow_redirects=True,
    )
    assert b"between 8 and 128 characters" in weak.data

    # Valid password change succeeds and refreshes session
    ok = c.post(
        "/account/password",
        data={
            "csrf_token": _csrf(weak.data),
            "current_password": "Admin@Password1!",
            "new_password": "New@Strong2026!",
            "confirm_password": "New@Strong2026!",
        },
        follow_redirects=True,
    )
    assert ok.status_code == 200
    assert b"Your password was updated" in ok.data

    # Old password fails on fresh client, new password works
    c2 = viva_app.test_client()
    t2 = _csrf(c2.get("/login").data)
    assert c2.post("/login", data={"csrf_token": t2, "username": "viva_admin", "password": "Admin@Password1!"}).status_code == 401
    t3 = _csrf(c2.get("/login").data)
    ok_login = c2.post("/login", data={"csrf_token": t3, "username": "viva_admin", "password": "New@Strong2026!"}, follow_redirects=False)
    assert ok_login.status_code in (302, 303)

    # Admin page shows persistent Security Audit Log events (no plaintext password!)
    admin_page = c2.get("/admin/users")
    assert admin_page.status_code == 200
    assert b"Recent Security Audit Log" in admin_page.data
    assert b"PASSWORD_CHANGED" in admin_page.data
    assert b"ADMIN_SETUP_COMPLETED" in admin_page.data
    assert b"New@Strong2026!" not in admin_page.data


def test_verification_report_g2_benchmark_charts_and_pdf(viva_app):
    # Pure engine verification checks
    checks = run_g2_benchmark_cross_check()
    assert len(checks) == 9
    assert all(c["status"] == "MATCH" for c in checks)

    c = _setup_and_login_admin(viva_app)
    tok = _csrf(c.get("/").data)
    demo = c.post("/projects/demo", data={"csrf_token": tok}, follow_redirects=True)
    assert demo.status_code == 200

    with viva_app.app_context():
        pid = Project.query.first().id

    # Verification HTML report & PDF export
    ver_html = c.get(f"/projects/{pid}/verification")
    assert ver_html.status_code == 200
    assert b"Independent G+2 Benchmark Verification" in ver_html.data
    assert b"Measurement Book" in ver_html.data

    ver_pdf = c.get(f"/projects/{pid}/verification.pdf")
    assert ver_pdf.status_code == 200
    assert ver_pdf.data.startswith(b"%PDF")

    # SVG chart JSON hosts on Structured BOQ, Resources, Forecast, and Public Demo
    for url, expected_text in [
        (f"/projects/{pid}/boq", b"Work-section cost split"),
        (f"/projects/{pid}/resources", b"Local Market vs. SOR Cost Comparison"),
        (f"/projects/{pid}/forecast", b"Cement Shift Only"),
    ]:
        resp = c.get(url)
        assert resp.status_code == 200
        assert b"data-chart='" in resp.data
        assert expected_text in resp.data
        csp = resp.headers.get("Content-Security-Policy", "")
        assert "script-src 'self'" in csp


def test_sqlite_rate_limit_bucket_throttles_registration(viva_app):
    c = viva_app.test_client()
    for i in range(10):
        tok = _csrf(c.get("/register").data)
        c.post(
            "/register",
            data={
                "csrf_token": tok,
                "username": f"bad_u",  # triggers validation error or register
                "email": f"u{i}@example.com",
                "password": "short",
                "confirm_password": "short",
            },
        )
    tok = _csrf(c.get("/register").data)
    throttled = c.post(
        "/register",
        data={
            "csrf_token": tok,
            "username": "user_eleven",
            "email": "u11@example.com",
            "password": "Strong@Password1!",
            "confirm_password": "Strong@Password1!",
        },
    )
    assert throttled.status_code == 429


def test_responsive_layout_and_mobile_navigation_assets(viva_app):
    c = _setup_and_login_admin(viva_app)
    tok = _csrf(c.get("/").data)
    assert c.post("/projects/demo", data={"csrf_token": tok}, follow_redirects=True).status_code == 200
    with viva_app.app_context():
        pid = Project.query.first().id

    anon = viva_app.test_client()
    for path in ["/login", "/register", "/forgot-password", "/demo"]:
        resp = anon.get(path)
        assert resp.status_code == 200, path
        assert b'name="viewport" content="width=device-width, initial-scale=1"' in resp.data
        assert b'id="nav-toggle"' in resp.data
        assert b'id="main-nav"' in resp.data
        assert b"grid-column:span 2" not in resp.data

    for path in [
        "/",
        "/account/password",
        "/admin/users",
        f"/projects/{pid}",
        f"/projects/{pid}/estimator",
        f"/projects/{pid}/resources",
        f"/projects/{pid}/planning",
        f"/projects/{pid}/dxf",
        f"/projects/{pid}/bbs",
    ]:
        resp = c.get(path)
        assert resp.status_code == 200, path
        assert b'name="viewport" content="width=device-width, initial-scale=1"' in resp.data
        assert b'id="nav-toggle"' in resp.data
        assert b'id="main-nav"' in resp.data
        assert b"grid-column:span 2" not in resp.data

    css_resp = c.get("/static/css/style.css")
    assert css_resp.status_code == 200
    for marker in [
        b"@media(max-width:980px)",
        b"@media(max-width:920px)",
        b"@media(max-width:760px)",
        b"@media(max-width:480px)",
        b".nav-toggle",
        b".main-nav.is-open",
        b".span-2",
        b".code-grid-2",
        b".code-grid-3",
        b".table-wrap",
    ]:
        assert marker in css_resp.data

    js_resp = c.get("/static/js/app_common.js")
    assert js_resp.status_code == 200
    assert b"nav-toggle" in js_resp.data
    assert b"main-nav" in js_resp.data
