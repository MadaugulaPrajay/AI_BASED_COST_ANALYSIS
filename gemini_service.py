"""Isolated Google Gemini API service layer using the official google-genai SDK.

Reads credentials strictly from environment variables (.env via python-dotenv).
Never returns, logs, or exposes GEMINI_API_KEY in responses or error messages.
All final numerical quantities and costs come strictly from the Python calculation engines.
"""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable, Optional, Union

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field, ValidationError

from ai_tools import execute_allowed_tool, preview_quantity_calculation
from quantity_engine import ACTIVITIES

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
DEFAULT_FALLBACK_MODEL = "gemini-3.5-flash-lite"
DEFAULT_DAILY_LIMIT = 100
DEFAULT_MAX_OUTPUT_TOKENS = 4096

ENGINEERING_WARNING = (
    "Advisory AI Output Only: Gemini never computes or approves final engineering dimensions, "
    "quantities, or costs. All final quantities and estimates are calculated strictly by the "
    "verified Python IS 1200 & Rate Analysis engines and require qualified civil engineer approval."
)

_PLACEHOLDER_VALUES = {
    "",
    "paste_your_actual_api_key_here",
    "your_gemini_api_key_here",
    "your_actual_api_key",
    "changeme",
}

# Field specification metadata used for structured extraction & missing-input checks.
ACTIVITY_FIELD_SCHEMA: dict[str, dict[str, Any]] = {
    "site_clearance": {
        "method_field": "",
        "default_method": "",
        "fields": [
            ("nos", "Nos", 1.0),
            ("length", "Length (m)", None),
            ("breadth", "Breadth (m)", None),
            ("extra_margin", "Working margin (m)", 0.0),
        ],
        "supports_openings": False,
    },
    "earthwork_excavation": {
        "method_field": "method",
        "default_method": "standard",
        "fields": [
            ("nos", "Nos", 1.0),
            ("length", "Length (m)", None),
            ("breadth", "Breadth (m)", None),
            ("depth", "Excavation depth (m)", None),
            ("trench_width", "Trench width (m)", None),
            ("n_long", "Long wall count", None),
            ("long_cc", "Long wall C/C (m)", None),
            ("n_short", "Short wall count", None),
            ("short_cc", "Short wall C/C (m)", None),
            ("total_centre_length", "Total centre-line length (m)", None),
            ("t_junctions", "T-junctions", 0.0),
            ("cross_junctions", "Cross-junctions", 0.0),
        ],
        "supports_openings": False,
    },
    "pcc": {
        "method_field": "method",
        "default_method": "standard",
        "fields": [
            ("nos", "Nos", 1.0),
            ("length", "Length (m)", None),
            ("breadth", "Breadth (m)", None),
            ("thickness", "PCC thickness (m)", None),
            ("trench_width", "PCC bed width (m)", None),
            ("n_long", "Long wall count", None),
            ("long_cc", "Long wall C/C (m)", None),
            ("n_short", "Short wall count", None),
            ("short_cc", "Short wall C/C (m)", None),
            ("total_centre_length", "Total centre-line length (m)", None),
            ("t_junctions", "T-junctions", 0.0),
            ("cross_junctions", "Cross-junctions", 0.0),
        ],
        "supports_openings": False,
    },
    "rcc_footings": {
        "method_field": "mode",
        "default_method": "rectangular",
        "fields": [
            ("nos", "Number of footings", 1.0),
            ("length", "Base length L1 (m)", None),
            ("breadth", "Base breadth B1 (m)", None),
            ("depth", "Pad depth d1 (m)", None),
            ("top_length", "Top pedestal L2 (m)", None),
            ("top_breadth", "Top pedestal B2 (m)", None),
            ("slope_depth", "Slope height d2 (m)", None),
        ],
        "supports_openings": False,
    },
    "rcc_columns": {
        "method_field": "shape",
        "default_method": "rectangular",
        "fields": [
            ("nos", "Number of columns", 1.0),
            ("breadth", "Column width b (m)", None),
            ("depth", "Column depth D (m)", None),
            ("height", "Column height H (m)", None),
            ("diameter", "Column diameter (m)", None),
        ],
        "supports_openings": False,
    },
    "rcc_beams": {
        "method_field": "",
        "default_method": "",
        "fields": [
            ("nos", "Number of beams", 1.0),
            ("clear_span", "Clear span L (m)", None),
            ("breadth", "Beam width b (m)", None),
            ("rib_depth", "Rib depth below slab (m)", None),
        ],
        "supports_openings": False,
    },
    "rcc_slabs": {
        "method_field": "",
        "default_method": "",
        "fields": [
            ("nos", "Number of slabs", 1.0),
            ("length", "Length (m)", None),
            ("breadth", "Breadth (m)", None),
            ("thickness", "Slab thickness (m)", None),
        ],
        "supports_openings": True,
    },
    "reinforcement": {
        "method_field": "mode",
        "default_method": "bar_length",
        "fields": [
            ("nos", "Number of bars", 1.0),
            ("diameter_mm", "Bar diameter (mm)", None),
            ("bar_length_m", "Bar length (m)", None),
            ("rcc_volume_m3", "RCC volume (m3)", None),
            ("steel_kg_per_m3", "Steel ratio (kg/m3)", None),
        ],
        "supports_openings": False,
    },
    "brick_masonry": {
        "method_field": "method",
        "default_method": "standard",
        "fields": [
            ("nos", "Number of walls", 1.0),
            ("length", "Wall length (m)", None),
            ("wall_thickness", "Wall thickness (m)", None),
            ("height", "Wall height (m)", None),
            ("n_long", "Long wall count", None),
            ("long_cc", "Long wall C/C (m)", None),
            ("n_short", "Short wall count", None),
            ("short_cc", "Short wall C/C (m)", None),
            ("total_centre_length", "Total centre-line length (m)", None),
            ("t_junctions", "T-junctions", 0.0),
            ("cross_junctions", "Cross-junctions", 0.0),
        ],
        "supports_openings": True,
    },
    "plastering": {
        "method_field": "",
        "default_method": "",
        "fields": [
            ("wall_nos", "Wall count", 1.0),
            ("wall_length", "Wall length (m)", None),
            ("wall_height", "Wall height (m)", None),
            ("faces", "Wall faces (1 or 2)", 2.0),
            ("ceiling_nos", "Ceiling count", 0.0),
            ("ceiling_length", "Ceiling length (m)", None),
            ("ceiling_breadth", "Ceiling breadth (m)", None),
            ("reveal_width", "Reveal width (m)", 0.0),
        ],
        "supports_openings": True,
    },
    "flooring": {
        "method_field": "mode",
        "default_method": "floor_area",
        "fields": [
            ("nos", "Number of rooms", 1.0),
            ("length", "Room length (m)", None),
            ("breadth", "Room breadth (m)", None),
            ("deduct_area", "Deduct area (m2)", 0.0),
            ("door_deduction_width", "Door width deduction (m)", 0.0),
            ("skirting_height", "Skirting height (m)", None),
        ],
        "supports_openings": False,
    },
    "painting": {
        "method_field": "mode",
        "default_method": "wall_ceiling",
        "fields": [
            ("nos", "Nos", 1.0),
            ("length", "Length / Width (m)", None),
            ("height", "Height / Breadth (m)", None),
            ("faces", "Faces (1 or 2)", 1.0),
            ("factor", "IS 1200 Part 15 factor", 1.0),
        ],
        "supports_openings": True,
    },
    "doors_windows": {
        "method_field": "mode",
        "default_method": "shutter_area",
        "fields": [
            ("nos", "Number of units", 1.0),
            ("width", "Opening width (m)", None),
            ("height", "Opening height (m)", None),
            ("frame_width", "Frame width (m)", None),
            ("frame_thickness", "Frame thickness (m)", None),
            ("horn_allowance", "Horn allowance (m)", 0.0),
        ],
        "supports_openings": False,
    },
}


