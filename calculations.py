"""Pure validation and estimation calculation helpers for BuildCost."""

import math
from typing import Optional

ALLOWED_BUILDING_TYPES = ("Residential", "Commercial", "Institutional", "Mixed-Use")
ALLOWED_ITEM_TYPES = ("Measured", "Provisional", "Lump-Sum")
ALLOWED_CATEGORIES = (
    "Site Clearance",
    "Earthwork",
    "PCC",
    "RCC",
    "Steel",
    "Masonry",
    "Plastering",
    "Flooring",
    "Doors & Windows",
    "Painting",
    "Finishing",
    "MEP Allowance",
    "General",
)
ALLOWED_UNITS = ("m3", "m2", "m", "kg", "tonne", "no.", "LS", "unit")


def _clean_text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def safe_float(value, field: str, min_value: float = 0.0, max_value: Optional[float] = None) -> float:
    """Parse a finite float within [min_value, max_value], raising ValueError with a clear message."""
    raw = _clean_text(value)
    if not raw:
        raise ValueError(f"{field} is required.")
    try:
        number = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a valid number.")
    if math.isnan(number) or math.isinf(number):
        raise ValueError(f"{field} must be a finite number.")
    if number < min_value:
        if min_value == 0:
            raise ValueError(f"{field} must be a non-negative number.")
        raise ValueError(f"{field} must be at least {min_value}.")
    if max_value is not None and number > max_value:
        raise ValueError(f"{field} must not exceed {max_value}.")
    return number


def optional_float(value, field: str, min_value: float = 0.0, max_value: Optional[float] = None) -> Optional[float]:
    """Parse an optional float; returns None for blank input."""
    raw = _clean_text(value)
    if raw == "":
        return None
    return safe_float(raw, field, min_value=min_value, max_value=max_value)


def safe_int(value, field: str, min_value: int = 1, max_value: Optional[int] = None) -> int:
    """Parse an integer within [min_value, max_value] without silently truncating decimals."""
    raw = _clean_text(value)
    if not raw:
        raise ValueError(f"{field} is required.")
    try:
        number = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{field} must be a whole number.")
    if number < min_value:
        raise ValueError(f"{field} must be at least {min_value}.")
    if max_value is not None and number > max_value:
        raise ValueError(f"{field} must not exceed {max_value}.")
    return number


def safe_percentage(value, field: str, default: Optional[float] = None) -> float:
    """Parse a percentage between 0 and 100 inclusive."""
    raw = _clean_text(value)
    if raw == "" and default is not None:
        return float(default)
    return safe_float(raw, field, min_value=0.0, max_value=100.0)


def normalize_item_type(value: Optional[str]) -> str:
    """Normalize and validate item type against ALLOWED_ITEM_TYPES."""
    cleaned = _clean_text(value)
    if not cleaned:
        return "Measured"
    mapping = {
        "measured": "Measured",
        "measured quantity": "Measured",
        "provisional": "Provisional",
        "provisional sum": "Provisional",
        "provisional allowance": "Provisional",
        "lump-sum": "Lump-Sum",
        "lump sum": "Lump-Sum",
        "lumpsum": "Lump-Sum",
        "ls": "Lump-Sum",
    }
    normalized = mapping.get(cleaned.lower())
    if not normalized:
        allowed = ", ".join(ALLOWED_ITEM_TYPES)
        raise ValueError(f"Item type must be one of: {allowed}.")
    return normalized


def compute_item_quantity(
    item_type: str,
    direct_quantity=None,
    nos=None,
    length=None,
    breadth=None,
    depth=None,
) -> tuple[float, Optional[float], Optional[float], Optional[float], Optional[float]]:
    """Resolve item quantity from either measurement breakdown or direct quantity.

    For Measured items, if any dimension (length, breadth, depth) or nos is supplied,
    quantity = (nos or 1) * product(supplied dimensions).
    For Provisional and Lump-Sum items, breakdown dimensions are cleared and direct quantity is used.
    """
    normalized_type = normalize_item_type(item_type)

    if normalized_type != "Measured":
        # Provisional and Lump-Sum items use an allowance quantity directly rather than L x B x D.
        qty_raw = _clean_text(direct_quantity)
        if qty_raw == "" and normalized_type == "Lump-Sum":
            return 1.0, None, None, None, None
        qty = safe_float(direct_quantity, "Quantity", min_value=0.0)
        return round(qty, 4), None, None, None, None

    nos_val = optional_float(nos, "Nos", min_value=0.0)
    length_val = optional_float(length, "Length", min_value=0.0)
    breadth_val = optional_float(breadth, "Breadth", min_value=0.0)
    depth_val = optional_float(depth, "Depth / Height", min_value=0.0)

    has_dimensions = any(v is not None for v in (nos_val, length_val, breadth_val, depth_val))
    if has_dimensions:
        qty = nos_val if nos_val is not None else 1.0
        for dim in (length_val, breadth_val, depth_val):
            if dim is not None:
                qty *= dim
        return round(qty, 4), nos_val, length_val, breadth_val, depth_val

    qty = safe_float(direct_quantity, "Quantity", min_value=0.0)
    return round(qty, 4), None, None, None, None


