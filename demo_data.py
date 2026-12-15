"""Demonstration project builder: 2-Storey Residential Villa with Parking Space & Swimming Pool.

All quantities are calculated via quantity_engine (IS 1200) and saved as MeasurementRow entries;
rates use clearly labelled demonstration defaults via rate_engine until local/SOR rates are entered.
"""

from bbs_engine import infer_work_section
from quantity_engine import (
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


def create_villa_parking_pool_demo(
    db,
    Project,
    EstimateItem,
    MeasurementRow,
    sync_item_fn,
    apply_rate_template_fn,
):
    """Create and persist a complete demonstration project in SQLite."""
    project = Project(
        name="2-Storey Villa with Parking & Swimming Pool (Demo)",
        building_type="Residential",
        floors=2,
        location="Visakhapatnam, Andhra Pradesh",
        built_up_area=120.0,
        total_built_up_area=240.0,
        contingency_pct=3.0,
        overhead_pct=5.0,
        contractor_profit_pct=10.0,
        gst_pct=18.0,
    )
    db.session.add(project)
    db.session.flush()

    def _add_measured(description, category, unit, rows, template_key=None, notes="", work_section=None):
        resolved_section = work_section or infer_work_section(description, category, "Measured")
        item = EstimateItem(
            project_id=project.id,
            description=description,
            category=category,
            work_section=resolved_section,
            item_type="Measured",
            unit=unit,
            measurement_notes=notes,
            quantity=0.0,
            rate=0.0,
            amount=0.0,
        )
        db.session.add(item)
        db.session.flush()
        for r in rows:
            db.session.add(MeasurementRow(item_id=item.id, **r))
        db.session.flush()
        sync_item_fn(item)
        if template_key:
            apply_rate_template_fn(item, template_key, rate_source="local")
        return item

    # 1. Site clearance (18m x 14m plot + 1m margin = 320 m2)
    sc = calculate_site_clearance(1, 18.0, 14.0, extra_margin=1.0)
    _add_measured(
        "Site Clearance (Villa, Parking & Pool Plot)",
        "Site Clearance",
        "m2",
        sc["rows"],
        "site_clearance",
        sc["is_code"],
    )

    # 2. Earthwork excavation (villa trenches + pool pit + parking subgrade)
    ew_villa = calculate_earthwork_excavation(
        "centre_line", total_centre_length=44.0, trench_width=0.9, depth=1.2
    )
    ew_pool = calculate_earthwork_excavation(
        "standard", nos=1, length=6.6, breadth=4.6, depth=1.6
    )
    ew_pool["rows"][0]["sub_description"] = "Swimming pool excavation pit (6.6 x 4.6 x 1.6 m)"
    ew_park = calculate_earthwork_excavation(
        "standard", nos=1, length=6.0, breadth=5.0, depth=0.3
    )
    ew_park["rows"][0]["sub_description"] = "Parking space subgrade excavation (6.0 x 5.0 x 0.3 m)"
    _add_measured(
        "Earthwork Excavation (Villa Trenches, Parking & Pool Pit)",
        "Earthwork",
        "m3",
        ew_villa["rows"] + ew_pool["rows"] + ew_park["rows"],
        "earthwork_excavation",
        "IS 1200 (Part 1): Combined villa trenches, parking & swimming pool",
    )

    # 3. PCC M10 (1:3:6) bed
    pcc_villa = calculate_pcc("centre_line", total_centre_length=44.0, trench_width=0.9, thickness=0.15)
    pcc_pool = calculate_pcc("standard", nos=1, length=6.4, breadth=4.4, thickness=0.15)
    pcc_pool["rows"][0]["sub_description"] = "Swimming pool levelling PCC bed"
    pcc_park = calculate_pcc("standard", nos=1, length=6.0, breadth=5.0, thickness=0.10)
    pcc_park["rows"][0]["sub_description"] = "Covered parking sub-base PCC bed"
    _add_measured(
        "PCC M10 (1:3:6) below Footings, Parking & Swimming Pool",
        "PCC",
        "m3",
        pcc_villa["rows"] + pcc_pool["rows"] + pcc_park["rows"],
        "pcc_m10",
        "IS 1200 (Part 2): Lean concrete bedding",
    )

    # 4. RCC Footings (12 isolated footings)
    ftg = calculate_rcc_footings("rectangular", nos=12, length=1.5, breadth=1.5, depth=0.35)
    _add_measured(
        "RCC M20 Isolated Footings (12 nos.)",
        "RCC",
        "m3",
        ftg["rows"],
        "rcc_m20",
        ftg["is_code"],
    )

    # 5. RCC Columns (12 columns across 2 storeys = 6.0 m)
    cols = calculate_rcc_columns("rectangular", nos=12, breadth=0.30, depth=0.45, height=6.0)
    _add_measured(
        "RCC M20 Columns (Ground + First Floor)",
        "RCC",
        "m3",
        cols["rows"],
        "rcc_m20",
        cols["is_code"],
    )

    # 6. RCC Beams
    beams = calculate_rcc_beams(nos=12, clear_span=4.5, breadth=0.23, rib_depth=0.375)
    _add_measured(
        "RCC M20 Plinth & Floor Beams",
        "RCC",
        "m3",
        beams["rows"],
        "rcc_m20",
        beams["is_code"],
    )

    # 7. RCC Slabs (2 villa floors minus stair well + covered parking roof slab)
    slab_villa = calculate_rcc_slabs(
        nos=2,
        length=12.0,
        breadth=10.0,
        thickness=0.125,
        cutouts=[{"label": "Staircase cutout (2 floors)", "nos": 2, "width": 2.5, "height": 2.0}],
    )
    slab_park = calculate_rcc_slabs(nos=1, length=6.0, breadth=5.0, thickness=0.125)
    slab_park["rows"][0]["sub_description"] = "Covered parking porch roof slab (6.0 x 5.0 x 0.125 m)"
    _add_measured(
        "RCC M20 Roof & Floor Slabs (2 Storeys + Parking Porch)",
        "RCC",
        "m3",
        slab_villa["rows"] + slab_park["rows"],
        "rcc_m20",
        "IS 1200 (Part 2): 2 villa slabs (cutout deducted) + parking slab",
    )

    # 8. RCC M25 Swimming Pool Shell (6.0 x 4.0 x 1.5 m internal)
    pool_base = calculate_rcc_slabs(nos=1, length=6.4, breadth=4.4, thickness=0.20)
    pool_base["rows"][0]["sub_description"] = "Swimming pool RCC base raft (6.4 x 4.4 x 0.20 m)"
    pool_lw = calculate_brick_masonry("standard", nos=2, length=6.4, wall_thickness=0.20, height=1.5)
    pool_lw["rows"][0]["sub_description"] = "Swimming pool RCC long walls (2 x 6.4 x 0.20 x 1.5 m)"
    pool_lw["rows"][0]["is_rule"] = "IS 1200 (Part 2): Water-retaining RCC wall"
    pool_sw = calculate_brick_masonry("standard", nos=2, length=4.0, wall_thickness=0.20, height=1.5)
    pool_sw["rows"][0]["sub_description"] = "Swimming pool RCC short walls (2 x 4.0 x 0.20 x 1.5 m)"
    pool_sw["rows"][0]["is_rule"] = "IS 1200 (Part 2): Water-retaining RCC wall"
    _add_measured(
        "RCC M25 Swimming Pool Shell (6.0 x 4.0 x 1.5 m)",
        "RCC",
        "m3",
        pool_base["rows"] + pool_lw["rows"] + pool_sw["rows"],
        "rcc_m25",
        "IS 1200 (Part 2): Waterproofed M25 swimming pool base & walls",
    )

    # 9. Reinforcement steel (preliminary 110 kg/m3 across total RCC = 68.200 m3)
    total_rcc_vol = round(9.45 + 9.72 + 4.6575 + 32.5 + 11.872, 3)
    rebar = calculate_reinforcement("steel_ratio", rcc_volume_m3=total_rcc_vol, steel_kg_per_m3=110.0)
    _add_measured(
        "Reinforcement Steel TMT Fe500 (Preliminary Ratio)",
        "Steel",
        "kg",
        rebar["rows"],
        "reinforcement",
        rebar["rule_notes"],
    )

    # 10. Brick masonry (2 storeys, 44 m C/C, 0.23 m thick, 6.0 m cumulative wall height)
    masonry = calculate_brick_masonry(
        "centre_line",
        total_centre_length=44.0,
        wall_thickness=0.23,
        height=6.0,
        openings=[
            {"label": "Doors D1 (2 floors)", "nos": 2, "width": 1.0, "height": 2.1},
            {"label": "Windows W1 (2 floors)", "nos": 8, "width": 1.5, "height": 1.2},
        ],
    )
    _add_measured(
        "Brick Masonry CM 1:6 (230 mm Walls, 2 Storeys)",
        "Masonry",
        "m3",
        masonry["rows"],
        "brick_masonry_cm16",
        masonry["is_code"],
    )

    # 11. Plastering (internal + external walls + ceilings with IS 1200 Part 12 deductions)
    plaster = calculate_plastering(
        wall_nos=1,
        wall_length=44.0,
        wall_height=6.0,
        faces=2,
        ceiling_nos=2,
        ceiling_length=12.0,
        ceiling_breadth=10.0,
        deduction_mode="is1200",
        openings=[
            {"label": "Doors D1", "nos": 2, "width": 1.0, "height": 2.1},
            {"label": "Windows W1", "nos": 8, "width": 1.5, "height": 1.2},
        ],
    )
    _add_measured(
        "Internal & External Cement Plastering 12 mm CM 1:6",
        "Plastering",
        "m2",
        plaster["rows"],
        "plaster_12mm_cm16",
        plaster["is_code"],
    )

    # 12. Flooring, parking pavers & swimming pool tiling
    fl_villa = calculate_flooring("floor_area", nos=2, length=12.0, breadth=10.0, deduct_area=4.0)
    fl_park = calculate_flooring("floor_area", nos=1, length=6.0, breadth=5.0)
    fl_park["rows"][0]["sub_description"] = "Covered parking space heavy-duty paving (6.0 x 5.0 m)"
    fl_pool_floor = calculate_flooring("floor_area", nos=1, length=6.0, breadth=4.0)
    fl_pool_floor["rows"][0]["sub_description"] = "Swimming pool floor ceramic tiling (6.0 x 4.0 m)"
    fl_pool_walls = calculate_flooring("skirting_m2", nos=1, length=6.0, breadth=4.0, skirting_height=1.5)
    fl_pool_walls["rows"][0]["sub_description"] = "Swimming pool inner wall tiling (20 m perimeter x 1.5 m)"
    _add_measured(
        "Flooring, Parking Paving & Swimming Pool Tiling",
        "Flooring",
        "m2",
        fl_villa["rows"] + fl_park["rows"] + fl_pool_floor["rows"] + fl_pool_walls["rows"],
        "flooring_tiles",
        "IS 1200 (Part 11): Villa tiles, parking paving & pool tiling",
    )

    # 13. Doors & windows
    dw_doors = calculate_doors_windows("shutter_area", nos=2, width=1.0, height=2.1)
    dw_doors["rows"][0]["sub_description"] = "Main & internal doors D1 (2 nos. x 1.0 x 2.1 m)"
    dw_win = calculate_doors_windows("shutter_area", nos=8, width=1.5, height=1.2)
    dw_win["rows"][0]["sub_description"] = "Glazed windows W1 (8 nos. x 1.5 x 1.2 m)"
    _add_measured(
        "Doors & Windows (Shutters, Frames & Hardware)",
        "Doors & Windows",
        "m2",
        dw_doors["rows"] + dw_win["rows"],
        "doors_windows",
        "IS 1200 (Part 9/10): Doors & windows opening area",
    )

    # 14. Painting
    paint = calculate_painting(
        "wall_ceiling",
        nos=1,
        length=749.4,
        height=1.0,
        faces=1,
    )
    paint["rows"][0]["sub_description"] = "Wall & ceiling emulsion painting (net plastered area 749.4 m2)"
    _add_measured(
        "Painting — Putty, Primer & 2 Coats Emulsion",
        "Painting",
        "m2",
        paint["rows"],
        "painting_2coat",
        paint["is_code"],
    )

    # 15-17. Provisional & Lump-Sum allowances (transparently separated)
    provisional_items = [
        ("Electrical, Plumbing & Sanitary Provisional Allowance", "MEP Allowance", "Provisional", "LS", 1.0, 250000.0, "Provisional allowance pending detailed MEP drawings"),
        ("Swimming Pool Filtration, Pump & Waterproofing Package", "MEP Allowance", "Provisional", "LS", 1.0, 180000.0, "Provisional pool circulation pump, filter & waterproofing"),
        ("Temporary Site Water, Power & Boundary Gate", "General", "Lump-Sum", "LS", 1.0, 65000.0, "Lump-sum site mobilization allowance"),
    ]
    for desc, cat, itype, unit, qty, rate, notes in provisional_items:
        db.session.add(
            EstimateItem(
                project_id=project.id,
                description=desc,
                category=cat,
                work_section=infer_work_section(desc, cat, itype),
                item_type=itype,
                unit=unit,
                measurement_notes=notes,
                quantity=qty,
                rate=rate,
                amount=round(qty * rate, 2),
            )
        )

    db.session.commit()
    return project
