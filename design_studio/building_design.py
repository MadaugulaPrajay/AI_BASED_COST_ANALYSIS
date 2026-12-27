"""Phase 3 Active Module: Architectural Planner, Zoning Envelope & Plinth/Carpet/FAR Engine.

Generates deterministic, non-overlapping Vastu-informed 2D/3D BuildingModel layouts inside
user-confirmed setback bounds, rebuilds walls/columns/openings/stairs/service markers
when room dimensions are edited, and distinguishes Plinth, Built-Up, Carpet, Open Space,
and Permissible FAR/FSI metrics cleanly.
"""

from dataclasses import dataclass
import math
from typing import Any, Iterable, Optional

from . import DESIGN_DISCLAIMER, DesignStudioValidationError, build_module_descriptor
from .building_model import (
    AssumptionSpec,
    BuildingModel,
    ColumnSpec,
    FloorSpec,
    MaterialSpec,
    OpeningSpec,
    RoomSpec,
    ServicePointSpec,
    SetbackSpec,
    SiteSpec,
    SlabSpec,
    StairSpec,
    WallSpec,
)
from .units import from_sqm, normalize_area_unit, to_sqm

MODULE_INFO = build_module_descriptor(
    name="building_design",
    phase=3,
    milestone="Building planning, plinth/carpet/FAR metrics & preliminary layout synthesis",
    status="active",
    summary="Generates editable multi-floor Vastu-informed room plans and separates plinth, carpet, built-up & FAR areas.",
)


@dataclass(frozen=True)
class ZoningRulesConfig:
    """Authority-configurable site development rules (never treated as municipal approval)."""

    front_setback_m: float = 3.0
    rear_setback_m: float = 2.0
    left_setback_m: float = 1.5
    right_setback_m: float = 1.5
    max_ground_coverage_pct: float = 60.0
    max_far: float = 2.0
    authority_note: str = "Configurable local municipal / NBC guideline parameters (verify locally)."


def compute_allowable_envelope(
    plot_width_m: float,
    plot_length_m: float,
    rules: ZoningRulesConfig | None = None,
    proposed_floors: int = 1,
    plot_area_override_m2: float | None = None,
) -> dict:
    """Compute buildable envelope dimensions after setbacks and allowable FAR area."""
    if plot_width_m <= 0 or plot_length_m <= 0:
        raise DesignStudioValidationError("Confirmed plot width and length (> 0 m) are required.")
    if proposed_floors < 1:
        raise DesignStudioValidationError("Proposed floors must be >= 1.")

    cfg = rules or ZoningRulesConfig()
    net_width = round(plot_width_m - (cfg.left_setback_m + cfg.right_setback_m), 4)
    net_length = round(plot_length_m - (cfg.front_setback_m + cfg.rear_setback_m), 4)
    if net_width <= 0 or net_length <= 0:
        raise DesignStudioValidationError(
            "Plot setbacks exceed confirmed plot dimensions; adjust setbacks or verify plot size."
        )

    plot_area = round(float(plot_area_override_m2), 4) if plot_area_override_m2 else round(plot_width_m * plot_length_m, 4)
    setback_footprint = round(min(net_width * net_length, plot_area), 4)
    coverage_cap = round(plot_area * (cfg.max_ground_coverage_pct / 100.0), 4)
    max_ground_footprint = min(setback_footprint, coverage_cap)
    max_total_bua = round(plot_area * cfg.max_far, 4)
    per_floor_far_cap = round(max_total_bua / proposed_floors, 4)

    return {
        "plot_area_m2": plot_area,
        "buildable_width_m": net_width,
        "buildable_length_m": net_length,
        "setback_footprint_m2": setback_footprint,
        "max_ground_coverage_m2": round(max_ground_footprint, 4),
        "max_total_bua_m2": max_total_bua,
        "recommended_max_floor_area_m2": round(min(max_ground_footprint, per_floor_far_cap), 4),
    }


