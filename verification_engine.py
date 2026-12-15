"""Engineering Verification & Rounding Audit Engine (IS 1200 / IS 2502).

Provides:
1. Independent hand-calculated vs. software cross-verification for the standard G+2
   residential demonstration building (12 m x 10 m x 3 floors = 360 m2).
2. Automated arithmetic & Measurement Book consistency checks for any user project.
"""

from bbs_engine import calculate_bbs_bar
from calculations import calculate_total_built_up_area
from quantity_engine import (
    calculate_brick_masonry,
    calculate_earthwork_excavation,
    calculate_pcc,
    calculate_plastering,
    calculate_rcc_footings,
    calculate_rcc_slabs,
    calculate_site_clearance,
)


def run_g2_benchmark_cross_check() -> list[dict]:
    """Compare independent hand calculations against Python engine outputs for G+2 (12m x 10m x 3)."""
    checks: list[dict] = []

    def _add(activity: str, is_code: str, formula: str, manual: float, software: float, unit: str, notes: str):
        diff = round(software - manual, 4)
        pct = round((abs(diff) / manual) * 100.0, 4) if manual else 0.0
        checks.append(
            {
                "activity": activity,
                "is_code": is_code,
                "formula": formula,
                "manual_value": round(manual, 4),
                "software_value": round(software, 4),
                "unit": unit,
                "diff": diff,
                "discrepancy_pct": pct,
                "status": "MATCH" if abs(diff) <= 0.005 else "CHECK",
                "notes": notes,
            }
        )

    # 1. Total Built-up Area
    manual_area = 120.0 * 3
    sw_area = calculate_total_built_up_area(120.0, 3)
    _add(
        "Total Built-up Area",
        "Plinth Area Norms",
        "120.0 m²/floor × 3 floors",
        manual_area,
        sw_area,
        "m2",
        "12 m × 10 m footprint across Ground + 2 floors",
    )

    # 2. Site Clearance (1 m working margin all around -> 14 m x 12 m)
    sc = calculate_site_clearance(1, 12.0, 10.0, extra_margin=1.0)
    _add(
        "Site Clearance (1 m working margin)",
        "IS 1200 (Part 1)",
        "(12 + 2×1) × (10 + 2×1)",
        168.0,
        sc["net_quantity"],
        "m2",
        "Includes 1.0 m clearance margin outside outer walls",
    )

    # 3. Earthwork Excavation (Centre-line: 2×12 + 3×10 = 54 m C/L, width 0.90 m, 2 T-junctions -> L_net = 53.10 m, depth 1.20 m)
    ew = calculate_earthwork_excavation(
        "centre_line",
        total_centre_length=54.0,
        trench_width=0.90,
        depth=1.20,
        t_junctions=2,
        cross_junctions=0,
    )
    _add(
        "Earthwork Excavation (Centre-Line)",
        "IS 1200 (Part 1)",
        "[54.0 − 2×(0.90/2)] × 0.90 × 1.20",
        57.348,
        ew["net_quantity"],
        "m3",
        "Exact half-width deduction applied at 2 internal T-junctions",
    )

    # 4. PCC 1:4:8 Levelling Bed (53.10 m × 0.90 m × 0.15 m)
    pcc = calculate_pcc(
        "centre_line",
        total_centre_length=54.0,
        trench_width=0.90,
        thickness=0.15,
        t_junctions=2,
        cross_junctions=0,
    )
    _add(
        "PCC M10 Levelling Course",
        "IS 1200 (Part 2)",
        "53.10 × 0.90 × 0.15",
        7.1685,
        pcc["net_quantity"],
        "m3",
        "Consistent net centre-line length from foundation trench",
    )

    # 5. RCC Footings (6 sloped footings: pad 1.5x1.5x0.30 + frustum 0.35m high top 0.45x0.45)
    ftg = calculate_rcc_footings(
        "sloped",
        nos=6,
        length=1.5,
        breadth=1.5,
        depth=0.30,
        top_length=0.45,
        top_breadth=0.45,
        slope_depth=0.35,
    )
    # Pad = 6*(2.25*0.30)=4.05; Frustum per ftg = (0.35/3)*(2.25 + 0.2025 + sqrt(2.25*0.2025)) = 0.1166667*(2.4525+0.675)=0.364875; ×6 = 2.18925 -> total = 6.23925 -> 6.2393
    _add(
        "RCC Sloped Footings (6 nos.)",
        "IS 1200 (Part 2)",
        "6 × [L1·B1·d1 + (d2/3)·(A1+A2+√(A1A2))]",
        6.2393,
        ftg["net_quantity"],
        "m3",
        "Trapezoidal/frustum volume rounded to 4 decimals per MB row",
    )

    # 6. RCC Slabs (3 slabs 12×10×0.125 minus 3 stair cutouts 3.5×2.0)
    slabs = calculate_rcc_slabs(
        nos=3,
        length=12.0,
        breadth=10.0,
        thickness=0.125,
        cutouts=[{"label": "Stair Cutout", "nos": 3, "width": 3.5, "height": 2.0}],
    )
    _add(
        "RCC Roof & Floor Slabs (3 levels)",
        "IS 1200 (Part 2)",
        "3×(12×10×0.125) − 3×(3.5×2.0×0.125)",
        42.375,
        slabs["net_quantity"],
        "m3",
        "Stairwell cutouts (>0.10 m²) deducted in full",
    )

    # 7. Brick Masonry (3 storeys, 44m perimeter, 3.0m height, 0.23m wall, less 3 doors 1×2.1 + 12 windows 1.5×1.2)
    masonry = calculate_brick_masonry(
        "standard",
        nos=3,
        length=44.0,
        wall_thickness=0.23,
        height=3.0,
        openings=[
            {"label": "Doors", "nos": 3, "width": 1.0, "height": 2.1, "thickness": 0.23},
            {"label": "Windows", "nos": 12, "width": 1.5, "height": 1.2, "thickness": 0.23},
        ],
    )
    # Gross = 91.08; Ded = 1.449 + 4.968 = 6.417 -> Net = 84.663
    _add(
        "Brick Masonry (230 mm Outer Walls, 3 Floors)",
        "IS 1200 (Part 3)",
        "3×(44×0.23×3.0) − (3×1.0×2.1×0.23 + 12×1.5×1.2×0.23)",
        84.663,
        masonry["net_quantity"],
        "m3",
        "Openings > 0.10 m² deducted strictly from gross masonry volume",
    )

    # 8. Internal + External Plastering (IS 1200 Part 12 three-tier rule on 12m opening 1.5×1.2=1.8 m2 -> 0.50–3.0 m2 deduct one face!)
    plaster = calculate_plastering(
        wall_nos=3,
        wall_length=44.0,
        wall_height=3.0,
        faces=2,
        deduction_mode="is1200",
        openings=[{"label": "Windows", "nos": 12, "width": 1.5, "height": 1.2}],
    )
    # Gross = 3*44*3*2 = 792.0; each window is 1.8 m2 (0.5..3.0 m2 -> deduct ONE face = 12*1.8 = 21.6) -> 770.40 m2
    _add(
        "Cement Plastering (Both Faces, IS 1200 Pt 12)",
        "IS 1200 (Part 12)",
        "3×44×3×2 − 12×(1.5×1.2) [0.5–3.0 m²: deduct 1 face]",
        770.4,
        plaster["net_quantity"],
        "m2",
        "Follows IS 1200 Part 12 three-tier opening rule (single face deducted)",
    )

    # 9. BBS Rectangular Stirrups (6 columns × 20 ties, Ø8, 0.30×0.45 m, cover 40mm, 2×10d hooks, 3×90° + 2×135° bends)
    bbs = calculate_bbs_bar(
        bar_mark="C1 Stirrup",
        member_type="Column",
        shape="rectangular_stirrup",
        diameter_mm=8,
        member_count=6,
        cover_mm=40,
        member_width=0.30,
        member_depth=0.45,
        n_hooks=2,
        hook_d_factor=10.0,
        bends_90=3,
        bends_135=2,
        bars_per_member=20,
    )
    # cut = 2*(0.22+0.37) + 2*10*0.008 - (3*2+2*3)*0.008 = 1.18 + 0.16 - 0.096 = 1.244 m
    _add(
        "BBS Stirrup Cutting Length (Ø8 mm)",
        "IS 2502 / SP 34",
        "2(0.22+0.37) + 2×10d − (3×2d + 2×3d)",
        1.244,
        bbs["cutting_length_m"],
        "m",
        f"Total 120 ties = {bbs['total_weight_kg']:.3f} kg at d²/162 = {bbs['unit_weight_kg_per_m']:.4f} kg/m",
    )

    return checks


