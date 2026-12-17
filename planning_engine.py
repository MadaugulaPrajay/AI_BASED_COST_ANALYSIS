"""Deterministic Project Planning, Drawing Takeoff Mapping, and Cost Analysis Engine.

Converts verified drawing geometry (AutoCAD DXF or engineer-reviewed Gemini Vision floor-plan
extractions) and live SQLite BOQ/Rate Analysis data into:
- Structured 4-phase construction sequencing (Substructure -> Frame -> Plaster/Openings -> Finishes/MEP)
- Labour-driven working-day and week-by-week Gantt schedule estimates (6-day work week)
- Cumulative S-curve cash flow and phase-wise cost reconciliation (including markups & GST)
- Demonstration market unit-rate lookups via rate_engine (clearly flagged as demo defaults)
"""

import json
import math
from typing import Iterable, Optional

from bbs_engine import infer_work_section
from calculations import safe_float
from gemini_service import ACTIVITY_FIELD_SCHEMA
from quantity_engine import ACTIVITIES
from rate_engine import DEMO_CATALOG_BY_KEY, RATE_TEMPLATES, compute_rate_side

# Map IS 1200 quantity_engine activity keys -> standard rate_engine template keys
ACTIVITY_RATE_TEMPLATE_MAP: dict[str, str] = {
    "site_clearance": "site_clearance",
    "earthwork_excavation": "earthwork_excavation",
    "pcc": "pcc_m10",
    "rcc_footings": "rcc_m20",
    "rcc_columns": "rcc_m20",
    "rcc_beams": "rcc_m20",
    "rcc_slabs": "rcc_m20",
    "reinforcement": "reinforcement",
    "brick_masonry": "brick_masonry_cm16",
    "plastering": "plaster_12mm_cm16",
    "flooring": "flooring_tiles",
    "painting": "painting_2coat",
    "doors_windows": "doors_windows",
}

PHASE_DEFINITIONS = (
    {
        "phase_no": 1,
        "code": "P1",
        "name": "Phase 1: Site Clearance & Substructure",
        "description": "Site clearing, foundation excavation, lean PCC bed, RCC footings & plinth masonry.",
        "base_crew_per_day": 6.0,
        "min_days": 6,
        "curing_buffer_days": 3,
        "color": "#183b56",
    },
    {
        "phase_no": 2,
        "code": "P2",
        "name": "Phase 2: RCC Frame & Masonry Superstructure",
        "description": "Columns, beams, slabs, TMT steel reinforcement, and external/internal brickwork.",
        "base_crew_per_day": 8.0,
        "min_days": 10,
        "curing_buffer_days": 7,
        "color": "#247ba0",
    },
    {
        "phase_no": 3,
        "code": "P3",
        "name": "Phase 3: Plastering, Flooring & Openings",
        "description": "Internal & external cement plastering, tile flooring/skirting, door & window joinery.",
        "base_crew_per_day": 6.0,
        "min_days": 6,
        "curing_buffer_days": 2,
        "color": "#2b908f",
    },
    {
        "phase_no": 4,
        "code": "P4",
        "name": "Phase 4: Finishing, Painting & MEP Packages",
        "description": "Wall putty, primer & emulsion painting, site works, electrical & plumbing allowances.",
        "base_crew_per_day": 4.0,
        "min_days": 5,
        "curing_buffer_days": 0,
        "color": "#c98200",
    },
)


def resolve_rate_template_key(activity_key: str, method_value: str = "") -> Optional[str]:
    """Return the best matching rate_engine template key for an estimation activity."""
    if activity_key == "brick_masonry" and method_value == "half_brick":
        return "half_brick_cm14"
    return ACTIVITY_RATE_TEMPLATE_MAP.get(activity_key)