def calculate_building_area(
    floors: Iterable[dict],
    plot_area: float,
    unit: str = "sqft",
    *,
    max_far: float = 2.0,
    max_coverage_pct: float = 60.0,
) -> dict:
    """Compute multi-floor plinth, carpet estimate, built-up, open space, and FAR checks safely.

    Explicitly identifies the ground floor (`level_index == 0` or 'ground' in floor name) rather
    than assuming an unsorted list always places Ground Floor first.
    """
    floor_list = list(floors or [])
    if not floor_list:
        raise DesignStudioValidationError("At least one floor is required for area calculation.")
    if float(plot_area) <= 0:
        raise DesignStudioValidationError("Plot area must be positive.")

    area_unit = normalize_area_unit(unit)
    plot_area_val = round(float(plot_area), 3)
    plot_area_m2 = to_sqm(plot_area_val, area_unit, "Plot area")

    normalized_floors: list[dict] = []
    ground_area_val = None
    total_plinth = 0.0
    total_carpet = 0.0
    total_balcony = 0.0
    total_built_up = 0.0

    for idx, f in enumerate(floor_list):
        plinth = float(f.get("plinth_area", 0.0))
        if plinth <= 0:
            raise DesignStudioValidationError(f"Floor '{f.get('name', idx)}' plinth area must be positive.")
        balcony = max(0.0, float(f.get("balcony_area", 0.0) or 0.0))
        # IS 3861 / RERA heuristic when room walls aren't supplied directly
        wall_factor = float(f.get("wall_deduction_m2", 0.0) or 0.0)
        if wall_factor > 0 and wall_factor < plinth:
            carpet = round(plinth - wall_factor, 2)
        else:
            carpet = float(f.get("carpet_area", round(plinth * 0.84, 2)))
        built_up = float(f.get("built_up_area", round(plinth + balcony, 2)))

        level_idx = f.get("level_index")
        fname = str(f.get("name") or f"Floor {idx}").strip()
        is_ground = (level_idx == 0) or ("ground" in fname.lower()) or ("stilt" in fname.lower())
        if is_ground and ground_area_val is None:
            ground_area_val = plinth

        total_plinth += plinth
        total_carpet += carpet
        total_balcony += balcony
        total_built_up += built_up
        normalized_floors.append(
            {
                "floor": fname,
                "level_index": level_idx if level_idx is not None else idx,
                "plinth_area": round(plinth, 2),
                "carpet_area": round(carpet, 2),
                "balcony_area": round(balcony, 2),
                "built_up_area": round(built_up, 2),
            }
        )

    if ground_area_val is None:
        # Fallback cleanly to lowest level index if explicit level 0 / 'ground' name wasn't provided
        lowest = min(normalized_floors, key=lambda x: int(x["level_index"]))
        ground_area_val = lowest["plinth_area"]

    ground_coverage_pct = round((ground_area_val / plot_area_val) * 100.0, 2)
    open_space = round(max(0.0, plot_area_val - ground_area_val), 2)
    achieved_far = round(total_built_up / plot_area_val, 3)

    return {
        "unit": area_unit,
        "plot_area": plot_area_val,
        "plot_area_m2": round(plot_area_m2, 3),
        "floors": normalized_floors,
        "ground_floor_footprint": round(ground_area_val, 2),
        "total_plinth_area": round(total_plinth, 2),
        "total_carpet_area": round(total_carpet, 2),
        "total_balcony_area": round(total_balcony, 2),
        "total_built_up_area": round(total_built_up, 2),
        "open_space": open_space,
        "ground_coverage_percent": ground_coverage_pct,
        "achieved_far": achieved_far,
        "permissible_far": float(max_far),
        "max_coverage_percent": float(max_coverage_pct),
        "far_compliant": achieved_far <= float(max_far) + 1e-4,
        "coverage_compliant": ground_coverage_pct <= float(max_coverage_pct) + 1e-2,
        "distinction_note": (
            "Carpet Area (usable inside walls per RERA), Plinth Area (wall-to-wall covered area per IS 3861), "
            "Built-Up Area (Plinth + Balconies), and Permissible FAR/FSI are tracked separately and require statutory review."
        ),
    }


def _resolve_setback_box(model: BuildingModel) -> tuple[float, float, float, float, float, float]:
    """Compute plot bounds (W, L) and net buildable box (x0, y0, box_w, box_l) in metres."""
    plot_w = float(model.site.plot_width_m or 12.0)
    plot_l = float(model.site.plot_length_m or 15.0)
    sb = model.site.setbacks or SetbackSpec()
    front_m = float(sb.front_m if sb.front_m is not None else 1.5)
    rear_m = float(sb.rear_m if sb.rear_m is not None else 1.5)
    left_m = float(sb.left_m if sb.left_m is not None else 1.2)
    right_m = float(sb.right_m if sb.right_m is not None else 1.2)

    road = (model.site.road_direction or "north").lower()
    if "south" in road and "north" not in road:
        y_south, y_north = front_m, rear_m
        x_west, x_east = left_m, right_m
    elif road == "east":
        x_east, x_west = front_m, rear_m
        y_south, y_north = left_m, right_m
    elif road == "west":
        x_west, x_east = front_m, rear_m
        y_south, y_north = left_m, right_m
    else:
        # north, northeast, northwest default: Front at +Y (North), Rear at -Y (South)
        y_north, y_south = front_m, rear_m
        x_west, x_east = left_m, right_m

    box_w = plot_w - (x_west + x_east)
    box_l = plot_l - (y_south + y_north)
    if box_w <= 2.5 or box_l <= 2.5:
        raise DesignStudioValidationError(
            "Buildable envelope after setbacks is smaller than 2.5m × 2.5m; review plot size or setbacks."
        )
    return plot_w, plot_l, round(x_west, 3), round(y_south, 3), round(box_w, 3), round(box_l, 3)


def _floor_bounding_box(rooms: list[RoomSpec]) -> tuple[float, float, float, float]:
    min_x = min(r.x_m for r in rooms)
    min_y = min(r.y_m for r in rooms)
    max_x = max(r.x_m + r.width_m for r in rooms)
    max_y = max(r.y_m + r.length_m for r in rooms)
    return round(min_x, 3), round(min_y, 3), round(max_x, 3), round(max_y, 3)