@dataclass(frozen=True)
class GeminiConfig:
    api_key: str
    model: str
    daily_limit: int
    max_output_tokens: int
    fallback_model: str = DEFAULT_FALLBACK_MODEL

    @property
    def is_configured(self) -> bool:
        cleaned = self.api_key.strip()
        return bool(cleaned) and cleaned.lower() not in _PLACEHOLDER_VALUES


class ExplainableReplySchema(BaseModel):
    answer: str = Field(description="Clear technical response in markdown/plain text.")
    information_used: Union[list[str], str] = Field(default_factory=list)
    assumptions_made: Union[list[str], str] = Field(default_factory=list)
    reasoning: Union[str, list[str]] = Field(default="")
    missing_information_and_uncertainty: Union[list[str], str] = Field(default_factory=list)


class ExtractedOpeningSchema(BaseModel):
    label: str = Field(default="Opening")
    nos: float = Field(default=1.0)
    width: Optional[float] = Field(default=None)
    height: Optional[float] = Field(default=None)


class ExtractedFieldSchema(BaseModel):
    name: str
    value: Optional[float] = Field(default=None)


class ExtractedActivitySchema(BaseModel):
    activity_key: str
    boq_description: str
    method_value: str = Field(default="")
    fields: list[ExtractedFieldSchema] = Field(default_factory=list)
    openings: list[ExtractedOpeningSchema] = Field(default_factory=list)
    missing_inputs: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    reasoning: str = Field(default="")


class BuildingExtractionSchema(BaseModel):
    summary: str = Field(description="Summary of the user's building description.")
    proposed_items: list[ExtractedActivitySchema] = Field(default_factory=list)
    overall_missing_information: list[str] = Field(default_factory=list)
    overall_assumptions: list[str] = Field(default_factory=list)
    reasoning: str = Field(default="")