def get_demo_template_unit_rate(template_key: Optional[str]) -> float:
    """Calculate the demonstration local market unit rate for a rate_engine template."""
    if not template_key or template_key not in RATE_TEMPLATES:
        return 0.0
    tpl = RATE_TEMPLATES[template_key]
    comps = []
    for spec in tpl["components"]:
        meta = DEMO_CATALOG_BY_KEY[spec["resource_key"]]
        comps.append(
            {
                "resource_key": spec["resource_key"],
                "resource_name": meta["resource_name"],
                "resource_type": meta["resource_type"],
                "unit": meta["unit"],
                "base_coefficient": spec["base_coefficient"],
                "wastage_pct": spec["wastage_pct"],
                "local_rate": meta["demo_local_rate"],
                "sor_rate": meta["demo_sor_rate"],
                "formula_note": spec["formula_note"],
            }
        )
    res = compute_rate_side(
        comps,
        "local",
        transport_pct=tpl["transport_pct"],
        other_charges_pct=tpl["other_charges_pct"],
    )
    return float(res["computed_unit_rate"])


def _default_work_section_for_activity(activity_key: str, description: str = "") -> str:
    cat = ACTIVITIES.get(activity_key, {}).get("category", "General")
    return infer_work_section(cat, description, "Measured")


RELEVANT_FIELDS_BY_METHOD: dict[tuple[str, str], list[str]] = {
    ("site_clearance", ""): ["nos", "length", "breadth", "extra_margin"],
    ("earthwork_excavation", "standard"): ["nos", "length", "breadth", "depth"],
    ("earthwork_excavation", "long_short_wall"): ["trench_width", "depth", "n_long", "long_cc", "n_short", "short_cc"],
    ("earthwork_excavation", "centre_line"): ["trench_width", "depth", "total_centre_length", "t_junctions", "cross_junctions"],
    ("pcc", "standard"): ["nos", "length", "breadth", "thickness"],
    ("pcc", "long_short_wall"): ["trench_width", "thickness", "n_long", "long_cc", "n_short", "short_cc"],
    ("pcc", "centre_line"): ["trench_width", "thickness", "total_centre_length", "t_junctions", "cross_junctions"],
    ("rcc_footings", "rectangular"): ["nos", "length", "breadth", "depth"],
    ("rcc_footings", "sloped"): ["nos", "length", "breadth", "depth", "top_length", "top_breadth", "slope_depth"],
    ("rcc_columns", "rectangular"): ["nos", "breadth", "depth", "height"],
    ("rcc_columns", "circular"): ["nos", "diameter", "height"],
    ("rcc_beams", ""): ["nos", "clear_span", "breadth", "rib_depth"],
    ("rcc_slabs", ""): ["nos", "length", "breadth", "thickness"],
    ("reinforcement", "bar_length"): ["nos", "diameter_mm", "bar_length_m"],
    ("reinforcement", "thumb_rule"): ["rcc_volume_m3", "steel_kg_per_m3"],
    ("brick_masonry", "standard"): ["nos", "length", "wall_thickness", "height"],
    ("brick_masonry", "half_brick"): ["nos", "length", "wall_thickness", "height"],
    ("brick_masonry", "long_short_wall"): ["wall_thickness", "height", "n_long", "long_cc", "n_short", "short_cc"],
    ("brick_masonry", "centre_line"): ["wall_thickness", "height", "total_centre_length", "t_junctions", "cross_junctions"],
    ("plastering", ""): ["wall_nos", "wall_length", "wall_height", "faces", "ceiling_nos", "ceiling_length", "ceiling_breadth", "reveal_width"],
    ("flooring", "floor_area"): ["nos", "length", "breadth", "deduct_area"],
    ("flooring", "skirting"): ["nos", "length", "breadth", "skirting_height", "door_deduction_width"],
    ("painting", "wall_ceiling"): ["nos", "length", "height", "faces", "factor"],
    ("painting", "joinery"): ["nos", "length", "height", "faces", "factor"],
    ("doors_windows", "shutter_area"): ["nos", "width", "height"],
    ("doors_windows", "count_only"): ["nos", "width", "height"],
    ("doors_windows", "timber_frame"): ["nos", "width", "height", "frame_width", "frame_thickness", "horn_allowance"],
}


