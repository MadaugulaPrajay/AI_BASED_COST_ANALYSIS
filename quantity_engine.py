"""IS 1200 compliant Quantity Estimation Engine for 13 core residential construction activities.

Every calculation requires explicit user-supplied building dimensions (never inferred or invented)
and returns transparent measurement rows showing formulas, deductions, net quantities, units,
and the applicable IS 1200 measurement rule.
"""

import math
from typing import Iterable, Optional

from calculations import optional_float, safe_float, safe_int

ACTIVITIES = {
    "site_clearance": {
        "name": "Site Clearance",
        "category": "Site Clearance",
        "default_unit": "m2",
        "is_code": "IS 1200 (Part 1): Earthwork — Site clearance",
        "rule": "Measured in m² on plan over the cleared area (plus explicit working margin if specified).",
    },
    "earthwork_excavation": {
        "name": "Earthwork Excavation",
        "category": "Earthwork",
        "default_unit": "m3",
        "is_code": "IS 1200 (Part 1): Earthwork — Foundation trenches & pits",
        "rule": "Measured in m³ (L × B × D); Long-Wall/Short-Wall or Centre-Line methods supported for wall trenches.",
    },
    "pcc": {
        "name": "Plain Cement Concrete (PCC)",
        "category": "PCC",
        "default_unit": "m3",
        "is_code": "IS 1200 (Part 2): Concrete Works — Lean/PCC beds",
        "rule": "Measured in m³ (L × B × thickness) below footings or along wall trenches.",
    },
    "rcc_footings": {
        "name": "RCC Footings",
        "category": "RCC",
        "default_unit": "m3",
        "is_code": "IS 1200 (Part 2): Concrete Works — RCC footings",
        "rule": "Rectangular pad (L×B×D) or sloped frustum V = (d/3)(A1+A2+√(A1·A2)); steel volume not deducted.",
    },
    "rcc_columns": {
        "name": "RCC Columns",
        "category": "RCC",
        "default_unit": "m3",
        "is_code": "IS 1200 (Part 2): Concrete Works — RCC columns",
        "rule": "Measured in m³ between footing/floor top and beam/slab soffit to avoid junction double counting.",
    },
    "rcc_beams": {
        "name": "RCC Beams",
        "category": "RCC",
        "default_unit": "m3",
        "is_code": "IS 1200 (Part 2): Concrete Works — RCC beams",
        "rule": "Measured in m³ over clear span between column faces; rib depth taken below slab soffit.",
    },
    "rcc_slabs": {
        "name": "RCC Slabs",
        "category": "RCC",
        "default_unit": "m3",
        "is_code": "IS 1200 (Part 2): Concrete Works — RCC slabs",
        "rule": "Measured in m³ (L × B × thickness); cutouts > 0.10 m² (e.g., stair/duct wells) deducted.",
    },
    "reinforcement": {
        "name": "Reinforcement Steel",
        "category": "Steel",
        "default_unit": "kg",
        "is_code": "IS 1200 (Part 8): Steelwork — Bar reinforcement",
        "rule": "Measured by weight in kg using sectional unit weight (d²/162 kg/m) or explicit preliminary kg/m³ ratio.",
    },
    "brick_masonry": {
        "name": "Brick Masonry",
        "category": "Masonry",
        "default_unit": "m3",
        "is_code": "IS 1200 (Part 3): Brickwork — Masonry & deductions",
        "rule": "Walls > half-brick measured in m³; half-brick walls in m². Openings ≤ 0.10 m² are not deducted; > 0.10 m² deducted in full.",
    },
    "plastering": {
        "name": "Internal & External Plastering",
        "category": "Plastering",
        "default_unit": "m2",
        "is_code": "IS 1200 (Part 12): Plastering and Pointing",
        "rule": "Measured in m². Openings ≤ 0.50 m²: nil; 0.50–3.00 m²: one-face deduction; > 3.00 m²: both faces deducted + reveals added if specified.",
    },
    "flooring": {
        "name": "Flooring & Skirting",
        "category": "Flooring",
        "default_unit": "m2",
        "is_code": "IS 1200 (Part 11): Paving, Floor Finishes & Skirting",
        "rule": "Floor finishes measured net in m² between wall faces; skirting measured in running m or m² deducting door widths.",
    },
    "painting": {
        "name": "Painting & Finishing",
        "category": "Painting",
        "default_unit": "m2",
        "is_code": "IS 1200 (Part 15): Painting, Polishing & Varnishing",
        "rule": "Walls/ceilings measured in m² with IS 1200 Part 12 deduction rules; joinery/grills multiplied by IS 1200 Part 15 coefficients.",
    },
    "doors_windows": {
        "name": "Doors & Windows",
        "category": "Doors & Windows",
        "default_unit": "m2",
        "is_code": "IS 1200 (Part 9 / 10 / 21): Joinery & Metal Doors/Windows",
        "rule": "Shutters/openings measured in m² (W × H) or count (no.); timber frames measured in m³ along posts, head, and horns.",
    },
}

PAINTING_COEFFICIENTS = (
    (1.00, "1.00 — Plain surface / fully glazed one side"),
    (1.30, "1.30 — Panelled / framed door (each side)"),
    (1.14, "1.14 — Corrugated steel / asbestos sheet"),
    (1.20, "1.20 — Flush door (each side) / open grill"),
    (2.00, "2.00 — Flush / glazed joinery (both sides)"),
    (2.25, "2.25 — Panelled / battened door (both sides)"),
)


def _row(
    sub_description: str,
    method: str,
    computed_quantity: float,
    unit: str,
    formula_display: str,
    is_rule: str,
    is_deduction: bool = False,
    nos: Optional[float] = 1.0,
    length: Optional[float] = None,
    breadth: Optional[float] = None,
    depth: Optional[float] = None,
    multiplier: float = 1.0,
) -> dict:
    signed_qty = -abs(round(computed_quantity, 4)) if is_deduction else round(computed_quantity, 4)
    return {
        "sub_description": sub_description,
        "method": method,
        "is_deduction": is_deduction,
        "nos": nos,
        "length": length,
        "breadth": breadth,
        "depth": depth,
        "multiplier": round(multiplier, 4),
        "formula_display": formula_display,
        "computed_quantity": signed_qty,
        "unit": unit,
        "is_rule": is_rule,
    }


