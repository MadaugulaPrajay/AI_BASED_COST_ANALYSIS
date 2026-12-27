"""Predefined, read-only & calculation-preview tool wrappers for Gemini function calling.

Security boundary:
- Every tool is strictly scoped to a validated Project ORM object supplied by Flask.
- No arbitrary SQL, shell, file-system, or Python eval/exec operations exist here.
- Writes to SQLite are NOT allowed from AI tool calls; extracted calculations require
  explicit user approval via the Flask approval route.
"""

from typing import Any

from calculations import calculate_project_totals
from quantity_engine import (
    ACTIVITIES,
    calculate_brick_masonry,
    calculate_doors_windows,
    calculate_earthwork_excavation,
    calculate_flooring,
    calculate_painting,
    calculate_pcc,
    calculate_plastering,
    calculate_rcc_beams,
    calculate_rcc_columns,
    calculate_rcc_footings,
    calculate_rcc_slabs,
    calculate_reinforcement,
    calculate_site_clearance,
)
from rate_engine import aggregate_project_resources


def get_project_info(project) -> dict[str, Any]:
    """Return verified project metadata, built-up area, and configurable markup/tax settings."""
    totals = calculate_project_totals(project)
    return {
        "project_id": project.id,
        "name": project.name,
        "building_type": project.building_type,
        "location": project.location or "Not specified",
        "floors": project.floors,
        "area_per_floor_m2": totals["area_per_floor"],
        "total_built_up_area_m2": totals["total_built_up_area"],
        "contingency_pct": totals["contingency_pct"],
        "overhead_pct": totals["overhead_pct"],
        "contractor_profit_pct": totals["contractor_profit_pct"],
        "gst_pct": totals["gst_pct"],
        "item_count": len(project.items),
    }


def get_boq_summary(project) -> dict[str, Any]:
    """Return verified project BOQ totals, item-type subtotals, and all BOQ line items."""
    totals = calculate_project_totals(project)
    sorted_items = sorted(project.items, key=lambda i: float(i.amount or 0.0), reverse=True)
    items_out = []
    for item in project.items:
        items_out.append(
            {
                "item_id": item.id,
                "description": item.description,
                "category": item.category,
                "item_type": item.item_type,
                "unit": item.unit,
                "quantity": round(float(item.quantity or 0.0), 4),
                "rate_inr": round(float(item.rate or 0.0), 2),
                "amount_inr": round(float(item.amount or 0.0), 2),
                "share_of_direct_subtotal_pct": (
                    round((float(item.amount or 0.0) / totals["subtotal"]) * 100.0, 2)
                    if totals["subtotal"] > 0
                    else 0.0
                ),
                "measurement_method": item.measurement_method,
                "measurement_row_count": len(item.measurement_rows),
                "has_rate_analysis": item.rate_analysis is not None,
            }
        )

    top_cost_drivers = [
        {
            "description": i.description,
            "category": i.category,
            "amount_inr": round(float(i.amount or 0.0), 2),
            "share_pct": (
                round((float(i.amount or 0.0) / totals["subtotal"]) * 100.0, 2)
                if totals["subtotal"] > 0
                else 0.0
            ),
        }
        for i in sorted_items[:5]
    ]

    return {
        "totals": totals,
        "top_cost_drivers": top_cost_drivers,
        "items": items_out,
    }


