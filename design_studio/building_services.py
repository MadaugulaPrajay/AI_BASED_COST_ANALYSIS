"""Phase 4 Active Module: Building Services & Infrastructure Engineering.

Implements deterministic preliminary calculations and engineering schedules for:
1. Water Supply System (Demand Q = P*q, UGT Sump, OHT, Pump Duty, Floor Risers, RWH link)
2. Electrical Power Supply (Connected Load, Diversity/Demand kW & kVA, DB, Earthing, Backup)
3. Sewage & Wastewater System (Return flow, Black/Greywater split, Stacks/ICs, Septic vs Sewer)
4. Stormwater & Seepage Management (Rational Q = C*i*A/1000, Downpipes, Recharge Pit, Seepage)

All design rates (LPCD, diversity, return factor, rainfall intensity) are configurable
and clearly flagged as preliminary estimates requiring licensed MEP engineer verification.
"""

import math
from typing import Any, Iterable, Optional

from . import DesignStudioValidationError, build_module_descriptor
from .building_model import BuildingModel

MODULE_INFO = build_module_descriptor(
    name="building_services",
    phase=4,
    milestone="Water supply, electrical load, sewage & stormwater planning",
    status="active",
    summary="Preliminary water demand/tanks/pump, electrical load/DB, separate sewage & stormwater sizing.",
)

# Configurable IS 1172 / NBC Part 9 reference water demand guidance (L/person/day)
DEFAULT_LPCD_BY_CATEGORY: dict[str, float] = {
    "Residential": 135.0,
    "Commercial": 45.0,
    "Institutional": 60.0,
    "Mixed-Use": 110.0,
}


def calculate_daily_water_demand(population: int | float, demand_litres_per_person_per_day: float) -> dict:
    """Calculate daily domestic water demand using Q = P x q."""
    if float(population) <= 0:
        raise DesignStudioValidationError("Design population must be positive.")
    if float(demand_litres_per_person_per_day) <= 0:
        raise DesignStudioValidationError("Water demand rate (LPCD) must be positive.")
    daily_demand = float(population) * float(demand_litres_per_person_per_day)
    return {
        "population": int(round(float(population))),
        "unit_rate_lpcd": round(float(demand_litres_per_person_per_day), 2),
        "daily_demand_litres": round(daily_demand, 2),
        "daily_demand_kl": round(daily_demand / 1000.0, 3),
        "status": "preliminary_design",
    }


def calculate_connected_load(appliances: Iterable[dict]) -> dict:
    """Compute electrical connected load P_total = sum(quantity * watts_each)."""
    total_watts = 0.0
    results = []
    for appliance in appliances or []:
        quantity = float(appliance.get("quantity", 0))
        watts = float(appliance.get("watts_each", 0))
        if quantity < 0 or watts < 0:
            raise DesignStudioValidationError("Appliance quantity and wattage cannot be negative.")
        load = round(quantity * watts, 2)
        total_watts += load
        results.append(
            {
                "name": str(appliance.get("name") or "Load Item"),
                "quantity": int(quantity) if quantity.is_integer() else round(quantity, 2),
                "watts_each": round(watts, 2),
                "total_watts": load,
            }
        )
    return {
        "appliances": results,
        "connected_load_watts": round(total_watts, 2),
        "connected_load_kw": round(total_watts / 1000.0, 3),
        "status": "preliminary_load_schedule",
    }


def calculate_sewage_flow(
    population: int | float,
    water_demand_litres_per_person_per_day: float,
    return_factor: float = 0.80,
) -> dict:
    """Calculate preliminary wastewater/sewage flow using water return factor (0 < rf <= 1)."""
    if float(population) <= 0:
        raise DesignStudioValidationError("Population must be positive for sewage calculation.")
    if float(water_demand_litres_per_person_per_day) <= 0:
        raise DesignStudioValidationError("Water demand rate must be positive.")
    if not (0.0 < float(return_factor) <= 1.0):
        raise DesignStudioValidationError("Return factor must be between 0 and 1.")
    water_demand = float(population) * float(water_demand_litres_per_person_per_day)
    sewage_flow = water_demand * float(return_factor)
    return {
        "population": int(round(float(population))),
        "water_demand_litres": round(water_demand, 2),
        "return_factor": round(float(return_factor), 3),
        "sewage_flow_litres_per_day": round(sewage_flow, 2),
        "sewage_flow_kl_per_day": round(sewage_flow / 1000.0, 3),
        "status": "preliminary_design",
    }