def _add_rect_edges(
    edges: dict[tuple[tuple[float, float], tuple[float, float]], int],
    x: float,
    y: float,
    w: float,
    l: float,
) -> None:
    x1, y1, x2, y2 = round(x, 3), round(y, 3), round(x + w, 3), round(y + l, 3)
    segs = [
        ((x1, y1), (x2, y1)),
        ((x2, y1), (x2, y2)),
        ((x1, y2), (x2, y2)),
        ((x1, y1), (x1, y2)),
    ]
    for a, b in segs:
        key = (min(a, b), max(a, b))
        edges[key] = edges.get(key, 0) + 1


def rebuild_model_geometry(
    model: BuildingModel,
    *,
    ext_wall_m: float = 0.23,
    int_wall_m: float = 0.115,
    preserve_openings: bool = False,
) -> BuildingModel:
    """Deterministically rebuild deduplicated walls, columns, slabs, stairs, openings & MEP symbols."""
    if not model.floors or not model.rooms:
        raise DesignStudioValidationError("BuildingModel must contain floors and rooms before rebuilding geometry.")

    walls: list[WallSpec] = []
    columns: list[ColumnSpec] = []
    slabs: list[SlabSpec] = []
    doors: list[OpeningSpec] = []
    windows: list[OpeningSpec] = []
    stairs: list[StairSpec] = []
    service_points: list[ServicePointSpec] = []

    road = (model.site.road_direction or "north").lower()

    for floor in sorted(model.floors, key=lambda fl: fl.level_index):
        fl_rooms = [r for r in model.rooms if r.floor_level == floor.level_index]
        if not fl_rooms:
            continue

        min_x, min_y, max_x, max_y = _floor_bounding_box(fl_rooms)
        enclosed_rooms = [r for r in fl_rooms if r.is_enclosed]
        wall_source_rooms = enclosed_rooms or fl_rooms

        # Slab covers active built floor plate
        s_min_x, s_min_y, s_max_x, s_max_y = _floor_bounding_box(fl_rooms)
        slabs.append(
            SlabSpec(
                slab_id=f"S{floor.level_index}",
                floor_level=floor.level_index,
                x_m=s_min_x,
                y_m=s_min_y,
                width_m=round(max(0.5, s_max_x - s_min_x), 3),
                length_m=round(max(0.5, s_max_y - s_min_y), 3),
                thickness_m=floor.slab_thickness_m,
            )
        )

        # Deduplicate wall segments; perimeter edges have count == 1 or sit on outer hull
        edges: dict[tuple[tuple[float, float], tuple[float, float]], int] = {}
        for r in wall_source_rooms:
            _add_rect_edges(edges, r.x_m, r.y_m, r.width_m, r.length_m)

        wall_height = round(max(1.8, floor.floor_height_m - floor.slab_thickness_m), 3)
        hull_x1, hull_y1, hull_x2, hull_y2 = _floor_bounding_box(wall_source_rooms)
        col_pts: set[tuple[float, float]] = set()
        fl_ext_walls: list[WallSpec] = []
        fl_int_walls: list[WallSpec] = []

        w_idx = 1
        for (p1, p2), cnt in sorted(edges.items()):
            on_hull = (
                (abs(p1[1] - p2[1]) < 1e-3 and (abs(p1[1] - hull_y1) < 1e-3 or abs(p1[1] - hull_y2) < 1e-3))
                or (abs(p1[0] - p2[0]) < 1e-3 and (abs(p1[0] - hull_x1) < 1e-3 or abs(p1[0] - hull_x2) < 1e-3))
            )
            is_ext = cnt == 1 and on_hull
            kind = "exterior" if is_ext else "interior"
            thick = ext_wall_m if is_ext else int_wall_m
            wid = f"W_F{floor.level_index}_{w_idx}"
            w_idx += 1
            ws = WallSpec(
                wall_id=wid,
                floor_level=floor.level_index,
                x1_m=p1[0],
                y1_m=p1[1],
                x2_m=p2[0],
                y2_m=p2[1],
                thickness_m=thick,
                height_m=wall_height,
                kind=kind,
            )
            walls.append(ws)
            if is_ext:
                fl_ext_walls.append(ws)
            else:
                fl_int_walls.append(ws)
            col_pts.add((round(p1[0], 2), round(p1[1], 2)))
            col_pts.add((round(p2[0], 2), round(p2[1], 2)))

        # Structural RCC column grid at outer corners + main interior bay nodes
        filtered_pts: list[tuple[float, float]] = []
        for cx, cy in sorted(col_pts):
            if all(math.hypot(cx - fx, cy - fy) >= 1.2 for fx, fy in filtered_pts):
                filtered_pts.append((cx, cy))
        for c_i, (cx, cy) in enumerate(filtered_pts, 1):
            columns.append(
                ColumnSpec(
                    column_id=f"C_F{floor.level_index}_{c_i}",
                    floor_level=floor.level_index,
                    x_m=cx,
                    y_m=cy,
                    width_m=0.30,
                    depth_m=0.45,
                    height_m=floor.floor_height_m,
                )
            )

        # Openings (doors & windows)
        if not preserve_openings:
            d_i = 1
            w_op_i = 1
            main_door_placed = False
            # Pick longest road-facing exterior wall on ground (or living terrace door) for main entrance
            for ws in fl_ext_walls:
                seg_len = math.hypot(ws.x2_m - ws.x1_m, ws.y2_m - ws.y1_m)
                if seg_len < 1.4:
                    continue
                is_road_edge = False
                if "south" in road and abs(ws.y1_m - ws.y2_m) < 1e-3 and abs(ws.y1_m - hull_y1) < 1e-3:
                    is_road_edge = True
                elif "east" in road and abs(ws.x1_m - ws.x2_m) < 1e-3 and abs(ws.x1_m - hull_x2) < 1e-3:
                    is_road_edge = True
                elif "west" in road and abs(ws.x1_m - ws.x2_m) < 1e-3 and abs(ws.x1_m - hull_x1) < 1e-3:
                    is_road_edge = True
                elif abs(ws.y1_m - ws.y2_m) < 1e-3 and abs(ws.y1_m - hull_y2) < 1e-3:
                    is_road_edge = True

                if is_road_edge and not main_door_placed:
                    doors.append(
                        OpeningSpec(
                            opening_id=f"D_F{floor.level_index}_{d_i}",
                            wall_id=ws.wall_id,
                            floor_level=floor.level_index,
                            kind="door",
                            width_m=min(1.20, round(seg_len * 0.45, 2)),
                            height_m=2.10,
                            sill_height_m=0.0,
                            offset_m=round(seg_len * 0.5, 3),
                            swing_inward=True,
                        )
                    )
                    d_i += 1
                    main_door_placed = True
                elif seg_len >= 1.8:
                    win_w = 1.50 if seg_len >= 3.2 else 1.20
                    windows.append(
                        OpeningSpec(
                            opening_id=f"WIN_F{floor.level_index}_{w_op_i}",
                            wall_id=ws.wall_id,
                            floor_level=floor.level_index,
                            kind="window",
                            width_m=win_w,
                            height_m=1.20,
                            sill_height_m=0.90,
                            offset_m=round(seg_len * 0.5, 3),
                        )
                    )
                    w_op_i += 1

            for ws in fl_int_walls:
                seg_len = math.hypot(ws.x2_m - ws.x1_m, ws.y2_m - ws.y1_m)
                if seg_len >= 1.25:
                    doors.append(
                        OpeningSpec(
                            opening_id=f"D_F{floor.level_index}_{d_i}",
                            wall_id=ws.wall_id,
                            floor_level=floor.level_index,
                            kind="door",
                            width_m=0.90 if seg_len >= 1.8 else 0.75,
                            height_m=2.10,
                            sill_height_m=0.0,
                            offset_m=round(seg_len * 0.5, 3),
                            swing_inward=True,
                        )
                    )
                    d_i += 1

        # Stairs + Schematic Electrical & Plumbing markers inside rooms
        st_i = 1
        mep_i = 1
        for r in fl_rooms:
            cx = round(r.x_m + r.width_m * 0.5, 3)
            cy = round(r.y_m + r.length_m * 0.5, 3)
            usage = (r.usage or "").lower()
            rname = (r.name or "").lower()

            if "stair" in usage or "stair" in rname:
                risers = max(8, math.ceil(floor.floor_height_m / 0.175))
                stairs.append(
                    StairSpec(
                        stair_id=f"ST_F{floor.level_index}_{st_i}",
                        floor_level=floor.level_index,
                        x_m=round(r.x_m + 0.15, 3),
                        y_m=round(r.y_m + 0.15, 3),
                        width_m=round(max(0.9, r.width_m - 0.30), 3),
                        length_m=round(max(1.2, r.length_m - 0.30), 3),
                        risers=risers,
                        tread_m=0.27,
                        riser_m=round(floor.floor_height_m / risers, 3),
                        flight_direction="N",
                    )
                )
                st_i += 1

            # Electrical points in enclosed habitable rooms
            if r.is_enclosed and usage not in ("parking", "balcony", "terrace"):
                service_points.append(
                    ServicePointSpec(
                        point_id=f"EL_F{floor.level_index}_{mep_i}",
                        floor_level=floor.level_index,
                        discipline="electrical",
                        symbol="light",
                        x_m=cx,
                        y_m=round(r.y_m + r.length_m * 0.65, 3),
                        label="L",
                    )
                )
                mep_i += 1
                if usage in ("living", "master_bedroom", "bedroom", "commercial", "classroom", "office"):
                    service_points.append(
                        ServicePointSpec(
                            point_id=f"EL_F{floor.level_index}_{mep_i}",
                            floor_level=floor.level_index,
                            discipline="electrical",
                            symbol="fan",
                            x_m=cx,
                            y_m=cy,
                            label="F",
                        )
                    )
                    mep_i += 1
                    service_points.append(
                        ServicePointSpec(
                            point_id=f"EL_F{floor.level_index}_{mep_i}",
                            floor_level=floor.level_index,
                            discipline="electrical",
                            symbol="ac",
                            x_m=round(r.x_m + 0.35, 3),
                            y_m=round(r.y_m + r.length_m - 0.35, 3),
                            label="AC",
                        )
                    )
                    mep_i += 1

            if usage in ("living", "lobby", "commercial") and mep_i <= 20:
                service_points.append(
                    ServicePointSpec(
                        point_id=f"EL_F{floor.level_index}_DB",
                        floor_level=floor.level_index,
                        discipline="electrical",
                        symbol="db_board",
                        x_m=round(r.x_m + 0.30, 3),
                        y_m=round(r.y_m + 0.30, 3),
                        label="DB",
                    )
                )

            if usage in ("toilet", "bath", "washroom"):
                service_points.append(
                    ServicePointSpec(
                        point_id=f"PL_F{floor.level_index}_{mep_i}",
                        floor_level=floor.level_index,
                        discipline="plumbing",
                        symbol="wc",
                        x_m=round(r.x_m + 0.45, 3),
                        y_m=round(r.y_m + 0.45, 3),
                        label="WC",
                    )
                )
                mep_i += 1
            elif usage in ("kitchen", "pantry", "utility"):
                service_points.append(
                    ServicePointSpec(
                        point_id=f"PL_F{floor.level_index}_{mep_i}",
                        floor_level=floor.level_index,
                        discipline="plumbing",
                        symbol="sink",
                        x_m=round(r.x_m + r.width_m - 0.45, 3),
                        y_m=round(r.y_m + 0.45, 3),
                        label="SK",
                    )
                )
                mep_i += 1

        # Roof stormwater rain downpipe corners
        service_points.append(
            ServicePointSpec(
                point_id=f"DR_F{floor.level_index}_RWP1",
                floor_level=floor.level_index,
                discipline="drainage",
                symbol="rwp",
                x_m=min_x,
                y_m=max_y,
                label="RWP",
            )
        )

    model.walls = walls
    model.columns = columns
    model.slabs = slabs
    if not preserve_openings:
        model.doors = doors
        model.windows = windows
    model.stairs = stairs
    model.service_points = service_points
    return model


