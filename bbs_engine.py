"""Bar Bending Schedule (BBS) Engine & BOQ Work-Section Helpers (IS 2502 / SP 34 aligned).

Assumptions and formulas are documented explicitly on every computed bar row:
- Unit sectional weight of steel: w = d^2 / 162 (kg/m), where d is bar diameter in mm.
- Bend deductions (IS 2502): 45 deg = 1*d, 90 deg = 2*d, 135 deg = 3*d.
- Cranked bar extra length (45 deg): 0.42 * crank_depth per crank.
- Bar count from spacing: floor((effective_dist_span_mm) / spacing_mm) + 1.
"""

import math
from typing import Iterable, Optional

from calculations import optional_float, safe_float, safe_int

ALLOWED_BBS_MEMBERS = ("Footing", "Column", "Beam", "Slab", "Custom")
ALLOWED_BAR_SHAPES = ("straight_or_u_bar", "cranked_slab_bar", "rectangular_stirrup")
ALLOWED_WORK_SECTIONS = (
    "Substructure",
    "Superstructure",
    "Site & External",
    "MEP & Provisional",
)


def infer_work_section(category: str = "", description: str = "", item_type: str = "Measured") -> str:
    """Infer default BOQ work section for new/migrated items (always user-editable)."""
    if item_type in ("Provisional", "Lump-Sum") or category == "MEP Allowance":
        return "MEP & Provisional"
    text = f"{category} {description}".lower()
    if any(k in text for k in ("site clearance", "boundary", "external", "compound")):
        return "Site & External"
    if any(k in text for k in ("earthwork", "excavation", "pcc", "footing", "foundation", "plinth")):
        return "Substructure"
    if category in ("RCC", "Steel", "Masonry", "Plastering", "Flooring", "Doors & Windows", "Painting", "Finishing"):
        return "Superstructure"
    return "Superstructure"