def _finalize(activity_key: str, rows: list[dict], unit: Optional[str] = None, extra_note: str = "") -> dict:
    meta = ACTIVITIES[activity_key]
    resolved_unit = unit or meta["default_unit"]
    gross = round(sum(r["computed_quantity"] for r in rows if not r["is_deduction"]), 4)
    deduction = round(sum(abs(r["computed_quantity"]) for r in rows if r["is_deduction"]), 4)
    net = round(gross - deduction, 4)
    if net < 0:
        raise ValueError(
            f"Deductions ({deduction:.3f} {resolved_unit}) exceed gross quantity ({gross:.3f} {resolved_unit}). "
            "Check opening or cutout dimensions."
        )
    if deduction > 0:
        summary = f"Gross {gross:.3f} − Ded {deduction:.3f} = {net:.3f} {resolved_unit}"
    else:
        summary = f"Net {net:.3f} {resolved_unit}"

    return {
        "activity_key": activity_key,
        "activity_name": meta["name"],
        "category": meta["category"],
        "unit": resolved_unit,
        "is_code": meta["is_code"],
        "rule_notes": extra_note or meta["rule"],
        "rows": rows,
        "gross_quantity": gross,
        "deduction_quantity": deduction,
        "net_quantity": net,
        "summary_formula": summary,
    }


def _build_wall_plan_rows(
    method_mode: str,
    wall_width: float,
    height_or_depth: float,
    unit: str,
    is_rule: str,
    *,
    n_long: int = 0,
    long_cc: Optional[float] = None,
    n_short: int = 0,
    short_cc: Optional[float] = None,
    total_centre_length: Optional[float] = None,
    t_junctions: int = 0,
    cross_junctions: int = 0,
    measure_area_only: bool = False,
) -> list[dict]:
    """Shared generator for Long-Wall / Short-Wall and Centre-Line wall/trench calculations."""
    rows: list[dict] = []
    if method_mode == "long_short_wall":
        if n_long <= 0 and n_short <= 0:
            raise ValueError("Specify at least one long wall or short wall count.")
        if n_long > 0:
            if long_cc is None or long_cc <= 0:
                raise ValueError("Long wall centre-to-centre length must be greater than 0.")
            eff_long = round(long_cc + wall_width, 4)
            if measure_area_only:
                qty = round(n_long * eff_long * height_or_depth, 4)
                formula = f"{n_long} × ({long_cc:g} + {wall_width:g}) × {height_or_depth:g} = {qty:.3f} {unit}"
                rows.append(
                    _row(
                        "Long walls (Out-to-Out)",
                        "Long-Wall / Short-Wall",
                        qty,
                        unit,
                        formula,
                        is_rule,
                        nos=float(n_long),
                        length=eff_long,
                        breadth=None,
                        depth=height_or_depth,
                    )
                )
            else:
                qty = round(n_long * eff_long * wall_width * height_or_depth, 4)
                formula = (
                    f"{n_long} × ({long_cc:g} + {wall_width:g}) × {wall_width:g} × {height_or_depth:g}"
                    f" = {qty:.3f} {unit}"
                )
                rows.append(
                    _row(
                        "Long walls (Out-to-Out)",
                        "Long-Wall / Short-Wall",
                        qty,
                        unit,
                        formula,
                        is_rule,
                        nos=float(n_long),
                        length=eff_long,
                        breadth=wall_width,
                        depth=height_or_depth,
                    )
                )
        if n_short > 0:
            if short_cc is None or short_cc <= 0:
                raise ValueError("Short wall centre-to-centre length must be greater than 0.")
            eff_short = round(short_cc - wall_width, 4)
            if eff_short <= 0:
                raise ValueError("Short wall centre-to-centre length must exceed wall/trench width.")
            if measure_area_only:
                qty = round(n_short * eff_short * height_or_depth, 4)
                formula = f"{n_short} × ({short_cc:g} - {wall_width:g}) × {height_or_depth:g} = {qty:.3f} {unit}"
                rows.append(
                    _row(
                        "Short walls (In-to-In)",
                        "Long-Wall / Short-Wall",
                        qty,
                        unit,
                        formula,
                        is_rule,
                        nos=float(n_short),
                        length=eff_short,
                        breadth=None,
                        depth=height_or_depth,
                    )
                )
            else:
                qty = round(n_short * eff_short * wall_width * height_or_depth, 4)
                formula = (
                    f"{n_short} × ({short_cc:g} - {wall_width:g}) × {wall_width:g} × {height_or_depth:g}"
                    f" = {qty:.3f} {unit}"
                )
                rows.append(
                    _row(
                        "Short walls (In-to-In)",
                        "Long-Wall / Short-Wall",
                        qty,
                        unit,
                        formula,
                        is_rule,
                        nos=float(n_short),
                        length=eff_short,
                        breadth=wall_width,
                        depth=height_or_depth,
                    )
                )
        return rows

    if method_mode == "centre_line":
        if total_centre_length is None or total_centre_length <= 0:
            raise ValueError("Total centre-line length must be greater than 0.")
        deduct_len = round((0.5 * t_junctions + 1.0 * cross_junctions) * wall_width, 4)
        if deduct_len >= total_centre_length:
            raise ValueError("Junction deductions cannot equal or exceed total centre-line length.")

        if measure_area_only:
            gross_qty = round(total_centre_length * height_or_depth, 4)
            rows.append(
                _row(
                    "Gross centre-line wall",
                    "Centre-Line",
                    gross_qty,
                    unit,
                    f"1 × {total_centre_length:g} × {height_or_depth:g} = {gross_qty:.3f} {unit}",
                    is_rule,
                    nos=1.0,
                    length=total_centre_length,
                    breadth=None,
                    depth=height_or_depth,
                )
            )
            if deduct_len > 0:
                ded_qty = round(deduct_len * height_or_depth, 4)
                rows.append(
                    _row(
                        f"Junction deduction ({t_junctions} T, {cross_junctions} +)",
                        "Centre-Line Junction Deduction",
                        ded_qty,
                        unit,
                        f"- ({deduct_len:g} × {height_or_depth:g}) = -{ded_qty:.3f} {unit}",
                        "Centre-Line rule: deduct 0.5×width per T-junction & 1.0×width per cross-junction",
                        is_deduction=True,
                        nos=1.0,
                        length=deduct_len,
                        breadth=None,
                        depth=height_or_depth,
                    )
                )
        else:
            gross_qty = round(total_centre_length * wall_width * height_or_depth, 4)
            rows.append(
                _row(
                    "Gross centre-line wall/trench",
                    "Centre-Line",
                    gross_qty,
                    unit,
                    f"1 × {total_centre_length:g} × {wall_width:g} × {height_or_depth:g} = {gross_qty:.3f} {unit}",
                    is_rule,
                    nos=1.0,
                    length=total_centre_length,
                    breadth=wall_width,
                    depth=height_or_depth,
                )
            )
            if deduct_len > 0:
                ded_qty = round(deduct_len * wall_width * height_or_depth, 4)
                rows.append(
                    _row(
                        f"Junction deduction ({t_junctions} T, {cross_junctions} +)",
                        "Centre-Line Junction Deduction",
                        ded_qty,
                        unit,
                        f"- ({deduct_len:g} × {wall_width:g} × {height_or_depth:g}) = -{ded_qty:.3f} {unit}",
                        "Centre-Line rule: deduct 0.5×width per T-junction & 1.0×width per cross-junction",
                        is_deduction=True,
                        nos=1.0,
                        length=deduct_len,
                        breadth=wall_width,
                        depth=height_or_depth,
                    )
                )
        return rows

    raise ValueError(f"Unsupported wall calculation method: {method_mode}")


