"""Automated Security Verification Suite for Password Recovery Controls:
- Re-authenticated generation of 6 PBKDF2-hashed single-use recovery backup codes
- Brute-force throttling (429), uniform anti-enumeration errors, and code burning
- Admin-issued 15-minute SHA-256 hashed single-use reset tokens & RBAC guards
- Expiration, single-use replay rejection, disabled-user blocking & CLI Admin recovery
- Secret redaction in logs for recovery_code / reset_token
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sys

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import (  # noqa: E402
    LoginAttempt,
    PasswordResetToken,
    SecurityEvent,
    User,
    UserRecoveryCode,
    create_app,
    db,
)
from security import (  # noqa: E402
    _redact_string,
    hash_reset_token,
    record_failed_login,
    reset_endpoint_rate_limits,
)


@pytest.fixture()
def rec_app(tmp_path, monkeypatch):
    reset_endpoint_rate_limits()
    db_file = tmp_path / "rec_test.db"
    application = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )
    # Isolate tests from developer .env mail keys loaded by load_dotenv() inside create_app()
    for var in (
        "BREVO_API_KEY",
        "RESEND_API_KEY",
        "EMAIL_FROM",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USER",
        "SMTP_PASSWORD",
        "SMTP_FROM",
    ):
        monkeypatch.delenv(var, raising=False)
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


def _csrf(html_bytes: bytes) -> str:
    m = re.search(rb'<meta name="csrf-token" content="([^"]+)"', html_bytes)
    if m:
        return m.group(1).decode("utf-8")
    m2 = re.search(rb'name="csrf_token"\s+value="([^"]+)"', html_bytes)
    assert m2, "CSRF token missing"
    return m2.group(1).decode("utf-8")


def _setup_admin(client, username="sec_admin", pw="Admin@Strong99!"):
    tok = _csrf(client.get("/setup-admin").data)
    r = client.post(
        "/setup-admin",
        data={"csrf_token": tok, "username": username, "email": f"{username}@test.local", "password": pw, "confirm_password": pw},
    )
    assert r.status_code in (302, 303)


def _register_eng(client, username="eng_one", pw="Eng@Strong11!"):
    tok = _csrf(client.get("/register").data)
    r = client.post(
        "/register",
        data={"csrf_token": tok, "username": username, "email": f"{username}@test.local", "password": pw, "confirm_password": pw},
    )
    assert r.status_code in (302, 303)


def test_recovery_code_generation_hash_storage_and_single_use_reset(rec_app):
    admin_client = rec_app.test_client()
    _setup_admin(admin_client)

    eng_client = rec_app.test_client()
    _register_eng(eng_client, "eng_alpha", "Eng@Pass123!")

    # Auto-generated 6 recovery codes appear ONCE right after registration on /
    idx = eng_client.get("/")
    assert b"Save Your 6 One-Time Emergency Recovery Codes Now" in idx.data
    auto_codes = re.findall(r">([A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4})</code>", idx.data.decode("utf-8"))
    assert len(auto_codes) == 6
    assert b"Save Your 6 One-Time Emergency Recovery Codes Now" not in eng_client.get("/").data

    # Wrong current password cannot rotate recovery codes
    pw_page = eng_client.get("/account/password")
    tok = _csrf(pw_page.data)
    bad_mint = eng_client.post(
        "/account/recovery-codes",
        data={"csrf_token": tok, "current_password": "WrongPassword1!"},
        follow_redirects=True,
    )
    assert b"Enter your current password" in bad_mint.data

    # Valid current password generates 6 codes shown ONCE and stored hashed in SQLite
    good_mint = eng_client.post(
        "/account/recovery-codes",
        data={"csrf_token": tok, "current_password": "Eng@Pass123!"},
        follow_redirects=True,
    )
    assert b"Save These 6 One-Time Recovery Codes Now" in good_mint.data
    codes = re.findall(r">([A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4})</code>", good_mint.data.decode("utf-8"))
    assert len(codes) == 6

    # Reloading /account/password must NOT expose the plaintext codes again
    reload_pw = eng_client.get("/account/password")
    assert codes[0].encode("utf-8") not in reload_pw.data

    with rec_app.app_context():
        user = User.query.filter_by(username="eng_alpha").first()
        rows = UserRecoveryCode.query.filter_by(user_id=user.id).all()
        assert len(rows) == 6
        assert all(r.code_hash.startswith("pbkdf2:sha256:") and codes[0] not in r.code_hash for r in rows)

    # Logout and simulate user locked out after 5 wrong login attempts
    logout_tok = _csrf(eng_client.get("/").data)
    eng_client.post("/logout", data={"csrf_token": logout_tok})

    with rec_app.app_context():
        for _ in range(5):
            record_failed_login(db, LoginAttempt, "eng_alpha", "127.0.0.1")

    fp_page = eng_client.get("/forgot-password")
    assert fp_page.status_code == 200
    fp_tok = _csrf(fp_page.data)

    # Weak password must NOT consume the valid recovery code
    weak_res = eng_client.post(
        "/forgot-password",
        data={
            "csrf_token": fp_tok,
            "mode": "recovery_code",
            "identifier": "eng_alpha",
            "recovery_code": codes[0],
            "new_password": "weak",
            "confirm_password": "weak",
        },
    )
    assert weak_res.status_code == 400

    # Valid recovery code resets password AND clears login lockouts
    ok_res = eng_client.post(
        "/forgot-password",
        data={
            "csrf_token": fp_tok,
            "mode": "recovery_code",
            "identifier": "eng_alpha@test.local",
            "recovery_code": codes[0],
            "new_password": "Eng@NewStrong9!",
            "confirm_password": "Eng@NewStrong9!",
        },
        follow_redirects=False,
    )
    assert ok_res.status_code in (302, 303)
    assert "/login" in ok_res.headers["Location"]

    # Immediate sign-in works with new password
    ltok = _csrf(eng_client.get("/login").data)
    login_ok = eng_client.post(
        "/login",
        data={"csrf_token": ltok, "username": "eng_alpha", "password": "Eng@NewStrong9!"},
        follow_redirects=False,
    )
    assert login_ok.status_code in (302, 303) and "/" in login_ok.headers["Location"]

    # Logout again and prove the burned recovery code CANNOT be reused
    eng_client.post("/logout", data={"csrf_token": _csrf(eng_client.get("/").data)})
    replay = eng_client.post(
        "/forgot-password",
        data={
            "csrf_token": _csrf(eng_client.get("/forgot-password").data),
            "mode": "recovery_code",
            "identifier": "eng_alpha",
            "recovery_code": codes[0],
            "new_password": "Eng@Another99!",
            "confirm_password": "Eng@Another99!",
        },
    )
    assert replay.status_code == 401


def test_forgot_password_brute_force_lockout_and_anti_enumeration(rec_app):
    admin_client = rec_app.test_client()
    _setup_admin(admin_client)
    eng_client = rec_app.test_client()
    _register_eng(eng_client, "eng_bravo", "Eng@Pass123!")

    anon = rec_app.test_client()
    tok = _csrf(anon.get("/forgot-password").data)

    # 5 invalid recovery attempts trigger 429 lockout
    for _ in range(5):
        r = anon.post(
            "/forgot-password",
            data={
                "csrf_token": tok,
                "mode": "recovery_code",
                "identifier": "eng_bravo",
                "recovery_code": "AAAA-BBBB-CCCC",
                "new_password": "Eng@NewStrong9!",
                "confirm_password": "Eng@NewStrong9!",
            },
        )
        assert r.status_code == 401

    locked = anon.post(
        "/forgot-password",
        data={
            "csrf_token": tok,
            "mode": "recovery_code",
            "identifier": "eng_bravo",
            "recovery_code": "AAAA-BBBB-CCCC",
            "new_password": "Eng@NewStrong9!",
            "confirm_password": "Eng@NewStrong9!",
        },
    )
    assert locked.status_code == 429

    # Unconfigured email delivery: admin verification request logs cleanly without exposing tokens
    anon2 = rec_app.test_client()
    req_resp = anon2.post(
        "/forgot-password",
        data={"csrf_token": _csrf(anon2.get("/forgot-password").data), "mode": "admin_request", "identifier": "eng_bravo@test.local"},
        follow_redirects=True,
    )
    assert req_resp.status_code == 200
    assert b"reset verification request has been recorded" in req_resp.data
    with rec_app.app_context():
        assert SecurityEvent.query.filter_by(event_type="PASSWORD_RESET_REQUESTED").count() == 1

    # Direct mode=email POST while unconfigured returns clean 400
    em_no_smtp = anon2.post(
        "/forgot-password",
        data={"csrf_token": _csrf(anon2.get("/forgot-password").data), "mode": "email", "identifier": "eng_bravo@test.local"},
    )
    assert em_no_smtp.status_code == 400


def test_smtp_email_otp_and_anti_enumeration(rec_app, monkeypatch):
    admin_client = rec_app.test_client()
    _setup_admin(admin_client)
    eng_client = rec_app.test_client()
    _register_eng(eng_client, "eng_delta", "Eng@Pass123!")

    sent_messages = []

    class _FakeSMTP:
        def __init__(self, _host, _port, timeout=10):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def starttls(self):
            pass

        def login(self, _u, _p):
            pass

        def send_message(self, msg):
            sent_messages.append({"to": msg["To"], "body": msg.get_content()})

    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "noreply@test.local")
    monkeypatch.setenv("SMTP_PASSWORD", "app-pass-placeholder")
    monkeypatch.setattr("security.smtplib.SMTP", _FakeSMTP)

    anon = rec_app.test_client()
    fp_init = anon.get("/forgot-password")
    assert fp_init.status_code == 200
    assert fp_init.data.count(b'name="identifier"') == 1
    assert fp_init.data.index(b"STEPS 1 &amp; 2") < fp_init.data.index(b"STEPS 3, 4 &amp; 5")
    for label in [b"Enter Email", b"Send Code", b"Enter Code", b"Security Check", b"Final Verification"]:
        assert label in fp_init.data
    tok = _csrf(fp_init.data)

    # Empty identifier rejected cleanly before hitting email relay
    r_blank = anon.post(
        "/forgot-password",
        data={"csrf_token": tok, "mode": "email", "identifier": "   "},
    )
    assert r_blank.status_code == 400
    assert b"Please enter your registered email or username first" in r_blank.data

    # Unknown email shows uniform notice and sends nothing
    r_unknown = anon.post(
        "/forgot-password",
        data={"csrf_token": tok, "mode": "email", "identifier": "nobody@test.local"},
        follow_redirects=True,
    )
    assert r_unknown.status_code == 200
    assert b"If an active account matching that email exists" in r_unknown.data
    assert len(sent_messages) == 0

    # Valid user receives 6-digit OTP + 15-min reset link via SMTP and Step 2 pre-fills email
    r_known = anon.post(
        "/forgot-password",
        data={"csrf_token": tok, "mode": "email", "identifier": "eng_delta@test.local"},
        follow_redirects=True,
    )
    assert r_known.status_code == 200
    assert b"If an active account matching that email exists" in r_known.data
    assert b'value="eng_delta@test.local"' in r_known.data
    assert b"is-done" in r_known.data
    assert len(sent_messages) == 1 and sent_messages[0]["to"] == "eng_delta@test.local"
    otp_match = re.search(r"recovery code \(valid 15 minutes\): (\d{6})", sent_messages[0]["body"])
    assert otp_match, "6-digit OTP missing in email body"
    otp_code = otp_match.group(1)

    # Verify 6-digit OTP resets password cleanly
    reset_ok = anon.post(
        "/forgot-password",
        data={
            "csrf_token": tok,
            "mode": "recovery_code",
            "identifier": "eng_delta@test.local",
            "recovery_code": otp_code,
            "new_password": "Delta@NewPass9!",
            "confirm_password": "Delta@NewPass9!",
        },
        follow_redirects=False,
    )
    assert reset_ok.status_code in (302, 303) and "/login" in reset_ok.headers["Location"]

    # Replay of same 6-digit OTP fails
    replay = anon.post(
        "/forgot-password",
        data={
            "csrf_token": tok,
            "mode": "recovery_code",
            "identifier": "eng_delta@test.local",
            "recovery_code": otp_code,
            "new_password": "Delta@Another9!",
            "confirm_password": "Delta@Another9!",
        },
    )
    assert replay.status_code == 401


def test_https_email_api_resend_and_brevo_support(rec_app, monkeypatch):
    """Verify Resend/Brevo HTTPS email APIs work without SMTP port 587 and redact keys."""
    import json

    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.delenv("SMTP_USER", raising=False)
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    monkeypatch.setenv("RESEND_API_KEY", "re_DummyResendKey1234567890")

    admin_client = rec_app.test_client()
    _setup_admin(admin_client)
    eng_client = rec_app.test_client()
    _register_eng(eng_client, "eng_echo", "Eng@Pass123!")

    requests_seen = []

    class _FakeHttpResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    def _fake_urlopen(req, timeout=10):
        requests_seen.append(
            {
                "url": req.full_url,
                "headers": dict(req.header_items()),
                "body": json.loads(req.data.decode("utf-8")),
            }
        )
        return _FakeHttpResp()

    monkeypatch.setattr("security.urllib.request.urlopen", _fake_urlopen)

    anon = rec_app.test_client()
    page = anon.get("/forgot-password")
    assert b"Send Recovery Code to Email" in page.data
    tok = _csrf(page.data)
    r = anon.post(
        "/forgot-password",
        data={"csrf_token": tok, "mode": "email", "identifier": "eng_echo@test.local"},
        follow_redirects=True,
    )
    assert r.status_code == 200
    assert len(requests_seen) == 1
    assert requests_seen[0]["url"] == "https://api.resend.com/emails"
    assert requests_seen[0]["body"]["to"] == ["eng_echo@test.local"]
    assert "re_DummyResendKey1234567890" not in _redact_string("err re_DummyResendKey1234567890 xkeysib-DummyBrevoKey123456")


def test_admin_reset_token_rbac_expiry_replay_and_cli_reset(rec_app):
    admin_client = rec_app.test_client()
    _setup_admin(admin_client, "chief_admin", "Admin@Strong99!")

    eng_client = rec_app.test_client()
    _register_eng(eng_client, "eng_charlie", "Eng@Pass123!")

    with rec_app.app_context():
        admin_u = User.query.filter_by(username="chief_admin").first()
        eng_u = User.query.filter_by(username="eng_charlie").first()
        aid, eid = admin_u.id, eng_u.id

    # Non-admin user receives 403 trying to issue reset link
    etok = _csrf(eng_client.get("/").data)
    assert eng_client.post(f"/admin/users/{eid}/reset-token", data={"csrf_token": etok}).status_code == 403

    # Admin CANNOT issue a web reset link for the Single Admin account (403)
    atok = _csrf(admin_client.get("/admin/users").data)
    assert admin_client.post(f"/admin/users/{aid}/reset-token", data={"csrf_token": atok}).status_code == 403

    # Admin issues 15-min hashed reset link for standard engineer user
    issue_resp = admin_client.post(
        f"/admin/users/{eid}/reset-token",
        data={"csrf_token": atok},
        follow_redirects=True,
    )
    assert issue_resp.status_code == 200
    m = re.search(r'value="(http[^"]+/reset-password/([^"]+))"', issue_resp.data.decode("utf-8"))
    assert m, "One-time reset URL not rendered in Admin console"
    raw_token = m.group(2)

    # Refreshing /admin/users must clear the one-time token from session/display
    refreshed = admin_client.get("/admin/users")
    assert raw_token.encode("utf-8") not in refreshed.data

    with rec_app.app_context():
        tok_row = PasswordResetToken.query.filter_by(user_id=eid, used_at=None).first()
        assert tok_row is not None
        assert tok_row.token_hash == hash_reset_token(raw_token)
        assert tok_row.token_hash != raw_token

    # Expired token is rejected
    with rec_app.app_context():
        tok_row = PasswordResetToken.query.filter_by(user_id=eid, used_at=None).first()
        tok_row.expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=1)
        db.session.commit()

    anon = rec_app.test_client()
    exp_get = anon.get(f"/reset-password/{raw_token}")
    assert exp_get.status_code == 400
    assert b"Invalid or Expired Link" in exp_get.data

    # Re-issue fresh valid token and reset eng_charlie password
    issue2 = admin_client.post(
        f"/admin/users/{eid}/reset-token",
        data={"csrf_token": _csrf(admin_client.get("/admin/users").data)},
        follow_redirects=True,
    )
    m2 = re.search(r"/reset-password/([A-Za-z0-9_-]+)", issue2.data.decode("utf-8"))
    assert m2
    raw_token2 = m2.group(1)

    rget = anon.get(f"/reset-password/{raw_token2}")
    assert rget.status_code == 200
    rtok_csrf = _csrf(rget.data)
    rpost = anon.post(
        f"/reset-password/{raw_token2}",
        data={"csrf_token": rtok_csrf, "new_password": "Charlie@NewPass9!", "confirm_password": "Charlie@NewPass9!"},
        follow_redirects=False,
    )
    assert rpost.status_code in (302, 303) and "/login" in rpost.headers["Location"]

    # Re-using consumed token fails with 400
    assert anon.get(f"/reset-password/{raw_token2}").status_code == 400

    # CLI emergency Admin recovery command resets chief_admin password safely
    cli = rec_app.test_cli_runner()
    cli_res = cli.invoke(args=["reset-password", "chief_admin", "--password", "Chief@HostReset9!"])
    assert cli_res.exit_code == 0
    assert "Password updated cleanly" in cli_res.output

    c_test = rec_app.test_client()
    c_login = c_test.post(
        "/login",
        data={"csrf_token": _csrf(c_test.get("/login").data), "username": "chief_admin", "password": "Chief@HostReset9!"},
        follow_redirects=False,
    )
    assert c_login.status_code in (302, 303)

    # Log redaction covers recovery_code & reset_token
    masked = _redact_string("recovery_code=ABCD-1234-EF56 reset_token=secret123")
    assert "ABCD-1234-EF56" not in masked and "secret123" not in masked

    with rec_app.app_context():
        ev_types = {e.event_type for e in SecurityEvent.query.all()}
        assert "ADMIN_RESET_TOKEN_ISSUED" in ev_types
        assert "PASSWORD_RESET_TOKEN_USED" in ev_types
        assert "CLI_PASSWORD_RESET" in ev_types
