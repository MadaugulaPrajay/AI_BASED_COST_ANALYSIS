"""Phase 5 Active Module: Preliminary Structural Gravity Load, Slab Span & Seismic Checks.

Evaluates conceptual structural adequacy referencing:
- IS 456:2000 (Plain and Reinforced Concrete: span/effective-depth ratio, column axial load check)
- IS 875 Part 1 & Part 2 (Dead & Imposed Live Loads)
- IS 1893 Part 1:2016 (Seismic mass symmetry, OHT eccentricity & slenderness advisories)

Strictly preliminary conceptual checking only — never constitutes structural design approval.
"""

import math
from typing import Any, Optional

from . import DESIGN_DISCLAIMER, DesignStudioValidationError, build_module_descriptor
from .building_model import BuildingModel

MODULE_INFO = build_module_descriptor(
    name="structural_analysis",
    phase=5,
    milestone="Preliminary IS 456 / IS 875 / IS 1893 structural checks",
    status="active",
    summary="Runs preliminary slab span-to-depth, column axial load, footing SBC & seismic proportion checks.",
)

STRUCTURAL_WARNING = (
    "Preliminary Conceptual Sizing Check Only — NOT structural engineering design or approval. "
    "Soil SBC, seismic zone (IS 1893), wind loads (IS 875 Part 3), and reinforcement detailing (IS 456 / IS 13920) "
    "must be analyzed and stamped by a licensed structural engineer. "
    + DESIGN_DISCLAIMER
)

LIVE_LOAD_DEFAULTS_KN_M2: dict[str, float] = {
    "Residential": 2.0,
    "Commercial": 4.0,
    "Institutional": 3.5,
    "Mixed-Use": 3.0,
}

CONCRETE_FCK_MPA: dict[str, float] = {"M20": 20.0, "M25": 25.0, "M30": 30.0, "M35": 35.0}
STEEL_FY_MPA: dict[str, float] = {"Fe415": 415.0, "Fe500": 500.0, "Fe500D": 500.0, "Fe550D": 550.0}