def _validate_positive(value, field: str) -> float:
    return safe_float(value, field, min_value=0.0001)


def _normalize_openings(openings: Optional[Iterable[dict]]) -> list[dict]:
    parsed = []
    for idx, entry in enumerate(openings or (), start=1):
        label = (entry.get("label") or f"Opening #{idx}").strip()
        nos_raw = entry.get("nos", 1)
        w_raw = entry.get("width")
        h_raw = entry.get("height")
        if (w_raw is None or str(w_raw).strip() == "") and (h_raw is None or str(h_raw).strip() == ""):
            continue
        nos = safe_float(nos_raw if str(nos_raw).strip() != "" else 1, f"{label} nos", min_value=0.0001)
        width = _validate_positive(w_raw, f"{label} width")
        height = _validate_positive(h_raw, f"{label} height")
        parsed.append({"label": label, "nos": nos, "width": width, "height": height})
    return parsed


def calculate_site_clearance(nos, length, breadth, extra_margin=0.0) -> dict:
    n = safe_float(nos, "Nos", min_value=0.0001)
    l_val = _validate_positive(length, "Plot / clearance length")
    b_val = _validate_positive(breadth, "Plot / clearance breadth")
    margin = safe_float(extra_margin if str(extra_margin).strip() != "" else 0.0, "Working margin", min_value=0.0)

    eff_l = round(l_val + 2.0 * margin, 4)
    eff_b = round(b_val + 2.0 * margin, 4)
    area = round(n * eff_l * eff_b, 4)
    formula = f"{n:g} × {eff_l:g} × {eff_b:g} = {area:.3f} m2"
    rows = [
        _row(
            "Site clearance & levelling",
            "Area (L×B)",
            area,
            "m2",
            formula,
            ACTIVITIES["site_clearance"]["rule"],
            nos=n,
            length=eff_l,
            breadth=eff_b,
        )
    ]
    return _finalize("site_clearance", rows)


def calculate_earthwork_excavation(
    method: str,
    *,
    nos=1,
    length=None,
    breadth=None,
    depth=None,
    trench_width=None,
    n_long=0,
    long_cc=None,
    n_short=0,
    short_cc=None,
    total_centre_length=None,
    t_junctions=0,
    cross_junctions=0,
) -> dict:
    d_val = _validate_positive(depth, "Excavation depth")
    if method == "standard":
        n = safe_float(nos, "Nos", min_value=0.0001)
        l_val = _validate_positive(length, "Pit / trench length")
        b_val = _validate_positive(breadth, "Pit / trench breadth")
        vol = round(n * l_val * b_val * d_val, 4)
        rows = [
            _row(
                "Foundation pit / trench excavation",
                "Standard (L×B×D)",
                vol,
                "m3",
                f"{n:g} × {l_val:g} × {b_val:g} × {d_val:g} = {vol:.3f} m3",
                ACTIVITIES["earthwork_excavation"]["rule"],
                nos=n,
                length=l_val,
                breadth=b_val,
                depth=d_val,
            )
        ]
        return _finalize("earthwork_excavation", rows)

    w_val = _validate_positive(trench_width, "Trench width")
    rows = _build_wall_plan_rows(
        method,
        w_val,
        d_val,
        "m3",
        ACTIVITIES["earthwork_excavation"]["rule"],
        n_long=safe_int(n_long if str(n_long).strip() != "" else 0, "Long wall count", min_value=0),
        long_cc=optional_float(long_cc, "Long wall C/C length", min_value=0.0001),
        n_short=safe_int(n_short if str(n_short).strip() != "" else 0, "Short wall count", min_value=0),
        short_cc=optional_float(short_cc, "Short wall C/C length", min_value=0.0001),
        total_centre_length=optional_float(total_centre_length, "Total centre-line length", min_value=0.0001),
        t_junctions=safe_int(t_junctions if str(t_junctions).strip() != "" else 0, "T-junctions", min_value=0),
        cross_junctions=safe_int(cross_junctions if str(cross_junctions).strip() != "" else 0, "Cross-junctions", min_value=0),
    )
    return _finalize("earthwork_excavation", rows)


