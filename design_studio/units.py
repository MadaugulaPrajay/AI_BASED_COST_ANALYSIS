"""Deterministic Imperial <-> Metric unit conversion helpers for AI BIM VISION."""

import math
from typing import Literal

from . import DesignStudioValidationError, build_module_descriptor

MODULE_INFO = build_module_descriptor(
    name="units",
    phase=1,
    milestone="Dual metric/imperial site & engineering unit conversions",
    status="active",
    summary="Exact SI <-> Imperial length and area conversions (ft/m and sqft/m2) with finite bounds checks.",
)

FT_TO_M = 0.3048
M_TO_FT = 1.0 / FT_TO_M
SQFT_TO_SQM = 0.09290304
SQM_TO_SQFT = 1.0 / SQFT_TO_SQM

ALLOWED_LINEAR_UNITS = ("ft", "m")
ALLOWED_AREA_UNITS = ("sqft", "m2")


def _validate_unit_value(value: float, label: str, *, allow_zero: bool = False) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise DesignStudioValidationError(f"{label} must be a valid number.") from exc
    if math.isnan(num) or math.isinf(num):
        raise DesignStudioValidationError(f"{label} must be finite.")
    if allow_zero:
        if num < 0:
            raise DesignStudioValidationError(f"{label} cannot be negative.")
    elif num <= 0:
        raise DesignStudioValidationError(f"{label} must be greater than zero.")
    return num


def normalize_linear_unit(unit: str) -> Literal["ft", "m"]:
    u = (unit or "").strip().lower()
    if u in ("ft", "feet", "foot"):
        return "ft"
    if u in ("m", "meter", "meters", "metre", "metres"):
        return "m"
    raise DesignStudioValidationError("Linear unit must be 'ft' or 'm'.")


def normalize_area_unit(unit: str) -> Literal["sqft", "m2"]:
    u = (unit or "").strip().lower().replace(" ", "")
    if u in ("sqft", "sq.ft", "ft2", "sft"):
        return "sqft"
    if u in ("m2", "sqm", "sq.m"):
        return "m2"
    raise DesignStudioValidationError("Area unit must be 'sqft' or 'm2'.")


def to_meters(value: float, unit: str, label: str = "Dimension", *, allow_zero: bool = False) -> float:
    num = _validate_unit_value(value, label, allow_zero=allow_zero)
    u = normalize_linear_unit(unit)
    return round(num * FT_TO_M if u == "ft" else num, 6)


def from_meters(value_m: float, target_unit: str, label: str = "Length (m)", *, allow_zero: bool = False) -> float:
    num = _validate_unit_value(value_m, label, allow_zero=allow_zero)
    u = normalize_linear_unit(target_unit)
    return round(num * M_TO_FT if u == "ft" else num, 4)


def to_sqm(value: float, unit: str, label: str = "Area", *, allow_zero: bool = False) -> float:
    num = _validate_unit_value(value, label, allow_zero=allow_zero)
    u = normalize_area_unit(unit)
    return round(num * SQFT_TO_SQM if u == "sqft" else num, 6)


def from_sqm(value_m2: float, target_unit: str, label: str = "Area (m2)", *, allow_zero: bool = False) -> float:
    num = _validate_unit_value(value_m2, label, allow_zero=allow_zero)
    u = normalize_area_unit(target_unit)
    return round(num * SQM_TO_SQFT if u == "sqft" else num, 4)


def format_dual_length(value_m: float) -> str:
    ft = from_meters(value_m, "ft", allow_zero=True)
    return f"{round(float(value_m), 3):g} m ({round(ft, 2):g} ft)"


def format_dual_area(value_m2: float) -> str:
    sqft = from_sqm(value_m2, "sqft", allow_zero=True)
    return f"{round(float(value_m2), 2):,.2f} m2 ({round(sqft, 2):,.2f} sq.ft)"