def calculate_rainwater_runoff(
    roof_area_sqm: float,
    rainfall_mm_per_hour: float,
    runoff_coefficient: float = 0.85,
) -> dict:
    """Calculate peak roof stormwater runoff via Rational Method Q = (A * i * C) / 1000 (m3/hr)."""
    if float(roof_area_sqm) <= 0 or float(rainfall_mm_per_hour) < 0:
        raise DesignStudioValidationError("Roof area must be positive and rainfall non-negative.")
    if not (0.0 <= float(runoff_coefficient) <= 1.0):
        raise DesignStudioValidationError("Runoff coefficient must be between 0 and 1.")
    runoff_m3_per_hour = float(roof_area_sqm) * float(rainfall_mm_per_hour) * float(runoff_coefficient) / 1000.0
    return {
        "roof_area_sqm": round(float(roof_area_sqm), 3),
        "rainfall_mm_per_hour": round(float(rainfall_mm_per_hour), 2),
        "runoff_coefficient": round(float(runoff_coefficient), 3),
        "runoff_m3_per_hour": round(runoff_m3_per_hour, 3),
        "runoff_litres_per_second": round((runoff_m3_per_hour * 1000.0) / 3600.0, 3),
        "status": "preliminary_design",
    }


def derive_default_services_inputs(
    bm: Optional[BuildingModel] = None,
    *,
    category: str = "Residential",
    floors_count: int = 3,
    building_area_m2: float = 111.5,
    plot_area_m2: float = 223.0,
) -> dict[str, Any]:
    """Derive sensible starting occupancy, area & fixture defaults from BuildingModel when available."""
    cat = bm.project_type if bm else category
    n_floors = len(bm.floors) if (bm and bm.floors) else max(1, int(floors_count or 3))
    floor_h = float(bm.floors[0].floor_height_m) if (bm and bm.floors) else 3.0

    if bm and bm.slabs:
        ground_slabs = [s for s in bm.slabs if s.floor_level == bm.floors[0].level_index]
        roof_area = round(sum(s.width_m * s.length_m for s in ground_slabs) or building_area_m2, 2)
    elif bm and bm.rooms:
        g_rooms = [r for r in bm.rooms if r.floor_level == bm.floors[0].level_index]
        roof_area = round(sum(r.width_m * r.length_m for r in g_rooms) or building_area_m2, 2)
    else:
        roof_area = round(float(building_area_m2 or 111.5), 2)

    if bm and bm.site.plot_width_m and bm.site.plot_length_m:
        total_plot = float(bm.site.custom_plot_area_m2 or (bm.site.plot_width_m * bm.site.plot_length_m))
    else:
        total_plot = float(plot_area_m2 or max(roof_area * 1.5, 150.0))
    open_area = round(max(0.0, total_plot - roof_area), 2)

    prog = (bm.program if bm else {}) or {}
    bedrooms_pf = int(prog.get("bedrooms_per_floor", 3) or 2)
    bathrooms_pf = int(prog.get("bathrooms_per_floor", 2) or 2)
    lift_req = str(prog.get("lift_required", "0")) in ("1", "true", "True")

    if cat == "Residential":
        occupancy = max(4, n_floors * max(4, bedrooms_pf * 2))
    elif cat == "Commercial":
        occupancy = max(10, int(round((roof_area * n_floors) / 10.0)))
    elif cat == "Institutional":
        occupancy = max(20, int(round((roof_area * n_floors) / 6.0)))
    else:
        # Mixed-Use: ground commercial + upper residential
        occ_ground = max(8, int(round(roof_area / 12.0)))
        occ_upper = max(1, n_floors - 1) * max(4, bedrooms_pf * 2)
        occupancy = occ_ground + occ_upper

    if bm and bm.service_points:
        lighting_pts = sum(1 for sp in bm.service_points if sp.symbol == "light")
        fan_pts = sum(1 for sp in bm.service_points if sp.symbol == "fan")
        ac_pts = sum(1 for sp in bm.service_points if sp.symbol == "ac")
        wc_count = sum(1 for sp in bm.service_points if sp.symbol == "wc")
    else:
        lighting_pts = max(8, n_floors * 8)
        fan_pts = max(4, n_floors * 4)
        ac_pts = max(2, n_floors * max(1, bedrooms_pf))
        wc_count = max(2, n_floors * bathrooms_pf)

    return {
        "category": cat,
        "floors_count": n_floors,
        "floor_height_m": floor_h,
        "occupancy_count": occupancy,
        "lpcd_rate": DEFAULT_LPCD_BY_CATEGORY.get(cat, 135.0),
        "ugt_days": 1.5,
        "oht_days": 0.75,
        "roof_area_sqm": roof_area,
        "open_area_sqm": open_area,
        "lighting_points": lighting_pts,
        "fan_points": fan_pts,
        "socket_6a_points": max(8, n_floors * 6),
        "power_16a_points": max(3, n_floors * 2),
        "ac_points": ac_pts,
        "lift_kw": 5.5 if lift_req else 0.0,
        "diversity_factor": 0.60,
        "power_factor": 0.85,
        "return_factor": 0.80,
        "sewage_mode": "municipal_sewer",
        "wc_fixtures": wc_count,
        "rainfall_mm_per_hr": 50.0,
        "annual_rainfall_mm": 900.0,
        "runoff_coefficient": 0.85,
    }