def calculate_pcc(
    method: str,
    *,
    nos=1,
    length=None,
    breadth=None,
    thickness=None,
    trench_width=None,
    n_long=0,
    long_cc=None,
    n_short=0,
    short_cc=None,
    total_centre_length=None,
    t_junctions=0,
    cross_junctions=0,
) -> dict:
    t_val = _validate_positive(thickness, "PCC thickness")
    if method == "standard":
        n = safe_float(nos, "Nos", min_value=0.0001)
        l_val = _validate_positive(length, "PCC length")
        b_val = _validate_positive(breadth, "PCC breadth")
        vol = round(n * l_val * b_val * t_val, 4)
        rows = [
            _row(
                "Plain cement concrete bed",
                "Standard (L×B×D)",
                vol,
                "m3",
                f"{n:g} × {l_val:g} × {b_val:g} × {t_val:g} = {vol:.3f} m3",
                ACTIVITIES["pcc"]["rule"],
                nos=n,
                length=l_val,
                breadth=b_val,
                depth=t_val,
            )
        ]
        return _finalize("pcc", rows)

    w_val = _validate_positive(trench_width, "PCC bed width")
    rows = _build_wall_plan_rows(
        method,
        w_val,
        t_val,
        "m3",
        ACTIVITIES["pcc"]["rule"],
        n_long=safe_int(n_long if str(n_long).strip() != "" else 0, "Long wall count", min_value=0),
        long_cc=optional_float(long_cc, "Long wall C/C length", min_value=0.0001),
        n_short=safe_int(n_short if str(n_short).strip() != "" else 0, "Short wall count", min_value=0),
        short_cc=optional_float(short_cc, "Short wall C/C length", min_value=0.0001),
        total_centre_length=optional_float(total_centre_length, "Total centre-line length", min_value=0.0001),
        t_junctions=safe_int(t_junctions if str(t_junctions).strip() != "" else 0, "T-junctions", min_value=0),
        cross_junctions=safe_int(cross_junctions if str(cross_junctions).strip() != "" else 0, "Cross-junctions", min_value=0),
    )
    return _finalize("pcc", rows)


def calculate_rcc_footings(
    mode: str,
    *,
    nos=1,
    length=None,
    breadth=None,
    depth=None,
    top_length=None,
    top_breadth=None,
    slope_depth=None,
) -> dict:
    n = safe_float(nos, "Number of footings", min_value=0.0001)
    l1 = _validate_positive(length, "Footing base length")
    b1 = _validate_positive(breadth, "Footing base breadth")
    d1 = _validate_positive(depth, "Rectangular pad depth")

    pad_vol = round(n * l1 * b1 * d1, 4)
    rows = [
        _row(
            "Footing bottom rectangular pad",
            "Standard (L×B×D)",
            pad_vol,
            "m3",
            f"{n:g} × {l1:g} × {b1:g} × {d1:g} = {pad_vol:.3f} m3",
            ACTIVITIES["rcc_footings"]["rule"],
            nos=n,
            length=l1,
            breadth=b1,
            depth=d1,
        )
    ]

    if mode == "sloped":
        l2 = _validate_positive(top_length, "Pedestal/top length")
        b2 = _validate_positive(top_breadth, "Pedestal/top breadth")
        d2 = _validate_positive(slope_depth, "Sloped height")
        if l2 > l1 or b2 > b1:
            raise ValueError("Top pedestal dimensions must not exceed base footing dimensions.")
        a1 = l1 * b1
        a2 = l2 * b2
        frustum_single = (d2 / 3.0) * (a1 + a2 + math.sqrt(a1 * a2))
        frustum_total = round(n * frustum_single, 4)
        rows.append(
            _row(
                f"Footing sloped frustum ({l1:g}×{b1:g} to {l2:g}×{b2:g})",
                "Trapezoidal Frustum",
                frustum_total,
                "m3",
                f"{n:g} × ({d2:g}/3) × ({a1:.3f} + {a2:.3f} + √({a1:.3f}×{a2:.3f})) = {frustum_total:.3f} m3",
                "IS 1200 (Part 2): Sloped footing frustum volume V = (h/3)(A1 + A2 + √(A1·A2))",
                nos=n,
                length=l2,
                breadth=b2,
                depth=d2,
            )
        )
    elif mode != "rectangular":
        raise ValueError("Footing mode must be rectangular or sloped.")

    return _finalize("rcc_footings", rows)


def calculate_rcc_columns(shape: str, *, nos=1, breadth=None, depth=None, height=None, diameter=None) -> dict:
    n = safe_float(nos, "Number of columns", min_value=0.0001)
    h = _validate_positive(height, "Column height")
    if shape == "rectangular":
        b = _validate_positive(breadth, "Column width (b)")
        d = _validate_positive(depth, "Column depth (D)")
        vol = round(n * b * d * h, 4)
        rows = [
            _row(
                f"RCC rectangular columns ({b:g} × {d:g} m)",
                "Standard (L×B×D)",
                vol,
                "m3",
                f"{n:g} × {b:g} × {d:g} × {h:g} = {vol:.3f} m3",
                ACTIVITIES["rcc_columns"]["rule"],
                nos=n,
                length=b,
                breadth=d,
                depth=h,
            )
        ]
        return _finalize("rcc_columns", rows)

    if shape == "circular":
        dia = _validate_positive(diameter, "Column diameter")
        area = (math.pi / 4.0) * (dia ** 2)
        vol = round(n * area * h, 4)
        rows = [
            _row(
                f"RCC circular columns (dia {dia:g} m)",
                "Circular Column (πd²/4 × H)",
                vol,
                "m3",
                f"{n:g} × (π/4 × {dia:g}²) × {h:g} = {vol:.3f} m3",
                ACTIVITIES["rcc_columns"]["rule"],
                nos=n,
                length=dia,
                breadth=dia,
                depth=h,
                multiplier=round(math.pi / 4.0, 6),
            )
        ]
        return _finalize("rcc_columns", rows)

    raise ValueError("Column shape must be rectangular or circular.")


def calculate_rcc_beams(nos, clear_span, breadth, rib_depth) -> dict:
    n = safe_float(nos, "Number of beams", min_value=0.0001)
    span = _validate_positive(clear_span, "Beam clear span")
    b = _validate_positive(breadth, "Beam width")
    d = _validate_positive(rib_depth, "Beam rib depth below slab")
    vol = round(n * span * b * d, 4)
    rows = [
        _row(
            f"RCC beams ({b:g} × {d:g} m rib)",
            "Standard (L×B×D)",
            vol,
            "m3",
            f"{n:g} × {span:g} × {b:g} × {d:g} = {vol:.3f} m3",
            ACTIVITIES["rcc_beams"]["rule"],
            nos=n,
            length=span,
            breadth=b,
            depth=d,
        )
    ]
    return _finalize("rcc_beams", rows)