class DrawingPlanExtractionSchema(BuildingExtractionSchema):
    building_footprint_area_m2: Optional[float] = Field(default=None)
    floors_detected: Optional[int] = Field(default=None)
    rooms_detected: list[str] = Field(default_factory=list)
    drawing_scale_note: str = Field(default="")


def sanitize_error_message(message: str, api_key: Optional[str] = None) -> str:
    """Ensure raw API keys are never leaked inside error messages or logs."""
    cleaned = str(message or "Unknown error")
    if api_key and len(api_key.strip()) >= 6:
        cleaned = cleaned.replace(api_key.strip(), "[REDACTED]")
    return cleaned


def load_gemini_config(env_path: Optional[Path] = None, override_env: bool = True) -> GeminiConfig:
    """Load configuration from .env and process environment without exposing keys."""
    dotenv_file = Path(env_path) if env_path else (BASE_DIR / ".env")
    if dotenv_file.exists():
        load_dotenv(dotenv_path=dotenv_file, override=override_env)

    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    model = (os.environ.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    fallback_model = (os.environ.get("GEMINI_FALLBACK_MODEL") or DEFAULT_FALLBACK_MODEL).strip()

    try:
        daily_limit = max(1, int(os.environ.get("GEMINI_DAILY_LIMIT", str(DEFAULT_DAILY_LIMIT))))
    except ValueError:
        daily_limit = DEFAULT_DAILY_LIMIT

    try:
        max_tokens = max(64, int(os.environ.get("GEMINI_MAX_OUTPUT_TOKENS", str(DEFAULT_MAX_OUTPUT_TOKENS))))
    except ValueError:
        max_tokens = DEFAULT_MAX_OUTPUT_TOKENS

    return GeminiConfig(
        api_key=api_key,
        model=model,
        daily_limit=daily_limit,
        max_output_tokens=max_tokens,
        fallback_model=fallback_model,
    )


def create_gemini_client(api_key: str) -> genai.Client:
    """Create a Google Gen AI SDK client for the supplied API key."""
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=15000))


def _map_api_error(exc: Exception, cfg: GeminiConfig) -> dict:
    if isinstance(exc, genai_errors.APIError):
        status_code = getattr(exc, "code", None)
        safe_msg = sanitize_error_message(getattr(exc, "message", str(exc)), cfg.api_key)
        if status_code in (401, 403) or (status_code == 400 and "api key" in safe_msg.lower()):
            err_code = "INVALID_API_KEY_OR_AUTH"
        elif status_code == 400:
            err_code = "BAD_REQUEST"
        elif status_code == 404:
            err_code = "MODEL_NOT_FOUND"
        elif status_code == 429:
            err_code = "RATE_LIMIT_EXCEEDED"
        elif status_code in (503, 504):
            err_code = "SERVICE_UNAVAILABLE"
        else:
            err_code = "GEMINI_API_ERROR"
        return {
            "ok": False,
            "model": cfg.model,
            "error_code": err_code,
            "message": f"Gemini API error ({status_code or 'unknown'}): {safe_msg}",
        }
    safe_msg = sanitize_error_message(str(exc), cfg.api_key)
    return {
        "ok": False,
        "model": cfg.model,
        "error_code": "CONNECTION_ERROR",
        "message": f"Could not reach Gemini API: {safe_msg}",
    }


