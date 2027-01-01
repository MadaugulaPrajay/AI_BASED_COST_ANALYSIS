"""Phase 6 Active Module: Automated BIM + Building Services -> IS 1200 BOQ, MB & BBS Bridge.

Translates an engineer-approved BuildingModel (walls, slabs, columns, footings, openings,
finishes) plus Phase 4 Building Services schedules (water tanks, electrical load, drainage)
into verified Python `quantity_engine` measurement rows, `bbs_engine` steel schedules,
`rate_engine` Rate Analyses, and `EstimateItem` BOQ lines without duplicating calculation engines.
"""

import math
from typing import Any, Callable, Optional

from bbs_engine import calculate_bbs_bar
from planning_engine import get_demo_template_unit_rate
from quantity_engine import (
    calculate_brick_masonry,
    calculate_doors_windows,
    calculate_earthwork_excavation,
    calculate_flooring,
    calculate_painting,
    calculate_pcc,
    calculate_plastering,
    calculate_rcc_columns,
    calculate_rcc_footings,
    calculate_rcc_slabs,
    calculate_reinforcement,
    calculate_site_clearance,
)

from . import DesignStudioValidationError, build_module_descriptor
from .building_design import compute_model_area_breakdown
from .building_model import BuildingModel, compute_model_metrics

MODULE_INFO = build_module_descriptor(
    name="estimation_bridge",
    phase=6,
    milestone="BuildingModel & MEP Services to IS 1200 BOQ, MB, Rate Analysis & BBS bridge",
    status="active",
    summary="Translates approved BuildingModel & MEP Services into verified Measurement Book, BBS & Cost BOQ.",
)

BRIDGE_SYNC_TAG = "[AI_BIM_SYNC]"
BBS_BRIDGE_PREFIX = "[BIM-BBS]"