def compute_model_area_breakdown(
    model: BuildingModel,
    *,
    max_far: float = 2.0,
    max_coverage_pct: float = 60.0,
) -> dict:
    """Compute exact per-floor Plinth, Wall Deduction, Carpet, Balcony, Built-Up & FAR breakdown from BuildingModel."""
    if not model.floors:
        raise DesignStudioValidationError("BuildingModel has no floors defined.")
    plot_w = float(model.site.plot_width_m or 0.0)
    plot_l = float(model.site.plot_length_m or 0.0)
    plot_area_m2 = (
        float(model.site.custom_plot_area_m2)
        if model.site.custom_plot_area_m2
        else (plot_w * plot_l if plot_w > 0 and plot_l > 0 else 0.0)
    )
    if plot_area_m2 <= 0:
        raise DesignStudioValidationError("Confirmed plot dimensions are required for area/FAR breakdown.")

    floor_entries: list[dict] = []
    for floor in sorted(model.floors, key=lambda fl: fl.level_index):
        fl_rooms = [r for r in model.rooms if r.floor_level == floor.level_index]
        fl_walls = [w for w in model.walls if w.floor_level == floor.level_index]

        enclosed_area = sum(r.width_m * r.length_m for r in fl_rooms if r.is_enclosed)
        balcony_area = sum(r.width_m * r.length_m for r in fl_rooms if not r.is_enclosed)
        plinth = enclosed_area if enclosed_area > 0 else sum(s.width_m * s.length_m for s in model.slabs if s.floor_level == floor.level_index)
        if plinth <= 0:
            plinth = 1.0

        # Wall plan footprint deduction (exterior takes full thickness on footprint, internal partitions deducted once)
        wall_area = 0.0
        for w in fl_walls:
            seg_len = math.hypot(w.x2_m - w.x1_m, w.y2_m - w.y1_m)
            factor = 0.5 if w.kind == "exterior" else 1.0
            wall_area += seg_len * w.thickness_m * factor
        wall_area = min(wall_area, plinth * 0.25)

        floor_entries.append(
            {
                "name": floor.name,
                "level_index": floor.level_index,
                "plinth_area": round(plinth, 3),
                "balcony_area": round(balcony_area, 3),
                "wall_deduction_m2": round(wall_area, 3),
                "carpet_area": round(max(0.0, plinth - wall_area), 3),
                "built_up_area": round(plinth + balcony_area, 3),
                "plinth_sqft": round(from_sqm(plinth, "sqft"), 2),
                "carpet_sqft": round(from_sqm(max(0.0, plinth - wall_area), "sqft"), 2),
                "built_up_sqft": round(from_sqm(plinth + balcony_area, "sqft"), 2),
            }
        )

    m2_summary = calculate_building_area(
        floor_entries,
        plot_area=plot_area_m2,
        unit="m2",
        max_far=max_far,
        max_coverage_pct=max_coverage_pct,
    )
    m2_summary["plot_area_sqft"] = round(from_sqm(plot_area_m2, "sqft"), 2)
    m2_summary["ground_floor_footprint_sqft"] = round(from_sqm(m2_summary["ground_floor_footprint"], "sqft"), 2)
    m2_summary["total_plinth_area_sqft"] = round(from_sqm(m2_summary["total_plinth_area"], "sqft"), 2)
    m2_summary["total_carpet_area_sqft"] = round(from_sqm(m2_summary["total_carpet_area"], "sqft"), 2)
    m2_summary["total_built_up_area_sqft"] = round(from_sqm(m2_summary["total_built_up_area"], "sqft"), 2)
    m2_summary["open_space_sqft"] = round(from_sqm(m2_summary["open_space"], "sqft", allow_zero=True), 2)
    m2_summary["floors_detailed"] = floor_entries
    return m2_summary