def _relevant_field_names(activity_key: str, method_value: str) -> Optional[set[str]]:
    names = RELEVANT_FIELDS_BY_METHOD.get((activity_key, method_value))
    if names is not None:
        return set(names)
    default_method = ACTIVITY_FIELD_SCHEMA.get(activity_key, {}).get("default_method", "")
    names = RELEVANT_FIELDS_BY_METHOD.get((activity_key, default_method))
    return set(names) if names is not None else None


def _make_schema_fields(activity_key: str, prefill: dict[str, Optional[float]], method_value: str = "") -> list[dict]:
    spec = ACTIVITY_FIELD_SCHEMA[activity_key]
    allowed = _relevant_field_names(activity_key, method_value)
    fields = []
    for fname, label, default_val in spec["fields"]:
        if allowed is not None and fname not in allowed:
            continue
        val = prefill.get(fname, default_val)
        fields.append({"name": fname, "label": label, "value": val})
    return fields


def dxf_parsed_to_plan_items(parsed: dict, floors_hint: int = 1) -> list[dict]:
    """Convert parse_dxf_file() output into unified review-table items for planning & costing."""
    safe_floors = max(1, int(floors_hint or 1))
    items: list[dict] = []

    for ex in parsed.get("extracted_items") or []:
        role = ex["role"]
        activity_key = ex["suggested_activity"]
        desc = f"{ex['suggested_description']} (DXF layer {ex['layer_name']})"
        method_field = ACTIVITY_FIELD_SCHEMA[activity_key]["method_field"]
        method_value = ACTIVITY_FIELD_SCHEMA[activity_key]["default_method"]

        prefill: dict[str, Optional[float]] = {}
        missing_inputs: list[str] = []
        assumptions = [f"2D geometry extracted from AutoCAD DXF layer '{ex['layer_name']}' ({ex['entity_count']} entity/ies)."]

        if role in ("WALL_EXT", "WALL_INT"):
            prefill = {
                "nos": float(safe_floors),
                "length": round(float(ex["total_length_m"]), 3),
                "wall_thickness": None,
                "height": None,
            }
            missing_inputs.extend(["Wall thickness (m) is not in 2D DXF plan", "Wall height (m) is not in 2D DXF plan"])
            work_section = "Superstructure"
        elif role == "FOOTING":
            prefill = {
                "nos": float(max(1, int(ex["entity_count"]))),
                "length": ex.get("avg_length_m"),
                "breadth": ex.get("avg_width_m"),
                "depth": None,
            }
            missing_inputs.append("Footing pad depth d1 (m) must be confirmed from structural schedule")
            work_section = "Substructure"
        elif role == "COLUMN":
            prefill = {
                "nos": float(max(1, int(ex["entity_count"]) * safe_floors)),
                "breadth": ex.get("avg_width_m"),
                "depth": ex.get("avg_length_m"),
                "height": None,
            }
            missing_inputs.append("Storey column height H (m) must be confirmed")
            work_section = "Superstructure"
        elif role == "SLAB":
            prefill = {
                "nos": float(safe_floors),
                "length": ex.get("avg_length_m"),
                "breadth": ex.get("avg_width_m"),
                "thickness": None,
            }
            missing_inputs.append("Slab thickness (m) must be confirmed from structural drawing")
            work_section = "Superstructure"
        else:  # DOOR / WINDOW
            prefill = {
                "nos": float(max(1, int(ex["entity_count"]) * safe_floors)),
                "width": ex.get("avg_width_m"),
                "height": None,
            }
            missing_inputs.append("Opening width/height (m) must be verified from joinery schedule")
            work_section = "Superstructure"

        tpl_key = resolve_rate_template_key(activity_key, method_value)
        items.append(
            {
                "activity_key": activity_key,
                "boq_description": desc[:200],
                "work_section": work_section,
                "method_field": method_field,
                "method_value": method_value,
                "fields": _make_schema_fields(activity_key, prefill, method_value),
                "openings": [],
                "missing_inputs": missing_inputs,
                "assumptions": assumptions,
                "suggested_template_key": tpl_key or "",
                "demo_unit_rate": get_demo_template_unit_rate(tpl_key),
                "unit": ACTIVITIES[activity_key]["default_unit"],
                "ready_for_python_engine": False,
            }
        )

    return items