def summarize_estimable_elements(model: BuildingModel) -> dict[str, Any]:
    """Inspect how many model components can map into existing IS 1200 activities."""
    metrics = compute_model_metrics(model)
    return {
        "model_metrics": metrics,
        "activity_targets": {
            "earthwork_excavation": metrics["footing_count"] or max(1, metrics["column_count"] // max(1, metrics["floor_count"])),
            "rcc_footings": metrics["footing_count"] or max(1, metrics["column_count"] // max(1, metrics["floor_count"])),
            "rcc_columns": metrics["column_count"],
            "rcc_beams": metrics["beam_count"],
            "rcc_slabs": len(model.slabs),
            "brick_masonry": metrics["wall_count"],
            "doors_windows": metrics["opening_count"],
        },
        "ready_for_boq_sync": (
            model.design_status == "approved"
            and metrics["unapproved_assumptions"] == 0
            and (metrics["wall_count"] + len(model.slabs) + metrics["column_count"]) > 0
        ),
    }


def _openings_dicts(model: BuildingModel, *, kinds: tuple[str, ...]) -> list[dict]:
    out = []
    for op in model.doors + model.windows:
        if op.kind in kinds:
            out.append({"label": op.opening_id, "nos": 1, "width": op.width_m, "height": op.height_m})
    return out


def preview_model_cost_takeoff(
    model: BuildingModel,
    *,
    services_summary: Optional[dict] = None,
    footing_side_m: float = 1.40,
    concrete_grade: str = "M25",
    allow_unapproved: bool = True,
) -> dict[str, Any]:
    """Compute complete BOQ + MB + BBS takeoff deterministically from BuildingModel via IS 1200/2502 engines."""
    status = summarize_estimable_elements(model)
    if not allow_unapproved and not status["ready_for_boq_sync"]:
        raise DesignStudioValidationError(
            "BuildingModel must be marked 'approved' with zero unapproved assumptions before syncing to BOQ."
        )
    if not model.floors or (not model.rooms and not model.slabs and not model.walls):
        raise DesignStudioValidationError("BuildingModel must contain floors and geometry before estimating quantities.")

    floors = sorted(model.floors, key=lambda f: f.level_index)
    n_floors = len(floors)
    rcc_tpl = "rcc_m25" if concrete_grade in ("M25", "M30", "M35") else "rcc_m20"

    plot_w = float(model.site.plot_width_m or 12.192)
    plot_l = float(model.site.plot_length_m or 18.288)
    g_cols = [c for c in model.columns if c.floor_level == floors[0].level_index]
    n_footings = max(4, len(g_cols))
    pad_w = round(max(1.0, float(footing_side_m)), 2)

    items_spec: list[dict[str, Any]] = []

    # 1. Site Clearance (Plot Level)
    sc = calculate_site_clearance(1, plot_w, plot_l)
    items_spec.append(
        {
            "description": f"{BRIDGE_SYNC_TAG} Site Clearance & Vegetation Grubbing",
            "category": "Site Clearance",
            "work_section": "Site & External",
            "item_type": "Measured",
            "unit": sc["unit"],
            "rate_template_key": "site_clearance",
            "rows": sc["rows"],
            "quantity": sc["net_quantity"],
            "is_code": sc["is_code"],
        }
    )

    # 2. Earthwork Excavation in Foundation Trenches/Pits (Substructure)
    ex = calculate_earthwork_excavation("standard", nos=n_footings, length=pad_w + 0.30, breadth=pad_w + 0.30, depth=1.50)
    items_spec.append(
        {
            "description": f"{BRIDGE_SYNC_TAG} Earthwork Excavation for Column Footings ({n_footings} Pits)",
            "category": "Earthwork",
            "work_section": "Substructure",
            "item_type": "Measured",
            "unit": ex["unit"],
            "rate_template_key": "earthwork_excavation",
            "rows": ex["rows"],
            "quantity": ex["net_quantity"],
            "is_code": ex["is_code"],
        }
    )

    # 3. Lean PCC 1:4:8 Bed below Footings
    pcc = calculate_pcc("standard", nos=n_footings, length=pad_w + 0.15, breadth=pad_w + 0.15, thickness=0.10)
    items_spec.append(
        {
            "description": f"{BRIDGE_SYNC_TAG} Plain Cement Concrete (PCC 1:4:8) Levelling Bed",
            "category": "PCC",
            "work_section": "Substructure",
            "item_type": "Measured",
            "unit": pcc["unit"],
            "rate_template_key": "pcc_m10",
            "rows": pcc["rows"],
            "quantity": pcc["net_quantity"],
            "is_code": pcc["is_code"],
        }
    )

    # 4. RCC Footings
    ft = calculate_rcc_footings("rectangular", nos=n_footings, length=pad_w, breadth=pad_w, depth=0.40)
    items_spec.append(
        {
            "description": f"{BRIDGE_SYNC_TAG} RCC Isolated Footings ({concrete_grade})",
            "category": "RCC",
            "work_section": "Substructure",
            "item_type": "Measured",
            "unit": ft["unit"],
            "rate_template_key": rcc_tpl,
            "rows": ft["rows"],
            "quantity": ft["net_quantity"],
            "is_code": ft["is_code"],
        }
    )

    # 5. RCC Columns (grouped across all floors)
    if model.columns:
        c0 = model.columns[0]
        col_rows = []
        for fl in floors:
            fl_cols = [c for c in model.columns if c.floor_level == fl.level_index]
            if not fl_cols:
                continue
            res_col = calculate_rcc_columns(
                "rectangular",
                nos=len(fl_cols),
                breadth=c0.width_m,
                depth=c0.depth_m,
                height=fl.floor_height_m,
            )
            for row in res_col["rows"]:
                row["sub_description"] = f"{fl.name}: {row['sub_description']}"
                col_rows.append(row)
        col_qty = round(sum(r["computed_quantity"] for r in col_rows), 4)
        if col_qty > 0:
            items_spec.append(
                {
                    "description": f"{BRIDGE_SYNC_TAG} RCC Columns ({concrete_grade} Framing)",
                    "category": "RCC",
                    "work_section": "Superstructure",
                    "item_type": "Measured",
                    "unit": "m3",
                    "rate_template_key": rcc_tpl,
                    "rows": col_rows,
                    "quantity": col_qty,
                    "is_code": "IS 1200 Part 2",
                }
            )

    # 6. RCC Slabs (floor slabs + roof terrace)
    slab_rows = []
    for sl in model.slabs:
        res_sl = calculate_rcc_slabs(1, sl.width_m, sl.length_m, sl.thickness_m)
        for row in res_sl["rows"]:
            row["sub_description"] = f"Floor Level {sl.floor_level} ({sl.slab_id}): {row['sub_description']}"
            slab_rows.append(row)
    slab_qty = round(sum(r["computed_quantity"] for r in slab_rows), 4)
    if slab_qty > 0:
        items_spec.append(
            {
                "description": f"{BRIDGE_SYNC_TAG} RCC Slabs & Roof Slab ({concrete_grade})",
                "category": "RCC",
                "work_section": "Superstructure",
                "item_type": "Measured",
                "unit": "m3",
                "rate_template_key": rcc_tpl,
                "rows": slab_rows,
                "quantity": slab_qty,
                "is_code": "IS 1200 Part 2",
            }
        )

    # 7. Bar Bending Schedule (IS 2502) + Steel Reinforcement Weight
    g_slab = model.slabs[0] if model.slabs else None
    span_x = round(g_slab.width_m if g_slab else 8.0, 2)
    span_y = round(g_slab.length_m if g_slab else 10.0, 2)
    col_total_h = round(sum(f.floor_height_m for f in floors) + 1.5, 2)

    bbs_inputs = [
        dict(
            bar_mark=f"{BBS_BRIDGE_PREFIX} F1 Footing Bottom Mesh (Both Ways)",
            member_type="Footing",
            shape="straight_or_u_bar",
            diameter_mm=12,
            member_count=n_footings * 2,
            cover_mm=50,
            member_length=pad_w,
            cover_ends=2,
            end_leg_1=0.15,
            end_leg_2=0.15,
            bends_90=2,
            dist_length_m=pad_w,
            spacing_mm=150,
            deduct_cover_from_dist=True,
        ),
        dict(
            bar_mark=f"{BBS_BRIDGE_PREFIX} C1 Column Main Vertical Bars",
            member_type="Column",
            shape="straight_or_u_bar",
            diameter_mm=16,
            member_count=n_footings,
            cover_mm=40,
            member_length=col_total_h,
            cover_ends=1,
            end_leg_1=0.30,
            end_leg_2=0.0,
            bends_90=1,
            lap_count=max(0, n_floors - 1),
            lap_d_factor=50,
            bars_per_member=6,
        ),
        dict(
            bar_mark=f"{BBS_BRIDGE_PREFIX} C1 Column Lateral Stirrups",
            member_type="Column",
            shape="rectangular_stirrup",
            diameter_mm=8,
            member_count=n_footings,
            cover_mm=40,
            member_width=model.columns[0].width_m if model.columns else 0.30,
            member_depth=model.columns[0].depth_m if model.columns else 0.45,
            n_hooks=2,
            hook_d_factor=10,
            bends_90=3,
            bends_135=2,
            bars_per_member=max(12, int(col_total_h / 0.15)),
        ),
        dict(
            bar_mark=f"{BBS_BRIDGE_PREFIX} S1 Floor & Roof Slab Main Bars",
            member_type="Slab",
            shape="cranked_slab_bar",
            diameter_mm=10,
            member_count=n_floors,
            cover_mm=20,
            member_length=span_x,
            cover_ends=2,
            crank_count=1,
            crank_depth_mm=80,
            bends_45=2,
            dist_length_m=span_y,
            spacing_mm=150,
            deduct_cover_from_dist=True,
        ),
    ]
    bbs_rows = [calculate_bbs_bar(**kw) for kw in bbs_inputs]
    total_steel_kg = round(sum(r["total_weight_kg"] for r in bbs_rows), 2)
    rcc_total_vol = round(ft["net_quantity"] + col_qty + slab_qty, 3)
    steel_density_approx = round(total_steel_kg / max(1.0, rcc_total_vol), 1)
    reinf = calculate_reinforcement("steel_ratio", rcc_volume_m3=rcc_total_vol, steel_kg_per_m3=steel_density_approx)
    items_spec.append(
        {
            "description": f"{BRIDGE_SYNC_TAG} TMT Reinforcement Steel Fe500D (IS 2502 BBS Linked)",
            "category": "Steel",
            "work_section": "Superstructure",
            "item_type": "Measured",
            "unit": "kg",
            "rate_template_key": "reinforcement",
            "rows": reinf["rows"],
            "quantity": reinf["net_quantity"],
            "is_code": "IS 2502 / SP 34",
        }
    )

    # 8. Brickwork Masonry (230mm Exterior & 115mm Interior minus Openings)
    ext_len = sum(math.hypot(w.x2_m - w.x1_m, w.y2_m - w.y1_m) for w in model.walls if w.kind == "exterior")
    int_len = sum(math.hypot(w.x2_m - w.x1_m, w.y2_m - w.y1_m) for w in model.walls if w.kind != "exterior")
    avg_h = round(sum(w.height_m for w in model.walls) / max(1, len(model.walls)), 3) if model.walls else 2.85
    ext_t = next((w.thickness_m for w in model.walls if w.kind == "exterior"), 0.23)
    int_t = next((w.thickness_m for w in model.walls if w.kind != "exterior"), 0.115)

    all_ops = _openings_dicts(model, kinds=("door", "window", "ventilator"))
    if ext_len > 0:
        ext_ops = [op for op in all_ops if str(op["label"]).startswith("WIN_")][:10] + [op for op in all_ops if str(op["label"]).startswith("D_F") and "1" in op["label"]][:n_floors]
        bw_ext = calculate_brick_masonry(
            "standard",
            nos=1,
            length=round(ext_len, 3),
            wall_thickness=ext_t,
            height=avg_h,
            openings=ext_ops,
        )
        items_spec.append(
            {
                "description": f"{BRIDGE_SYNC_TAG} External Brick Masonry ({int(ext_t * 1000)}mm CM 1:6)",
                "category": "Masonry",
                "work_section": "Superstructure",
                "item_type": "Measured",
                "unit": bw_ext["unit"],
                "rate_template_key": "brick_masonry_cm16",
                "rows": bw_ext["rows"],
                "quantity": bw_ext["net_quantity"],
                "is_code": bw_ext["is_code"],
            }
        )
    if int_len > 0:
        bw_int = calculate_brick_masonry(
            "half_brick",
            nos=1,
            length=round(int_len, 3),
            wall_thickness=int_t,
            height=avg_h,
        )
        items_spec.append(
            {
                "description": f"{BRIDGE_SYNC_TAG} Internal Partition Half-Brick Masonry ({int(int_t * 1000)}mm CM 1:4)",
                "category": "Masonry",
                "work_section": "Superstructure",
                "item_type": "Measured",
                "unit": bw_int["unit"],
                "rate_template_key": "half_brick_cm14",
                "rows": bw_int["rows"],
                "quantity": bw_int["net_quantity"],
                "is_code": bw_int["is_code"],
            }
        )

    # 9. Cement Plastering (Wall 2 faces + Ceiling slabs minus IS 1200 opening rules)
    total_wall_len = round(ext_len + int_len, 3)
    enclosed_area = round(sum(r.width_m * r.length_m for r in model.rooms if r.is_enclosed), 3)
    if total_wall_len > 0:
        pl = calculate_plastering(
            wall_nos=1,
            wall_length=total_wall_len,
            wall_height=avg_h,
            faces=2,
            ceiling_nos=1 if enclosed_area > 0 else 0,
            ceiling_length=enclosed_area,
            ceiling_breadth=1.0,
            openings=all_ops,
        )
        items_spec.append(
            {
                "description": f"{BRIDGE_SYNC_TAG} Cement Plastering 12mm (Walls & Ceilings)",
                "category": "Plastering",
                "work_section": "Superstructure",
                "item_type": "Measured",
                "unit": pl["unit"],
                "rate_template_key": "plaster_12mm_cm16",
                "rows": pl["rows"],
                "quantity": pl["net_quantity"],
                "is_code": pl["is_code"],
            }
        )

        # 11. Acrylic Emulsion Painting
        pt = calculate_painting(
            "wall_ceiling",
            nos=1,
            length=total_wall_len,
            height=avg_h,
            faces=2,
            openings=all_ops,
        )
        items_spec.append(
            {
                "description": f"{BRIDGE_SYNC_TAG} Putty, Primer & 2-Coat Acrylic Emulsion Painting",
                "category": "Painting",
                "work_section": "Superstructure",
                "item_type": "Measured",
                "unit": pt["unit"],
                "rate_template_key": "painting_2coat",
                "rows": pt["rows"],
                "quantity": pt["net_quantity"],
                "is_code": pt["is_code"],
            }
        )

    # 10. Vitrified Tile Flooring across Rooms
    if model.rooms:
        fl_rows = []
        for rm in model.rooms:
            if not rm.is_enclosed:
                continue
            res_fl = calculate_flooring("floor_area", nos=1, length=rm.width_m, breadth=rm.length_m)
            for row in res_fl["rows"]:
                row["sub_description"] = f"Floor {rm.floor_level} · {rm.name}"
                fl_rows.append(row)
        fl_qty = round(sum(r["computed_quantity"] for r in fl_rows), 4)
        if fl_qty > 0:
            items_spec.append(
                {
                    "description": f"{BRIDGE_SYNC_TAG} Vitrified / Ceramic Tile Flooring & Skirting",
                    "category": "Flooring",
                    "work_section": "Superstructure",
                    "item_type": "Measured",
                    "unit": "m2",
                    "rate_template_key": "flooring_tiles",
                    "rows": fl_rows,
                    "quantity": fl_qty,
                    "is_code": "IS 1200 Part 11",
                }
            )

    # 12. Doors & Windows Joinery
    if all_ops:
        dw_rows = []
        for op in model.doors + model.windows:
            res_dw = calculate_doors_windows("shutter_area", nos=1, width=op.width_m, height=op.height_m)
            for row in res_dw["rows"]:
                row["sub_description"] = f"Floor {op.floor_level} · {op.opening_id} ({op.kind})"
                dw_rows.append(row)
        dw_qty = round(sum(r["computed_quantity"] for r in dw_rows), 4)
        if dw_qty > 0:
            items_spec.append(
                {
                    "description": f"{BRIDGE_SYNC_TAG} Timber Doors & Glazed Windows Joinery",
                    "category": "Doors & Windows",
                    "work_section": "Superstructure",
                    "item_type": "Measured",
                    "unit": "m2",
                    "rate_template_key": "doors_windows",
                    "rows": dw_rows,
                    "quantity": dw_qty,
                    "is_code": "IS 1200 Part 14",
                }
            )

    # 13. Waterproofing (Roof Slab + Wet Toilets)
    roof_slab_area = sum(s.width_m * s.length_m for s in model.slabs if s.floor_level == floors[-1].level_index)
    wet_area = sum(r.width_m * r.length_m for r in model.rooms if "toilet" in r.usage.lower() or "wash" in r.usage.lower())
    wp_area = round(roof_slab_area + wet_area, 2)
    if wp_area > 0:
        items_spec.append(
            {
                "description": f"{BRIDGE_SYNC_TAG} Terrace & Wet-Area Polymer Waterproofing Treatment",
                "category": "Finishing",
                "work_section": "Superstructure",
                "item_type": "Measured",
                "unit": "m2",
                "rate_template_key": None,
                "fallback_rate": 420.0,
                "rows": [
                    {
                        "sub_description": "Terrace Roof + Sunken Toilet Slabs Waterproofing",
                        "method": "IS 1200 Area",
                        "is_deduction": False,
                        "nos": 1,
                        "length": wp_area,
                        "breadth": 1.0,
                        "depth": None,
                        "multiplier": 1.0,
                        "formula_display": f"{wp_area:.2f} m2 × 1",
                        "computed_quantity": wp_area,
                        "unit": "m2",
                        "is_rule": "IS 1200 Part 9 / Brickbat Coba + Chemical",
                    }
                ],
                "quantity": wp_area,
                "is_code": "IS 1200 / Waterproofing",
            }
        )

    # 14 & 15. Building Services Provisional Packages (Linked cleanly to Phase 4 Plumbing & Electrical!)
    srv = services_summary or model.services_summary or {}
    area_b = compute_model_area_breakdown(model)
    bua_m2 = max(10.0, float(area_b["total_built_up_area"]))
    ugt_l = float(srv.get("ugt_litres", 3000.0))
    oht_l = float(srv.get("oht_litres", 1500.0))
    pump_kw = float(srv.get("pump_kw", 0.75))
    conn_kw = float(srv.get("connected_load_kw", 12.0))

    plumbing_allowance = round(max(95000.0, bua_m2 * 1250.0 + (ugt_l + oht_l) * 18.0 + pump_kw * 14000.0), 2)
    electrical_allowance = round(max(85000.0, bua_m2 * 1150.0 + conn_kw * 8500.0), 2)

    items_spec.append(
        {
            "description": f"{BRIDGE_SYNC_TAG} Water Supply, UGT/OHT, Pump, Sanitary & RWH Plumbing Allowance (Provisional)",
            "category": "MEP Allowance",
            "work_section": "MEP & Provisional",
            "item_type": "Provisional",
            "unit": "LS",
            "rate_template_key": None,
            "fallback_rate": plumbing_allowance,
            "rows": [],
            "quantity": 1.0,
            "is_code": "Provisional MEP Allowance (Phase 4 Linked)",
        }
    )
    items_spec.append(
        {
            "description": f"{BRIDGE_SYNC_TAG} Electrical Conduits, Wiring, Sub-DBs, Earthing & Backup Allowance (Provisional)",
            "category": "MEP Allowance",
            "work_section": "MEP & Provisional",
            "item_type": "Provisional",
            "unit": "LS",
            "rate_template_key": None,
            "fallback_rate": electrical_allowance,
            "rows": [],
            "quantity": 1.0,
            "is_code": "Provisional MEP Allowance (Phase 4 Linked)",
        }
    )

    # Preview amounts with demo template rates for clean pre-sync inspection
    preview_total = 0.0
    for it in items_spec:
        tpl_k = it.get("rate_template_key")
        u_rate = get_demo_template_unit_rate(tpl_k) if tpl_k else float(it.get("fallback_rate", 0.0))
        it["preview_unit_rate"] = round(u_rate, 2)
        it["preview_amount"] = round(float(it["quantity"]) * u_rate, 2)
        preview_total += it["preview_amount"]

    bim_total_bua_m2 = round(float(area_b["total_built_up_area"]), 2)
    bua_per_floor_m2 = round(bim_total_bua_m2 / max(1, n_floors), 2)
    return {
        "status": status,
        "items": items_spec,
        "bbs_rows": bbs_rows,
        "total_steel_kg": total_steel_kg,
        "area_per_floor_m2": bua_per_floor_m2,
        "bim_total_built_up_area_m2": bim_total_bua_m2,
        "plinth_area_per_floor_m2": round(area_b["ground_floor_footprint"], 2),
        "bim_total_plinth_area_m2": round(area_b["total_plinth_area"], 2),
        "floors_count": n_floors,
        "preview_direct_subtotal": round(preview_total, 2),
        "engineering_note": (
            "Quantities are generated strictly by Python IS 1200 & IS 2502 engines from BuildingModel geometry. "
            "Plumbing and Electrical allowances are clearly segregated as Provisional Sums until contractor bids arrive."
        ),
    }


def sync_building_model_to_boq(
    db,
    project,
    model: BuildingModel,
    *,
    EstimateItem,
    MeasurementRow,
    BarBendingRow,
    apply_rate_template_fn: Callable,
    sync_item_fn: Callable,
    services_summary: Optional[dict] = None,
    footing_side_m: float = 1.40,
    concrete_grade: str = "M25",
    rate_source: str = "local",
    rate_source_label: str = "",
    rate_edition_date: str = "",
    replace_existing_synced: bool = True,
    require_approved: bool = True,
    active_version_id: Optional[int] = None,
) -> dict[str, Any]:
    """Commit BuildingModel + Services takeoff cleanly into EstimateItem, MeasurementRow, RateAnalysis & BBS."""
    takeoff = preview_model_cost_takeoff(
        model,
        services_summary=services_summary,
        footing_side_m=footing_side_m,
        concrete_grade=concrete_grade,
        allow_unapproved=not require_approved,
    )

    if replace_existing_synced:
        old_items = EstimateItem.query.filter_by(project_id=project.id).all()
        for old in old_items:
            if BRIDGE_SYNC_TAG in (old.description or "") or BRIDGE_SYNC_TAG in (old.measurement_notes or ""):
                db.session.delete(old)
        old_bbs = BarBendingRow.query.filter_by(project_id=project.id).all()
        for br in old_bbs:
            if BBS_BRIDGE_PREFIX in (br.bar_mark or ""):
                db.session.delete(br)
        db.session.flush()

    created_items = 0
    for spec in takeoff["items"]:
        fallback_rate = float(spec.get("fallback_rate", 0.0))
        item = EstimateItem(
            project_id=project.id,
            description=spec["description"][:200],
            category=spec["category"],
            work_section=spec["work_section"],
            item_type=spec["item_type"],
            unit=spec["unit"],
            measurement_notes=f"{BRIDGE_SYNC_TAG} Synced from BIM ({spec['is_code']})"[:250],
            quantity=float(spec["quantity"]),
            rate=fallback_rate,
            amount=round(float(spec["quantity"]) * fallback_rate, 2),
        )
        db.session.add(item)
        db.session.flush()

        if spec["rows"]:
            for rdict in spec["rows"]:
                db.session.add(MeasurementRow(item_id=item.id, **rdict))
            db.session.flush()
            sync_item_fn(item)

        if spec.get("rate_template_key"):
            ra = apply_rate_template_fn(item, spec["rate_template_key"], rate_source=rate_source)
            if rate_source_label:
                ra.rate_source_label = rate_source_label[:140]
            if rate_edition_date:
                ra.rate_edition_date = rate_edition_date[:30]

        created_items += 1

    for bbs_kwargs in takeoff["bbs_rows"]:
        db.session.add(BarBendingRow(project_id=project.id, **bbs_kwargs))

    # Sync Project metadata built-up dimensions cleanly to match selected BIM revision
    project.floors = takeoff["floors_count"]
    project.built_up_area = takeoff["area_per_floor_m2"]
    project.sync_total_area()
    if active_version_id is not None and hasattr(project, "active_design_version_id"):
        project.active_design_version_id = int(active_version_id)
    db.session.flush()

    return {
        "items_synced": created_items,
        "bbs_rows_synced": len(takeoff["bbs_rows"]),
        "total_steel_kg": takeoff["total_steel_kg"],
        "area_per_floor_m2": takeoff["area_per_floor_m2"],
        "bim_total_built_up_area_m2": takeoff["bim_total_built_up_area_m2"],
        "floors_count": takeoff["floors_count"],
    }