def get_bim_vastu_and_services_context(project) -> dict[str, Any]:
    """Return verified SQLite SiteSurvey, VastuAssessment, BuildingModelVersion & BuildingServices summary."""
    import json

    surveys = list(getattr(project, "site_surveys", []) or [])
    vastus = list(getattr(project, "vastu_assessments", []) or [])
    versions = list(getattr(project, "building_model_versions", []) or [])
    services = list(getattr(project, "building_services_plans", []) or [])

    out: dict[str, Any] = {
        "has_site_survey": bool(surveys),
        "has_vastu_assessment": bool(vastus),
        "has_bim_model": bool(versions),
        "has_services_plan": bool(services),
    }
    if surveys:
        sv = surveys[0]
        out["site_survey"] = {
            "category": sv.category,
            "road_direction": getattr(sv, "road_direction", "north"),
            "plot_length_m": sv.plot_length_m,
            "plot_width_m": sv.plot_width_m,
            "proposed_floors": sv.proposed_floors,
            "soil_type": sv.soil_type or "Pending investigation",
            "seepage_observed": bool(getattr(sv, "seepage_observed", False)),
            "warnings": json.loads(sv.unknowns_json or "[]"),
        }
    if vastus:
        va = vastus[0]
        parsed_v = json.loads(va.mandala_findings_json or "{}")
        out["vastu"] = {
            "tradition": va.tradition,
            "zone_resolution": va.zone_resolution,
            "road_direction": va.road_direction,
            "entrance_direction": va.entrance_direction,
            "summary": parsed_v.get("summary", {}),
            "conflicts": json.loads(va.conflicts_json or "[]"),
        }
    if versions:
        mv = versions[0]
        out["bim_revision"] = {
            "version_num": mv.version_num,
            "design_status": mv.design_status,
            "area_and_far": json.loads(mv.nbc_far_check_json or "{}"),
        }
    if services:
        sp = services[0]
        out["building_services"] = {
            "occupancy": sp.occupancy_count,
            "lpcd_rate": sp.lpcd_rate,
            "water": json.loads(sp.water_json or "{}").get("ugt_sump", {}),
            "electrical": json.loads(sp.electrical_json or "{}").get("maximum_demand_kw"),
            "sewage_litres_per_day": json.loads(sp.sewage_json or "{}").get("sewage_flow_litres_per_day"),
            "stormwater_runoff_m3_hr": json.loads(sp.stormwater_json or "{}").get("runoff_m3_per_hour"),
        }
    return out


def get_measurement_breakdown(project, item_id: int | None = None) -> dict[str, Any]:
    """Return detailed IS 1200 Measurement Book rows and formulas for the project or one item."""
    target_items = project.items
    if item_id is not None:
        target_items = [i for i in project.items if i.id == int(item_id)]
        if not target_items:
            return {"error": f"BOQ item #{item_id} was not found in project #{project.id}."}

    breakdown_list = []
    items_without_mb = []
    for item in target_items:
        rows = []
        for r in item.measurement_rows:
            rows.append(
                {
                    "sub_description": r.sub_description,
                    "method": r.method,
                    "is_deduction": bool(r.is_deduction),
                    "nos": r.nos,
                    "length": r.length,
                    "breadth": r.breadth,
                    "depth": r.depth,
                    "multiplier": r.multiplier,
                    "formula_display": r.formula_display,
                    "computed_quantity": r.computed_quantity,
                    "unit": r.unit,
                    "is_rule": r.is_rule,
                }
            )
        if item.item_type == "Measured" and not rows:
            items_without_mb.append(item.description)
        breakdown_list.append(
            {
                "item_id": item.id,
                "description": item.description,
                "item_type": item.item_type,
                "unit": item.unit,
                "net_quantity": round(float(item.quantity or 0.0), 4),
                "measurement_method": item.measurement_method,
                "single_entry_breakdown": item.measurement_breakdown,
                "measurement_rows": rows,
            }
        )

    return {
        "items": breakdown_list,
        "measured_items_without_detailed_mb_rows": items_without_mb,
    }


def get_material_and_labour_requirements(project) -> dict[str, Any]:
    """Aggregate material, labour, and equipment requirements across rate-analysed BOQ items."""
    agg = aggregate_project_resources(project.items)
    demo_rate_count = sum(1 for r in project.resource_rates if r.is_demo_rate)
    return {
        "summary": agg["summary"],
        "materials": agg["materials"],
        "labour": agg["labour"],
        "equipment": agg["equipment"],
        "unlinked_boq_items": [
            {"item_id": i.id, "description": i.description, "amount_inr": round(float(i.amount or 0.0), 2)}
            for i in agg["unlinked_items"]
        ],
        "demo_placeholder_rates_count": demo_rate_count,
    }