def compute_water_supply_schedule(
    *,
    population: int,
    lpcd_rate: float,
    floors_count: int,
    floor_height_m: float = 3.0,
    ugt_storage_days: float = 1.5,
    oht_storage_days: float = 0.75,
    pump_fill_hours: float = 2.0,
    water_source: str = "Municipal Water Connection + Borewell Backup",
) -> dict:
    """Compute preliminary water demand, UGT sump, OHT, pump duty & floor riser distribution."""
    if floors_count < 1:
        raise DesignStudioValidationError("Floors count must be >= 1.")
    if not (0.25 <= float(ugt_storage_days) <= 7.0) or not (0.25 <= float(oht_storage_days) <= 3.0):
        raise DesignStudioValidationError("UGT/OHT storage retention days must be practical (0.25–7 days).")
    if float(pump_fill_hours) <= 0.2:
        raise DesignStudioValidationError("Pump fill window must exceed 0.2 hours.")

    demand = calculate_daily_water_demand(population, lpcd_rate)
    daily_l = demand["daily_demand_litres"]

    ugt_litres = round(daily_l * float(ugt_storage_days), 1)
    oht_litres = round(daily_l * float(oht_storage_days), 1)

    # Tank sizing (depth 2.0m UGT, 1.5m OHT water height + 0.3m freeboard)
    ugt_m3 = round(ugt_litres / 1000.0, 2)
    oht_m3 = round(oht_litres / 1000.0, 2)
    ugt_w = round(math.sqrt(max(1.0, ugt_m3 / 2.0) / 1.5), 2)
    ugt_l = round(max(1.2, ugt_w * 1.5), 2)
    oht_w = round(math.sqrt(max(0.8, oht_m3 / 1.5) / 1.4), 2)
    oht_l = round(max(1.0, oht_w * 1.4), 2)

    # Pump total dynamic head: UGT suction (2.5m) + building height + tank pedestal (2.5m) + 20% friction
    static_head_m = 2.5 + (floors_count * float(floor_height_m)) + 2.5
    total_head_m = round(static_head_m * 1.20, 2)
    pump_flow_lpm = round(oht_litres / (float(pump_fill_hours) * 60.0), 1)
    flow_m3_s = (pump_flow_lpm / 1000.0) / 60.0
    # P_shaft = (rho * g * Q * H) / eta (eta = 0.55 conservative small centrifugal efficiency)
    pump_kw = round(max(0.37, (1000.0 * 9.81 * flow_m3_s * total_head_m) / (1000.0 * 0.55)), 2)
    pump_hp = round(pump_kw / 0.746, 2)

    per_floor_l = round(daily_l / floors_count, 1)
    floor_distribution = [
        {
            "floor": "Ground Floor" if i == 0 else f"Floor {i}",
            "estimated_demand_litres": per_floor_l,
            "riser_size_mm": 25 if floors_count <= 3 else 32,
            "pressure_note": "Gravity down-take (verify PRV if > 4 storeys)" if i == 0 else "Gravity branch header",
        }
        for i in range(floors_count)
    ]

    return {
        **demand,
        "water_source": water_source,
        "flushing_share_litres": round(daily_l * 0.33, 1),
        "domestic_potable_litres": round(daily_l * 0.67, 1),
        "ugt_sump": {
            "days": ugt_storage_days,
            "capacity_litres": ugt_litres,
            "capacity_m3": ugt_m3,
            "prelim_size_m": f"{ugt_l:.2f}m × {ugt_w:.2f}m × 2.30m (incl. 0.3m freeboard)",
        },
        "oht_tank": {
            "days": oht_storage_days,
            "capacity_litres": oht_litres,
            "capacity_m3": oht_m3,
            "water_weight_kn": round(oht_m3 * 9.81, 2),
            "prelim_size_m": f"{oht_l:.2f}m × {oht_w:.2f}m × 1.80m (incl. 0.3m freeboard)",
        },
        "pump_sizing": {
            "total_head_m": total_head_m,
            "flow_lpm": pump_flow_lpm,
            "fill_hours": pump_fill_hours,
            "motor_kw": pump_kw,
            "motor_hp": pump_hp,
        },
        "floor_distribution": floor_distribution,
        "municipal_inlet_mm": 20 if daily_l <= 4000 else (25 if daily_l <= 10000 else 32),
    }


