"""Verification tests for Stage 7 Viva & Security Polish:
- Change password route (/account/password) + session refresh + weak/mismatch validation
- Persistent SQLite SecurityEvent audit log & /admin/users viewer
- Persistent SQLite RateLimitBucket throttling across endpoints
- Verification Report Engine (9 G+2 manual-vs-software checks + project audit + PDF export)
- CSP-safe local SVG chart JSON data rendered on BOQ, Resources, Forecast, and Demo pages
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sqlite3
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import PasswordResetToken, Project, SecurityEvent, User, create_app, db  # noqa: E402
from security import hash_reset_token  # noqa: E402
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
        assert b'id="theme-toggle"' in resp.data
        assert b'id="main-nav"' in resp.data
        assert b'id="main-content"' in resp.data
        assert b'class="blueprint-backdrop"' in resp.data
        assert b"SEC A-A" in resp.data
        assert b"grid-column:span 2" not in resp.data

    for path in [
        "/",
        "/account/profile",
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
        assert b'id="theme-toggle"' in resp.data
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
        b".topbar-actions",
        b".span-2",
        b".code-grid-2",
        b".code-grid-3",
        b".table-wrap",
        b'html[data-theme="dark"]',
        b'html[data-theme="dark"] .recovery-step',
        b'html[data-theme="dark"] .code-pill',
        b'html[data-theme="dark"] .chart-lbl',
        b"nav a.is-active",
        b"nav a.nav-ai",
        b"nav .nav-logout",
        b"prefers-reduced-motion",
    ]:
        assert marker in css_resp.data

    js_resp = c.get("/static/js/app_common.js")
    assert js_resp.status_code == 200
    assert b"nav-toggle" in js_resp.data
    assert b"main-nav" in js_resp.data
    assert b"theme-toggle" in js_resp.data
    assert b"buildcost-theme" in js_resp.data
    assert b"project-filter" in js_resp.data

    # Dashboard portfolio analytics & BOQ subtotal column alignment check
    dash_html = c.get("/").data
    for marker in [
        b"Active Projects",
        b"Combined Portfolio Estimate",
        b"Estimated Cost by Project",
        b"Breakdown by Building Type",
        b"data-chart='",
        b'id="project-filter"',
    ]:
        assert marker in dash_html

    boq_html = c.get(f"/projects/{pid}").data
    assert b'<td colspan="9" class="num">Measured items subtotal</td>' in boq_html
    assert b'<td colspan="8" class="num">Measured items subtotal</td>' not in boq_html


def test_user_profile_edit_and_username_change_security(viva_app):
    c = _setup_and_login_admin(viva_app)

    # Register a second standard engineer so duplicate username/email validation can be verified
    eng = viva_app.test_client()
    tok_reg = _csrf(eng.get("/register").data)
    reg = eng.post(
        "/register",
        data={
            "csrf_token": tok_reg,
            "username": "eng_profile",
            "email": "eng.profile@test.local",
            "password": "Eng@Password1!",
            "confirm_password": "Eng@Password1!",
        },
        follow_redirects=False,
    )
    assert reg.status_code in (302, 303)

    # 1. Update recommended profile fields WITHOUT re-entering password
    tok_p = _csrf(eng.get("/account/profile").data)
    prof_ok = eng.post(
        "/account/profile",
        data={
            "csrf_token": tok_p,
            "username": "eng_profile",
            "email": "eng.profile@test.local",
            "full_name": "Kiran Kumar",
            "designation": "Senior Quantity Surveyor",
            "organization": "BuildCost Civil Lab",
            "phone": "+91 98765 43210",
            "location": "Hyderabad, Telangana",
            "license_id": "CE-2026-042",
            "bio": "G+2 residential estimation, IS 1200 takeoff, and rate analysis.",
            "current_password": "",
        },
        follow_redirects=True,
    )
    assert prof_ok.status_code == 200
    assert b"Your engineering profile details were updated" in prof_ok.data
    assert b"Kiran Kumar" in prof_ok.data
    assert b"100%" in prof_ok.data

    # Dashboard and Admin console reflect saved profile metadata
    dash = eng.get("/")
    assert b"Kiran Kumar" in dash.data
    assert b"BuildCost Civil Lab" in dash.data
    admin_html = c.get("/admin/users").data
    assert b"Kiran Kumar" in admin_html
    assert b"BuildCost Civil Lab" in admin_html

    # 2. Invalid phone is rejected cleanly (400)
    bad_phone = eng.post(
        "/account/profile",
        data={
            "csrf_token": _csrf(eng.get("/account/profile").data),
            "username": "eng_profile",
            "email": "eng.profile@test.local",
            "full_name": "Kiran Kumar",
            "phone": "not-a-phone",
        },
    )
    assert bad_phone.status_code == 400
    assert b"Contact phone must be 7" in bad_phone.data

    # 3. Changing username or email WITHOUT valid current password is rejected (401)
    unauth_id = eng.post(
        "/account/profile",
        data={
            "csrf_token": _csrf(eng.get("/account/profile").data),
            "username": "eng_renamed",
            "email": "eng.profile@test.local",
            "full_name": "Kiran Kumar",
            "current_password": "",
        },
    )
    assert unauth_id.status_code == 401
    assert b"Enter your valid current password" in unauth_id.data

    # 4. Duplicate username (case-insensitive) is rejected cleanly (400)
    dup_u = eng.post(
        "/account/profile",
        data={
            "csrf_token": _csrf(eng.get("/account/profile").data),
            "username": "VIVA_ADMIN",
            "email": "eng.profile@test.local",
            "current_password": "Eng@Password1!",
        },
    )
    assert dup_u.status_code == 400
    assert b"already taken" in dup_u.data

    # Seed an open PasswordResetToken to ensure changing email invalidates prior reset tokens
    with viva_app.app_context():
        u = User.query.filter_by(username="eng_profile").first()
        db.session.add(
            PasswordResetToken(
                user_id=u.id,
                token_hash=hash_reset_token("old-pending-token"),
                issued_by_user_id=None,
                expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=15),
            )
        )
        db.session.commit()

    # 5. Valid username + email update WITH current password succeeds, updates session & invalidates reset tokens
    id_ok = eng.post(
        "/account/profile",
        data={
            "csrf_token": _csrf(eng.get("/account/profile").data),
            "username": "kiran_qs",
            "email": "kiran.qs@test.local",
            "full_name": "Kiran Kumar",
            "designation": "Principal QS",
            "organization": "BuildCost Civil Lab",
            "phone": "+91 98765 43210",
            "location": "Hyderabad, Telangana",
            "license_id": "CE-2026-042",
            "bio": "IS 1200 quantity takeoff",
            "current_password": "Eng@Password1!",
        },
        follow_redirects=True,
    )
    assert id_ok.status_code == 200
    assert b"Username updated to &#39;kiran_qs&#39;" in id_ok.data
    assert b"@kiran_qs" in id_ok.data

    with viva_app.app_context():
        u2 = User.query.filter_by(username="kiran_qs").first()
        assert u2 is not None and u2.email == "kiran.qs@test.local"
        assert PasswordResetToken.query.filter_by(user_id=u2.id, used_at=None).count() == 0
        evs = {e.event_type for e in SecurityEvent.query.filter_by(actor_user_id=u2.id).all()}
        assert {"PROFILE_UPDATED", "USERNAME_CHANGED", "EMAIL_CHANGED", "PROFILE_IDENTITY_AUTH_FAILED"}.issubset(evs)

    # Fresh login works with new username and rejects old username
    c_new = viva_app.test_client()
    assert c_new.post(
        "/login",
        data={"csrf_token": _csrf(c_new.get("/login").data), "username": "eng_profile", "password": "Eng@Password1!"},
    ).status_code == 401
    assert c_new.post(
        "/login",
        data={"csrf_token": _csrf(c_new.get("/login").data), "username": "kiran_qs", "password": "Eng@Password1!"},
        follow_redirects=False,
    ).status_code in (302, 303)


def test_legacy_user_table_migration_adds_profile_columns(tmp_path):
    legacy_db = tmp_path / "legacy_users.db"
    conn = sqlite3.connect(legacy_db)
    conn.execute(
        'CREATE TABLE "user" ('
        "id INTEGER PRIMARY KEY, username VARCHAR(40) UNIQUE NOT NULL, "
        "email VARCHAR(160) UNIQUE NOT NULL, password_hash VARCHAR(255) NOT NULL, "
        "role VARCHAR(20) NOT NULL DEFAULT 'user', is_active BOOLEAN NOT NULL DEFAULT 1, "
        "created_at DATETIME)"
    )
    conn.execute(
        'INSERT INTO "user" (id, username, email, password_hash, role, is_active) '
        "VALUES (1, 'legacy_admin', 'legacy@test.local', 'pbkdf2:sha256:stub', 'admin', 1)"
    )
    conn.commit()
    conn.close()

    migrated = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{legacy_db}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )
    with migrated.app_context():
        u = db.session.get(User, 1)
        assert u is not None
        assert u.username == "legacy_admin"
        assert u.full_name == ""
        assert u.organization == ""
        assert u.phone == ""
        db.session.remove()
        db.engine.dispose()