def format_measurement_breakdown(
    nos: Optional[float],
    length: Optional[float],
    breadth: Optional[float],
    depth: Optional[float],
) -> str:
    """Format stored measurement factors into a human-readable string like '2 × 12 × 0.23 × 3'."""
    factors = []
    if nos is not None:
        factors.append(f"{round(nos, 4):g}")
    for dim in (length, breadth, depth):
        if dim is not None:
            factors.append(f"{round(dim, 4):g}")
    if not factors:
        return ""
    if len(factors) == 1 and nos is not None:
        return f"{round(nos, 4):g} no."
    return " × ".join(factors)


def calculate_total_built_up_area(area_per_floor: float, floors: int) -> float:
    """Calculate total built-up area = area per floor x number of floors."""
    return round(float(area_per_floor or 0.0) * int(floors or 0), 4)


def calculate_project_totals(project) -> dict:
    """Compute item-type subtotals, configurable markups, GST, grand total, and cost per m2."""
    measured_total = 0.0
    provisional_total = 0.0
    lump_sum_total = 0.0

    for item in project.items:
        item_type = getattr(item, "item_type", None) or "Measured"
        amt = float(item.amount or 0.0)
        if item_type == "Provisional":
            provisional_total += amt
        elif item_type == "Lump-Sum":
            lump_sum_total += amt
        else:
            measured_total += amt

    measured_total = round(measured_total, 2)
    provisional_total = round(provisional_total, 2)
    lump_sum_total = round(lump_sum_total, 2)
    subtotal = round(measured_total + provisional_total + lump_sum_total, 2)

    contingency_pct = float(getattr(project, "contingency_pct", 0.0) or 0.0)
    overhead_pct = float(getattr(project, "overhead_pct", 0.0) or 0.0)
    contractor_profit_pct = float(getattr(project, "contractor_profit_pct", 0.0) or 0.0)
    gst_pct = float(getattr(project, "gst_pct", 0.0) or 0.0)

    contingency = round(subtotal * (contingency_pct / 100.0), 2)
    overheads = round(subtotal * (overhead_pct / 100.0), 2)
    contractor_profit = round(subtotal * (contractor_profit_pct / 100.0), 2)
    pre_tax_total = round(subtotal + contingency + overheads + contractor_profit, 2)
    gst_amount = round(pre_tax_total * (gst_pct / 100.0), 2)
    grand_total = round(pre_tax_total + gst_amount, 2)

    area_per_floor = float(getattr(project, "built_up_area", 0.0) or 0.0)
    floors = int(getattr(project, "floors", 0) or 0)
    total_built_up_area = calculate_total_built_up_area(area_per_floor, floors)
    cost_per_sqm = round(grand_total / total_built_up_area, 2) if total_built_up_area > 0 else 0.0
    cost_per_sqm_pre_tax = round(pre_tax_total / total_built_up_area, 2) if total_built_up_area > 0 else 0.0

    return {
        "measured_total": measured_total,
        "provisional_total": provisional_total,
        "lump_sum_total": lump_sum_total,
        "subtotal": subtotal,
        "contingency_pct": contingency_pct,
        "contingency": contingency,
        "overhead_pct": overhead_pct,
        "overheads": overheads,
        "contractor_profit_pct": contractor_profit_pct,
        "contractor_profit": contractor_profit,
        # Keep overhead_profit key for any legacy template/caller compatibility.
        "overhead_profit": round(overheads + contractor_profit, 2),
        "pre_tax_total": pre_tax_total,
        "gst_pct": gst_pct,
        "gst_amount": gst_amount,
        "grand_total": grand_total,
        "area_per_floor": area_per_floor,
        "floors": floors,
        "total_built_up_area": total_built_up_area,
        "cost_per_sqm": cost_per_sqm,
        "cost_per_sqm_pre_tax": cost_per_sqm_pre_tax,
    }
