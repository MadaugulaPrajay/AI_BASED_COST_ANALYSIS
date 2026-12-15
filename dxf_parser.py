"""AutoCAD DXF Geometry Extraction Engine using ezdxf.

Extracts supported 2D plan entities (LINE, LWPOLYLINE, POLYLINE, CIRCLE, ARC, INSERT, POINT)
using configurable layer mappings and explicit unit/scale assumptions.
Never guesses third-dimension values (heights, depths, thicknesses) from 2D CAD plans;
extracted values require engineer review, completion, and approval before BOQ import.
"""

import math
from pathlib import Path
from typing import Iterable, Optional

import ezdxf

# DXF $INSUNITS code -> (unit_label, factor_to_metres)
INSUNITS_MAP = {
    0: ("Unitless", None),
    1: ("Inches", 0.0254),
    2: ("Feet", 0.3048),
    4: ("Millimeters", 0.001),
    5: ("Centimeters", 0.01),
    6: ("Meters", 1.0),
}

DEFAULT_LAYER_MAPPING = {
    "WALL_EXT": "WALL_EXT",
    "WALL_INT": "WALL_INT",
    "COLUMN": "COLUMN",
    "FOOTING": "FOOTING",
    "DOOR": "DOOR",
    "WINDOW": "WINDOW",
    "SLAB": "SLAB",
}

ROLE_ACTIVITY_SUGGESTIONS = {
    "WALL_EXT": ("brick_masonry", "External Walls (230 mm Brick Masonry)", "m3"),
    "WALL_INT": ("brick_masonry", "Internal Partition Walls", "m3"),
    "COLUMN": ("rcc_columns", "RCC Columns", "m3"),
    "FOOTING": ("rcc_footings", "RCC Footings", "m3"),
    "DOOR": ("doors_windows", "Doors Schedule", "m2"),
    "WINDOW": ("doors_windows", "Windows Schedule", "m2"),
    "SLAB": ("rcc_slabs", "RCC Slab / Floor Area", "m3"),
}


def _shoelace_area(points: list[tuple[float, float]]) -> float:
    if len(points) < 3:
        return 0.0
    total = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return abs(total) * 0.5


def _polyline_length_and_area(pts: list[tuple[float, float]], closed: bool) -> tuple[float, float]:
    if len(pts) < 2:
        return 0.0, 0.0
    length = 0.0
    for i in range(len(pts) - 1):
        length += math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
    if closed and len(pts) >= 3:
        length += math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1])
        area = _shoelace_area(pts)
    else:
        area = 0.0
    return length, area