def _strip_json_fences(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _build_gemini_tools() -> types.Tool:
    """Declare the strictly allowlisted application functions exposed to Gemini."""
    return types.Tool(
        function_declarations=[
            types.FunctionDeclaration(
                name="get_project_info",
                description="Retrieve verified project metadata, floors, total built-up area, and configurable markup/GST percentages.",
                parameters_json_schema={"type": "object", "properties": {}, "required": []},
            ),
            types.FunctionDeclaration(
                name="get_boq_summary",
                description="Retrieve verified BOQ totals, Measured/Provisional/Lump-Sum subtotals, cost/m2, top cost drivers, and line items.",
                parameters_json_schema={"type": "object", "properties": {}, "required": []},
            ),
            types.FunctionDeclaration(
                name="get_measurement_breakdown",
                description="Retrieve IS 1200 Measurement Book rows, formulas, deductions, and items lacking detailed MB rows.",
                parameters_json_schema={
                    "type": "object",
                    "properties": {
                        "item_id": {
                            "type": "integer",
                            "description": "Optional specific BOQ item ID; omit to retrieve all items.",
                        }
                    },
                },
            ),
            types.FunctionDeclaration(
                name="get_material_and_labour_requirements",
                description="Calculate aggregated cement bags, sand m3, aggregate m3, steel kg/tonnes, bricks, labour days, and equipment hours across rate-analysed BOQ items.",
                parameters_json_schema={"type": "object", "properties": {}, "required": []},
            ),
            types.FunctionDeclaration(
                name="compare_local_vs_sor_rates",
                description="Compare Local Market Rates vs. SOR Rates across rate-analysed BOQ items and report variances and demo-rate flags.",
                parameters_json_schema={"type": "object", "properties": {}, "required": []},
            ),
            types.FunctionDeclaration(
                name="preview_quantity_calculation",
                description="Run the verified Python IS 1200 calculation engine on explicit dimensions to preview quantities without saving.",
                parameters_json_schema={
                    "type": "object",
                    "properties": {
                        "activity_key": {
                            "type": "string",
                            "description": f"One of: {', '.join(ACTIVITIES.keys())}",
                        },
                        "params": {
                            "type": "object",
                            "description": "Explicit dimensions and method/mode keys for the activity.",
                        },
                    },
                    "required": ["activity_key", "params"],
                },
            ),
            types.FunctionDeclaration(
                name="get_bim_vastu_and_services_context",
                description="Retrieve verified AI BIM VISION site survey, Indian/Telugu Vastu findings, plinth/carpet/FAR metrics, and Water/Electrical/Sewage/Stormwater schedules.",
                parameters_json_schema={"type": "object", "properties": {}, "required": []},
            ),
        ]
    )


def _generate_with_resilience(client, cfg: GeminiConfig, contents: Any, gen_config: types.GenerateContentConfig) -> tuple[Any, str]:
    """Call generate_content with transient 503/504 & timeout retry across healthy fallback models."""
    candidates = [cfg.model]
    for alt in (cfg.fallback_model, "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"):
        if alt and alt not in candidates:
            candidates.append(alt)

    last_exc = None
    for idx, model_name in enumerate(candidates):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=gen_config,
            )
            return response, model_name
        except genai_errors.APIError as exc:
            last_exc = exc
            if getattr(exc, "code", None) in (503, 504) and idx + 1 < len(candidates):
                time.sleep(0.15)
                continue
            raise
        except Exception as exc:
            last_exc = exc
            is_timeout = (
                isinstance(exc, TimeoutError)
                or "timeout" in type(exc).__name__.lower()
                or "timed out" in str(exc).lower()
            )
            if is_timeout and idx + 1 < len(candidates):
                time.sleep(0.15)
                continue
            raise
    raise last_exc


def test_gemini_connection(
    config: Optional[GeminiConfig] = None,
    client_factory: Optional[Callable[[str], object]] = None,
) -> dict:
    """Verify Gemini API connectivity and model availability without leaking secrets."""
    cfg = config or load_gemini_config()
    if not cfg.is_configured:
        return {
            "ok": False,
            "model": cfg.model,
            "error_code": "MISSING_API_KEY",
            "message": (
                "GEMINI_API_KEY is not configured. Set it in your local .env file "
                "(or in your host environment variables such as Railway Variables) and retry."
            ),
            "reply_preview": "",
        }

    factory = client_factory or create_gemini_client
    try:
        client = factory(cfg.api_key)
        response = client.models.generate_content(
            model=cfg.model,
            contents="Respond with exactly: GEMINI_CONNECTION_OK",
            config=types.GenerateContentConfig(
                max_output_tokens=128,
                temperature=0.0,
            ),
        )
        reply_text = (getattr(response, "text", None) or "").strip()
        if not reply_text:
            return {
                "ok": False,
                "model": cfg.model,
                "error_code": "EMPTY_RESPONSE",
                "message": "Gemini returned an empty response.",
                "reply_preview": "",
            }
        return {
            "ok": True,
            "model": cfg.model,
            "error_code": None,
            "message": "Gemini API connection successful.",
            "reply_preview": reply_text[:120],
        }
    except Exception as exc:
        err = _map_api_error(exc, cfg)
        err["reply_preview"] = ""
        return err


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _parse_explainable_payload(raw_text: str, tools_called: list[dict]) -> dict:
    """Parse Gemini's structured Explainable AI JSON, falling back cleanly if plain text."""
    cleaned = _strip_json_fences(raw_text)
    if not cleaned.startswith("{") and "{" in cleaned and "}" in cleaned:
        cleaned = cleaned[cleaned.find("{") : cleaned.rfind("}") + 1]

    parsed: dict[str, Any] | None = None
    try:
        candidate = json.loads(cleaned)
        if isinstance(candidate, dict) and "answer" in candidate:
            validated = ExplainableReplySchema(**candidate)
            reasoning_val = validated.reasoning
            if isinstance(reasoning_val, list):
                reasoning_val = " ".join(str(x).strip() for x in reasoning_val if str(x).strip())
            parsed = {
                "answer": str(validated.answer).strip(),
                "information_used": _as_list(validated.information_used),
                "assumptions_made": _as_list(validated.assumptions_made),
                "reasoning": reasoning_val.strip(),
                "missing_information_and_uncertainty": _as_list(validated.missing_information_and_uncertainty),
            }
    except (json.JSONDecodeError, ValidationError, TypeError):
        parsed = None

    if parsed is None:
        # Handle partially truncated JSON gracefully without showing raw JSON braces to the user.
        display_answer = raw_text.strip()
        match = re.search(r'"answer"\s*:\s*"((?:[^"\\]|\\.)*)', cleaned, flags=re.DOTALL)
        if match:
            try:
                display_answer = json.loads('"' + match.group(1) + '"')
            except Exception:
                display_answer = match.group(1).replace("\\n", "\n")
        parsed = {
            "answer": display_answer,
            "information_used": [],
            "assumptions_made": ["Response returned in narrative form; verify against project BOQ tables."],
            "reasoning": "Generated from verified project data retrieved during the request.",
            "missing_information_and_uncertainty": [
                "Verify whether all BOQ items have detailed Measurement Book rows and local/SOR rates."
            ],
        }

    tool_notes = [
        f"{t['name']}({json.dumps(t['args']) if t['args'] else ''})"
        for t in tools_called
    ]
    combined_info = list(dict.fromkeys(tool_notes + list(parsed.get("information_used") or [])))
    if not combined_info:
        combined_info = ["General civil engineering / IS 1200 estimation knowledge (no project records queried)."]
    parsed["information_used"] = combined_info
    parsed["engineering_warning"] = ENGINEERING_WARNING
    return parsed