def compute_electrical_schedule(
    *,
    lighting_points: int,
    fan_points: int,
    socket_6a_points: int,
    power_16a_points: int,
    ac_points: int,
    water_pump_kw: float,
    lift_kw: float = 0.0,
    floors_count: int = 3,
    diversity_factor: float = 0.60,
    power_factor: float = 0.85,
) -> dict:
    """Compute preliminary electrical connected load, demand kW/kVA, DB ways & earthing schedule."""
    if not (0.2 <= float(diversity_factor) <= 1.0):
        raise DesignStudioValidationError("Demand / diversity factor must be between 0.2 and 1.0.")
    if not (0.7 <= float(power_factor) <= 1.0):
        raise DesignStudioValidationError("Assumed power factor must be between 0.7 and 1.0.")

    appliances = [
        {"name": "LED Lighting Points (15W avg)", "quantity": max(0, int(lighting_points)), "watts_each": 15.0},
        {"name": "Ceiling / Exhaust Fans (70W avg)", "quantity": max(0, int(fan_points)), "watts_each": 70.0},
        {"name": "6A Convenience Sockets (100W avg)", "quantity": max(0, int(socket_6a_points)), "watts_each": 100.0},
        {"name": "16A Power Sockets (1500W avg)", "quantity": max(0, int(power_16a_points)), "watts_each": 1500.0},
        {"name": "Split AC Points (~1800W each)", "quantity": max(0, int(ac_points)), "watts_each": 1800.0},
        {"name": "Water Supply Pump Motor", "quantity": 1 if water_pump_kw > 0 else 0, "watts_each": round(float(water_pump_kw) * 1000.0, 1)},
    ]
    if float(lift_kw) > 0:
        appliances.append({"name": "Passenger Lift Traction Drive", "quantity": 1, "watts_each": round(float(lift_kw) * 1000.0, 1)})

    base = calculate_connected_load(appliances)
    conn_kw = base["connected_load_kw"]
    max_demand_kw = round(conn_kw * float(diversity_factor), 3)
    demand_kva = round(max_demand_kw / float(power_factor), 2)
    supply_type = "Three-Phase 415V (50Hz)" if max_demand_kw >= 5.0 or ac_points >= 3 or lift_kw > 0 else "Single-Phase 230V (50Hz)"
    earthing_pits = 2 if "Three-Phase" in supply_type else 1
    if lift_kw > 0:
        earthing_pits = max(earthing_pits, 4)

    backup_kw = round(
        ((max(0, int(lighting_points)) * 15.0 + max(0, int(fan_points)) * 70.0 + max(0, int(socket_6a_points)) * 40.0) * 0.70) / 1000.0,
        2,
    )

    floor_boards = []
    n_fl = max(1, int(floors_count))
    for i in range(n_fl):
        fl_conn = round(conn_kw / n_fl, 2)
        floor_boards.append(
            {
                "floor": "Ground Floor" if i == 0 else f"Floor {i}",
                "sub_db": f"SDB-{i}",
                "estimated_kw": fl_conn,
                "mcb_ways": "8-Way SPN DB + 30mA RCCB" if fl_conn < 6.0 else "12-Way TPN/SPN DB + 30mA RCCB",
            }
        )

    return {
        **base,
        "diversity_factor": float(diversity_factor),
        "power_factor": float(power_factor),
        "maximum_demand_kw": max_demand_kw,
        "apparent_power_kva": demand_kva,
        "recommended_supply": supply_type,
        "earthing_pits_count": earthing_pits,
        "earthing_spec": f"{earthing_pits} × Dedicated Earth Pit(s) (IS 3043) + 30mA RCCB/ELCB protection",
        "backup_essential_kw": backup_kw,
        "backup_note": f"~{backup_kw:.2f} kW inverter/DG essential backup (lights, fans & low sockets)",
        "floor_boards": floor_boards,
        "safety_notice": (
            "Preliminary electrical schedule only: cable sizing, breaker fault-current rating, "
            "voltage drop, and DISCOM/CEIG sanction require a licensed electrical engineer."
        ),
    }