def _partition_residential_floor(
    *,
    level_index: int,
    x0: float,
    y0: float,
    bw: float,
    bl: float,
    bedrooms: int,
    bathrooms: int,
    kitchens: int,
    pooja: int,
    parking: int,
    lift: bool,
    balconies: int,
) -> list[RoomSpec]:
    """Tile rectangular buildable footprint cleanly into non-overlapping Vastu-informed bays."""
    rooms: list[RoomSpec] = []
    rid = 1

    def add_room(name: str, usage: str, x: float, y: float, w: float, l: float, zone: str, enclosed: bool = True):
        nonlocal rid
        rooms.append(
            RoomSpec(
                room_id=f"R{level_index}_{rid}",
                floor_level=level_index,
                name=name,
                usage=usage,
                x_m=round(x, 3),
                y_m=round(y, 3),
                width_m=round(max(0.4, w), 3),
                length_m=round(max(0.4, l), 3),
                vastu_zone=zone,
                is_enclosed=enclosed,
            )
        )
        rid += 1

    # Three Y-bands: South (0.34*bl), Middle (0.32*bl), North/Front (0.34*bl)
    y_south_h = round(bl * 0.34, 3)
    y_mid_h = round(bl * 0.32, 3)
    y_north_h = round(bl - y_south_h - y_mid_h, 3)

    # Band 1: South (SW Master Bedroom | South Staircase/Lift | SE Kitchen)
    w_sw = round(bw * 0.42, 3)
    w_stair = round(bw * 0.24, 3)
    w_se = round(bw - w_sw - w_stair, 3)

    if bedrooms >= 1:
        add_room("Master Bedroom (SW)", "master_bedroom", x0, y0, w_sw, y_south_h, "southwest", True)
    else:
        add_room("Multipurpose Hall (SW)", "living", x0, y0, w_sw, y_south_h, "southwest", True)

    stair_label = "Staircase & Lift" if lift else "Staircase Core"
    add_room(stair_label, "staircase", x0 + w_sw, y0, w_stair, y_south_h, "south", True)

    if kitchens >= 1:
        add_room("Kitchen (Agneya)", "kitchen", x0 + w_sw + w_stair, y0, w_se, y_south_h, "southeast", True)
    else:
        add_room("Utility / Pantry", "utility", x0 + w_sw + w_stair, y0, w_se, y_south_h, "southeast", True)

    # Band 2: Middle (West Toilets / Bedroom 2 | Central-East Living & Dining)
    y_mid = round(y0 + y_south_h, 3)
    w_west = round(bw * 0.42, 3)
    w_east = round(bw - w_west, 3)

    if bathrooms >= 2:
        h_bath = round(y_mid_h * 0.45, 3)
        w_bath1 = round(w_west * 0.5, 3)
        w_bath2 = round(w_west - w_bath1, 3)
        add_room("Attached Bath", "toilet", x0, y_mid, w_bath1, h_bath, "west", True)
        add_room("Common Bath", "toilet", x0 + w_bath1, y_mid, w_bath2, h_bath, "west", True)
        if bedrooms >= 2:
            add_room("Bedroom 2", "bedroom", x0, y_mid + h_bath, w_west, round(y_mid_h - h_bath, 3), "west", True)
        else:
            add_room("Utility Store", "utility", x0, y_mid + h_bath, w_west, round(y_mid_h - h_bath, 3), "west", True)
    elif bathrooms == 1:
        add_room("Common Bathroom", "toilet", x0, y_mid, w_west, y_mid_h, "west", True)
    else:
        add_room("Study / Lounge", "living", x0, y_mid, w_west, y_mid_h, "west", True)

    add_room("Dining & Family Lounge", "living", x0 + w_west, y_mid, w_east, y_mid_h, "east", True)

    # Band 3: North / Front (NW Guest Bedroom / Parking | Living Foyer | NE Pooja + Balcony/Porch)
    y_top = round(y0 + y_south_h + y_mid_h, 3)
    w_nw = round(bw * 0.36, 3)
    w_ne = round(bw * 0.24, 3)
    w_nc = round(bw - w_nw - w_ne, 3)

    if level_index == 0 and parking > 0 and bedrooms <= 2:
        add_room("Covered Parking Bay", "parking", x0, y_top, w_nw, y_north_h, "northwest", False)
    elif bedrooms >= 3:
        add_room("Bedroom 3 (NW)", "bedroom", x0, y_top, w_nw, y_north_h, "northwest", True)
    else:
        add_room("Home Office / Study", "office", x0, y_top, w_nw, y_north_h, "northwest", True)

    add_room("Drawing & Entry Foyer", "living", x0 + w_nw, y_top, w_nc, y_north_h, "north", True)

    if pooja >= 1 and (balconies > 0 and level_index > 0):
        h_pooja = round(y_north_h * 0.55, 3)
        add_room("Pooja Room (NE)", "pooja", x0 + w_nw + w_nc, y_top, w_ne, h_pooja, "northeast", True)
        add_room("North Balcony", "balcony", x0 + w_nw + w_nc, y_top + h_pooja, w_ne, round(y_north_h - h_pooja, 3), "northeast", False)
    elif pooja >= 1:
        add_room("Pooja Room (NE)", "pooja", x0 + w_nw + w_nc, y_top, w_ne, y_north_h, "northeast", True)
    elif level_index > 0 and balconies > 0:
        add_room("North Sit-Out Balcony", "balcony", x0 + w_nw + w_nc, y_top, w_ne, y_north_h, "northeast", False)
    else:
        add_room("Front Entrance Veranda", "living", x0 + w_nw + w_nc, y_top, w_ne, y_north_h, "northeast", False)

    return rooms


