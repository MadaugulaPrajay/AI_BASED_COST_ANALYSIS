"""Application security utilities for BuildCost.

Covers:
- Runtime secret key resolution (never relies on a weak hardcoded production secret)
- Password strength checks and Werkzeug password hashing
- SQLite-backed login brute-force throttling + sliding-window endpoint rate limiting
- Strict .xlsx / .dxf file upload header validation and Excel formula-injection sanitization
- HTTP security headers and secret-redacting security logging
"""

from collections import deque
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import smtplib
from threading import Lock
import time
import urllib.request

from flask import request
from werkzeug.security import check_password_hash, generate_password_hash

WEAK_SECRET_VALUES = {
    "",
    "change-this-development-key",
    "dev",
    "secret",
    "changeme",
    "test",
}

MAX_LOGIN_USER_FAILURES = 5
MAX_LOGIN_IP_FAILURES = 15
LOGIN_WINDOW_SECONDS = 900  # 15 minutes
LOGIN_LOCKOUT_SECONDS = 900  # 15 minutes
RESET_TOKEN_TTL_SECONDS = 900  # 15 minutes
RECOVERY_CODE_COUNT = 6
_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,40}$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PHONE_RE = re.compile(r"^[+0-9()\-\s]{7,25}$")
EXCEL_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

_RATE_LOCK = Lock()
_ENDPOINT_BUCKETS: dict[str, deque[float]] = {}


def resolve_secret_key(data_dir: Path, testing: bool = False) -> str:
    """Resolve Flask SECRET_KEY from environment or a persisted random instance key."""
    env_key = (os.environ.get("SECRET_KEY") or "").strip()
    if env_key and env_key.lower() not in WEAK_SECRET_VALUES and len(env_key) >= 16:
        return env_key

    if testing:
        return secrets.token_hex(32)

    secret_file = Path(data_dir) / ".flask_secret"
    if secret_file.exists():
        stored = secret_file.read_text(encoding="utf-8").strip()
        if len(stored) >= 32 and stored.lower() not in WEAK_SECRET_VALUES:
            return stored

    generated = secrets.token_hex(32)
    try:
        secret_file.parent.mkdir(parents=True, exist_ok=True)
        secret_file.write_text(generated, encoding="utf-8")
        try:
            os.chmod(secret_file, 0o600)
        except OSError:
            pass
    except OSError:
        pass
    return generated


def _redact_string(text: str) -> str:
    msg = str(text or "")
    for env_name, tag in (
        ("GEMINI_API_KEY", "[REDACTED_API_KEY]"),
        ("RESEND_API_KEY", "[REDACTED_EMAIL_KEY]"),
        ("BREVO_API_KEY", "[REDACTED_EMAIL_KEY]"),
        ("SMTP_PASSWORD", "[REDACTED_PASSWORD]"),
        ("SECRET_KEY", "[REDACTED_SECRET]"),
    ):
        val = (os.environ.get(env_name) or "").strip()
        if val and len(val) >= 6 and val in msg:
            msg = msg.replace(val, tag)
    msg = re.sub(r"AIza[0-9A-Za-z_-]{15,}", "[REDACTED_API_KEY]", msg)
    msg = re.sub(r"\bre_[0-9A-Za-z_]{12,}", "[REDACTED_EMAIL_KEY]", msg)
    msg = re.sub(r"\bxkeysib-[0-9A-Za-z_-]{12,}", "[REDACTED_EMAIL_KEY]", msg)
    msg = re.sub(
        r"(?i)(password|passwd|secret_key|api_key|token|recovery_code|reset_token)\s*=\s*([^\s,;]+)",
        r"\1=[REDACTED]",
        msg,
    )
    return msg