def run_preliminary_checks(
    model: BuildingModel,
    *,
    live_load_kn_m2: Optional[float] = None,
    floor_finish_kn_m2: float = 1.5,
    soil_sbc_kpa: Optional[float] = None,
    concrete_grade: str = "M25",
    steel_grade: str = "Fe500D",
    seismic_zone: str = "III",
) -> dict[str, Any]:
    """Run preliminary gravity, column axial, footing bearing, slab span & seismic proportion checks."""
    if not model or not model.floors or (not model.rooms and not model.slabs):
        raise DesignStudioValidationError("BuildingModel must contain floors and rooms/slabs for structural checks.")

    fck = CONCRETE_FCK_MPA.get(concrete_grade, 25.0)
    fy = STEEL_FY_MPA.get(steel_grade, 500.0)
    ll_val = float(live_load_kn_m2 if live_load_kn_m2 is not None else LIVE_LOAD_DEFAULTS_KN_M2.get(model.project_type, 2.0))
    if ll_val <= 0 or float(floor_finish_kn_m2) < 0:
        raise DesignStudioValidationError("Live load must be positive and floor finish load non-negative.")

    sbc_assumed = False
    eff_sbc = soil_sbc_kpa or model.site.soil_bearing_kpa
    if eff_sbc is None or float(eff_sbc) <= 0:
        eff_sbc = 150.0
        sbc_assumed = True
    eff_sbc = float(eff_sbc)

    floors = sorted(model.floors, key=lambda f: f.level_index)
    n_floors = len(floors)
    total_height_m = sum(f.floor_height_m for f in floors)

    # 1. Gravity Dead + Live Load Takeoff (IS 875 Part 1 & 2)
    slab_dl_kn = sum(s.width_m * s.length_m * s.thickness_m * 25.0 for s in model.slabs)
    floor_area_total_m2 = sum(s.width_m * s.length_m for s in model.slabs) or sum(r.width_m * r.length_m for r in model.rooms)
    finish_dl_kn = floor_area_total_m2 * float(floor_finish_kn_m2)
    wall_dl_kn = sum(
        math.hypot(w.x2_m - w.x1_m, w.y2_m - w.y1_m) * w.height_m * w.thickness_m * 19.0
        for w in model.walls
    )
    col_dl_kn = sum(c.width_m * c.depth_m * c.height_m * 25.0 for c in model.columns)
    oht_kn = float((model.services_summary or {}).get("oht_weight_kn", 25.0))

    total_dl_kn = round(slab_dl_kn + finish_dl_kn + wall_dl_kn + col_dl_kn + oht_kn, 2)
    total_ll_kn = round(floor_area_total_m2 * ll_val, 2)
    service_total_kn = round(total_dl_kn + total_ll_kn, 2)
    factored_total_kn = round(1.5 * service_total_kn, 2)

    # 2. Ground Column Axial Capacity Check (IS 456 Clause 39.3 @ 1.2% assumed preliminary reinforcement)
    g_cols = [c for c in model.columns if c.floor_level == floors[0].level_index]
    num_g_cols = max(1, len(g_cols))
    avg_service_col_kn = round(service_total_kn / num_g_cols, 2)
    avg_factored_col_kn = round(factored_total_kn / num_g_cols, 2)
    col_w = g_cols[0].width_m if g_cols else 0.30
    col_d = g_cols[0].depth_m if g_cols else 0.45
    ag_mm2 = (col_w * 1000.0) * (col_d * 1000.0)
    asc_mm2 = 0.012 * ag_mm2
    ac_mm2 = ag_mm2 - asc_mm2
    # Pu = 0.4*fck*Ac + 0.67*fy*Asc (in N -> kN / 1000)
    col_pu_cap_kn = round((0.4 * fck * ac_mm2 + 0.67 * fy * asc_mm2) / 1000.0, 2)
    col_utilization_pct = round((avg_factored_col_kn / max(1.0, col_pu_cap_kn)) * 100.0, 1)

    # 3. Preliminary Footing Area & Bearing Check
    # Include ~10% self-weight for footing + soil overburden under service load
    req_footing_area_m2 = round((avg_service_col_kn * 1.10) / eff_sbc, 3)
    req_footing_side_m = round(max(1.0, math.sqrt(req_footing_area_m2)), 2)

    # 4. Slab Span / Effective Depth Ratio (IS 456 Cl 23.2.1 continuous two-way / one-way threshold)
    enclosed_rooms = [r for r in model.rooms if r.is_enclosed]
    max_short_span = max((min(r.width_m, r.length_m) for r in enclosed_rooms), default=4.0)
    slab_thk_m = floors[0].slab_thickness_m
    eff_depth_m = max(0.08, slab_thk_m - 0.025)
    span_d_ratio = round(max_short_span / eff_depth_m, 1)
    slab_ok = span_d_ratio <= 28.0

    # 5. Seismic & Geometric Proportion Advisory (IS 1893 Part 1:2016)
    g_slabs = [s for s in model.slabs if s.floor_level == floors[0].level_index]
    min_lateral_m = min((min(s.width_m, s.length_m) for s in g_slabs), default=6.0)
    slenderness_hb = round(total_height_m / max(1.0, min_lateral_m), 2)
    has_parking_soft_storey = any("parking" in r.usage.lower() for r in model.rooms if r.floor_level == floors[0].level_index)

    advisories: list[str] = []
    if sbc_assumed:
        advisories.append(
            "Soil Safe Bearing Capacity (SBC) not verified by borehole investigation: 150 kPa assumed only for preliminary sizing."
        )
    if not slab_ok:
        advisories.append(
            f"Max room short-span/effective-depth ratio ({span_d_ratio}) exceeds 28: consider 175–200 mm slab or intermediate secondary beam."
        )
    if col_utilization_pct > 75.0:
        advisories.append(
            f"Average column axial utilization ({col_utilization_pct}%) exceeds 75% conceptual threshold: increase column cross-section or concrete grade."
        )
    if oht_kn > 15.0:
        advisories.append(
            f"Elevated Roof OHT water mass ({oht_kn:.1f} kN) concentrated on corner bay: check IS 1893 torsional eccentricity & support directly over column grid."
        )
    if has_parking_soft_storey and n_floors >= 3:
        advisories.append(
            "Ground floor includes open/parking bay: check IS 1893 open ground storey soft-storey magnification & infill stiffness balance."
        )
    if model.site.seepage_observed or (model.site.groundwater_depth_m is not None and model.site.groundwater_depth_m <= 2.0):
        advisories.append(
            "High water table / seepage observed: provide sulphate-resistant M25+ cover (>=50 mm for footings) and check hydrostatic uplift."
        )

    return {
        "codes_referenced": [
            "IS 456:2000 (Span/Depth & Axial Column Capacity)",
            "IS 875 Part 1 & Part 2 (Dead & Imposed Live Loads)",
            "IS 1893 Part 1:2016 (Seismic Mass Regularity & Soft Storey)",
        ],
        "inputs": {
            "concrete_grade": concrete_grade,
            "steel_grade": steel_grade,
            "live_load_kn_m2": ll_val,
            "floor_finish_kn_m2": float(floor_finish_kn_m2),
            "soil_sbc_kpa": eff_sbc,
            "sbc_assumed": sbc_assumed,
            "seismic_zone": seismic_zone,
        },
        "gravity_loads_kn": {
            "slab_dl": round(slab_dl_kn, 1),
            "finish_dl": round(finish_dl_kn, 1),
            "wall_dl": round(wall_dl_kn, 1),
            "column_dl": round(col_dl_kn, 1),
            "oht_water_dl": round(oht_kn, 1),
            "total_dead_load": total_dl_kn,
            "total_live_load": total_ll_kn,
            "total_service_load": service_total_kn,
            "total_factored_load": factored_total_kn,
        },
        "column_check": {
            "ground_column_count": num_g_cols,
            "assumed_size_mm": f"{int(col_w * 1000)} × {int(col_d * 1000)}",
            "avg_factored_axial_kn": avg_factored_col_kn,
            "prelim_capacity_kn": col_pu_cap_kn,
            "utilization_pct": col_utilization_pct,
            "status": "Conceptual OK" if col_utilization_pct <= 75.0 else "Review Column Size",
        },
        "footing_check": {
            "avg_service_load_kn": avg_service_col_kn,
            "req_area_m2": req_footing_area_m2,
            "suggested_pad_m": f"{req_footing_side_m:.2f} × {req_footing_side_m:.2f} m",
            "status": "Pending Geotech SBC" if sbc_assumed else "Prelim Pad Sized",
        },
        "slab_check": {
            "max_short_span_m": round(max_short_span, 2),
            "slab_thickness_mm": int(slab_thk_m * 1000),
            "span_to_eff_depth": span_d_ratio,
            "status": "Conceptual OK" if slab_ok else "Increase Depth / Add Beam",
        },
        "seismic_check": {
            "building_height_m": round(total_height_m, 2),
            "min_lateral_width_m": round(min_lateral_m, 2),
            "height_width_ratio": slenderness_hb,
            "seismic_zone": seismic_zone,
        },
        "advisories": advisories,
        "structural_warning": STRUCTURAL_WARNING,
    }