def ask_construction_assistant(
    project,
    user_prompt: str,
    mode: str = "chat",
    history: Optional[list[dict]] = None,
    usage_count_today: int = 0,
    config: Optional[GeminiConfig] = None,
    client_factory: Optional[Callable[[str], object]] = None,
) -> dict:
    """Run an Explainable AI assistant turn with allowlisted Gemini function calling."""
    prompt_text = (user_prompt or "").strip()
    if not prompt_text:
        return {
            "ok": False,
            "error_code": "EMPTY_PROMPT",
            "message": "Enter a question or select an analysis action first.",
        }

    cfg = config or load_gemini_config()
    if not cfg.is_configured:
        return {
            "ok": False,
            "model": cfg.model,
            "error_code": "MISSING_API_KEY",
            "message": "GEMINI_API_KEY is missing or still set to a placeholder (set it in local .env or deployment environment variables such as Railway Variables).",
        }

    if usage_count_today >= cfg.daily_limit:
        return {
            "ok": False,
            "model": cfg.model,
            "error_code": "USAGE_LIMIT_EXCEEDED",
            "message": f"Daily Gemini usage limit ({cfg.daily_limit} requests/day) reached. Try again tomorrow or raise GEMINI_DAILY_LIMIT in .env.",
        }

    system_instruction = (
        "You are an Explainable Civil Engineering & Quantity Surveying AI Assistant inside BuildCost.\n"
        f"Active project: #{project.id} '{project.name}'.\n"
        "STRICT RULES:\n"
        "1. Use the provided function tools to fetch ACTUAL project metadata, BOQ totals, Measurement Book rows, "
        "material/labour requirements, and Local vs. SOR comparisons whenever discussing the user's project.\n"
        "2. If asked to compute a quantity from dimensions, call preview_quantity_calculation instead of doing math in your head.\n"
        "3. NEVER invent missing building dimensions or final BOQ numbers. If dimensions, MB rows, or rate analyses are missing, "
        "explicitly report them in missing_information_and_uncertainty.\n"
        "4. Clearly separate verified SQLite/Python calculations from advisory AI suggestions.\n"
        "5. Output ONLY valid JSON (no markdown code fence outside JSON) matching these exact keys:\n"
        '{"answer": "...", "information_used": ["..."], "assumptions_made": ["..."], '
        '"reasoning": "...", "missing_information_and_uncertainty": ["..."]}.'
    )

    contents: list[Any] = []
    for turn in (history or [])[-4:]:
        if turn.get("user_prompt"):
            contents.append(types.Content(role="user", parts=[types.Part.from_text(text=turn["user_prompt"])]))
        if turn.get("assistant_summary"):
            contents.append(types.Content(role="model", parts=[types.Part.from_text(text=turn["assistant_summary"])]))

    mode_prefix = {
        "cost_analysis": "[COST ANALYSIS REQUEST] ",
        "summary": "[PROJECT TECHNICAL SUMMARY REQUEST] ",
        "audit": "[MISSING DATA & UNCERTAINTY AUDIT] ",
    }.get(mode, "")
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=mode_prefix + prompt_text)]))

    tools_called: list[dict] = []
    factory = client_factory or create_gemini_client
    try:
        client = factory(cfg.api_key)
        gen_config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=[_build_gemini_tools()],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            max_output_tokens=cfg.max_output_tokens,
            temperature=0.2,
        )

        response = None
        active_model = cfg.model
        for _ in range(5):
            response, active_model = _generate_with_resilience(client, cfg, contents, gen_config)
            fcalls = getattr(response, "function_calls", None) or []
            if not fcalls:
                break

            candidates = getattr(response, "candidates", None) or []
            if candidates and getattr(candidates[0], "content", None):
                contents.append(candidates[0].content)

            tool_parts = []
            for fc in fcalls:
                fname = getattr(fc, "name", "")
                fargs = dict(getattr(fc, "args", None) or {})
                tool_result = execute_allowed_tool(project, fname, fargs)
                tools_called.append({"name": fname, "args": fargs})
                tool_parts.append(
                    types.Part.from_function_response(
                        name=fname,
                        response={"result": tool_result},
                    )
                )
            contents.append(types.Content(role="user", parts=tool_parts))

        raw_text = (getattr(response, "text", None) or "").strip()
        if not raw_text:
            return {
                "ok": False,
                "model": cfg.model,
                "error_code": "EMPTY_RESPONSE",
                "message": "Gemini returned an empty response.",
            }

        explainable = _parse_explainable_payload(raw_text, tools_called)
        return {
            "ok": True,
            "model": active_model,
            "tools_called": tools_called,
            "reply": explainable,
        }
    except Exception as exc:
        return _map_api_error(exc, cfg)