def _partition_commercial_or_mixed_floor(
    *,
    level_index: int,
    x0: float,
    y0: float,
    bw: float,
    bl: float,
    category: str,
    lift: bool,
) -> list[RoomSpec]:
    """Partition commercial, institutional, or mixed-use ground floor cleanly."""
    rooms: list[RoomSpec] = []
    rid = 1

    def add_room(name: str, usage: str, x: float, y: float, w: float, l: float, zone: str, enclosed: bool = True):
        nonlocal rid
        rooms.append(
            RoomSpec(
                room_id=f"R{level_index}_{rid}",
                floor_level=level_index,
                name=name,
                usage=usage,
                x_m=round(x, 3),
                y_m=round(y, 3),
                width_m=round(max(0.4, w), 3),
                length_m=round(max(0.4, l), 3),
                vastu_zone=zone,
                is_enclosed=enclosed,
            )
        )
        rid += 1

    y_core_h = round(bl * 0.34, 3)
    y_main_h = round(bl - y_core_h, 3)
    w_stair = round(bw * 0.28, 3)
    w_wc = round(bw * 0.24, 3)
    w_util = round(bw - w_stair - w_wc, 3)

    add_room("Washrooms & Duct", "washroom", x0, y0, w_wc, y_core_h, "southwest", True)
    add_room("Staircase & Lift" if lift else "Staircase Core", "staircase", x0 + w_wc, y0, w_stair, y_core_h, "south", True)
    add_room("Pantry / Service Store", "pantry", x0 + w_wc + w_stair, y0, w_util, y_core_h, "southeast", True)

    if category == "Institutional":
        w_left = round(bw * 0.5, 3)
        add_room("Lecture / Activity Hall", "classroom", x0, y0 + y_core_h, w_left, y_main_h, "west", True)
        add_room("Reception & Admin Office", "office", x0 + w_left, y0 + y_core_h, round(bw - w_left, 3), y_main_h, "northeast", True)
    else:
        w_left = round(bw * 0.65, 3)
        label = "Retail Showroom / Hall" if category == "Mixed-Use" else "Commercial Office Hall"
        add_room(label, "commercial", x0, y0 + y_core_h, w_left, y_main_h, "north", True)
        add_room("Manager / Reception Cabin", "office", x0 + w_left, y0 + y_core_h, round(bw - w_left, 3), y_main_h, "northeast", True)

    return rooms