def calculate_rcc_slabs(nos, length, breadth, thickness, cutouts: Optional[Iterable[dict]] = None) -> dict:
    n = safe_float(nos, "Number of slabs", min_value=0.0001)
    l_val = _validate_positive(length, "Slab length")
    b_val = _validate_positive(breadth, "Slab breadth")
    t_val = _validate_positive(thickness, "Slab thickness")
    gross_vol = round(n * l_val * b_val * t_val, 4)
    rows = [
        _row(
            f"RCC slab ({t_val:g} m thick)",
            "Standard (L×B×D)",
            gross_vol,
            "m3",
            f"{n:g} × {l_val:g} × {b_val:g} × {t_val:g} = {gross_vol:.3f} m3",
            ACTIVITIES["rcc_slabs"]["rule"],
            nos=n,
            length=l_val,
            breadth=b_val,
            depth=t_val,
        )
    ]

    for cut in _normalize_openings(cutouts):
        area = cut["width"] * cut["height"]
        if area <= 0.1:
            rows.append(
                _row(
                    f"Cutout ignored: {cut['label']} ({area:.3f} m² ≤ 0.10 m²)",
                    "Deduction Rule",
                    0.0,
                    "m3",
                    f"Area {area:.3f} m² ≤ 0.10 m² → 0.000 m3 deducted",
                    "IS 1200 (Part 2): Small openings ≤ 0.10 m² not deducted",
                    is_deduction=True,
                    nos=cut["nos"],
                    length=cut["width"],
                    breadth=cut["height"],
                    depth=t_val,
                )
            )
        else:
            ded_vol = round(cut["nos"] * cut["width"] * cut["height"] * t_val, 4)
            rows.append(
                _row(
                    f"Deduct cutout: {cut['label']}",
                    "Deduction",
                    ded_vol,
                    "m3",
                    f"- ({cut['nos']:g} × {cut['width']:g} × {cut['height']:g} × {t_val:g}) = -{ded_vol:.3f} m3",
                    "IS 1200 (Part 2): Openings > 0.10 m² deducted in full",
                    is_deduction=True,
                    nos=cut["nos"],
                    length=cut["width"],
                    breadth=cut["height"],
                    depth=t_val,
                )
            )
    return _finalize("rcc_slabs", rows)


def calculate_reinforcement(mode: str, *, nos=1, diameter_mm=None, bar_length_m=None, rcc_volume_m3=None, steel_kg_per_m3=None) -> dict:
    if mode == "bar_length":
        n = safe_float(nos, "Number of bars", min_value=0.0001)
        d = _validate_positive(diameter_mm, "Bar diameter (mm)")
        length_m = _validate_positive(bar_length_m, "Bar length (m)")
        unit_wt = round((d ** 2) / 162.0, 4)
        total_wt = round(n * length_m * ((d ** 2) / 162.0), 4)
        rows = [
            _row(
                f"TMT bars Ø{d:g} mm (unit wt {unit_wt:.4f} kg/m)",
                "Reinforcement (d²/162)",
                total_wt,
                "kg",
                f"{n:g} × {length_m:g} m × ({d:g}² / 162) = {total_wt:.3f} kg",
                "IS 1200 (Part 8): Weight = Nos × Length × (d² / 162) kg",
                nos=n,
                length=length_m,
                multiplier=unit_wt,
            )
        ]
        return _finalize("reinforcement", rows, unit="kg")

    if mode == "steel_ratio":
        vol = _validate_positive(rcc_volume_m3, "RCC concrete volume (m³)")
        ratio = _validate_positive(steel_kg_per_m3, "Steel ratio (kg/m³)")
        total_wt = round(vol * ratio, 4)
        rows = [
            _row(
                f"Preliminary reinforcement ({ratio:g} kg/m³ of RCC)",
                "Preliminary Steel Ratio",
                total_wt,
                "kg",
                f"{vol:g} m³ × {ratio:g} kg/m³ = {total_wt:.3f} kg",
                "Preliminary estimate from RCC volume & explicit kg/m³ ratio (replace with BBS in Step 4)",
                nos=1.0,
                length=vol,
                multiplier=ratio,
            )
        ]
        return _finalize(
            "reinforcement",
            rows,
            unit="kg",
            extra_note="Preliminary steel ratio entered by engineer; verify against structural Bar Bending Schedule.",
        )

    raise ValueError("Reinforcement mode must be bar_length or steel_ratio.")