def vision_extraction_to_plan_items(extraction: dict) -> list[dict]:
    """Attach work section and demonstration rate-template defaults to Gemini Vision items."""
    enriched: list[dict] = []
    for raw in extraction.get("proposed_items") or []:
        act_key = raw["activity_key"]
        method_val = raw.get("method_value", "")
        desc = raw.get("boq_description") or ACTIVITIES[act_key]["name"]
        tpl_key = resolve_rate_template_key(act_key, method_val)
        allowed = _relevant_field_names(act_key, method_val)
        raw_fields = raw.get("fields") or []
        filtered_fields = [f for f in raw_fields if allowed is None or f.get("name") in allowed]
        enriched.append(
            {
                "activity_key": act_key,
                "boq_description": desc[:200],
                "work_section": _default_work_section_for_activity(act_key, desc),
                "method_field": raw.get("method_field", ""),
                "method_value": method_val,
                "fields": filtered_fields,
                "openings": raw.get("openings") or [],
                "missing_inputs": list(raw.get("missing_inputs") or []),
                "assumptions": list(raw.get("assumptions") or []),
                "suggested_template_key": tpl_key or "",
                "demo_unit_rate": get_demo_template_unit_rate(tpl_key),
                "unit": raw.get("unit") or ACTIVITIES[act_key]["default_unit"],
                "ready_for_python_engine": bool(raw.get("ready_for_python_engine")),
            }
        )
    return enriched


def classify_item_phase(item) -> int:
    """Assign an EstimateItem deterministically to Construction Phase 1..4."""
    cat = (getattr(item, "category", "") or "").strip()
    sec = (getattr(item, "work_section", "") or "").strip()
    desc = (getattr(item, "description", "") or "").lower()

    if cat in ("Site Clearance", "Earthwork", "PCC") or sec == "Substructure":
        return 1
    if cat in ("RCC", "Steel", "Masonry"):
        return 2
    if cat in ("Plastering", "Flooring", "Doors & Windows"):
        return 3
    if any(tok in desc for tok in ("excavation", "footing", "foundation", "plinth")):
        return 1
    return 4


def _phase_labour_days_for_items(items: Iterable) -> float:
    total_days = 0.0
    for item in items:
        ra = getattr(item, "rate_analysis", None)
        if not ra:
            continue
        qty = float(getattr(item, "quantity", 0.0) or 0.0)
        for comp in ra.components:
            if comp.resource_type == "Labour":
                total_days += qty * float(comp.effective_coefficient or 0.0)
    return round(total_days, 2)