class SecretRedactingFilter(logging.Filter):
    """Mask API keys, secrets, and password fields before emitting security logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _redact_string(record.getMessage())
        record.args = ()
        return True


def configure_security_logging(application) -> logging.Logger:
    """Attach a secret-redacting security logger without duplicating handlers."""
    logger = logging.getLogger("buildcost.security")
    logger.setLevel(logging.INFO)
    if not any(isinstance(f, SecretRedactingFilter) for f in logger.filters):
        logger.addFilter(SecretRedactingFilter())
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("[%(asctime)s] %(levelname)s %(name)s: %(message)s"))
        handler.addFilter(SecretRedactingFilter())
        logger.addHandler(handler)
    logger.propagate = False
    application.extensions["security_logger"] = logger
    return logger


def validate_username(raw: str) -> str:
    username = (raw or "").strip()
    if not USERNAME_RE.match(username):
        raise ValueError(
            "Username must be 3–40 characters and contain only letters, numbers, '.', '_' or '-'."
        )
    return username


def validate_email(raw: str) -> str:
    email = (raw or "").strip().lower()
    if not email or len(email) > 160 or not EMAIL_RE.match(email):
        raise ValueError("Enter a valid email address.")
    return email


def validate_phone(raw: str) -> str:
    cleaned = re.sub(r"\s+", " ", (raw or "").strip())
    if not cleaned:
        return ""
    digits = sum(ch.isdigit() for ch in cleaned)
    if not PHONE_RE.match(cleaned) or digits < 7 or digits > 15:
        raise ValueError("Contact phone must be 7–15 digits (optional +, spaces, hyphens, parentheses).")
    return cleaned


def validate_profile_text(raw: str, label: str, max_len: int = 120, allow_newlines: bool = False) -> str:
    text = (raw or "").strip()
    if not allow_newlines:
        text = re.sub(r"\s+", " ", text)
    else:
        text = re.sub(r"\r\n?", "\n", text)
    for ch in text:
        if ord(ch) < 32 and not (allow_newlines and ch == "\n"):
            raise ValueError(f"{label} contains unsupported control characters.")
    if len(text) > max_len:
        raise ValueError(f"{label} must not exceed {max_len} characters.")
    return text


def validate_password_strength(password: str, username: str = "") -> str:
    pw = password or ""
    if len(pw) < 8 or len(pw) > 128:
        raise ValueError("Password must be between 8 and 128 characters long.")
    if username and username.lower() in pw.lower():
        raise ValueError("Password must not contain your username.")
    has_upper = any(c.isupper() for c in pw)
    has_lower = any(c.islower() for c in pw)
    has_digit = any(c.isdigit() for c in pw)
    has_special = any(not c.isalnum() for c in pw)
    if not (has_upper and has_lower and has_digit and has_special):
        raise ValueError(
            "Password must include at least 1 uppercase letter, 1 lowercase letter, 1 digit, and 1 special character."
        )
    return pw


def hash_password(password: str) -> str:
    return generate_password_hash(password, method="pbkdf2:sha256", salt_length=16)


def verify_password(password_hash: str, password: str) -> bool:
    if not password_hash or not password:
        return False
    return check_password_hash(password_hash, password)


def normalize_recovery_code(raw: str) -> str:
    """Normalize human-entered recovery codes (ignore hyphens/spaces, uppercase)."""
    return re.sub(r"[^A-Z0-9]", "", (raw or "").strip().upper())


def generate_recovery_codes(count: int = RECOVERY_CODE_COUNT) -> list[str]:
    """Generate single-use high-entropy recovery codes formatted XXXX-XXXX-XXXX."""
    codes = []
    for _ in range(count):
        raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(12))
        codes.append(f"{raw[:4]}-{raw[4:8]}-{raw[8:]}")
    return codes


def hash_recovery_code(raw_code: str) -> str:
    normalized = normalize_recovery_code(raw_code)
    return generate_password_hash(normalized, method="pbkdf2:sha256", salt_length=16)


def verify_recovery_code(code_hash: str, raw_code: str) -> bool:
    normalized = normalize_recovery_code(raw_code)
    if not code_hash or len(normalized) < 8:
        return False
    return check_password_hash(code_hash, normalized)


def hash_reset_token(raw_token: str) -> str:
    """Hash high-entropy URL-safe reset tokens via SHA-256 before SQLite storage."""
    return hashlib.sha256((raw_token or "").strip().encode("utf-8")).hexdigest()


def generate_reset_token() -> tuple[str, str]:
    """Return (raw_url_safe_token, sha256_token_hash)."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_reset_token(raw)


def generate_email_otp() -> str:
    """Generate a CSPRNG 6-digit numeric one-time email recovery code."""
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_email_otp(user_id: int, raw_otp: str) -> str:
    """Bind and hash a 6-digit email OTP with SHA-256 to a specific user ID."""
    cleaned = normalize_recovery_code(raw_otp)
    return hashlib.sha256(f"otp:{int(user_id)}:{cleaned}".encode("utf-8")).hexdigest()