def prune_satisfied_missing_inputs(normalized_fields: list[dict], missing_inputs: list[str]) -> list[str]:
    """Strip field-name warnings when a populated/default value satisfies the Python engine."""
    populated_tokens = set()
    for f in normalized_fields or []:
        if f.get("value") is not None:
            name = str(f.get("name") or "").lower()
            label = str(f.get("label") or "").lower()
            if name:
                populated_tokens.add(name)
                populated_tokens.add(name.replace("_", " "))
            if label:
                populated_tokens.add(label)
    return [m for m in (missing_inputs or []) if str(m).strip().lower() not in populated_tokens]


def _normalize_extracted_item(raw_item: dict) -> dict | None:
    """Validate and enrich an AI-extracted item against Python quantity_engine rules."""
    activity_key = str(raw_item.get("activity_key") or "").strip()
    if activity_key not in ACTIVITY_FIELD_SCHEMA:
        return None

    schema_spec = ACTIVITY_FIELD_SCHEMA[activity_key]
    raw_fields = {f["name"]: f.get("value") for f in (raw_item.get("fields") or []) if f.get("name")}

    method_field = schema_spec["method_field"]
    method_value = str(raw_item.get("method_value") or schema_spec["default_method"]).strip()
    if method_field and not method_value:
        method_value = schema_spec["default_method"]

    normalized_fields = []
    preview_params: dict[str, Any] = {}
    if method_field:
        preview_params[method_field] = method_value

    for fname, label, default_val in schema_spec["fields"]:
        val = raw_fields.get(fname)
        if val is None and default_val is not None:
            val = default_val
        normalized_fields.append({"name": fname, "label": label, "value": val})
        if val is not None:
            preview_params[fname] = val

    openings_out = []
    if schema_spec["supports_openings"]:
        for idx, op in enumerate(raw_item.get("openings") or [], start=1):
            openings_out.append(
                {
                    "label": str(op.get("label") or f"Opening #{idx}"),
                    "nos": op.get("nos") if op.get("nos") is not None else 1.0,
                    "width": op.get("width"),
                    "height": op.get("height"),
                }
            )
        if openings_out:
            preview_params["openings"] = openings_out
            preview_params["cutouts"] = openings_out

    # Cross-check with deterministic Python engine to guarantee no missing required dimension slips through.
    missing_inputs = list(raw_item.get("missing_inputs") or [])
    python_preview = preview_quantity_calculation(activity_key, preview_params)
    if "error" in python_preview:
        err_msg = python_preview["error"]
        if err_msg not in missing_inputs:
            missing_inputs.append(err_msg)
        preview_summary = ""
    else:
        preview_summary = python_preview.get("summary_formula", "")
        missing_inputs = prune_satisfied_missing_inputs(normalized_fields, missing_inputs)

    return {
        "activity_key": activity_key,
        "activity_name": ACTIVITIES[activity_key]["name"],
        "unit": ACTIVITIES[activity_key]["default_unit"],
        "is_code": ACTIVITIES[activity_key]["is_code"],
        "boq_description": (raw_item.get("boq_description") or ACTIVITIES[activity_key]["name"])[:200],
        "method_field": method_field,
        "method_value": method_value,
        "fields": normalized_fields,
        "supports_openings": schema_spec["supports_openings"],
        "openings": openings_out,
        "missing_inputs": missing_inputs,
        "assumptions": list(raw_item.get("assumptions") or []),
        "reasoning": str(raw_item.get("reasoning") or ""),
        "ready_for_python_engine": "error" not in python_preview,
        "python_preview_summary": preview_summary,
    }