def calculate_bbs_bar(
    *,
    bar_mark: str,
    member_type: str,
    shape: str,
    diameter_mm,
    member_count=1,
    cover_mm=40.0,
    member_length=None,
    cover_ends: int = 2,
    end_leg_1=0.0,
    end_leg_2=0.0,
    member_width=None,
    member_depth=None,
    crank_count: int = 0,
    crank_depth_mm=0.0,
    n_hooks: int = 0,
    hook_d_factor: float = 10.0,
    lap_count: int = 0,
    lap_d_factor: float = 50.0,
    bends_45: int = 0,
    bends_90: int = 0,
    bends_135: int = 0,
    bars_per_member: Optional[int] = None,
    dist_length_m=None,
    spacing_mm=None,
    deduct_cover_from_dist: bool = True,
) -> dict:
    """Compute cutting length, bar count, total length, and weight for a single BBS entry."""
    mark = (bar_mark or "").strip()
    if not mark:
        raise ValueError("Bar mark / description is required.")
    if member_type not in ALLOWED_BBS_MEMBERS:
        raise ValueError(f"Member type must be one of: {', '.join(ALLOWED_BBS_MEMBERS)}.")
    if shape not in ALLOWED_BAR_SHAPES:
        raise ValueError(f"Bar shape must be one of: {', '.join(ALLOWED_BAR_SHAPES)}.")

    d_mm = safe_float(diameter_mm, "Bar diameter (mm)", min_value=4.0, max_value=64.0)
    d_m = d_mm / 1000.0
    m_count = safe_int(member_count, "Member count", min_value=1, max_value=10000)
    cover_val_mm = safe_float(cover_mm if str(cover_mm).strip() != "" else "0", "Clear cover (mm)", min_value=0.0, max_value=200.0)
    cover_m = cover_val_mm / 1000.0

    n45 = safe_int(bends_45 if str(bends_45).strip() != "" else 0, "45° bends", min_value=0)
    n90 = safe_int(bends_90 if str(bends_90).strip() != "" else 0, "90° bends", min_value=0)
    n135 = safe_int(bends_135 if str(bends_135).strip() != "" else 0, "135° bends", min_value=0)
    hooks = safe_int(n_hooks if str(n_hooks).strip() != "" else 0, "Number of hooks", min_value=0)
    hook_df = safe_float(hook_d_factor if str(hook_d_factor).strip() != "" else 10.0, "Hook allowance (×d)", min_value=0.0)
    laps = safe_int(lap_count if str(lap_count).strip() != "" else 0, "Number of laps", min_value=0)
    lap_df = safe_float(lap_d_factor if str(lap_d_factor).strip() != "" else 50.0, "Lap length (×d)", min_value=0.0)

    bend_deduction_m = (n45 * 1.0 + n90 * 2.0 + n135 * 3.0) * d_m
    hook_add_m = hooks * hook_df * d_m
    lap_add_m = laps * lap_df * d_m

    if shape == "rectangular_stirrup":
        w_m = safe_float(member_width, "Member width (m)", min_value=0.05)
        dep_m = safe_float(member_depth, "Member depth (m)", min_value=0.05)
        core_a = round(w_m - 2.0 * cover_m, 4)
        core_b = round(dep_m - 2.0 * cover_m, 4)
        if core_a <= 0 or core_b <= 0:
            raise ValueError("Member width/depth must exceed 2 × clear cover.")
        perim = 2.0 * (core_a + core_b)
        cutting_length_m = round(perim + hook_add_m + lap_add_m - bend_deduction_m, 4)
        formula = (
            f"2×({core_a:.3f} + {core_b:.3f}) + {hooks}×{hook_df:g}d"
            + (f" + {laps}×{lap_df:g}d" if laps else "")
            + (f" − ({n45}×1d + {n90}×2d + {n135}×3d)" if bend_deduction_m > 0 else "")
            + f" = {cutting_length_m:.3f} m"
        )
        effective_span_ref = round(w_m, 4)
    else:
        span_m = safe_float(member_length, "Member / bar run length (m)", min_value=0.05)
        c_ends = safe_int(cover_ends if str(cover_ends).strip() != "" else 2, "Covered ends", min_value=0, max_value=2)
        straight_m = round(span_m - c_ends * cover_m, 4)
        if straight_m <= 0:
            raise ValueError("Member length must exceed total end clear covers.")
        leg1 = safe_float(end_leg_1 if str(end_leg_1).strip() != "" else 0.0, "End leg / bend 1 (m)", min_value=0.0)
        leg2 = safe_float(end_leg_2 if str(end_leg_2).strip() != "" else 0.0, "End leg / bend 2 (m)", min_value=0.0)

        crank_add_m = 0.0
        n_cranks = 0
        if shape == "cranked_slab_bar":
            n_cranks = safe_int(crank_count if str(crank_count).strip() != "" else 1, "Crank count", min_value=0)
            cd_mm = safe_float(crank_depth_mm if str(crank_depth_mm).strip() != "" else 0.0, "Crank depth (mm)", min_value=0.0)
            crank_add_m = round(n_cranks * 0.42 * (cd_mm / 1000.0), 4)

        cutting_length_m = round(straight_m + leg1 + leg2 + crank_add_m + hook_add_m + lap_add_m - bend_deduction_m, 4)
        parts = [f"({span_m:.3f} − {c_ends}×{cover_m:.3f})"]
        if leg1 > 0:
            parts.append(f"+ {leg1:.3f}")
        if leg2 > 0:
            parts.append(f"+ {leg2:.3f}")
        if crank_add_m > 0:
            parts.append(f"+ {n_cranks}×0.42×{(crank_add_m / (n_cranks * 0.42)):.3f}")
        if hook_add_m > 0:
            parts.append(f"+ {hooks}×{hook_df:g}d")
        if lap_add_m > 0:
            parts.append(f"+ {laps}×{lap_df:g}d")
        if bend_deduction_m > 0:
            parts.append(f"− ({n45}×1d + {n90}×2d + {n135}×3d)")
        formula = " ".join(parts) + f" = {cutting_length_m:.3f} m"
        effective_span_ref = round(span_m, 4)

    if cutting_length_m <= 0:
        raise ValueError("Computed cutting length must be positive; check dimensions and bend deductions.")

    # Resolve bar count per member either directly or from spacing
    spacing_val = optional_float(spacing_mm, "Bar spacing (mm)", min_value=20.0, max_value=2000.0)
    dist_val = optional_float(dist_length_m, "Distribution length (m)", min_value=0.05)

    if bars_per_member is not None and str(bars_per_member).strip() != "":
        per_member_bars = safe_int(bars_per_member, "Bars per member", min_value=1, max_value=10000)
        spacing_stored = spacing_val
        dist_stored = dist_val
    elif spacing_val is not None and dist_val is not None:
        eff_dist = dist_val - (2.0 * cover_m if deduct_cover_from_dist else 0.0)
        if eff_dist <= 0:
            raise ValueError("Distribution length must exceed 2 × clear cover.")
        per_member_bars = math.floor((eff_dist * 1000.0) / spacing_val) + 1
        spacing_stored = spacing_val
        dist_stored = dist_val
    else:
        raise ValueError("Enter either Bars per member OR both Distribution length (m) and Spacing (mm).")

    total_bars = m_count * per_member_bars
    total_length_m = round(total_bars * cutting_length_m, 3)
    unit_weight = round((d_mm ** 2) / 162.0, 4)
    total_weight_kg = round(total_length_m * unit_weight, 3)

    return {
        "bar_mark": mark[:120],
        "member_type": member_type,
        "shape": shape,
        "diameter_mm": d_mm,
        "member_count": m_count,
        "cover_mm": cover_val_mm,
        "spacing_mm": spacing_stored,
        "dist_length_m": dist_stored,
        "bars_per_member": per_member_bars,
        "total_bars": total_bars,
        "member_length_m": effective_span_ref,
        "cutting_length_m": cutting_length_m,
        "total_length_m": total_length_m,
        "unit_weight_kg_per_m": unit_weight,
        "total_weight_kg": total_weight_kg,
        "formula_display": formula[:260],
        "assumptions": (
            f"Cover={cover_val_mm:g}mm; Unit wt={d_mm:g}²/162={unit_weight:.4f} kg/m; "
            f"Bends(45°={n45}, 90°={n90}, 135°={n135}); Hooks={hooks}×{hook_df:g}d; Laps={laps}×{lap_df:g}d"
        )[:260],
    }


