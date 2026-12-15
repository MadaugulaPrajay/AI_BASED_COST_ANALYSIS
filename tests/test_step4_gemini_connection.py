from pathlib import Path
import sys

from google.genai import errors as genai_errors

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gemini_service import (  # noqa: E402
    DEFAULT_GEMINI_MODEL,
    GeminiConfig,
    load_gemini_config,
    sanitize_error_message,
    test_gemini_connection as run_connection_check,
)


def test_placeholder_and_missing_api_key_handled_cleanly(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)

    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=paste_your_actual_api_key_here\nGEMINI_MODEL=gemini-4-hydrogen\n", encoding="utf-8")

    cfg = load_gemini_config(env_path=env_file, override_env=True)
    assert cfg.is_configured is False
    assert cfg.model == DEFAULT_GEMINI_MODEL

    result = run_connection_check(config=cfg)
    assert result["ok"] is False
    assert result["error_code"] == "MISSING_API_KEY"
    assert "paste_your_actual_api_key_here" not in result["message"]


def test_api_key_is_never_exposed_in_errors():
    secret = "AIzaSyFakeSecretKey123456789"
    cfg = GeminiConfig(api_key=secret, model="gemini-4-hydrogen", daily_limit=100, max_output_tokens=1500)

    def failing_factory(_key):
        raise genai_errors.ClientError(401, {"error": {"message": f"API key not valid: {secret}"}}, None)

    result = run_connection_check(config=cfg, client_factory=failing_factory)
    assert result["ok"] is False
    assert result["error_code"] == "INVALID_API_KEY_OR_AUTH"
    assert secret not in result["message"]
    assert "[REDACTED]" in result["message"] or "not valid" in result["message"]

    assert secret not in sanitize_error_message(f"Error with {secret}", secret)


def test_connectivity_success_with_mock_client():
    class _FakeResponse:
        text = "GEMINI_CONNECTION_OK"

    class _FakeModels:
        def generate_content(self, **_kwargs):
            return _FakeResponse()

    class _FakeClient:
        models = _FakeModels()

    cfg = GeminiConfig(api_key="valid-looking-key-1234", model="gemini-4-hydrogen", daily_limit=100, max_output_tokens=1500)
    result = run_connection_check(config=cfg, client_factory=lambda _k: _FakeClient())
    assert result["ok"] is True
    assert result["model"] == "gemini-4-hydrogen"
    assert result["reply_preview"] == "GEMINI_CONNECTION_OK"


def test_empty_response_and_rate_limit_handled():
    class _EmptyResponse:
        text = "   "

    class _EmptyModels:
        def generate_content(self, **_kwargs):
            return _EmptyResponse()

    class _EmptyClient:
        models = _EmptyModels()

    cfg = GeminiConfig(api_key="valid-looking-key-1234", model="gemini-4-hydrogen", daily_limit=100, max_output_tokens=1500)
    empty_res = run_connection_check(config=cfg, client_factory=lambda _k: _EmptyClient())
    assert empty_res["ok"] is False
    assert empty_res["error_code"] == "EMPTY_RESPONSE"

    def rate_limit_factory(_k):
        raise genai_errors.ClientError(429, {"error": {"message": "Quota exceeded"}}, None)

    rl_res = run_connection_check(config=cfg, client_factory=rate_limit_factory)
    assert rl_res["ok"] is False
    assert rl_res["error_code"] == "RATE_LIMIT_EXCEEDED"