def calculate_brick_masonry(
    method: str,
    *,
    nos=1,
    length=None,
    wall_thickness=None,
    height=None,
    n_long=0,
    long_cc=None,
    n_short=0,
    short_cc=None,
    total_centre_length=None,
    t_junctions=0,
    cross_junctions=0,
    openings: Optional[Iterable[dict]] = None,
) -> dict:
    h_val = _validate_positive(height, "Wall height")
    is_half_brick = method == "half_brick"
    unit = "m2" if is_half_brick else "m3"

    if is_half_brick:
        n = safe_float(nos, "Number of walls", min_value=0.0001)
        l_val = _validate_positive(length, "Wall length")
        area = round(n * l_val * h_val, 4)
        rows = [
            _row(
                "Half-brick partition wall",
                "Area (L×H)",
                area,
                "m2",
                f"{n:g} × {l_val:g} × {h_val:g} = {area:.3f} m2",
                ACTIVITIES["brick_masonry"]["rule"],
                nos=n,
                length=l_val,
                depth=h_val,
            )
        ]
        t_val = None
    elif method == "standard":
        n = safe_float(nos, "Number of walls", min_value=0.0001)
        l_val = _validate_positive(length, "Wall length")
        t_val = _validate_positive(wall_thickness, "Wall thickness")
        vol = round(n * l_val * t_val * h_val, 4)
        rows = [
            _row(
                f"Brick masonry wall ({t_val:g} m thick)",
                "Standard (L×B×D)",
                vol,
                "m3",
                f"{n:g} × {l_val:g} × {t_val:g} × {h_val:g} = {vol:.3f} m3",
                ACTIVITIES["brick_masonry"]["rule"],
                nos=n,
                length=l_val,
                breadth=t_val,
                depth=h_val,
            )
        ]
    else:
        t_val = _validate_positive(wall_thickness, "Wall thickness")
        rows = _build_wall_plan_rows(
            method,
            t_val,
            h_val,
            "m3",
            ACTIVITIES["brick_masonry"]["rule"],
            n_long=safe_int(n_long if str(n_long).strip() != "" else 0, "Long wall count", min_value=0),
            long_cc=optional_float(long_cc, "Long wall C/C length", min_value=0.0001),
            n_short=safe_int(n_short if str(n_short).strip() != "" else 0, "Short wall count", min_value=0),
            short_cc=optional_float(short_cc, "Short wall C/C length", min_value=0.0001),
            total_centre_length=optional_float(total_centre_length, "Total centre-line length", min_value=0.0001),
            t_junctions=safe_int(t_junctions if str(t_junctions).strip() != "" else 0, "T-junctions", min_value=0),
            cross_junctions=safe_int(cross_junctions if str(cross_junctions).strip() != "" else 0, "Cross-junctions", min_value=0),
        )

    for op in _normalize_openings(openings):
        op_area = round(op["width"] * op["height"], 4)
        if op_area <= 0.1:
            rows.append(
                _row(
                    f"No deduction: {op['label']} ({op_area:.3f} m² ≤ 0.10 m²)",
                    "Deduction Rule",
                    0.0,
                    unit,
                    f"Opening area {op_area:.3f} m² ≤ 0.10 m² → 0.000 {unit} deducted",
                    "IS 1200 (Part 3): Openings up to 0.10 m² are NOT deducted",
                    is_deduction=True,
                    nos=op["nos"],
                    length=op["width"],
                    breadth=t_val,
                    depth=op["height"],
                )
            )
        else:
            if is_half_brick:
                ded_qty = round(op["nos"] * op_area, 4)
                formula = f"- ({op['nos']:g} × {op['width']:g} × {op['height']:g}) = -{ded_qty:.3f} m2"
            else:
                ded_qty = round(op["nos"] * op["width"] * t_val * op["height"], 4)
                formula = f"- ({op['nos']:g} × {op['width']:g} × {t_val:g} × {op['height']:g}) = -{ded_qty:.3f} m3"
            rows.append(
                _row(
                    f"Deduct opening: {op['label']}",
                    "Deduction",
                    ded_qty,
                    unit,
                    formula,
                    "IS 1200 (Part 3): Openings > 0.10 m² deducted in full",
                    is_deduction=True,
                    nos=op["nos"],
                    length=op["width"],
                    breadth=t_val,
                    depth=op["height"],
                )
            )

    return _finalize("brick_masonry", rows, unit=unit)


def _apply_surface_openings(
    rows: list[dict],
    openings: list[dict],
    deduction_mode: str,
    faces_measured: float,
    reveal_width: float,
    frame_full_wall: bool,
    unit: str,
    part_label: str,
) -> None:
    """Apply IS 1200 Part 12 / Part 15 opening deduction rules cleanly."""
    for op in openings:
        op_area = round(op["width"] * op["height"], 4)
        if deduction_mode == "full_net" or frame_full_wall:
            ded_area = round(faces_measured * op["nos"] * op_area, 4)
            rule = f"{part_label}: Full opening deduction ({faces_measured:g} face(s))"
            rows.append(
                _row(
                    f"Deduct opening: {op['label']}",
                    "Deduction",
                    ded_area,
                    unit,
                    f"- ({faces_measured:g} × {op['nos']:g} × {op['width']:g} × {op['height']:g}) = -{ded_area:.3f} {unit}",
                    rule,
                    is_deduction=True,
                    nos=faces_measured * op["nos"],
                    length=op["width"],
                    depth=op["height"],
                )
            )
            if reveal_width > 0:
                rev_area = round(op["nos"] * (op["width"] + 2.0 * op["height"]) * reveal_width, 4)
                rows.append(
                    _row(
                        f"Add jambs & soffit: {op['label']}",
                        "Reveal Addition",
                        rev_area,
                        unit,
                        f"{op['nos']:g} × ({op['width']:g} + 2×{op['height']:g}) × {reveal_width:g} = {rev_area:.3f} {unit}",
                        f"{part_label}: Jambs, soffits & sills measured separately when full deduction applies",
                        nos=op["nos"],
                        length=round(op["width"] + 2.0 * op["height"], 4),
                        breadth=reveal_width,
                    )
                )
            continue

        # Standard IS 1200 Part 12 three-tier threshold
        if op_area <= 0.5:
            rows.append(
                _row(
                    f"No deduction: {op['label']} ({op_area:.3f} m² ≤ 0.50 m²)",
                    "Deduction Rule",
                    0.0,
                    unit,
                    f"Opening {op_area:.3f} m² ≤ 0.50 m² → 0.000 {unit} deducted",
                    f"{part_label}: Openings ≤ 0.50 m² not deducted; jambs/soffits not added",
                    is_deduction=True,
                    nos=op["nos"],
                    length=op["width"],
                    depth=op["height"],
                )
            )
        elif op_area <= 3.0:
            # Deduct one face out of two when both faces are measured, or 0.5x when single face is measured.
            ded_faces = 1.0 if faces_measured >= 2.0 else 0.5
            ded_area = round(ded_faces * op["nos"] * op_area, 4)
            rows.append(
                _row(
                    f"Deduct 1 face ({op['label']}, 0.50–3.00 m²)",
                    "Deduction (IS 1200 Part 12)",
                    ded_area,
                    unit,
                    f"- ({ded_faces:g} × {op['nos']:g} × {op['width']:g} × {op['height']:g}) = -{ded_area:.3f} {unit}",
                    f"{part_label}: 0.50 < area ≤ 3.00 m² → deduct one face only (offsets jambs/soffits)",
                    is_deduction=True,
                    nos=op["nos"],
                    length=op["width"],
                    depth=op["height"],
                    multiplier=ded_faces,
                )
            )
        else:
            ded_area = round(faces_measured * op["nos"] * op_area, 4)
            rows.append(
                _row(
                    f"Deduct both/all faces ({op['label']} > 3.00 m²)",
                    "Deduction (IS 1200 Part 12)",
                    ded_area,
                    unit,
                    f"- ({faces_measured:g} × {op['nos']:g} × {op['width']:g} × {op['height']:g}) = -{ded_area:.3f} {unit}",
                    f"{part_label}: Area > 3.00 m² → deduct all faces; add jambs/soffits/sills separately",
                    is_deduction=True,
                    nos=faces_measured * op["nos"],
                    length=op["width"],
                    depth=op["height"],
                )
            )
            if reveal_width > 0:
                rev_area = round(op["nos"] * (op["width"] + 2.0 * op["height"]) * reveal_width, 4)
                rows.append(
                    _row(
                        f"Add jambs & soffit: {op['label']}",
                        "Reveal Addition",
                        rev_area,
                        unit,
                        f"{op['nos']:g} × ({op['width']:g} + 2×{op['height']:g}) × {reveal_width:g} = {rev_area:.3f} {unit}",
                        f"{part_label}: Jambs & soffits added for opening > 3.00 m²",
                        nos=op["nos"],
                        length=round(op["width"] + 2.0 * op["height"], 4),
                        breadth=reveal_width,
                    )
                )