def compute_sewage_schedule(
    *,
    population: int,
    lpcd_rate: float,
    return_factor: float = 0.80,
    floors_count: int = 3,
    wc_fixtures: int = 6,
    sewage_mode: str = "municipal_sewer",
    groundwater_depth_m: Optional[float] = None,
    seepage_observed: bool = False,
) -> dict:
    """Compute sanitary sewage/blackwater/greywater volumes, stacks, ICs & septic sizing (strictly separate from stormwater)."""
    base = calculate_sewage_flow(population, lpcd_rate, return_factor)
    daily_l = base["sewage_flow_litres_per_day"]
    blackwater_l = round(daily_l * 0.35, 1)
    greywater_l = round(daily_l * 0.65, 1)

    num_stacks = max(1, math.ceil(max(1, wc_fixtures) / max(1, floors_count)))
    inspection_chambers = max(2, num_stacks + 2)

    septic_sizing = None
    alerts: list[str] = []
    if sewage_mode == "septic_tank":
        # IS 2470 preliminary basis: 24hr hydraulic retention + 2 yr desludging sludge allowance (~0.0708 m3/person)
        retention_m3 = daily_l / 1000.0
        sludge_m3 = population * 0.0708
        vol_m3 = round(max(2.0, retention_m3 + sludge_m3), 2)
        depth_m = 1.5
        area_m2 = vol_m3 / depth_m
        width_m = round(max(0.9, math.sqrt(area_m2 / 2.2)), 2)
        length_m = round(max(1.8, width_m * 2.2), 2)
        septic_sizing = {
            "liquid_capacity_m3": vol_m3,
            "liquid_capacity_litres": round(vol_m3 * 1000.0, 0),
            "prelim_size_m": f"{length_m:.2f}m × {width_m:.2f}m × 1.80m (incl. 0.3m freeboard)",
            "desludging_interval_years": 2,
            "separation_note": "Keep >= 15–18 m horizontal separation from potable UGT sump / borewells.",
        }
        if seepage_observed or (groundwater_depth_m is not None and groundwater_depth_m <= 2.5):
            alerts.append(
                "Shallow groundwater or site seepage observed: avoid open soak pit percolation; "
                "use watertight septic + sealed dispersion or connect to municipal sewer."
            )

    return {
        **base,
        "sewage_mode": sewage_mode,
        "blackwater_litres_per_day": blackwater_l,
        "greywater_litres_per_day": greywater_l,
        "soil_stack_spec": f"{num_stacks} × 110mm UPVC SWR Soil Stack + 50mm Vent Cowl (strictly separate from RWP)",
        "waste_stack_spec": f"{num_stacks} × 75mm UPVC Greywater Stack via Nahni/Gully Trap",
        "inspection_chambers": inspection_chambers,
        "manholes": 1 if sewage_mode == "municipal_sewer" else 2,
        "septic_sizing": septic_sizing,
        "alerts": alerts,
        "separation_notice": "Sanitary sewage & greywater lines are strictly isolated from roof/surface stormwater drains.",
    }