def is_smtp_configured() -> bool:
    """Return True when HTTPS email delivery (Resend/Brevo) or valid SMTP settings are configured."""
    if (os.environ.get("RESEND_API_KEY") or "").strip() or (os.environ.get("BREVO_API_KEY") or "").strip():
        return True
    host = (os.environ.get("SMTP_HOST") or "").strip()
    if not host:
        return False
    smtp_user = (os.environ.get("SMTP_USER") or "").strip()
    smtp_pass = (os.environ.get("SMTP_PASSWORD") or "").strip()
    return (not smtp_user) or bool(smtp_pass)


def _format_reset_email_body(username: str, reset_url: str, otp_code: str | None = None) -> tuple[str, str]:
    otp_block = f"One-time 6-digit recovery code (valid 15 minutes): {otp_code}\n\n" if otp_code else ""
    subject = "BuildCost Password Recovery Code & Reset Link (Valid 15 Minutes)"
    body = (
        f"Hello {username},\n\n"
        "A password recovery request was submitted for your BuildCost Construction Estimation account.\n\n"
        f"{otp_block}"
        "Or open this single-use reset link within 15 minutes to set a new password:\n"
        f"{reset_url}\n\n"
        "If you did not request this recovery, you can safely ignore this message.\n"
    )
    return subject, body


