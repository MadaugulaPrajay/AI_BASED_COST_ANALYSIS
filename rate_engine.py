"""Resource-based Rate Analysis Engine (Materials, Labour, Equipment, Wastage, Markups & Taxes).

Important engineering note:
All pre-populated sample rates in DEMO_RESOURCE_CATALOG are demonstration placeholders only,
not official CPWD DSR or State SOR rates. Users must enter and verify local market rates and
applicable Schedule of Rates (SOR) values for their project location and year.
"""

from typing import Iterable, Optional

ALLOWED_RESOURCE_TYPES = ("Material", "Labour", "Equipment")
ALLOWED_RATE_SOURCES = ("local", "sor")

# Demonstration placeholder resource rates only — NOT official statutory SOR rates.
DEMO_RESOURCE_CATALOG = (
    {
        "resource_key": "cement_bags",
        "resource_name": "Cement (OPC / PPC 50 kg bag)",
        "resource_type": "Material",
        "unit": "bag",
        "demo_local_rate": 400.0,
        "demo_sor_rate": 380.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "sand_m3",
        "resource_name": "River / M-Sand",
        "resource_type": "Material",
        "unit": "m3",
        "demo_local_rate": 1800.0,
        "demo_sor_rate": 1650.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "aggregate_m3",
        "resource_name": "Coarse Aggregate (20 mm nominal)",
        "resource_type": "Material",
        "unit": "m3",
        "demo_local_rate": 1600.0,
        "demo_sor_rate": 1500.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "steel_kg",
        "resource_name": "Reinforcement Steel (TMT Fe500/550)",
        "resource_type": "Material",
        "unit": "kg",
        "demo_local_rate": 72.0,
        "demo_sor_rate": 70.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "binding_wire_kg",
        "resource_name": "GI Binding Wire (18-20 Gauge)",
        "resource_type": "Material",
        "unit": "kg",
        "demo_local_rate": 95.0,
        "demo_sor_rate": 90.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "bricks_nos",
        "resource_name": "Clay / Fly-Ash Bricks (Standard Modular)",
        "resource_type": "Material",
        "unit": "no.",
        "demo_local_rate": 9.0,
        "demo_sor_rate": 8.5,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "tiles_m2",
        "resource_name": "Vitrified / Ceramic Flooring Tiles",
        "resource_type": "Material",
        "unit": "m2",
        "demo_local_rate": 650.0,
        "demo_sor_rate": 600.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "paint_l",
        "resource_name": "Acrylic Emulsion / Primer Paint",
        "resource_type": "Material",
        "unit": "L",
        "demo_local_rate": 320.0,
        "demo_sor_rate": 300.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "putty_kg",
        "resource_name": "Acrylic / Cement Wall Putty",
        "resource_type": "Material",
        "unit": "kg",
        "demo_local_rate": 35.0,
        "demo_sor_rate": 32.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "joinery_m2",
        "resource_name": "Door / Window Shutter & Frame Material",
        "resource_type": "Material",
        "unit": "m2",
        "demo_local_rate": 2800.0,
        "demo_sor_rate": 2650.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "hardware_set",
        "resource_name": "Doors & Windows Fittings / Hardware",
        "resource_type": "Material",
        "unit": "set",
        "demo_local_rate": 350.0,
        "demo_sor_rate": 320.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "mason_day",
        "resource_name": "Mason (Skilled)",
        "resource_type": "Labour",
        "unit": "day",
        "demo_local_rate": 900.0,
        "demo_sor_rate": 850.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "helper_day",
        "resource_name": "Helper / Mazdoor (Unskilled)",
        "resource_type": "Labour",
        "unit": "day",
        "demo_local_rate": 600.0,
        "demo_sor_rate": 550.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "bar_bender_day",
        "resource_name": "Bar Bender / Fitter (Skilled)",
        "resource_type": "Labour",
        "unit": "day",
        "demo_local_rate": 900.0,
        "demo_sor_rate": 850.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "bhisti_day",
        "resource_name": "Bhisti (Watering / Curing)",
        "resource_type": "Labour",
        "unit": "day",
        "demo_local_rate": 600.0,
        "demo_sor_rate": 550.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "carpenter_day",
        "resource_name": "Carpenter (Skilled)",
        "resource_type": "Labour",
        "unit": "day",
        "demo_local_rate": 950.0,
        "demo_sor_rate": 900.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "painter_day",
        "resource_name": "Painter (Skilled)",
        "resource_type": "Labour",
        "unit": "day",
        "demo_local_rate": 850.0,
        "demo_sor_rate": 800.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "concrete_mixer_hr",
        "resource_name": "Concrete Mixer Machine (Hire)",
        "resource_type": "Equipment",
        "unit": "hr",
        "demo_local_rate": 400.0,
        "demo_sor_rate": 360.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "vibrator_hr",
        "resource_name": "Needle Vibrator (Hire)",
        "resource_type": "Equipment",
        "unit": "hr",
        "demo_local_rate": 180.0,
        "demo_sor_rate": 160.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
    {
        "resource_key": "tools_hr",
        "resource_name": "Site Tools, Scaffolding & Sundries",
        "resource_type": "Equipment",
        "unit": "hr",
        "demo_local_rate": 120.0,
        "demo_sor_rate": 100.0,
        "sor_reference": "Demo Placeholder (Enter Local/Official SOR)",
    },
)

DEMO_CATALOG_BY_KEY = {row["resource_key"]: row for row in DEMO_RESOURCE_CATALOG}


def _c(resource_key: str, base_coefficient: float, wastage_pct: float, formula_note: str) -> dict:
    return {
        "resource_key": resource_key,
        "base_coefficient": base_coefficient,
        "wastage_pct": wastage_pct,
        "formula_note": formula_note,
    }


# Standard civil engineering unit rate templates (coefficients per 1.0 unit of item).
RATE_TEMPLATES = {
    "site_clearance": {
        "name": "Site Clearance & Levelling (per 1 m²)",
        "unit": "m2",
        "category": "Site Clearance",
        "transport_pct": 0.0,
        "other_charges_pct": 1.0,
        "components": [
            _c("helper_day", 0.030, 0.0, "3 helpers clear ~100 m²/day => 0.030 day/m²"),
            _c("tools_hr", 0.010, 0.0, "Clearing hand-tools & disposal allowance"),
        ],
    },
    "earthwork_excavation": {
        "name": "Earthwork Excavation in Ordinary Soil (per 1 m³)",
        "unit": "m3",
        "category": "Earthwork",
        "transport_pct": 0.0,
        "other_charges_pct": 1.5,
        "components": [
            _c("helper_day", 0.330, 0.0, "1 helper excavates ~3.0 m³/day => 0.330 day/m³"),
            _c("mason_day", 0.020, 0.0, "Layout / dressing & level checking"),
            _c("tools_hr", 0.050, 0.0, "Pickaxes, baskets & dewatering sundries"),
        ],
    },
    "pcc_m10": {
        "name": "PCC M10 (1:3:6) below Footings / Floors (per 1 m³)",
        "unit": "m3",
        "category": "PCC",
        "transport_pct": 2.0,
        "other_charges_pct": 1.5,
        "components": [
            _c("cement_bags", 4.440, 2.0, "Dry vol 1.54 ÷ (1+3+6) ÷ 0.0347 m³/bag = 4.44 bags"),
            _c("sand_m3", 0.462, 5.0, "Dry vol 1.54 × 3 / 10 = 0.462 m³"),
            _c("aggregate_m3", 0.924, 5.0, "Dry vol 1.54 × 6 / 10 = 0.924 m³"),
            _c("mason_day", 0.100, 0.0, "1 mason places ~10 m³/day PCC"),
            _c("helper_day", 1.600, 0.0, "Mixing, carrying & ramming crew"),
            _c("bhisti_day", 0.150, 0.0, "Curing & water supply"),
            _c("concrete_mixer_hr", 0.350, 0.0, "Mixer hire per m³"),
        ],
    },
    "pcc_m15": {
        "name": "PCC M15 (1:2:4) Concrete Bed (per 1 m³)",
        "unit": "m3",
        "category": "PCC",
        "transport_pct": 2.0,
        "other_charges_pct": 1.5,
        "components": [
            _c("cement_bags", 6.340, 2.0, "Dry vol 1.54 ÷ (1+2+4) ÷ 0.0347 m³/bag = 6.34 bags"),
            _c("sand_m3", 0.440, 5.0, "Dry vol 1.54 × 2 / 7 = 0.440 m³"),
            _c("aggregate_m3", 0.880, 5.0, "Dry vol 1.54 × 4 / 7 = 0.880 m³"),
            _c("mason_day", 0.100, 0.0, "Mason finishing & level control"),
            _c("helper_day", 1.600, 0.0, "Mixing, carrying & ramming crew"),
            _c("bhisti_day", 0.150, 0.0, "Curing & water supply"),
            _c("concrete_mixer_hr", 0.350, 0.0, "Mixer hire per m³"),
        ],
    },
    "rcc_m20": {
        "name": "RCC M20 (1:1.5:3) Footings / Columns / Beams / Slabs (per 1 m³)",
        "unit": "m3",
        "category": "RCC",
        "transport_pct": 2.0,
        "other_charges_pct": 1.5,
        "components": [
            _c("cement_bags", 8.070, 2.0, "Dry vol 1.54 ÷ (1+1.5+3) ÷ 0.0347 m³/bag = 8.07 bags"),
            _c("sand_m3", 0.420, 5.0, "Dry vol 1.54 × 1.5 / 5.5 = 0.420 m³"),
            _c("aggregate_m3", 0.840, 5.0, "Dry vol 1.54 × 3 / 5.5 = 0.840 m³"),
            _c("mason_day", 0.250, 0.0, "Skilled concrete finishing & leveling"),
            _c("helper_day", 2.000, 0.0, "Batching, conveying & pouring crew"),
            _c("bhisti_day", 0.250, 0.0, "Curing for 7-14 days"),
            _c("concrete_mixer_hr", 0.450, 0.0, "Mixer operation per m³"),
            _c("vibrator_hr", 0.450, 0.0, "Needle vibrator compaction"),
        ],
    },
    "rcc_m25": {
        "name": "RCC M25 Structural Concrete (per 1 m³)",
        "unit": "m3",
        "category": "RCC",
        "transport_pct": 2.0,
        "other_charges_pct": 1.5,
        "components": [
            _c("cement_bags", 8.500, 2.0, "Nominal design reference ~8.50 bags/m³ (adjust per mix design)"),
            _c("sand_m3", 0.420, 5.0, "Fine aggregate ~0.420 m³/m³"),
            _c("aggregate_m3", 0.840, 5.0, "Coarse aggregate ~0.840 m³/m³"),
            _c("mason_day", 0.250, 0.0, "Skilled concrete finishing"),
            _c("helper_day", 2.000, 0.0, "Conveying & pouring crew"),
            _c("bhisti_day", 0.250, 0.0, "Curing"),
            _c("concrete_mixer_hr", 0.450, 0.0, "Mixer operation per m³"),
            _c("vibrator_hr", 0.450, 0.0, "Needle vibrator compaction"),
        ],
    },
    "reinforcement": {
        "name": "Reinforcement Steel (TMT Cutting, Bending & Binding) (per 1 kg)",
        "unit": "kg",
        "category": "Steel",
        "transport_pct": 2.0,
        "other_charges_pct": 1.0,
        "components": [
            _c("steel_kg", 1.000, 5.0, "1.00 kg net steel + 5% cutting/rolling wastage = 1.05 kg"),
            _c("binding_wire_kg", 0.010, 0.0, "~1 kg GI binding wire per 100 kg steel"),
            _c("bar_bender_day", 0.010, 0.0, "1 bar bender processes ~100 kg/day"),
            _c("helper_day", 0.010, 0.0, "1 helper assisting bar bender"),
        ],
    },
    "brick_masonry_cm16": {
        "name": "Brick Masonry CM 1:6 (230 mm / > Half-Brick) (per 1 m³)",
        "unit": "m3",
        "category": "Masonry",
        "transport_pct": 2.0,
        "other_charges_pct": 1.5,
        "components": [
            _c("bricks_nos", 500.0, 5.0, "Standard modular 190×90×90 mm bricks ≈ 500 nos./m³"),
            _c("cement_bags", 1.240, 2.0, "Dry mortar 0.30 ÷ (1+6) ÷ 0.0347 = 1.24 bags"),
            _c("sand_m3", 0.257, 5.0, "Dry mortar 0.30 × 6 / 7 = 0.257 m³"),
            _c("mason_day", 0.750, 0.0, "1 mason lays ~1.33 m³/day brickwork"),
            _c("helper_day", 1.400, 0.0, "Mortar mixing, brick stacking & feeding"),
            _c("bhisti_day", 0.150, 0.0, "Soaking bricks & curing masonry"),
        ],
    },
    "half_brick_cm14": {
        "name": "Half-Brick Masonry CM 1:4 (100/115 mm Wall) (per 1 m²)",
        "unit": "m2",
        "category": "Masonry",
        "transport_pct": 2.0,
        "other_charges_pct": 1.5,
        "components": [
            _c("bricks_nos", 50.0, 5.0, "Standard bricks ≈ 50 nos./m² for half-brick wall"),
            _c("cement_bags", 0.202, 2.0, "Dry mortar 0.035 ÷ (1+4) ÷ 0.0347 = 0.202 bags"),
            _c("sand_m3", 0.028, 5.0, "Dry mortar 0.035 × 4 / 5 = 0.028 m³"),
            _c("mason_day", 0.120, 0.0, "1 mason lays ~8 m²/day"),
            _c("helper_day", 0.200, 0.0, "Helper assisting mason"),
            _c("bhisti_day", 0.030, 0.0, "Soaking & curing"),
        ],
    },
    "plaster_12mm_cm16": {
        "name": "Internal Cement Plaster 12 mm CM 1:6 (per 1 m²)",
        "unit": "m2",
        "category": "Plastering",
        "transport_pct": 2.0,
        "other_charges_pct": 1.5,
        "components": [
            _c("cement_bags", 0.082, 2.0, "Dry mortar ~0.020 m³ ÷ (1+6) ÷ 0.0347 = 0.082 bags"),
            _c("sand_m3", 0.017, 5.0, "Dry mortar 0.020 × 6 / 7 = 0.017 m³"),
            _c("mason_day", 0.090, 0.0, "1 mason plasters ~11 m²/day"),
            _c("helper_day", 0.120, 0.0, "Mortar preparation & scaffolding"),
            _c("bhisti_day", 0.030, 0.0, "Curing"),
        ],
    },
    "plaster_15mm_cm14": {
        "name": "External Cement Plaster 15 mm CM 1:4 (per 1 m²)",
        "unit": "m2",
        "category": "Plastering",
        "transport_pct": 2.0,
        "other_charges_pct": 1.5,
        "components": [
            _c("cement_bags", 0.144, 2.0, "Dry mortar ~0.025 m³ ÷ (1+4) ÷ 0.0347 = 0.144 bags"),
            _c("sand_m3", 0.020, 5.0, "Dry mortar 0.025 × 4 / 5 = 0.020 m³"),
            _c("mason_day", 0.110, 0.0, "1 mason plasters ~9 m²/day external"),
            _c("helper_day", 0.140, 0.0, "Mortar & external scaffolding"),
            _c("bhisti_day", 0.035, 0.0, "Curing"),
        ],
    },
    "flooring_tiles": {
        "name": "Vitrified / Ceramic Tile Flooring (CM 1:4 Bedding) (per 1 m²)",
        "unit": "m2",
        "category": "Flooring",
        "transport_pct": 2.0,
        "other_charges_pct": 1.5,
        "components": [
            _c("tiles_m2", 1.000, 5.0, "1.00 m² tile + 5% cutting/breakage wastage"),
            _c("cement_bags", 0.260, 2.0, "20 mm CM 1:4 bedding + neat cement slurry"),
            _c("sand_m3", 0.024, 5.0, "Mortar sand for 20 mm bedding"),
            _c("mason_day", 0.140, 0.0, "1 tiler lays ~7 m²/day"),
            _c("helper_day", 0.160, 0.0, "Mortar & tile handling"),
        ],
    },
    "painting_2coat": {
        "name": "Painting — Putty + Primer + 2 Coats Emulsion (per 1 m²)",
        "unit": "m2",
        "category": "Painting",
        "transport_pct": 1.0,
        "other_charges_pct": 1.0,
        "components": [
            _c("paint_l", 0.180, 5.0, "Primer + 2 coats emulsion (~0.18 L/m²)"),
            _c("putty_kg", 0.600, 3.0, "2-coat wall putty (~0.60 kg/m²)"),
            _c("painter_day", 0.060, 0.0, "1 painter covers ~16 m²/day finished"),
            _c("helper_day", 0.040, 0.0, "Surface sanding & scaffolding"),
        ],
    },
    "doors_windows": {
        "name": "Doors & Windows Joinery (Shutter, Frame & Fittings) (per 1 m²)",
        "unit": "m2",
        "category": "Doors & Windows",
        "transport_pct": 2.0,
        "other_charges_pct": 1.5,
        "components": [
            _c("joinery_m2", 1.000, 3.0, "Shutter & frame timber/UPVC/aluminium area"),
            _c("hardware_set", 0.500, 0.0, "Hinges, tower bolts, handles (~0.5 set/m²)"),
            _c("carpenter_day", 0.250, 0.0, "Fixing, planing & fitting hardware"),
            _c("helper_day", 0.200, 0.0, "Helper assisting carpenter"),
        ],
    },
}


def compute_rate_side(
    components: Iterable[dict],
    rate_source: str,
    transport_pct: float = 0.0,
    other_charges_pct: float = 0.0,
    overhead_pct: float = 0.0,
    profit_pct: float = 0.0,
    tax_pct: float = 0.0,
) -> dict:
    """Compute unit rate analysis totals for a single rate source ('local' or 'sor')."""
    material_cost = 0.0
    labour_cost = 0.0
    equipment_cost = 0.0
    line_items = []

    for comp in components:
        base_coeff = float(comp["base_coefficient"])
        wastage_pct = float(comp.get("wastage_pct", 0.0) or 0.0)
        eff_coeff = round(base_coeff * (1.0 + wastage_pct / 100.0), 4)
        unit_rate = float(comp["sor_rate"] if rate_source == "sor" else comp["local_rate"])
        line_cost = round(eff_coeff * unit_rate, 2)
        rtype = comp["resource_type"]

        if rtype == "Material":
            material_cost += line_cost
        elif rtype == "Labour":
            labour_cost += line_cost
        else:
            equipment_cost += line_cost

        line_items.append(
            {
                "resource_key": comp["resource_key"],
                "resource_name": comp["resource_name"],
                "resource_type": rtype,
                "unit": comp["unit"],
                "base_coefficient": base_coeff,
                "wastage_pct": wastage_pct,
                "effective_coefficient": eff_coeff,
                "unit_rate": unit_rate,
                "line_cost": line_cost,
                "formula_note": comp.get("formula_note", ""),
            }
        )

    material_cost = round(material_cost, 2)
    labour_cost = round(labour_cost, 2)
    equipment_cost = round(equipment_cost, 2)
    direct_cost = round(material_cost + labour_cost + equipment_cost, 2)

    transport_cost = round(material_cost * (float(transport_pct or 0.0) / 100.0), 2)
    other_charges = round(direct_cost * (float(other_charges_pct or 0.0) / 100.0), 2)
    base_with_charges = round(direct_cost + transport_cost + other_charges, 2)

    overheads = round(base_with_charges * (float(overhead_pct or 0.0) / 100.0), 2)
    contractor_profit = round(base_with_charges * (float(profit_pct or 0.0) / 100.0), 2)
    pre_tax_rate = round(base_with_charges + overheads + contractor_profit, 2)
    tax_amount = round(pre_tax_rate * (float(tax_pct or 0.0) / 100.0), 2)
    unit_rate_total = round(pre_tax_rate + tax_amount, 2)

    return {
        "rate_source": rate_source,
        "lines": line_items,
        "material_cost": material_cost,
        "labour_cost": labour_cost,
        "equipment_cost": equipment_cost,
        "direct_cost": direct_cost,
        "transport_cost": transport_cost,
        "other_charges": other_charges,
        "base_with_charges": base_with_charges,
        "overheads": overheads,
        "contractor_profit": contractor_profit,
        "pre_tax_rate": pre_tax_rate,
        "tax_amount": tax_amount,
        "computed_unit_rate": unit_rate_total,
    }


def compute_dual_rate_analysis(
    components: Iterable[dict],
    rate_source: str = "local",
    transport_pct: float = 0.0,
    other_charges_pct: float = 0.0,
    overhead_pct: float = 0.0,
    profit_pct: float = 0.0,
    tax_pct: float = 0.0,
) -> dict:
    """Compute both Local Market and SOR unit rate analyses for instant side-by-side comparison."""
    comp_list = list(components)
    local_side = compute_rate_side(
        comp_list,
        "local",
        transport_pct=transport_pct,
        other_charges_pct=other_charges_pct,
        overhead_pct=overhead_pct,
        profit_pct=profit_pct,
        tax_pct=tax_pct,
    )
    sor_side = compute_rate_side(
        comp_list,
        "sor",
        transport_pct=transport_pct,
        other_charges_pct=other_charges_pct,
        overhead_pct=overhead_pct,
        profit_pct=profit_pct,
        tax_pct=tax_pct,
    )
    active = sor_side if rate_source == "sor" else local_side
    return {
        "active": active,
        "local": local_side,
        "sor": sor_side,
        "variance_local_minus_sor": round(local_side["computed_unit_rate"] - sor_side["computed_unit_rate"], 2),
    }


def aggregate_project_resources(items: Iterable) -> dict:
    """Aggregate total Material, Labour, and Equipment requirements across all BOQ items with RateAnalysis."""
    totals_by_resource: dict[tuple[str, str, str, str], dict] = {}
    item_comparisons = []
    unlinked_items = []

    total_local_material = 0.0
    total_local_labour = 0.0
    total_local_equipment = 0.0
    total_sor_material = 0.0
    total_sor_labour = 0.0
    total_sor_equipment = 0.0

    for item in items:
        ra = getattr(item, "rate_analysis", None)
        if not ra:
            unlinked_items.append(item)
            continue

        boq_qty = float(item.quantity or 0.0)
        comp_dicts = [
            {
                "resource_key": c.resource_key,
                "resource_name": c.resource_name,
                "resource_type": c.resource_type,
                "unit": c.unit,
                "base_coefficient": c.base_coefficient,
                "wastage_pct": c.wastage_pct,
                "local_rate": c.local_rate,
                "sor_rate": c.sor_rate,
                "formula_note": c.formula_note,
            }
            for c in ra.components
        ]
        dual = compute_dual_rate_analysis(
            comp_dicts,
            rate_source=ra.rate_source,
            transport_pct=ra.transport_pct,
            other_charges_pct=ra.other_charges_pct,
            overhead_pct=ra.overhead_pct,
            profit_pct=ra.profit_pct,
            tax_pct=ra.tax_pct,
        )
        local_unit = dual["local"]["computed_unit_rate"]
        sor_unit = dual["sor"]["computed_unit_rate"]
        local_amount = round(boq_qty * local_unit, 2)
        sor_amount = round(boq_qty * sor_unit, 2)

        item_comparisons.append(
            {
                "item": item,
                "rate_analysis": ra,
                "local_unit_rate": local_unit,
                "sor_unit_rate": sor_unit,
                "local_amount": local_amount,
                "sor_amount": sor_amount,
                "boq_amount": round(float(item.amount or 0.0), 2),
                "variance": round(local_amount - sor_amount, 2),
            }
        )

        for c in ra.components:
            eff_coeff = float(c.effective_coefficient or 0.0)
            req_qty = round(boq_qty * eff_coeff, 4)
            l_cost = round(req_qty * float(c.local_rate or 0.0), 2)
            s_cost = round(req_qty * float(c.sor_rate or 0.0), 2)

            if c.resource_type == "Material":
                total_local_material += l_cost
                total_sor_material += s_cost
            elif c.resource_type == "Labour":
                total_local_labour += l_cost
                total_sor_labour += s_cost
            else:
                total_local_equipment += l_cost
                total_sor_equipment += s_cost

            group_key = (c.resource_key, c.resource_name, c.resource_type, c.unit)
            if group_key not in totals_by_resource:
                totals_by_resource[group_key] = {
                    "resource_key": c.resource_key,
                    "resource_name": c.resource_name,
                    "resource_type": c.resource_type,
                    "unit": c.unit,
                    "total_quantity": 0.0,
                    "tonnes": None,
                    "local_rate": float(c.local_rate or 0.0),
                    "sor_rate": float(c.sor_rate or 0.0),
                    "local_cost": 0.0,
                    "sor_cost": 0.0,
                }
            bucket = totals_by_resource[group_key]
            bucket["total_quantity"] = round(bucket["total_quantity"] + req_qty, 4)
            bucket["local_cost"] = round(bucket["local_cost"] + l_cost, 2)
            bucket["sor_cost"] = round(bucket["sor_cost"] + s_cost, 2)
            if c.resource_key == "steel_kg" or (c.unit.lower() == "kg" and "steel" in c.resource_name.lower()):
                bucket["tonnes"] = round(bucket["total_quantity"] / 1000.0, 4)

    type_order = {"Material": 0, "Labour": 1, "Equipment": 2}
    aggregated_rows = sorted(
        totals_by_resource.values(),
        key=lambda r: (type_order.get(r["resource_type"], 9), r["resource_name"]),
    )

    return {
        "resources": aggregated_rows,
        "materials": [r for r in aggregated_rows if r["resource_type"] == "Material"],
        "labour": [r for r in aggregated_rows if r["resource_type"] == "Labour"],
        "equipment": [r for r in aggregated_rows if r["resource_type"] == "Equipment"],
        "item_comparisons": item_comparisons,
        "unlinked_items": unlinked_items,
        "summary": {
            "local_material_cost": round(total_local_material, 2),
            "local_labour_cost": round(total_local_labour, 2),
            "local_equipment_cost": round(total_local_equipment, 2),
            "local_direct_total": round(total_local_material + total_local_labour + total_local_equipment, 2),
            "sor_material_cost": round(total_sor_material, 2),
            "sor_labour_cost": round(total_sor_labour, 2),
            "sor_equipment_cost": round(total_sor_equipment, 2),
            "sor_direct_total": round(total_sor_material + total_sor_labour + total_sor_equipment, 2),
            "boq_local_total": round(sum(c["local_amount"] for c in item_comparisons), 2),
            "boq_sor_total": round(sum(c["sor_amount"] for c in item_comparisons), 2),
        },
    }