def parse_dxf_file(
    file_path: Path,
    layer_mapping: Optional[dict[str, str]] = None,
    override_scale_to_m: Optional[float] = None,
) -> dict:
    """Parse a DXF file and extract geometry grouped by mapped engineering roles."""
    doc = ezdxf.readfile(str(file_path))
    msp = doc.modelspace()

    insunits_code = int(doc.header.get("$INSUNITS", 0) or 0)
    unit_label, auto_scale = INSUNITS_MAP.get(insunits_code, (f"DXF Code {insunits_code}", None))

    warnings: list[str] = []
    if override_scale_to_m is not None and override_scale_to_m > 0:
        scale = float(override_scale_to_m)
        scale_note = f"User-confirmed scale: 1 drawing unit = {scale:g} m (DXF $INSUNITS={insunits_code}: {unit_label})"
    elif auto_scale is not None:
        scale = auto_scale
        scale_note = f"Detected from DXF $INSUNITS={insunits_code} ({unit_label}): 1 unit = {scale:g} m"
    else:
        scale = 1.0
        scale_note = f"DXF $INSUNITS={insunits_code} ({unit_label}) — defaulted to 1.0 m/unit; verify drawing scale!"
        warnings.append(
            f"Drawing units are {unit_label} ($INSUNITS={insunits_code}). Verify the scale factor to metres before approving."
        )

    mapping = dict(DEFAULT_LAYER_MAPPING)
    if layer_mapping:
        for role, lname in layer_mapping.items():
            if role in mapping and (lname or "").strip():
                mapping[role] = lname.strip()

    # Invert case-insensitive layer name -> list of roles mapped to it
    layer_to_roles: dict[str, list[str]] = {}
    for role, lname in mapping.items():
        layer_to_roles.setdefault(lname.strip().lower(), []).append(role)

    buckets: dict[str, dict] = {}
    for role, lname in mapping.items():
        act_key, act_desc, default_unit = ROLE_ACTIVITY_SUGGESTIONS[role]
        buckets[role] = {
            "role": role,
            "layer_name": lname,
            "entity_count": 0,
            "total_length_m": 0.0,
            "total_area_m2": 0.0,
            "sample_widths_m": [],
            "sample_lengths_m": [],
            "coordinates": [],
            "suggested_activity": act_key,
            "suggested_description": act_desc,
            "default_unit": default_unit,
        }

    unsupported_counts: dict[str, int] = {}
    unmapped_layers: set[str] = set()
    all_layers_seen: set[str] = set()
    supported_types = {"LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE", "ARC", "INSERT", "POINT"}

    max_entities = 25000
    for idx, entity in enumerate(msp, start=1):
        if idx > max_entities:
            raise ValueError(f"DXF modelspace exceeds the {max_entities:,}-entity safety limit.")
        etype = entity.dxftype()
        layer_raw = str(getattr(entity.dxf, "layer", "0") or "0")
        all_layers_seen.add(layer_raw)
        roles = layer_to_roles.get(layer_raw.strip().lower())

        if etype not in supported_types:
            if etype not in ("TEXT", "MTEXT", "DIMENSION"):
                unsupported_counts[etype] = unsupported_counts.get(etype, 0) + 1
            continue

        if not roles:
            unmapped_layers.add(layer_raw)
            continue

        for role in roles:
            b = buckets[role]
            b["entity_count"] += 1

            if etype == "LINE":
                s = entity.dxf.start
                e = entity.dxf.end
                seg_len = math.hypot((e.x - s.x) * scale, (e.y - s.y) * scale)
                b["total_length_m"] += seg_len
                if len(b["coordinates"]) < 5:
                    b["coordinates"].append(
                        f"({s.x * scale:.2f}, {s.y * scale:.2f})→({e.x * scale:.2f}, {e.y * scale:.2f})"
                    )
            elif etype in ("LWPOLYLINE", "POLYLINE"):
                if etype == "LWPOLYLINE":
                    pts = [(p[0] * scale, p[1] * scale) for p in entity.get_points("xy")]
                    closed = bool(entity.closed)
                else:
                    pts = [(v.dxf.location.x * scale, v.dxf.location.y * scale) for v in entity.vertices]
                    closed = bool(entity.is_closed)
                plen, parea = _polyline_length_and_area(pts, closed)
                b["total_length_m"] += plen
                b["total_area_m2"] += parea
                if pts:
                    xs = [p[0] for p in pts]
                    ys = [p[1] for p in pts]
                    dx = round(max(xs) - min(xs), 4)
                    dy = round(max(ys) - min(ys), 4)
                    if closed and dx > 0 and dy > 0:
                        b["sample_lengths_m"].append(max(dx, dy))
                        b["sample_widths_m"].append(min(dx, dy))
                    if len(b["coordinates"]) < 5:
                        b["coordinates"].append(f"({pts[0][0]:.2f}, {pts[0][1]:.2f})")
            elif etype == "CIRCLE":
                r_m = float(entity.dxf.radius) * scale
                c = entity.dxf.center
                b["total_length_m"] += 2.0 * math.pi * r_m
                b["total_area_m2"] += math.pi * (r_m ** 2)
                b["sample_lengths_m"].append(round(2.0 * r_m, 4))
                b["sample_widths_m"].append(round(2.0 * r_m, 4))
                if len(b["coordinates"]) < 5:
                    b["coordinates"].append(f"({c.x * scale:.2f}, {c.y * scale:.2f}) Ø{2 * r_m:.2f}m")
            elif etype == "ARC":
                r_m = float(entity.dxf.radius) * scale
                ang_deg = (float(entity.dxf.end_angle) - float(entity.dxf.start_angle)) % 360.0
                b["total_length_m"] += r_m * math.radians(ang_deg)
            elif etype == "INSERT":
                pos = entity.dxf.insert
                if len(b["coordinates"]) < 5:
                    b["coordinates"].append(f"{entity.dxf.name}@({pos.x * scale:.2f}, {pos.y * scale:.2f})")
            elif etype == "POINT":
                pos = entity.dxf.location
                if len(b["coordinates"]) < 5:
                    b["coordinates"].append(f"({pos.x * scale:.2f}, {pos.y * scale:.2f})")

    if unsupported_counts:
        summary_unsup = ", ".join(f"{k} ({v})" for k, v in sorted(unsupported_counts.items()))
        warnings.append(f"Unsupported geometry entities skipped: {summary_unsup}.")
    if unmapped_layers:
        warnings.append(
            f"Unmapped layers ignored ({', '.join(sorted(unmapped_layers))}). Update layer mapping if needed."
        )

    extracted_items = []
    for role, b in buckets.items():
        if b["entity_count"] == 0:
            continue
        avg_len = round(sum(b["sample_lengths_m"]) / len(b["sample_lengths_m"]), 4) if b["sample_lengths_m"] else None
        avg_wid = round(sum(b["sample_widths_m"]) / len(b["sample_widths_m"]), 4) if b["sample_widths_m"] else None
        extracted_items.append(
            {
                "role": role,
                "layer_name": b["layer_name"],
                "entity_count": b["entity_count"],
                "total_length_m": round(b["total_length_m"], 4),
                "total_area_m2": round(b["total_area_m2"], 4),
                "avg_length_m": avg_len,
                "avg_width_m": avg_wid,
                "coordinates_preview": "; ".join(b["coordinates"]),
                "suggested_activity": b["suggested_activity"],
                "suggested_description": b["suggested_description"],
                "default_unit": b["default_unit"],
            }
        )

    if not extracted_items:
        warnings.append("No entities matched the configured layer mapping.")

    return {
        "insunits_code": insunits_code,
        "unit_label": unit_label,
        "scale_to_m": scale,
        "scale_note": scale_note,
        "layers_found": sorted(all_layers_seen),
        "unsupported_entities": unsupported_counts,
        "warnings": warnings,
        "extracted_items": extracted_items,
    }