def compare_local_vs_sor_rates(project) -> dict[str, Any]:
    """Compare Local Market Rates vs. Schedule of Rates (SOR) across rate-analysed BOQ items."""
    agg = aggregate_project_resources(project.items)
    comparisons = []
    for row in agg["item_comparisons"]:
        comparisons.append(
            {
                "item_id": row["item"].id,
                "description": row["item"].description,
                "quantity": round(float(row["item"].quantity or 0.0), 4),
                "unit": row["item"].unit,
                "active_source": row["rate_analysis"].rate_source,
                "local_unit_rate": row["local_unit_rate"],
                "sor_unit_rate": row["sor_unit_rate"],
                "local_amount": row["local_amount"],
                "sor_amount": row["sor_amount"],
                "variance_local_minus_sor": row["variance"],
            }
        )
    demo_resources = [
        {"resource_name": r.resource_name, "sor_reference": r.sor_reference}
        for r in project.resource_rates
        if r.is_demo_rate
    ]
    return {
        "item_comparisons": comparisons,
        "boq_local_total": agg["summary"]["boq_local_total"],
        "boq_sor_total": agg["summary"]["boq_sor_total"],
        "total_variance_local_minus_sor": round(
            agg["summary"]["boq_local_total"] - agg["summary"]["boq_sor_total"], 2
        ),
        "unlinked_items_count": len(agg["unlinked_items"]),
        "demo_rates_still_in_use": len(demo_resources),
    }


def preview_quantity_calculation(activity_key: str, params: dict[str, Any]) -> dict[str, Any]:
    """Execute the deterministic Python IS 1200 quantity engine for previewing calculations."""
    if activity_key not in ACTIVITIES:
        return {"error": f"Unknown activity '{activity_key}'. Allowed: {', '.join(ACTIVITIES.keys())}"}

    p = params or {}
    try:
        if activity_key == "site_clearance":
            return calculate_site_clearance(
                nos=p.get("nos", 1),
                length=p.get("length"),
                breadth=p.get("breadth"),
                extra_margin=p.get("extra_margin", 0.0),
            )
        if activity_key == "earthwork_excavation":
            return calculate_earthwork_excavation(
                p.get("method", "standard"),
                nos=p.get("nos", 1),
                length=p.get("length"),
                breadth=p.get("breadth"),
                depth=p.get("depth"),
                trench_width=p.get("trench_width"),
                n_long=p.get("n_long", 0),
                long_cc=p.get("long_cc"),
                n_short=p.get("n_short", 0),
                short_cc=p.get("short_cc"),
                total_centre_length=p.get("total_centre_length"),
                t_junctions=p.get("t_junctions", 0),
                cross_junctions=p.get("cross_junctions", 0),
            )
        if activity_key == "pcc":
            return calculate_pcc(
                p.get("method", "standard"),
                nos=p.get("nos", 1),
                length=p.get("length"),
                breadth=p.get("breadth"),
                thickness=p.get("thickness"),
                trench_width=p.get("trench_width"),
                n_long=p.get("n_long", 0),
                long_cc=p.get("long_cc"),
                n_short=p.get("n_short", 0),
                short_cc=p.get("short_cc"),
                total_centre_length=p.get("total_centre_length"),
                t_junctions=p.get("t_junctions", 0),
                cross_junctions=p.get("cross_junctions", 0),
            )
        if activity_key == "rcc_footings":
            return calculate_rcc_footings(
                p.get("mode", "rectangular"),
                nos=p.get("nos", 1),
                length=p.get("length"),
                breadth=p.get("breadth"),
                depth=p.get("depth"),
                top_length=p.get("top_length"),
                top_breadth=p.get("top_breadth"),
                slope_depth=p.get("slope_depth"),
            )
        if activity_key == "rcc_columns":
            return calculate_rcc_columns(
                p.get("shape", "rectangular"),
                nos=p.get("nos", 1),
                breadth=p.get("breadth"),
                depth=p.get("depth"),
                height=p.get("height"),
                diameter=p.get("diameter"),
            )
        if activity_key == "rcc_beams":
            return calculate_rcc_beams(
                nos=p.get("nos", 1),
                clear_span=p.get("clear_span"),
                breadth=p.get("breadth"),
                rib_depth=p.get("rib_depth"),
            )
        if activity_key == "rcc_slabs":
            return calculate_rcc_slabs(
                nos=p.get("nos", 1),
                length=p.get("length"),
                breadth=p.get("breadth"),
                thickness=p.get("thickness"),
                cutouts=p.get("cutouts"),
            )
        if activity_key == "reinforcement":
            return calculate_reinforcement(
                p.get("mode", "bar_length"),
                nos=p.get("nos", 1),
                diameter_mm=p.get("diameter_mm"),
                bar_length_m=p.get("bar_length_m"),
                rcc_volume_m3=p.get("rcc_volume_m3"),
                steel_kg_per_m3=p.get("steel_kg_per_m3"),
            )
        if activity_key == "brick_masonry":
            return calculate_brick_masonry(
                p.get("method", "standard"),
                nos=p.get("nos", 1),
                length=p.get("length"),
                wall_thickness=p.get("wall_thickness"),
                height=p.get("height"),
                n_long=p.get("n_long", 0),
                long_cc=p.get("long_cc"),
                n_short=p.get("n_short", 0),
                short_cc=p.get("short_cc"),
                total_centre_length=p.get("total_centre_length"),
                t_junctions=p.get("t_junctions", 0),
                cross_junctions=p.get("cross_junctions", 0),
                openings=p.get("openings"),
            )
        if activity_key == "plastering":
            return calculate_plastering(
                wall_nos=p.get("wall_nos", 1),
                wall_length=p.get("wall_length"),
                wall_height=p.get("wall_height"),
                faces=p.get("faces", 2),
                ceiling_nos=p.get("ceiling_nos", 0),
                ceiling_length=p.get("ceiling_length"),
                ceiling_breadth=p.get("ceiling_breadth"),
                deduction_mode=p.get("deduction_mode", "is1200"),
                reveal_width=p.get("reveal_width", 0.0),
                frame_full_wall=bool(p.get("frame_full_wall", False)),
                openings=p.get("openings"),
            )
        if activity_key == "flooring":
            return calculate_flooring(
                p.get("mode", "floor_area"),
                nos=p.get("nos", 1),
                length=p.get("length"),
                breadth=p.get("breadth"),
                deduct_area=p.get("deduct_area", 0.0),
                door_deduction_width=p.get("door_deduction_width", 0.0),
                skirting_height=p.get("skirting_height"),
            )
        if activity_key == "painting":
            return calculate_painting(
                p.get("mode", "wall_ceiling"),
                nos=p.get("nos", 1),
                length=p.get("length"),
                height=p.get("height"),
                faces=p.get("faces", 1),
                factor=p.get("factor", 1.0),
                deduction_mode=p.get("deduction_mode", "is1200"),
                openings=p.get("openings"),
            )
        return calculate_doors_windows(
            p.get("mode", "shutter_area"),
            nos=p.get("nos", 1),
            width=p.get("width"),
            height=p.get("height"),
            frame_width=p.get("frame_width"),
            frame_thickness=p.get("frame_thickness"),
            horn_allowance=p.get("horn_allowance", 0.0),
            include_sill=bool(p.get("include_sill", False)),
        )
    except ValueError as exc:
        return {"error": str(exc)}