def generate_preliminary_design(
    base_model: BuildingModel,
    *,
    program: Optional[dict[str, Any]] = None,
    floor_height_m: float = 3.0,
    slab_thickness_m: float = 0.15,
    target_ground_footprint_m2: Optional[float] = None,
    ext_wall_m: float = 0.23,
    int_wall_m: float = 0.115,
) -> BuildingModel:
    """Synthesize a physically aligned multi-floor Vastu-informed BuildingModel from confirmed site & program."""
    if not isinstance(base_model, BuildingModel):
        raise DesignStudioValidationError("Valid BuildingModel is required for layout generation.")
    if not (2.4 <= float(floor_height_m) <= 6.0):
        raise DesignStudioValidationError("Typical floor height must be between 2.4 m and 6.0 m.")
    if not (0.10 <= float(slab_thickness_m) <= 0.45):
        raise DesignStudioValidationError("Slab thickness must be between 0.10 m and 0.45 m.")

    plot_w, plot_l, sb_x0, sb_y0, box_w, box_l = _resolve_setback_box(base_model)
    max_box_area = box_w * box_l

    if target_ground_footprint_m2 and float(target_ground_footprint_m2) > 0:
        target_area = min(float(target_ground_footprint_m2), max_box_area)
        ratio = math.sqrt(target_area / max_box_area)
        foot_w = round(max(4.0, min(box_w, box_w * ratio)), 3)
        foot_l = round(max(4.0, min(box_l, target_area / foot_w)), 3)
    else:
        foot_w, foot_l = box_w, box_l

    # Center footprint symmetrically inside the setback envelope box
    foot_x0 = round(sb_x0 + (box_w - foot_w) * 0.5, 3)
    foot_y0 = round(sb_y0 + (box_l - foot_l) * 0.5, 3)

    prog = dict(base_model.program or {})
    if program:
        prog.update(program)

    bedrooms = int(prog.get("bedrooms_per_floor", 3) or 0)
    bathrooms = int(prog.get("bathrooms_per_floor", 2) or 0)
    kitchens = int(prog.get("kitchen_per_floor", 1) or 0)
    pooja = int(prog.get("pooja_room", 1) or 0)
    parking = int(prog.get("parking_spaces", 1) or 0)
    balconies = int(prog.get("balcony", 1) or 0)
    lift = str(prog.get("lift_required", "0")) in ("1", "true", "True")

    num_floors = len(base_model.floors) if base_model.floors else 3
    floors: list[FloorSpec] = []
    all_rooms: list[RoomSpec] = []

    for lvl in range(num_floors):
        fname = "Ground Floor" if lvl == 0 else f"Floor {lvl}"
        floors.append(
            FloorSpec(
                level_index=lvl,
                name=fname,
                elevation_m=round(lvl * float(floor_height_m), 3),
                floor_height_m=float(floor_height_m),
                slab_thickness_m=float(slab_thickness_m),
            )
        )
        cat = base_model.project_type
        if cat in ("Commercial", "Institutional") or (cat == "Mixed-Use" and lvl == 0):
            fl_rooms = _partition_commercial_or_mixed_floor(
                level_index=lvl,
                x0=foot_x0,
                y0=foot_y0,
                bw=foot_w,
                bl=foot_l,
                category=cat,
                lift=lift,
            )
        else:
            fl_rooms = _partition_residential_floor(
                level_index=lvl,
                x0=foot_x0,
                y0=foot_y0,
                bw=foot_w,
                bl=foot_l,
                bedrooms=bedrooms,
                bathrooms=bathrooms,
                kitchens=kitchens,
                pooja=pooja,
                parking=parking,
                lift=lift,
                balconies=balconies,
            )
        all_rooms.extend(fl_rooms)

    updated = base_model.model_copy(deep=True)
    updated.program = prog
    updated.floors = floors
    updated.rooms = all_rooms
    updated.materials = [
        MaterialSpec(category="RCC Framing", specification="M25 Concrete · Fe500D Steel (Verify per IS 456 / IS 1893)", grade="M25"),
        MaterialSpec(category="Masonry", specification=f"{int(ext_wall_m * 1000)}mm Ext / {int(int_wall_m * 1000)}mm Int Brick/AAC Walls", grade="Class A"),
    ]
    updated.assumptions = [
        AssumptionSpec(
            field_key="preliminary_bay_layout",
            note="Preliminary room sizes generated inside setback envelope; engineer review required prior to GFC drawings.",
            source="nbc_default",
            approved=False,
        ),
        AssumptionSpec(
            field_key="preliminary_column_grid",
            note="Column sizes (300×450 mm) & slab (150 mm) are preliminary placeholders pending IS 456 / IS 1893 structural design.",
            source="nbc_default",
            approved=False,
        ),
    ]
    updated.engineering_disclaimer = DESIGN_DISCLAIMER
    return rebuild_model_geometry(updated, ext_wall_m=ext_wall_m, int_wall_m=int_wall_m)