def build_project_plan(
    project,
    totals: dict,
    abstract: dict,
    aggregated_resources: dict,
    ml_benchmark: Optional[dict] = None,
    crew_factor: float = 1.0,
) -> dict:
    """Generate deterministic phase-wise schedule, cash-flow S-curve, and cost analysis charts."""
    crew_mult = safe_float(crew_factor, "Crew productivity factor", min_value=0.5, max_value=3.0)
    floors = max(1, int(getattr(project, "floors", 1) or 1))
    items_by_phase: dict[int, list] = {1: [], 2: [], 3: [], 4: []}
    for item in project.items:
        items_by_phase[classify_item_phase(item)].append(item)

    subtotal = float(totals.get("subtotal", 0.0) or 0.0)
    grand_total = float(totals.get("grand_total", 0.0) or 0.0)
    markup_ratio = (grand_total / subtotal) if subtotal > 0 else 1.0

    phases: list[dict] = []
    current_start_day = 1
    total_labour_days = 0.0
    missing_rate_count = 0

    for pdef in PHASE_DEFINITIONS:
        pno = pdef["phase_no"]
        p_items = items_by_phase[pno]
        direct_cost = round(sum(float(i.amount or 0.0) for i in p_items), 2)
        allocated_total = round(direct_cost * markup_ratio, 2)
        pct_share = round((direct_cost / subtotal) * 100.0, 2) if subtotal > 0 else 0.0
        labour_days = _phase_labour_days_for_items(p_items)
        total_labour_days += labour_days
        phase_unrated = sum(1 for i in p_items if getattr(i, "rate_analysis", None) is None)
        missing_rate_count += phase_unrated

        effective_crew = round(pdef["base_crew_per_day"] * crew_mult, 1)
        if not p_items:
            duration_days = 0
            start_day = 0
            end_day = 0
            start_week = 0.0
            end_week = 0.0
            basis_note = "No BOQ items staged in this phase yet."
        else:
            curing_extra = pdef["curing_buffer_days"] * (min(floors, 6) if pno == 2 else 1)
            if labour_days > 0:
                raw_days = math.ceil(labour_days / effective_crew) + curing_extra
                duration_days = max(pdef["min_days"], raw_days)
                basis_note = (
                    f"{labour_days:.1f} labour-days ÷ {effective_crew:g} crew/day"
                    + (f" + {curing_extra}d curing" if curing_extra else "")
                )
            else:
                # Fallback heuristic when BOQ items lack attached Rate Analysis labour coefficients
                raw_days = max(pdef["min_days"], round((len(p_items) * 4 + direct_cost / 250_000.0) / crew_mult))
                duration_days = max(pdef["min_days"], int(raw_days)) + curing_extra
                basis_note = f"Indicative ({len(p_items)} BOQ item(s); attach Rate Analysis for crew-driven duration)"

            start_day = current_start_day
            end_day = start_day + duration_days - 1
            start_week = round((start_day - 1) / 6.0 + 1.0, 1)
            end_week = round(end_day / 6.0, 1)

            # Controlled civil engineering overlap: next phase starts once ~70% of current phase completes
            advance = max(2, math.floor(duration_days * 0.70))
            current_start_day = start_day + advance

        phases.append(
            {
                "phase_no": pno,
                "code": pdef["code"],
                "name": pdef["name"],
                "description": pdef["description"],
                "color": pdef["color"],
                "item_count": len(p_items),
                "items": p_items,
                "direct_cost": direct_cost,
                "allocated_total": allocated_total,
                "pct_share": pct_share,
                "labour_days": labour_days,
                "crew_size": effective_crew,
                "duration_days": duration_days,
                "duration_weeks": round(duration_days / 6.0, 1) if duration_days else 0.0,
                "start_day": start_day,
                "end_day": end_day,
                "start_week": start_week,
                "end_week": end_week,
                "basis_note": basis_note,
            }
        )

    active_phases = [p for p in phases if p["item_count"] > 0]
    total_duration_days = max((p["end_day"] for p in active_phases), default=0)
    total_duration_weeks = math.ceil(total_duration_days / 6.0) if total_duration_days else 0

    # Build week-by-week cash-flow S-curve
    cash_flow_weeks: list[dict] = []
    if total_duration_weeks > 0:
        weekly_spend = [0.0] * total_duration_weeks
        for p in active_phases:
            w_start = max(1, math.floor((p["start_day"] - 1) / 6) + 1)
            w_end = max(w_start, math.ceil(p["end_day"] / 6))
            span = max(1, w_end - w_start + 1)
            per_week = p["allocated_total"] / span
            for w in range(w_start, min(w_end, total_duration_weeks) + 1):
                weekly_spend[w - 1] += per_week

        # Reconcile rounding drift against exact grand_total on final active week
        if grand_total > 0 and sum(weekly_spend) > 0:
            scale_fix = grand_total / sum(weekly_spend)
            weekly_spend = [val * scale_fix for val in weekly_spend]

        cum = 0.0
        for idx, wsp in enumerate(weekly_spend, start=1):
            w_rounded = round(wsp, 2)
            cum = round(cum + w_rounded, 2)
            cash_flow_weeks.append(
                {
                    "week": idx,
                    "label": f"W{idx}",
                    "weekly_cost": w_rounded,
                    "cumulative_cost": cum,
                }
            )
        if cash_flow_weeks and grand_total > 0:
            cash_flow_weeks[-1]["cumulative_cost"] = round(grand_total, 2)

    planning_notes: list[str] = []
    if not project.items:
        planning_notes.append("No BOQ items exist yet. Upload a floor plan (PNG/JPG/PDF) or AutoCAD DXF above and approve items to generate your schedule and cost analysis.")
    else:
        empty_phase_names = [p["name"] for p in phases if p["item_count"] == 0]
        if empty_phase_names:
            planning_notes.append(f"Empty construction phases ({len(empty_phase_names)}): {', '.join(empty_phase_names)}.")
        if missing_rate_count > 0:
            planning_notes.append(f"{missing_rate_count} BOQ item(s) lack Rate Analysis; attach templates for material & labour man-day scheduling.")
        if float(totals.get("total_built_up_area", 0.0) or 0.0) <= 0:
            planning_notes.append("Built-up area is 0 m² — update project area per floor to compute ₹/m² and ML benchmark comparison.")

    # Resource snapshot for Cost Analysis panel
    res_summary = aggregated_resources.get("summary", {})
    demo_rate_count = sum(1 for rr in (project.resource_rates or []) if getattr(rr, "is_demo_rate", False))

    # Build CSP-safe chart payloads for charts.js
    phase_cost_chart = json.dumps(
        {
            "type": "hbar",
            "title": "Phase-Wise Allocated Cost (incl. Markups & GST)",
            "items": [
                {"label": p["name"].replace("Phase ", "P"), "value": p["allocated_total"]}
                for p in phases
            ],
        }
    )
    gantt_chart = json.dumps(
        {
            "type": "gantt",
            "title": "Construction Execution Timeline (Days)",
            "total_days": max(total_duration_days, 1),
            "tasks": [
                {
                    "label": p["name"],
                    "start_day": p["start_day"],
                    "duration_days": p["duration_days"],
                    "cost": p["allocated_total"],
                    "color": p["color"],
                }
                for p in active_phases
            ],
        }
    )
    cashflow_chart = json.dumps(
        {
            "type": "line_cashflow",
            "title": "Cumulative Construction Cash-Flow S-Curve",
            "x_labels": [row["label"] for row in cash_flow_weeks],
            "values": [row["cumulative_cost"] for row in cash_flow_weeks],
            "weekly_values": [row["weekly_cost"] for row in cash_flow_weeks],
        }
    )

    return {
        "phases": phases,
        "active_phase_count": len(active_phases),
        "total_duration_days": total_duration_days,
        "total_duration_weeks": total_duration_weeks,
        "total_labour_days": round(total_labour_days, 2),
        "crew_factor": crew_mult,
        "cash_flow_weeks": cash_flow_weeks,
        "planning_notes": planning_notes,
        "demo_rate_count": demo_rate_count,
        "resource_summary": res_summary,
        "ml_benchmark": ml_benchmark,
        "chart_phase_cost_json": phase_cost_chart,
        "chart_gantt_json": gantt_chart,
        "chart_cashflow_json": cashflow_chart,
    }