def summarize_bbs(bbs_rows: Iterable) -> dict:
    """Summarize total BBS weight by diameter and by member type."""
    by_diameter: dict[float, dict] = {}
    by_member: dict[str, dict] = {}
    total_kg = 0.0
    total_length_m = 0.0
    total_bars = 0

    for row in bbs_rows:
        wt = float(row.total_weight_kg or 0.0)
        length = float(row.total_length_m or 0.0)
        bars = int(row.total_bars or 0)
        d = float(row.diameter_mm or 0.0)
        mtype = row.member_type or "Custom"

        total_kg += wt
        total_length_m += length
        total_bars += bars

        if d not in by_diameter:
            by_diameter[d] = {"diameter_mm": d, "total_bars": 0, "total_length_m": 0.0, "total_weight_kg": 0.0}
        by_diameter[d]["total_bars"] += bars
        by_diameter[d]["total_length_m"] = round(by_diameter[d]["total_length_m"] + length, 3)
        by_diameter[d]["total_weight_kg"] = round(by_diameter[d]["total_weight_kg"] + wt, 3)

        if mtype not in by_member:
            by_member[mtype] = {"member_type": mtype, "total_weight_kg": 0.0, "total_length_m": 0.0}
        by_member[mtype]["total_weight_kg"] = round(by_member[mtype]["total_weight_kg"] + wt, 3)
        by_member[mtype]["total_length_m"] = round(by_member[mtype]["total_length_m"] + length, 3)

    total_kg = round(total_kg, 3)
    return {
        "row_count": len(list(bbs_rows)) if not isinstance(bbs_rows, list) else len(bbs_rows),
        "total_bars": total_bars,
        "total_length_m": round(total_length_m, 3),
        "total_weight_kg": total_kg,
        "total_weight_tonnes": round(total_kg / 1000.0, 4),
        "by_diameter": [by_diameter[k] for k in sorted(by_diameter)],
        "by_member": list(by_member.values()),
    }


def build_abstract_estimate(project, totals: dict) -> dict:
    """Group BOQ items by Work Section (Substructure/Superstructure/etc.) and Category."""
    section_order = list(ALLOWED_WORK_SECTIONS)
    sections: dict[str, dict] = {
        sec: {"name": sec, "items": [], "subtotal": 0.0} for sec in section_order
    }
    by_category: dict[str, float] = {}

    for item in project.items:
        sec = getattr(item, "work_section", None) or infer_work_section(
            item.category, item.description, item.item_type
        )
        if sec not in sections:
            sections[sec] = {"name": sec, "items": [], "subtotal": 0.0}
        amt = float(item.amount or 0.0)
        sections[sec]["items"].append(item)
        sections[sec]["subtotal"] = round(sections[sec]["subtotal"] + amt, 2)
        by_category[item.category] = round(by_category.get(item.category, 0.0) + amt, 2)

    active_sections = [s for s in sections.values() if s["items"]]
    category_rows = [
        {
            "category": cat,
            "amount": amt,
            "share_pct": round((amt / totals["subtotal"]) * 100.0, 2) if totals["subtotal"] > 0 else 0.0,
        }
        for cat, amt in sorted(by_category.items(), key=lambda kv: kv[1], reverse=True)
    ]

    return {
        "sections": active_sections,
        "substructure_total": sections["Substructure"]["subtotal"],
        "superstructure_total": sections["Superstructure"]["subtotal"],
        "site_external_total": sections["Site & External"]["subtotal"],
        "mep_provisional_total": sections["MEP & Provisional"]["subtotal"],
        "category_rows": category_rows,
        "totals": totals,
    }