def calculate_plastering(
    *,
    wall_nos=1,
    wall_length=None,
    wall_height=None,
    faces=2,
    ceiling_nos=0,
    ceiling_length=None,
    ceiling_breadth=None,
    deduction_mode="is1200",
    reveal_width=0.0,
    frame_full_wall=False,
    openings: Optional[Iterable[dict]] = None,
) -> dict:
    rows: list[dict] = []
    f_val = safe_float(faces, "Wall faces", min_value=1.0, max_value=2.0)

    has_wall = wall_length is not None and str(wall_length).strip() != ""
    if has_wall:
        w_nos = safe_float(wall_nos, "Number of walls", min_value=0.0001)
        w_len = _validate_positive(wall_length, "Wall length")
        w_ht = _validate_positive(wall_height, "Wall height")
        wall_area = round(w_nos * f_val * w_len * w_ht, 4)
        rows.append(
            _row(
                f"Wall plaster ({f_val:g} face(s))",
                "Area (Nos × Faces × L × H)",
                wall_area,
                "m2",
                f"{w_nos:g} × {f_val:g} × {w_len:g} × {w_ht:g} = {wall_area:.3f} m2",
                ACTIVITIES["plastering"]["rule"],
                nos=w_nos * f_val,
                length=w_len,
                depth=w_ht,
            )
        )

    c_nos = safe_float(ceiling_nos if str(ceiling_nos).strip() != "" else 0, "Ceiling count", min_value=0.0)
    if c_nos > 0:
        c_len = _validate_positive(ceiling_length, "Ceiling length")
        c_brd = _validate_positive(ceiling_breadth, "Ceiling breadth")
        ceil_area = round(c_nos * c_len * c_brd, 4)
        rows.append(
            _row(
                "Ceiling soffit plaster",
                "Area (L×B)",
                ceil_area,
                "m2",
                f"{c_nos:g} × {c_len:g} × {c_brd:g} = {ceil_area:.3f} m2",
                "IS 1200 (Part 12): Ceiling soffit measured net in m²",
                nos=c_nos,
                length=c_len,
                breadth=c_brd,
            )
        )

    if not rows:
        raise ValueError("Enter wall dimensions and/or ceiling dimensions for plastering.")

    rev_w = safe_float(reveal_width if str(reveal_width).strip() != "" else 0.0, "Reveal width", min_value=0.0)
    parsed_openings = _normalize_openings(openings)
    _apply_surface_openings(
        rows,
        parsed_openings,
        deduction_mode,
        f_val,
        rev_w,
        bool(frame_full_wall),
        "m2",
        "IS 1200 (Part 12)",
    )
    return _finalize("plastering", rows)


def calculate_flooring(
    mode: str,
    *,
    nos=1,
    length=None,
    breadth=None,
    deduct_area=0.0,
    door_deduction_width=0.0,
    skirting_height=None,
) -> dict:
    n = safe_float(nos, "Number of rooms", min_value=0.0001)
    l_val = _validate_positive(length, "Room length")
    b_val = _validate_positive(breadth, "Room breadth")

    if mode == "floor_area":
        gross = round(n * l_val * b_val, 4)
        rows = [
            _row(
                "Room flooring finish",
                "Area (L×B)",
                gross,
                "m2",
                f"{n:g} × {l_val:g} × {b_val:g} = {gross:.3f} m2",
                ACTIVITIES["flooring"]["rule"],
                nos=n,
                length=l_val,
                breadth=b_val,
            )
        ]
        ded = safe_float(deduct_area if str(deduct_area).strip() != "" else 0.0, "Deducted area", min_value=0.0)
        if ded > 0:
            rows.append(
                _row(
                    "Floor cutout / column / hearth deduction",
                    "Deduction",
                    ded,
                    "m2",
                    f"- {ded:.3f} = -{ded:.3f} m2",
                    "IS 1200 (Part 11): Deduct large cutouts / structural projections",
                    is_deduction=True,
                    nos=1.0,
                    length=ded,
                )
            )
        return _finalize("flooring", rows, unit="m2")

    door_w = safe_float(
        door_deduction_width if str(door_deduction_width).strip() != "" else 0.0,
        "Door opening deduction width",
        min_value=0.0,
    )
    perim = round(2.0 * (l_val + b_val), 4)
    gross_len = round(n * perim, 4)

    if mode == "skirting_m":
        rows = [
            _row(
                "Skirting perimeter length",
                "Running (2×(L+B))",
                gross_len,
                "m",
                f"{n:g} × 2 × ({l_val:g} + {b_val:g}) = {gross_len:.3f} m",
                "IS 1200 (Part 11): Skirting measured in running metres stating height",
                nos=n,
                length=perim,
            )
        ]
        if door_w > 0:
            rows.append(
                _row(
                    "Deduct door widths",
                    "Deduction",
                    door_w,
                    "m",
                    f"- {door_w:g} = -{door_w:.3f} m",
                    "IS 1200 (Part 11): Deduct clear door openings from skirting",
                    is_deduction=True,
                    nos=1.0,
                    length=door_w,
                )
            )
        return _finalize("flooring", rows, unit="m")

    if mode == "skirting_m2":
        sk_ht = _validate_positive(skirting_height, "Skirting / dado height")
        gross_area = round(gross_len * sk_ht, 4)
        rows = [
            _row(
                f"Skirting / dado area (ht {sk_ht:g} m)",
                "Area (Perimeter × Height)",
                gross_area,
                "m2",
                f"{gross_len:g} × {sk_ht:g} = {gross_area:.3f} m2",
                "IS 1200 (Part 11): Dado / tall skirting measured in m²",
                nos=1.0,
                length=gross_len,
                depth=sk_ht,
            )
        ]
        if door_w > 0:
            ded_area = round(door_w * sk_ht, 4)
            rows.append(
                _row(
                    "Deduct door openings",
                    "Deduction",
                    ded_area,
                    "m2",
                    f"- ({door_w:g} × {sk_ht:g}) = -{ded_area:.3f} m2",
                    "IS 1200 (Part 11): Deduct door openings from dado / skirting",
                    is_deduction=True,
                    nos=1.0,
                    length=door_w,
                    depth=sk_ht,
                )
            )
        return _finalize("flooring", rows, unit="m2")

    raise ValueError("Flooring mode must be floor_area, skirting_m, or skirting_m2.")