def extract_building_requirements(
    description_text: str,
    usage_count_today: int = 0,
    config: Optional[GeminiConfig] = None,
    client_factory: Optional[Callable[[str], object]] = None,
) -> dict:
    """Extract structured measurement inputs from natural-language text for engineer approval."""
    text_in = (description_text or "").strip()
    if not text_in:
        return {
            "ok": False,
            "error_code": "EMPTY_PROMPT",
            "message": "Describe the building or construction items to extract.",
        }

    cfg = config or load_gemini_config()
    if not cfg.is_configured:
        return {
            "ok": False,
            "model": cfg.model,
            "error_code": "MISSING_API_KEY",
            "message": "GEMINI_API_KEY is missing or still set to a placeholder (set it in local .env or deployment environment variables such as Railway Variables).",
        }

    if usage_count_today >= cfg.daily_limit:
        return {
            "ok": False,
            "model": cfg.model,
            "error_code": "USAGE_LIMIT_EXCEEDED",
            "message": f"Daily Gemini usage limit ({cfg.daily_limit} requests/day) reached.",
        }

    activity_guide = "\n".join(
        f"- {k}: method_field='{spec['method_field']}' default='{spec['default_method']}' fields={[f[0] for f in spec['fields']]}"
        for k, spec in ACTIVITY_FIELD_SCHEMA.items()
    )
    system_instruction = (
        "You extract structured civil engineering measurement parameters from natural-language text.\n"
        "CRITICAL SAFETY RULES:\n"
        "1. NEVER invent, guess, or assume missing dimensions (such as slab thickness, wall thickness, wall height, footing depth, bar diameter).\n"
        "2. If a dimension is NOT explicitly stated by the user, set its field value to null and list it clearly in missing_inputs.\n"
        "3. Use ONLY these exact activity_key values and field names:\n"
        f"{activity_guide}\n"
        "4. Output strict JSON matching the schema."
    )

    factory = client_factory or create_gemini_client
    try:
        client = factory(cfg.api_key)
        gen_config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=BuildingExtractionSchema,
            max_output_tokens=cfg.max_output_tokens,
            temperature=0.1,
        )
        response, active_model = _generate_with_resilience(client, cfg, text_in, gen_config)
        raw_text = _strip_json_fences(getattr(response, "text", None) or "")
        if not raw_text:
            return {
                "ok": False,
                "model": cfg.model,
                "error_code": "EMPTY_RESPONSE",
                "message": "Gemini returned an empty extraction response.",
            }

        try:
            parsed = BuildingExtractionSchema.model_validate_json(raw_text)
        except ValidationError as exc:
            return {
                "ok": False,
                "model": cfg.model,
                "error_code": "INVALID_AI_RESPONSE",
                "message": f"AI returned an invalid structured extraction format: {exc.errors()[0]['msg']}",
            }

        normalized_items = []
        for raw_item in parsed.proposed_items:
            norm = _normalize_extracted_item(raw_item.model_dump())
            if norm is not None:
                normalized_items.append(norm)

        if not normalized_items:
            return {
                "ok": False,
                "model": cfg.model,
                "error_code": "NO_RECOGNIZED_ACTIVITIES",
                "message": "No supported construction estimation activities could be extracted. Please specify dimensions or element types (e.g., RCC slab, brick masonry, excavation).",
            }

        return {
            "ok": True,
            "model": active_model,
            "extraction": {
                "summary": parsed.summary,
                "proposed_items": normalized_items,
                "information_used": [f"User requirement text ({len(text_in)} chars)"],
                "assumptions_made": parsed.overall_assumptions,
                "reasoning": parsed.reasoning,
                "missing_information_and_uncertainty": parsed.overall_missing_information,
                "engineering_warning": ENGINEERING_WARNING,
            },
        }
    except Exception as exc:
        return _map_api_error(exc, cfg)