def send_password_reset_email(to_email: str, username: str, reset_url: str, otp_code: str | None = None) -> bool:
    """Send a 6-digit recovery code and 15-minute reset link via Resend, Brevo HTTPS API, or SMTP."""
    subject, body = _format_reset_email_body(username, reset_url, otp_code=otp_code)

    resend_key = (os.environ.get("RESEND_API_KEY") or "").strip()
    if resend_key:
        from_addr = (os.environ.get("EMAIL_FROM") or os.environ.get("SMTP_FROM") or "BuildCost <onboarding@resend.dev>").strip()
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=json.dumps({"from": from_addr, "to": [to_email], "subject": subject, "text": body}).encode("utf-8"),
            headers={"Authorization": f"Bearer {resend_key}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            if not (200 <= resp.status < 300):
                raise RuntimeError(f"Resend API failed with status {resp.status}")
        return True

    brevo_key = (os.environ.get("BREVO_API_KEY") or "").strip()
    if brevo_key:
        sender_email = (os.environ.get("EMAIL_FROM") or os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER") or "").strip()
        if not sender_email:
            raise ValueError("EMAIL_FROM or SMTP_FROM must be set when using BREVO_API_KEY.")
        req = urllib.request.Request(
            "https://api.brevo.com/v3/smtp/email",
            data=json.dumps(
                {
                    "sender": {"name": "BuildCost", "email": sender_email},
                    "to": [{"email": to_email, "name": username}],
                    "subject": subject,
                    "textContent": body,
                }
            ).encode("utf-8"),
            headers={"api-key": brevo_key, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            if not (200 <= resp.status < 300):
                raise RuntimeError(f"Brevo API failed with status {resp.status}")
        return True

    host = (os.environ.get("SMTP_HOST") or "").strip()
    if not host:
        return False
    port = int((os.environ.get("SMTP_PORT") or "587").strip() or "587")
    smtp_user = (os.environ.get("SMTP_USER") or "").strip()
    smtp_pass = os.environ.get("SMTP_PASSWORD") or ""
    from_addr = (os.environ.get("EMAIL_FROM") or os.environ.get("SMTP_FROM") or smtp_user or "no-reply@buildcost.local").strip()
    use_tls = (os.environ.get("SMTP_USE_TLS") or "1").strip().lower() not in ("0", "false", "no")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_email
    msg.set_content(body)
    with smtplib.SMTP(host, port, timeout=10) as client:
        if use_tls:
            client.starttls()
        if smtp_user:
            client.login(smtp_user, smtp_pass)
        client.send_message(msg)
    return True


def get_client_ip() -> str:
    return (request.remote_addr or "unknown").strip()[:64]


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def check_login_rate_limit(db, LoginAttempt, username: str, ip_addr: str) -> tuple[bool, int]:
    """Return (allowed, retry_after_seconds) for login attempts tracked in SQLite."""
    now = _utc_now_naive()
    keys = [f"ip:{ip_addr}"]
    if username:
        keys.append(f"user:{username.strip().lower()}:{ip_addr}")

    max_wait = 0
    for key in keys:
        rec = LoginAttempt.query.filter_by(key=key).first()
        if rec and rec.locked_until and rec.locked_until > now:
            wait = int((rec.locked_until - now).total_seconds()) + 1
            max_wait = max(max_wait, wait)
    if max_wait > 0:
        return False, max_wait
    return True, 0


def record_failed_login(db, LoginAttempt, username: str, ip_addr: str) -> None:
    """Increment SQLite failure counters and lock key temporarily once threshold is exceeded."""
    now = _utc_now_naive()
    targets = [(f"ip:{ip_addr}", MAX_LOGIN_IP_FAILURES)]
    if username:
        targets.append((f"user:{username.strip().lower()}:{ip_addr}", MAX_LOGIN_USER_FAILURES))

    for key, threshold in targets:
        rec = LoginAttempt.query.filter_by(key=key).first()
        if rec is None:
            rec = LoginAttempt(key=key, failed_count=1, window_start=now, locked_until=None)
            db.session.add(rec)
        else:
            if rec.window_start is None or (now - rec.window_start).total_seconds() > LOGIN_WINDOW_SECONDS:
                rec.failed_count = 1
                rec.window_start = now
                rec.locked_until = None
            else:
                rec.failed_count += 1
            if rec.failed_count >= threshold:
                rec.locked_until = now + timedelta(seconds=LOGIN_LOCKOUT_SECONDS)
    db.session.commit()


def clear_login_failures(db, LoginAttempt, username: str, ip_addr: str) -> None:
    if username:
        rec = LoginAttempt.query.filter_by(key=f"user:{username.strip().lower()}:{ip_addr}").first()
        if rec is not None:
            db.session.delete(rec)
            db.session.commit()


def check_endpoint_rate_limit(
    bucket_key: str,
    max_calls: int,
    window_seconds: int,
    db=None,
    RateLimitBucket=None,
) -> tuple[bool, int]:
    """SQLite-backed (when DB supplied) or in-process sliding-window rate limiter."""
    if db is not None and RateLimitBucket is not None:
        now = _utc_now_naive()
        rec = RateLimitBucket.query.filter_by(key=bucket_key).first()
        if rec is None:
            db.session.add(RateLimitBucket(key=bucket_key, request_count=1, window_start=now))
            db.session.commit()
            return True, 0
        elapsed = (now - rec.window_start).total_seconds() if rec.window_start else window_seconds + 1
        if elapsed >= window_seconds:
            rec.request_count = 1
            rec.window_start = now
            db.session.commit()
            return True, 0
        if rec.request_count >= max_calls:
            return False, max(1, int(window_seconds - elapsed))
        rec.request_count += 1
        db.session.commit()
        return True, 0

    now = time.monotonic()
    cutoff = now - window_seconds
    with _RATE_LOCK:
        q = _ENDPOINT_BUCKETS.setdefault(bucket_key, deque())
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= max_calls:
            retry_after = max(1, int(window_seconds - (now - q[0])))
            return False, retry_after
        q.append(now)
    return True, 0


def record_security_event(
    db,
    SecurityEvent,
    event_type: str,
    *,
    actor_user_id=None,
    actor_username: str = "",
    ip_address: str = "",
    target_path: str = "",
    details: str = "",
) -> None:
    """Persist a sanitized security audit event to SQLite without breaking main request flow."""
    try:
        ev = SecurityEvent(
            event_type=(event_type or "EVENT")[:60],
            actor_user_id=actor_user_id,
            actor_username=(actor_username or "")[:60],
            ip_address=(ip_address or "")[:64],
            target_path=(target_path or "")[:180],
            details=_redact_string(details)[:250],
        )
        db.session.add(ev)
        db.session.commit()
    except Exception:
        db.session.rollback()


def reset_endpoint_rate_limits() -> None:
    """Clear in-memory endpoint rate-limit state (useful in isolated tests)."""
    with _RATE_LOCK:
        _ENDPOINT_BUCKETS.clear()


def validate_xlsx_upload(file_storage) -> None:
    """Validate extension, non-empty size, and ZIP container magic bytes for .xlsx uploads."""
    if not file_storage or not file_storage.filename:
        raise ValueError("Select an .xlsx Excel file to upload.")
    if not file_storage.filename.lower().endswith(".xlsx"):
        raise ValueError("Only .xlsx Excel workbooks are permitted.")

    stream = file_storage.stream
    pos = stream.tell()
    header = stream.read(8)
    stream.seek(pos)
    if not header:
        raise ValueError("The uploaded Excel file is empty.")
    if not header.startswith(b"PK\x03\x04"):
        raise ValueError("Invalid Excel workbook signature. Upload a genuine .xlsx file.")


def validate_dxf_upload(file_storage) -> None:
    """Validate .dxf extension and reject disguised binaries/HTML/archives/scripts."""
    if not file_storage or not file_storage.filename:
        raise ValueError("Select an AutoCAD .dxf drawing file to upload.")
    if not file_storage.filename.lower().endswith(".dxf"):
        raise ValueError("Only AutoCAD .dxf files are permitted.")

    stream = file_storage.stream
    pos = stream.tell()
    head = stream.read(256)
    stream.seek(pos)
    if not head or not head.strip():
        raise ValueError("The uploaded DXF file is empty.")

    bad_prefixes = (b"MZ", b"\x7fELF", b"PK\x03\x04", b"%PDF-", b"<!DOCTYPE", b"<html", b"<script", b"<?php")
    head_stripped = head.lstrip()
    lowered = head_stripped[:32].lower()
    for sig in bad_prefixes:
        if head_stripped.startswith(sig) or lowered.startswith(sig.lower()):
            raise ValueError("Invalid DXF content signature.")


ALLOWED_DRAWING_EXTENSIONS = {"dxf", "pdf", "png", "jpg", "jpeg", "webp"}

_DRAWING_MIME_BY_EXT = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".dxf": "application/dxf",
}


def validate_drawing_upload(file_storage) -> tuple[str, str]:
    """Validate uploaded architectural/CAD drawing (.png, .jpg, .jpeg, .webp, .pdf, .dxf).

    Returns (extension_without_dot, mime_type) and raises ValueError on empty or spoofed files.
    """
    if not file_storage or not file_storage.filename:
        raise ValueError("Select a drawing file (.png, .jpg, .webp, .pdf, or .dxf) to analyze.")

    lower_name = file_storage.filename.lower().strip()
    matched_ext = next((ext for ext in _DRAWING_MIME_BY_EXT if lower_name.endswith(ext)), None)
    if not matched_ext:
        raise ValueError("Supported drawing formats are PNG, JPG, JPEG, WEBP, PDF, and AutoCAD DXF.")

    if matched_ext == ".dxf":
        validate_dxf_upload(file_storage)
        return "dxf", _DRAWING_MIME_BY_EXT[matched_ext]

    stream = file_storage.stream
    pos = stream.tell()
    header = stream.read(16)
    stream.seek(0, 2)
    size_bytes = stream.tell()
    stream.seek(pos)

    if size_bytes <= 0 or not header:
        raise ValueError("The uploaded drawing file is empty.")
    if size_bytes > 8 * 1024 * 1024:
        raise ValueError("Drawing file must not exceed 8 MB.")

    if matched_ext == ".pdf" and not header.lstrip().startswith(b"%PDF-"):
        raise ValueError("Invalid PDF signature. Upload a genuine PDF floor plan.")
    if matched_ext == ".png" and not header.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid PNG image signature.")
    if matched_ext in (".jpg", ".jpeg") and not header.startswith(b"\xff\xd8\xff"):
        raise ValueError("Invalid JPEG image signature.")
    if matched_ext == ".webp" and not (header[:4] == b"RIFF" and header[8:12] == b"WEBP"):
        raise ValueError("Invalid WEBP image signature.")

    return matched_ext.lstrip("."), _DRAWING_MIME_BY_EXT[matched_ext]


def sanitize_excel_cell(value):
    """Neutralize spreadsheet formula injection when exporting user-supplied text."""
    if not isinstance(value, str):
        return value
    if value and value[0] in EXCEL_FORMULA_PREFIXES:
        return "'" + value
    return value


def apply_security_headers(response, cache_no_store: bool = True):
    """Attach standard HTTP security headers and strict CSP."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "font-src 'self'; "
        "connect-src 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'",
    )
    if cache_no_store:
        response.headers.setdefault("Cache-Control", "no-store, max-age=0")
        response.headers.setdefault("Pragma", "no-cache")
    return response