def compute_stormwater_schedule(
    *,
    roof_area_sqm: float,
    open_area_sqm: float,
    rainfall_mm_per_hour: float = 50.0,
    annual_rainfall_mm: float = 900.0,
    runoff_coefficient: float = 0.85,
    site_slope: str = "flat",
    groundwater_depth_m: Optional[float] = None,
    seepage_observed: bool = False,
) -> dict:
    """Compute roof rainwater runoff, downpipes, recharge pit sizing & site seepage separation."""
    roof = calculate_rainwater_runoff(roof_area_sqm, rainfall_mm_per_hour, runoff_coefficient)
    open_c = 0.45
    open_runoff_m3_hr = round(max(0.0, float(open_area_sqm)) * float(rainfall_mm_per_hour) * open_c / 1000.0, 3)
    total_site_runoff_m3_hr = round(roof["runoff_m3_per_hour"] + open_runoff_m3_hr, 3)

    downpipes = max(2, math.ceil(float(roof_area_sqm) / 45.0))
    # 30-min peak roof storm retention sizing for preliminary recharge pit / RWH filter chamber
    recharge_vol_m3 = round(max(1.5, roof["runoff_m3_per_hour"] * 0.5), 2)
    annual_harvest_m3 = round(float(roof_area_sqm) * (float(annual_rainfall_mm) / 1000.0) * float(runoff_coefficient), 2)

    seepage_advisories: list[str] = []
    if seepage_observed:
        seepage_advisories.append(
            "Site seepage flagged: provide perforated subsoil perimeter French drain & damp-proof course (DPC) below plinth."
        )
    if groundwater_depth_m is not None and groundwater_depth_m <= 2.0:
        seepage_advisories.append(
            f"Shallow water table ({groundwater_depth_m:.1f} m): verify RWH recharge pit infiltration capacity before excavation."
        )

    return {
        **roof,
        "open_area_sqm": round(max(0.0, float(open_area_sqm)), 2),
        "open_runoff_m3_per_hour": open_runoff_m3_hr,
        "total_site_runoff_m3_per_hour": total_site_runoff_m3_hr,
        "rainwater_downpipes": downpipes,
        "downpipe_spec": f"{downpipes} × 110mm Rainwater Downpipes + First-Flush Sand/Gravel Filter",
        "recharge_pit_m3": recharge_vol_m3,
        "recharge_pit_litres": round(recharge_vol_m3 * 1000.0, 0),
        "annual_rwh_potential_m3": annual_harvest_m3,
        "annual_rwh_potential_kl": annual_harvest_m3,
        "site_slope": site_slope,
        "discharge_note": f"Maintain 1:100 apron/setback paving slope away from foundations toward municipal storm drain ({site_slope}).",
        "seepage_advisories": seepage_advisories,
    }