def extract_drawing_for_planning(
    file_bytes: bytes,
    mime_type: str,
    filename: str = "drawing",
    scale_hint: str = "",
    floor_hint: str = "",
    notes: str = "",
    usage_count_today: int = 0,
    config: Optional[GeminiConfig] = None,
    client_factory: Optional[Callable[[str], object]] = None,
) -> dict:
    """Read an uploaded architectural/structural drawing image or PDF via Gemini Vision for engineer review."""
    if not file_bytes:
        return {
            "ok": False,
            "error_code": "EMPTY_FILE",
            "message": "Drawing file is empty.",
        }

    cfg = config or load_gemini_config()
    if not cfg.is_configured:
        return {
            "ok": False,
            "model": cfg.model,
            "error_code": "MISSING_API_KEY",
            "message": "GEMINI_API_KEY is missing or still set to a placeholder (set it in local .env or deployment environment variables such as Railway Variables).",
        }

    if usage_count_today >= cfg.daily_limit:
        return {
            "ok": False,
            "model": cfg.model,
            "error_code": "USAGE_LIMIT_EXCEEDED",
            "message": f"Daily Gemini usage limit ({cfg.daily_limit} requests/day) reached.",
        }

    activity_guide = "\n".join(
        f"- {k}: method_field='{spec['method_field']}' default='{spec['default_method']}' fields={[f[0] for f in spec['fields']]}"
        for k, spec in ACTIVITY_FIELD_SCHEMA.items()
    )
    system_instruction = (
        "You are a civil engineering drawing-takeoff assistant reading a floor plan / structural drawing (image or PDF).\n"
        "CRITICAL ENGINEERING SAFETY RULES:\n"
        "1. Read ONLY visible dimensions, room labels, grid spans, wall lengths, column counts/sizes, door/window marks, "
        "and storey labels shown in the drawing or user hints.\n"
        "2. NEVER invent or silently assume missing 3rd-dimension values (such as slab thickness, wall thickness, storey height, "
        "footing pad depth, excavation depth, or steel reinforcement ratio). Set unreadable/missing values to null and report "
        "every missing input explicitly in missing_inputs and overall_missing_information.\n"
        "3. Cover logical construction phases from substructure to finishes wherever visible in the plan "
        "(e.g. site_clearance, earthwork_excavation, pcc, rcc_footings, rcc_columns, rcc_beams, rcc_slabs, "
        "reinforcement, brick_masonry, plastering, flooring, doors_windows, painting).\n"
        "4. Use ONLY these exact activity_key values and field names:\n"
        f"{activity_guide}\n"
        "5. Convert feet/inches or millimetres to metres when explicit units/scale are visible and explain conversions in assumptions.\n"
        "6. Output strict JSON matching DrawingPlanExtractionSchema."
    )

    hint_parts = [f"Filename: {filename}"]
    if floor_hint.strip():
        hint_parts.append(f"Engineer floor/storeys hint: {floor_hint.strip()}")
    if scale_hint.strip():
        hint_parts.append(f"Scale / units hint: {scale_hint.strip()}")
    if notes.strip():
        hint_parts.append(f"Engineer notes: {notes.strip()}")
    prompt_text = (
        "Inspect this construction drawing and extract structured measurement items for planning & cost analysis.\n"
        + "\n".join(hint_parts)
    )

    factory = client_factory or create_gemini_client
    try:
        client = factory(cfg.api_key)
        gen_config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=DrawingPlanExtractionSchema,
            max_output_tokens=cfg.max_output_tokens,
            temperature=0.1,
        )
        contents = [
            types.Part.from_bytes(data=file_bytes, mime_type=mime_type),
            prompt_text,
        ]
        response, active_model = _generate_with_resilience(client, cfg, contents, gen_config)
        raw_text = _strip_json_fences(getattr(response, "text", None) or "")
        if not raw_text:
            return {
                "ok": False,
                "model": cfg.model,
                "error_code": "EMPTY_RESPONSE",
                "message": "Gemini returned an empty drawing analysis response.",
            }

        try:
            parsed = DrawingPlanExtractionSchema.model_validate_json(raw_text)
        except ValidationError as exc:
            return {
                "ok": False,
                "model": cfg.model,
                "error_code": "INVALID_AI_RESPONSE",
                "message": f"AI returned an invalid drawing extraction format: {exc.errors()[0]['msg']}",
            }

        normalized_items = []
        for raw_item in parsed.proposed_items:
            norm = _normalize_extracted_item(raw_item.model_dump())
            if norm is not None:
                normalized_items.append(norm)

        if not normalized_items:
            return {
                "ok": False,
                "model": cfg.model,
                "error_code": "NO_RECOGNIZED_ACTIVITIES",
                "message": "No construction elements could be extracted from this drawing. Add clearer scale/dimensions or try a higher-resolution floor plan.",
            }

        return {
            "ok": True,
            "model": active_model,
            "extraction": {
                "summary": parsed.summary,
                "building_footprint_area_m2": parsed.building_footprint_area_m2,
                "floors_detected": parsed.floors_detected,
                "rooms_detected": parsed.rooms_detected,
                "drawing_scale_note": parsed.drawing_scale_note,
                "proposed_items": normalized_items,
                "information_used": [
                    f"Uploaded drawing: {filename} ({mime_type}, {len(file_bytes):,} bytes)",
                    *(hint_parts[1:]),
                ],
                "assumptions_made": parsed.overall_assumptions,
                "reasoning": parsed.reasoning,
                "missing_information_and_uncertainty": parsed.overall_missing_information,
                "engineering_warning": ENGINEERING_WARNING,
            },
        }
    except Exception as exc:
        return _map_api_error(exc, cfg)


if __name__ == "__main__":
    status = test_gemini_connection()
    print(
        f"ok={status['ok']} model={status['model']} "
        f"error_code={status['error_code']} message={status['message']}"
    )