def create_sample_dxf(output_path: Path) -> Path:
    """Create a valid sample 2D G+2 residential floor plan DXF (in metres) for demonstration and testing."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6  # Meters
    msp = doc.modelspace()

    for layer_name in DEFAULT_LAYER_MAPPING.values():
        if layer_name not in doc.layers:
            doc.layers.add(layer_name)

    # 12m x 10m outer wall centre-line on WALL_EXT (perimeter = 44m)
    msp.add_lwpolyline([(0, 0), (12, 0), (12, 10), (0, 10)], close=True, dxfattribs={"layer": "WALL_EXT"})
    # 1 internal partition wall of 10m on WALL_INT
    msp.add_line((6, 0), (6, 10), dxfattribs={"layer": "WALL_INT"})
    # 12m x 10m slab boundary on SLAB (area = 120 m2)
    msp.add_lwpolyline([(0, 0), (12, 0), (12, 10), (0, 10)], close=True, dxfattribs={"layer": "SLAB"})

    # 6 Columns (0.30 x 0.45 m) & 6 Footings (1.50 x 1.50 m)
    col_centers = [(0, 0), (6, 0), (12, 0), (0, 10), (6, 10), (12, 10)]
    for cx, cy in col_centers:
        msp.add_lwpolyline(
            [(cx - 0.15, cy - 0.225), (cx + 0.15, cy - 0.225), (cx + 0.15, cy + 0.225), (cx - 0.15, cy + 0.225)],
            close=True,
            dxfattribs={"layer": "COLUMN"},
        )
        msp.add_lwpolyline(
            [(cx - 0.75, cy - 0.75), (cx + 0.75, cy - 0.75), (cx + 0.75, cy + 0.75), (cx - 0.75, cy + 0.75)],
            close=True,
            dxfattribs={"layer": "FOOTING"},
        )

    # Door & Window blocks
    door_blk = doc.blocks.new(name="DOOR_D1")
    door_blk.add_line((0, 0), (1.0, 0))
    win_blk = doc.blocks.new(name="WINDOW_W1")
    win_blk.add_line((0, 0), (1.5, 0))

    msp.add_blockref("DOOR_D1", (3, 0), dxfattribs={"layer": "DOOR"})
    for wx, wy in [(2, 10), (9, 10), (0, 5), (12, 5)]:
        msp.add_blockref("WINDOW_W1", (wx, wy), dxfattribs={"layer": "WINDOW"})

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(str(output_path))
    return output_path