def audit_project_consistency(project, totals: dict, abstract: dict, aggregated: dict) -> list[dict]:
    """Run deterministic arithmetic & standard-compliance checks on any active project."""
    results: list[dict] = []

    # 1. Built-up area formula
    expected_area = calculate_total_built_up_area(project.built_up_area, project.floors)
    area_ok = abs(expected_area - float(project.total_built_up_area or 0.0)) <= 0.01
    results.append(
        {
            "check": "Total Built-Up Area Formula",
            "expected": f"{project.built_up_area:.2f} × {project.floors} = {expected_area:.2f} m²",
            "actual": f"{float(project.total_built_up_area or 0.0):.2f} m²",
            "passed": area_ok,
        }
    )

    # 2. Measurement Book synchronization check
    mb_items = [it for it in project.items if it.measurement_rows]
    mb_mismatch = []
    for it in mb_items:
        net = round(
            sum(float(r.computed_quantity or 0.0) for r in it.measurement_rows if not r.is_deduction)
            - sum(abs(float(r.computed_quantity or 0.0)) for r in it.measurement_rows if r.is_deduction),
            4,
        )
        if abs(net - float(it.quantity or 0.0)) > 0.01:
            mb_mismatch.append(it.description)
    results.append(
        {
            "check": "Measurement Book → BOQ Quantity Sync",
            "expected": f"All {len(mb_items)} MB-backed item(s) match net MB rows",
            "actual": "All synced cleanly" if not mb_mismatch else f"Mismatch on: {', '.join(mb_mismatch[:3])}",
            "passed": len(mb_mismatch) == 0,
        }
    )

    # 3. Item Quantity × Rate = Amount check
    amt_err = [
        it.description
        for it in project.items
        if abs(round(float(it.quantity or 0.0) * float(it.rate or 0.0), 2) - float(it.amount or 0.0)) > 0.05
    ]
    results.append(
        {
            "check": "BOQ Line-Item Arithmetic (Qty × Rate)",
            "expected": f"All {len(project.items)} BOQ line item(s) exact",
            "actual": "Exact" if not amt_err else f"Variance on {len(amt_err)} item(s)",
            "passed": len(amt_err) == 0,
        }
    )

    # 4. Section Abstract Reconciliation
    sec_sum = round(
        abstract["substructure_total"]
        + abstract["superstructure_total"]
        + abstract["site_external_total"]
        + abstract["mep_provisional_total"],
        2,
    )
    results.append(
        {
            "check": "Work-Section Abstract Reconciliation",
            "expected": f"Direct subtotal ₹{totals['subtotal']:,.2f}",
            "actual": f"Sum of 4 sections ₹{sec_sum:,.2f}",
            "passed": abs(sec_sum - totals["subtotal"]) <= 0.10,
        }
    )

    # 5. Grand Total Reconciliation
    calc_grand = round(
        totals["subtotal"]
        + totals["contingency"]
        + totals["overheads"]
        + totals["contractor_profit"]
        + totals["gst_amount"],
        2,
    )
    results.append(
        {
            "check": "Markups & GST Grand Total Check",
            "expected": f"₹{calc_grand:,.2f}",
            "actual": f"₹{totals['grand_total']:,.2f}",
            "passed": abs(calc_grand - totals["grand_total"]) <= 0.10,
        }
    )

    # 6. Rate Analysis & Placeholder Disclosure Audit
    measured_count = sum(1 for it in project.items if it.item_type == "Measured")
    ra_count = sum(1 for it in project.items if it.item_type == "Measured" and it.rate_analysis is not None)
    demo_rates_left = sum(1 for r in project.resource_rates if r.is_demo_rate)
    results.append(
        {
            "check": "Rate Analysis & SOR Placeholder Audit",
            "expected": f"{measured_count} measured item(s) linked; local/SOR rates verified",
            "actual": f"{ra_count}/{measured_count} analysed · {demo_rates_left} sample placeholder rate(s) remaining",
            "passed": measured_count > 0 and ra_count == measured_count and demo_rates_left == 0,
        }
    )

    return results