def compute_services_schedule(
    *,
    population: int,
    lpcd_rate: float = 135.0,
    floors_count: int = 3,
    floor_height_m: float = 3.0,
    ugt_storage_days: float = 1.5,
    oht_storage_days: float = 0.75,
    lighting_points: int = 24,
    fan_points: int = 12,
    socket_6a_points: int = 18,
    power_16a_points: int = 6,
    ac_points: int = 6,
    lift_kw: float = 0.0,
    diversity_factor: float = 0.60,
    power_factor: float = 0.85,
    return_factor: float = 0.80,
    wc_fixtures: int = 6,
    sewage_mode: str = "municipal_sewer",
    roof_area_sqm: float = 111.5,
    open_area_sqm: float = 111.5,
    rainfall_mm_per_hour: float = 50.0,
    annual_rainfall_mm: float = 900.0,
    runoff_coefficient: float = 0.85,
    site_slope: str = "flat",
    groundwater_depth_m: Optional[float] = None,
    seepage_observed: bool = False,
    water_source: str = "Municipal Water Connection",
) -> dict[str, Any]:
    """Run all 4 deterministic MEP & drainage modules together with cross-discipline checks."""
    water = compute_water_supply_schedule(
        population=population,
        lpcd_rate=lpcd_rate,
        floors_count=floors_count,
        floor_height_m=floor_height_m,
        ugt_storage_days=ugt_storage_days,
        oht_storage_days=oht_storage_days,
        water_source=water_source,
    )
    electrical = compute_electrical_schedule(
        lighting_points=lighting_points,
        fan_points=fan_points,
        socket_6a_points=socket_6a_points,
        power_16a_points=power_16a_points,
        ac_points=ac_points,
        water_pump_kw=water["pump_sizing"]["motor_kw"],
        lift_kw=lift_kw,
        floors_count=floors_count,
        diversity_factor=diversity_factor,
        power_factor=power_factor,
    )
    sewage = compute_sewage_schedule(
        population=population,
        lpcd_rate=lpcd_rate,
        return_factor=return_factor,
        floors_count=floors_count,
        wc_fixtures=wc_fixtures,
        sewage_mode=sewage_mode,
        groundwater_depth_m=groundwater_depth_m,
        seepage_observed=seepage_observed,
    )
    stormwater = compute_stormwater_schedule(
        roof_area_sqm=roof_area_sqm,
        open_area_sqm=open_area_sqm,
        rainfall_mm_per_hour=rainfall_mm_per_hour,
        annual_rainfall_mm=annual_rainfall_mm,
        runoff_coefficient=runoff_coefficient,
        site_slope=site_slope,
        groundwater_depth_m=groundwater_depth_m,
        seepage_observed=seepage_observed,
    )

    assumptions = [
        f"Water LPCD basis = {lpcd_rate:.1f} L/person/day across {population} design occupants (confirm per IS 1172 / local municipal norms).",
        f"UGT retention = {ugt_storage_days} days; OHT retention = {oht_storage_days} days; OHT wet weight = {water['oht_tank']['water_weight_kn']} kN.",
        f"Electrical demand diversity factor = {diversity_factor:.2f} at PF = {power_factor:.2f}; includes {water['pump_sizing']['motor_kw']} kW water pump.",
        f"Sanitary return factor = {return_factor:.2f} ({sewage_mode.replace('_', ' ')}); stormwater strictly isolated from sewage.",
        f"Roof peak storm intensity = {rainfall_mm_per_hour:.1f} mm/hr (C = {runoff_coefficient:.2f}) — replace with local IMD IDF curve.",
    ]

    return {
        "water": water,
        "electrical": electrical,
        "sewage": sewage,
        "stormwater": stormwater,
        "assumptions": assumptions,
        "summary": {
            "occupancy": int(population),
            "lpcd_rate": float(lpcd_rate),
            "daily_water_kl": water["daily_demand_kl"],
            "ugt_litres": water["ugt_sump"]["capacity_litres"],
            "oht_litres": water["oht_tank"]["capacity_litres"],
            "oht_weight_kn": water["oht_tank"]["water_weight_kn"],
            "pump_kw": water["pump_sizing"]["motor_kw"],
            "connected_load_kw": electrical["connected_load_kw"],
            "max_demand_kw": electrical["maximum_demand_kw"],
            "demand_kva": electrical["apparent_power_kva"],
            "sewage_litres_per_day": sewage["sewage_flow_litres_per_day"],
            "roof_runoff_m3_hr": stormwater["runoff_m3_per_hour"],
            "rwh_recharge_litres": stormwater["recharge_pit_litres"],
        },
        "engineering_disclaimer": (
            "Preliminary Building Services Sizing Only: MEP pipe diameters, pump head curve, electrical "
            "short-circuit & cable sizing, septic percolation, and municipal connections require licensed specialist approval."
        ),
    }