def apply_edited_rooms_to_model(
    model: BuildingModel,
    floor_level: int,
    edited_rooms: list[dict],
    *,
    ext_wall_m: float = 0.23,
    int_wall_m: float = 0.115,
) -> BuildingModel:
    """Apply user-edited room coordinates/dimensions on a target floor and rebuild 2D/BIM geometry."""
    if not isinstance(edited_rooms, list) or not edited_rooms:
        raise DesignStudioValidationError("At least one room entry is required when updating floor geometry.")

    kept_rooms = [r for r in model.rooms if r.floor_level != floor_level]
    new_fl_rooms: list[RoomSpec] = []
    for idx, raw in enumerate(edited_rooms, 1):
        try:
            new_fl_rooms.append(
                RoomSpec(
                    room_id=str(raw.get("room_id") or f"R{floor_level}_{idx}")[:40],
                    floor_level=int(floor_level),
                    name=str(raw.get("name") or f"Room {idx}").strip()[:80],
                    usage=str(raw.get("usage") or "living").strip()[:40],
                    x_m=float(raw["x_m"]),
                    y_m=float(raw["y_m"]),
                    width_m=float(raw["width_m"]),
                    length_m=float(raw["length_m"]),
                    vastu_zone=str(raw.get("vastu_zone") or "").strip()[:32],
                    is_enclosed=bool(raw.get("is_enclosed", True)),
                )
            )
        except Exception as exc:
            raise DesignStudioValidationError(f"Invalid room edit on row #{idx}: {exc}") from exc

    updated = model.model_copy(deep=True)
    updated.rooms = kept_rooms + new_fl_rooms
    return rebuild_model_geometry(updated, ext_wall_m=ext_wall_m, int_wall_m=int_wall_m)