def calculate_painting(
    mode: str,
    *,
    nos=1,
    length=None,
    height=None,
    faces=1,
    factor=1.0,
    deduction_mode="is1200",
    openings: Optional[Iterable[dict]] = None,
) -> dict:
    n = safe_float(nos, "Nos", min_value=0.0001)
    l_val = _validate_positive(length, "Width / length")
    h_val = _validate_positive(height, "Height / breadth")

    if mode == "joinery_factor":
        coeff = _validate_positive(factor, "IS 1200 Part 15 multiplying factor")
        eq_area = round(n * l_val * h_val * coeff, 4)
        rows = [
            _row(
                f"Joinery / grill painting (factor {coeff:g})",
                "Painting Coefficient",
                eq_area,
                "m2",
                f"{n:g} × {l_val:g} × {h_val:g} × {coeff:g} = {eq_area:.3f} m2",
                "IS 1200 (Part 15): Flat opening area multiplied by joinery coefficient",
                nos=n,
                length=l_val,
                depth=h_val,
                multiplier=coeff,
            )
        ]
        return _finalize("painting", rows)

    if mode == "wall_ceiling":
        f_val = safe_float(faces, "Faces", min_value=1.0, max_value=2.0)
        gross_area = round(n * f_val * l_val * h_val, 4)
        rows = [
            _row(
                f"Wall / ceiling painting ({f_val:g} face(s))",
                "Area (Nos × Faces × L × H)",
                gross_area,
                "m2",
                f"{n:g} × {f_val:g} × {l_val:g} × {h_val:g} = {gross_area:.3f} m2",
                ACTIVITIES["painting"]["rule"],
                nos=n * f_val,
                length=l_val,
                depth=h_val,
            )
        ]
        parsed_openings = _normalize_openings(openings)
        _apply_surface_openings(
            rows,
            parsed_openings,
            deduction_mode,
            f_val,
            0.0,
            False,
            "m2",
            "IS 1200 (Part 15 / Part 12)",
        )
        return _finalize("painting", rows)

    raise ValueError("Painting mode must be wall_ceiling or joinery_factor.")


def calculate_doors_windows(
    mode: str,
    *,
    nos=1,
    width=None,
    height=None,
    frame_width=None,
    frame_thickness=None,
    horn_allowance=0.0,
    include_sill=False,
) -> dict:
    n = safe_float(nos, "Number of units", min_value=0.0001)

    if mode == "count":
        qty = round(n, 4)
        rows = [
            _row(
                "Doors / windows schedule count",
                "Count (Nos)",
                qty,
                "no.",
                f"{n:g} no. = {qty:.3f} no.",
                ACTIVITIES["doors_windows"]["rule"],
                nos=n,
            )
        ]
        return _finalize("doors_windows", rows, unit="no.")

    w_val = _validate_positive(width, "Opening width")
    h_val = _validate_positive(height, "Opening height")

    if mode == "shutter_area":
        area = round(n * w_val * h_val, 4)
        rows = [
            _row(
                f"Door / window shutters ({w_val:g} × {h_val:g} m)",
                "Area (W×H)",
                area,
                "m2",
                f"{n:g} × {w_val:g} × {h_val:g} = {area:.3f} m2",
                "IS 1200 (Part 9/10): Shutters / openings measured in m²",
                nos=n,
                length=w_val,
                depth=h_val,
            )
        ]
        return _finalize("doors_windows", rows, unit="m2")

    if mode == "timber_frame":
        fw = _validate_positive(frame_width, "Frame cross-section width")
        ft = _validate_positive(frame_thickness, "Frame cross-section thickness")
        horn = safe_float(horn_allowance if str(horn_allowance).strip() != "" else 0.0, "Horn allowance", min_value=0.0)
        head_sill_mult = 2.0 if include_sill else 1.0
        # 2 vertical posts + head (and sill if included) + 2 horns on head (and sill if included)
        frame_len = round(2.0 * h_val + head_sill_mult * (w_val + 2.0 * horn), 4)
        vol = round(n * frame_len * fw * ft, 4)
        rows = [
            _row(
                f"Timber chaukhat / frame ({fw:g} × {ft:g} m)",
                "Timber Frame (L_frame × b × t)",
                vol,
                "m3",
                f"{n:g} × {frame_len:g} × {fw:g} × {ft:g} = {vol:.3f} m3",
                "IS 1200 (Part 9): Frame volume measured net in m³ over posts, head, sill (if any), and horns",
                nos=n,
                length=frame_len,
                breadth=fw,
                depth=ft,
            )
        ]
        return _finalize("doors_windows", rows, unit="m3")

    raise ValueError("Doors & windows mode must be shutter_area, count, or timber_frame.")