ALLOWED_TOOL_NAMES = frozenset(
    {
        "get_project_info",
        "get_boq_summary",
        "get_measurement_breakdown",
        "get_material_and_labour_requirements",
        "compare_local_vs_sor_rates",
        "preview_quantity_calculation",
        "get_bim_vastu_and_services_context",
    }
)


def execute_allowed_tool(project, tool_name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute only predefined allowlisted application tools scoped to the active project."""
    if tool_name not in ALLOWED_TOOL_NAMES:
        return {"error": f"Tool '{tool_name}' is not in the allowlisted application functions."}

    safe_args = args or {}
    if tool_name == "get_project_info":
        return get_project_info(project)
    if tool_name == "get_boq_summary":
        return get_boq_summary(project)
    if tool_name == "get_measurement_breakdown":
        raw_id = safe_args.get("item_id")
        item_id = int(raw_id) if raw_id not in (None, "") else None
        return get_measurement_breakdown(project, item_id=item_id)
    if tool_name == "get_material_and_labour_requirements":
        return get_material_and_labour_requirements(project)
    if tool_name == "compare_local_vs_sor_rates":
        return compare_local_vs_sor_rates(project)
    if tool_name == "get_bim_vastu_and_services_context":
        return get_bim_vastu_and_services_context(project)
    if tool_name == "preview_quantity_calculation":
        return preview_quantity_calculation(
            str(safe_args.get("activity_key") or ""),
            safe_args.get("params") if isinstance(safe_args.get("params"), dict) else {},
        )
    return {"error": "Tool dispatch error."}
