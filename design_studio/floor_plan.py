"""Phase 3 Active Module: AutoCAD-Level 2D Floor Plan, Elevation, Section & Multi-Layer DXF Engine.

Generates:
1. Dimensioned, engineering-grade 2D architectural SVGs (`floor_plan`, `front_elevation`, `section_aa`)
   with plot/setback envelopes, road edge banner, North compass, walls, door swings, windows,
   RCC columns, staircases, room dimension callouts (`ft` or `m`), and toggleable Electrical &
   Plumbing schematic overlays.
2. True AutoCAD `.dxf` CAD files (`ezdxf`) organized across standard layers (`PLOT_BOUNDARY`,
   `SETBACK`, `WALL_EXT`, `WALL_INT`, `COLUMN`, `SLAB`, `DOOR`, `WINDOW`, `STAIRCASE`,
   `ELECTRICAL`, `PLUMBING`, `ROOM_TEXT`, `DIMENSION`, `NORTH_ARROW`) compatible with both
   AutoCAD and BuildCost's `dxf_parser.py`.
"""

import html
import io
import math
from typing import Optional

import ezdxf

from . import DesignStudioValidationError, build_module_descriptor
from .building_model import BuildingModel, WallSpec
from .units import M_TO_FT, from_meters, from_sqm, normalize_linear_unit

MODULE_INFO = build_module_descriptor(
    name="floor_plan",
    phase=3,
    milestone="Deterministic 2D SVG & multi-layer AutoCAD DXF drawings",
    status="active",
    summary="Generates dimensioned 2D floor plans, elevations, sections, MEP overlays & AutoCAD DXF exports.",
)

SUPPORTED_2D_VIEWS = ("floor_plan", "front_elevation", "section_aa")

DXF_LAYERS = {
    "PLOT_BOUNDARY": 3,   # Green
    "SETBACK": 8,         # Grey
    "SLAB": 9,            # Light Grey
    "WALL_EXT": 7,        # White / Black
    "WALL_INT": 252,      # Charcoal
    "COLUMN": 1,          # Red
    "DOOR": 2,            # Yellow / Amber
    "WINDOW": 4,          # Cyan
    "STAIRCASE": 6,       # Magenta
    "ELECTRICAL": 30,     # Orange
    "PLUMBING": 5,        # Blue
    "ROOM_TEXT": 7,       # Contrast text
    "DIMENSION": 2,       # Yellow
    "NORTH_ARROW": 3,     # Green
}


def _fmt_dim(val_m: float, unit: str) -> str:
    if unit == "ft":
        return f"{val_m * M_TO_FT:.1f}'"
    return f"{val_m:.2f}m"


def _fmt_area(area_m2: float, unit: str) -> str:
    if unit == "ft":
        return f"{from_sqm(area_m2, 'sqft'):,.0f} sq.ft"
    return f"{area_m2:.2f} m²"


def _svg_line(x1: float, y1: float, x2: float, y2: float, stroke: str, sw: float = 1.5, dash: str = "") -> str:
    da = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{stroke}" stroke-width="{sw}"{da}/>'


def _wall_line_coord(ws: WallSpec, offset_m: float) -> tuple[float, float, float, float]:
    """Return opening center (x, y) and wall angle (radians)."""
    dx = ws.x2_m - ws.x1_m
    dy = ws.y2_m - ws.y1_m
    seg = max(0.01, math.hypot(dx, dy))
    t = max(0.1, min(0.9, offset_m / seg))
    cx = ws.x1_m + dx * t
    cy = ws.y1_m + dy * t
    return cx, cy, math.atan2(dy, dx), seg


def _render_floor_plan_svg(
    model: BuildingModel,
    *,
    floor_level: int,
    show_services: bool,
    unit: str,
) -> str:
    plot_w = float(model.site.plot_width_m or 12.192)
    plot_l = float(model.site.plot_length_m or 18.288)
    sb = model.site.setbacks
    front_m = float(sb.front_m if sb.front_m is not None else 1.5)
    rear_m = float(sb.rear_m if sb.rear_m is not None else 1.5)
    left_m = float(sb.left_m if sb.left_m is not None else 1.2)
    right_m = float(sb.right_m if sb.right_m is not None else 1.2)

    svg_w, svg_h = 920.0, 760.0
    pad_l, pad_t, pad_r, pad_b = 95.0, 85.0, 210.0, 95.0
    avail_w = svg_w - pad_l - pad_r
    avail_h = svg_h - pad_t - pad_b
    scale = min(avail_w / max(1.0, plot_w), avail_h / max(1.0, plot_l))
    ox = pad_l + (avail_w - plot_w * scale) * 0.5
    oy = pad_t + (avail_h - plot_l * scale) * 0.5

    def sx(xm: float) -> float:
        return ox + xm * scale

    def sy(ym: float) -> float:
        # World Y points North (+Y = top of SVG)
        return oy + (plot_l - ym) * scale

    elems: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {svg_w:.0f} {svg_h:.0f}" class="cad-2d-svg" role="img" aria-label="2D Architectural Floor Plan">',
        '<defs><style>'
        '.cad-bg{fill:#fcfdff}.cad-room{fill:#f3f7fc;stroke:#8aa3bd;stroke-width:0.8}'
        '.cad-room-open{fill:#eefaf4;stroke:#5aa382;stroke-width:0.9;stroke-dasharray:4 3}'
        '.cad-txt{font-family:Segoe UI,Arial,sans-serif;fill:#132a42;text-anchor:middle}'
        '.cad-dim{font-family:Consolas,monospace;font-size:10px;fill:#0e4f7a;text-anchor:middle}'
        '.cad-meta{font-family:Consolas,monospace;font-size:10px;fill:#3b526b}'
        '</style></defs>',
        f'<rect x="0" y="0" width="{svg_w:.0f}" height="{svg_h:.0f}" class="cad-bg"/>',
    ]

    # Plot boundary
    px1, py1 = sx(0.0), sy(plot_l)
    pw_px, pl_px = plot_w * scale, plot_l * scale
    elems.append(f'<rect x="{px1:.2f}" y="{py1:.2f}" width="{pw_px:.2f}" height="{pl_px:.2f}" fill="#ffffff" stroke="#183b56" stroke-width="2" stroke-dasharray="10 4 2 4"/>')

    # Road banner along primary abutting street edge
    road = (model.site.road_direction or "north").lower()
    if "south" in road and "north" not in road:
        rx, ry, rw, rh = px1, py1 + pl_px + 8, pw_px, 24
        rlbl = f"{road.upper()} ROAD ({_fmt_dim(model.site.road_width_m or 9.0, unit)})"
    elif road == "east":
        rx, ry, rw, rh = px1 + pw_px + 8, py1, 24, pl_px
        rlbl = "E ROAD"
    elif road == "west":
        rx, ry, rw, rh = px1 - 32, py1, 24, pl_px
        rlbl = "W ROAD"
    else:
        rx, ry, rw, rh = px1, py1 - 32, pw_px, 24
        rlbl = f"{road.upper()} ROAD ({_fmt_dim(model.site.road_width_m or 9.0, unit)})"
    elems.append(f'<rect x="{rx:.2f}" y="{ry:.2f}" width="{rw:.2f}" height="{rh:.2f}" fill="#e6eef7" stroke="#53779a" rx="4"/>')
    elems.append(f'<text x="{rx + rw*0.5:.2f}" y="{ry + rh*0.5 + 3:.2f}" class="cad-meta" text-anchor="middle" font-weight="bold">{html.escape(rlbl)}</text>')

    # Setback dotted envelope
    sb_y0 = front_m if ("south" in road and "north" not in road) else rear_m
    sb_y1 = rear_m if ("south" in road and "north" not in road) else front_m
    sb_x0 = front_m if road == "west" else (rear_m if road == "east" else left_m)
    sb_x1 = rear_m if road == "west" else (front_m if road == "east" else right_m)
    env_w = max(0.5, plot_w - sb_x0 - sb_x1)
    env_l = max(0.5, plot_l - sb_y0 - sb_y1)
    elems.append(
        f'<rect x="{sx(sb_x0):.2f}" y="{sy(sb_y0 + env_l):.2f}" width="{env_w*scale:.2f}" height="{env_l*scale:.2f}" '
        'fill="none" stroke="#247ba0" stroke-width="1.2" stroke-dasharray="4 4"/>'
    )

    # Rooms on floor
    fl_rooms = [r for r in model.rooms if r.floor_level == floor_level]
    for r in fl_rooms:
        rxp, ryp = sx(r.x_m), sy(r.y_m + r.length_m)
        rwp, rlp = r.width_m * scale, r.length_m * scale
        cls = "cad-room" if r.is_enclosed else "cad-room-open"
        elems.append(f'<rect x="{rxp:.2f}" y="{ryp:.2f}" width="{rwp:.2f}" height="{rlp:.2f}" class="{cls}"/>')
        cxp, cyp = rxp + rwp * 0.5, ryp + rlp * 0.5
        fsize = 10 if min(rwp, rlp) > 55 else 8
        elems.append(f'<text x="{cxp:.2f}" y="{cyp - 5:.2f}" class="cad-txt" font-size="{fsize}" font-weight="700">{html.escape(r.name)}</text>')
        dims_txt = f"{_fmt_dim(r.width_m, unit)} × {_fmt_dim(r.length_m, unit)}"
        elems.append(f'<text x="{cxp:.2f}" y="{cyp + 7:.2f}" class="cad-dim">{html.escape(dims_txt)}</text>')
        elems.append(f'<text x="{cxp:.2f}" y="{cyp + 18:.2f}" class="cad-meta" text-anchor="middle">{html.escape(_fmt_area(r.width_m * r.length_m, unit))}</text>')

    # Staircase treads + UP arrow
    for st in [s for s in model.stairs if s.floor_level == floor_level]:
        st_x, st_y = sx(st.x_m), sy(st.y_m + st.length_m)
        st_w, st_l = st.width_m * scale, st.length_m * scale
        elems.append(f'<rect x="{st_x:.2f}" y="{st_y:.2f}" width="{st_w:.2f}" height="{st_l:.2f}" fill="#fdf6ec" stroke="#b56a00" stroke-width="1.1"/>')
        steps = min(14, max(6, st.risers // 2))
        for k in range(1, steps):
            yk = st_y + (st_l / steps) * k
            elems.append(_svg_line(st_x, yk, st_x + st_w, yk, "#b56a00", 0.9))
        elems.append(_svg_line(st_x + st_w * 0.5, st_y + st_l - 6, st_x + st_w * 0.5, st_y + 6, "#8a4b00", 1.4))
        elems.append(f'<text x="{st_x + st_w*0.5:.2f}" y="{st_y + 14:.2f}" class="cad-meta" text-anchor="middle" font-weight="bold">UP</text>')

    # Walls
    wall_map: dict[str, WallSpec] = {}
    for w in [wm for wm in model.walls if wm.floor_level == floor_level]:
        wall_map[w.wall_id] = w
        sw_px = max(2.2, w.thickness_m * scale)
        stroke = "#182c42" if w.kind == "exterior" else "#3f5872"
        elems.append(_svg_line(sx(w.x1_m), sy(w.y1_m), sx(w.x2_m), sy(w.y2_m), stroke, sw_px))

    # Doors (leaf + 90 deg swing arc)
    for d in [dr for dr in model.doors if dr.floor_level == floor_level]:
        ws = wall_map.get(d.wall_id)
        if not ws:
            continue
        cxm, cym, ang, _ = _wall_line_coord(ws, d.offset_m or 1.0)
        dw = d.width_m * scale
        half_w = dw * 0.5
        dx_dir, dy_dir = math.cos(ang), -math.sin(ang)
        hx = sx(cxm) - dx_dir * half_w
        hy = sy(cym) - dy_dir * half_w
        ex = sx(cxm) + dx_dir * half_w
        ey = sy(cym) + dy_dir * half_w
        # Clear opening threshold + door leaf perpendicular inside
        elems.append(_svg_line(hx, hy, ex, ey, "#fcfdff", max(3.5, ws.thickness_m * scale + 1)))
        nx_dir, ny_dir = -dy_dir, dx_dir
        lx, ly = hx + nx_dir * dw, hy + ny_dir * dw
        elems.append(_svg_line(hx, hy, lx, ly, "#c98200", 1.8))
        elems.append(f'<path d="M {ex:.2f} {ey:.2f} A {dw:.2f} {dw:.2f} 0 0 0 {lx:.2f} {ly:.2f}" fill="none" stroke="#c98200" stroke-width="1" stroke-dasharray="3 2"/>')

    # Windows
    for win in [wn for wn in model.windows if wn.floor_level == floor_level]:
        ws = wall_map.get(win.wall_id)
        if not ws:
            continue
        cxm, cym, ang, _ = _wall_line_coord(ws, win.offset_m or 1.0)
        half_w = win.width_m * scale * 0.5
        dx_dir, dy_dir = math.cos(ang), -math.sin(ang)
        x1p, y1p = sx(cxm) - dx_dir * half_w, sy(cym) - dy_dir * half_w
        x2p, y2p = sx(cxm) + dx_dir * half_w, sy(cym) + dy_dir * half_w
        elems.append(_svg_line(x1p, y1p, x2p, y2p, "#fcfdff", max(3.5, ws.thickness_m * scale + 1)))
        elems.append(_svg_line(x1p, y1p, x2p, y2p, "#0284c7", 2.2))

    # Structural RCC Columns
    for col in [c for c in model.columns if c.floor_level == floor_level]:
        cw, cd = max(5.0, col.width_m * scale), max(5.0, col.depth_m * scale)
        elems.append(f'<rect x="{sx(col.x_m)-cw*0.5:.2f}" y="{sy(col.y_m)-cd*0.5:.2f}" width="{cw:.2f}" height="{cd:.2f}" fill="#991b1b" stroke="#450a0a" stroke-width="0.8"/>')

    # Schematic Electrical & Plumbing markers
    if show_services:
        for sp in [p for p in model.service_points if p.floor_level == floor_level]:
            px, py = sx(sp.x_m), sy(sp.y_m)
            color = "#ea580c" if sp.discipline == "electrical" else ("#0369a1" if sp.discipline == "plumbing" else "#0d9488")
            elems.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="7" fill="#ffffff" stroke="{color}" stroke-width="1.3"/>')
            elems.append(f'<text x="{px:.2f}" y="{py+3:.2f}" font-family="Consolas,monospace" font-size="7.5" font-weight="bold" fill="{color}" text-anchor="middle">{html.escape(sp.label[:4])}</text>')

    # Outer Dimension Chains
    dim_y = py1 + pl_px + 42
    elems.append(_svg_line(px1, dim_y, px1 + pw_px, dim_y, "#0e4f7a", 1.1))
    elems.append(_svg_line(px1, dim_y - 5, px1, dim_y + 5, "#0e4f7a", 1.2))
    elems.append(_svg_line(px1 + pw_px, dim_y - 5, px1 + pw_px, dim_y + 5, "#0e4f7a", 1.2))
    elems.append(f'<text x="{px1 + pw_px*0.5:.2f}" y="{dim_y + 14:.2f}" class="cad-dim" font-weight="bold">PLOT WIDTH: {html.escape(_fmt_dim(plot_w, unit))}</text>')

    dim_x = px1 - 46
    elems.append(_svg_line(dim_x, py1, dim_x, py1 + pl_px, "#0e4f7a", 1.1))
    elems.append(_svg_line(dim_x - 5, py1, dim_x + 5, py1, "#0e4f7a", 1.2))
    elems.append(_svg_line(dim_x - 5, py1 + pl_px, dim_x + 5, py1 + pl_px, "#0e4f7a", 1.2))
    elems.append(
        f'<text x="{dim_x - 10:.2f}" y="{py1 + pl_px*0.5:.2f}" class="cad-dim" font-weight="bold" '
        f'transform="rotate(-90 {dim_x - 10:.2f} {py1 + pl_px*0.5:.2f})">PLOT LENGTH: {html.escape(_fmt_dim(plot_l, unit))}</text>'
    )

    # Right Sidebar: North Compass, Legend & CAD Title Block
    lx = svg_w - pad_r + 16
    elems.append(f'<rect x="{lx:.0f}" y="{pad_t:.0f}" width="180" height="580" fill="#f7fafe" stroke="#b9cbe0" rx="8"/>')
    elems.append(f'<text x="{lx+90:.0f}" y="{pad_t+26:.0f}" class="cad-txt" font-size="11" font-weight="bold">NORTH ORIENTATION</text>')
    elems.append(f'<circle cx="{lx+90:.0f}" cy="{pad_t+58:.0f}" r="20" fill="#fff" stroke="#183b56" stroke-width="1.3"/>')
    elems.append(f'<polygon points="{lx+90:.0f},{pad_t+40:.0f} {lx+83:.0f},{pad_t+62:.0f} {lx+90:.0f},{pad_t+56:.0f} {lx+97:.0f},{pad_t+62:.0f}" fill="#183b56"/>')
    elems.append(f'<text x="{lx+90:.0f}" y="{pad_t+92:.0f}" class="cad-meta" text-anchor="middle">N ({html.escape(model.site.orientation)})</text>')

    floor_name = next((f.name for f in model.floors if f.level_index == floor_level), f"Floor {floor_level}")
    legend_rows = [
        ("CAD LAYER KEY", "#183b56", True),
        ("── Plot Boundary", "#183b56", False),
        ("- - Setback Box", "#247ba0", False),
        ("██ Ext/Int Masonry", "#182c42", False),
        ("■ RCC Column", "#991b1b", False),
        ("╰ Door Swing (D)", "#c98200", False),
        ("══ Window (W)", "#0284c7", False),
        ("☰ Staircase Steps", "#b56a00", False),
        ("◎ Light / Fan / AC / DB", "#ea580c", False),
        ("◎ WC / Sink / RWP", "#0369a1", False),
    ]
    ly = pad_t + 125
    for txt, clr, bold in legend_rows:
        fw = ' font-weight="bold"' if bold else ""
        elems.append(f'<text x="{lx+14:.0f}" y="{ly:.0f}" font-family="Segoe UI,Arial,sans-serif" font-size="10.5" fill="{clr}"{fw}>{html.escape(txt)}</text>')
        ly += 22

    # Engineering Title Block
    elems.append(f'<rect x="{lx+10:.0f}" y="{pad_t+375:.0f}" width="160" height="190" fill="#ffffff" stroke="#183b56" rx="4"/>')
    tb_lines = [
        ("AI BIM VISION · 2D CAD", True),
        (f"Type: {model.project_type}", False),
        (f"Config: {model.building_type}", False),
        (f"Level: {floor_name}", False),
        (f"Units: {unit.upper()}", False),
        (f"Rooms: {len(fl_rooms)}", False),
        (f"Doors: {len([d for d in model.doors if d.floor_level == floor_level])}", False),
        (f"Windows: {len([w for w in model.windows if w.floor_level == floor_level])}", False),
        ("PRELIMINARY CONCEPT ONLY", True),
        ("NOT APPROVED FOR CONST.", False),
    ]
    ty = pad_t + 396
    for tline, is_b in tb_lines:
        fw = ' font-weight="bold"' if is_b else ""
        elems.append(f'<text x="{lx+20:.0f}" y="{ty:.0f}" font-family="Consolas,monospace" font-size="9.2" fill="#183b56"{fw}>{html.escape(tline)}</text>')
        ty += 17

    elems.append("</svg>")
    return "\n".join(elems)


def _render_elevation_or_section_svg(model: BuildingModel, *, view: str, unit: str) -> str:
    """Render parametric Front Elevation or Cross-Section A-A across all building floors."""
    floors = sorted(model.floors, key=lambda f: f.level_index)
    if not floors:
        raise DesignStudioValidationError("Model must contain floors to render elevation or section.")

    rooms_g = [r for r in model.rooms if r.floor_level == floors[0].level_index] or model.rooms
    b_min_x = min(r.x_m for r in rooms_g)
    b_max_x = max(r.x_m + r.width_m for r in rooms_g)
    b_w = max(3.0, b_max_x - b_min_x)
    plinth_h = 0.60
    parapet_h = 0.90
    top_h = plinth_h + sum(f.floor_height_m for f in floors) + parapet_h

    svg_w, svg_h = 900.0, 520.0
    scale = min(560.0 / b_w, 330.0 / top_h)
    ox = 150.0 + (560.0 - b_w * scale) * 0.5
    ground_y = 435.0

    title = "PRELIMINARY FRONT ELEVATION" if view == "front_elevation" else "PRELIMINARY SECTION A-A (SCHEMATIC)"
    elems = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {svg_w:.0f} {svg_h:.0f}" class="cad-2d-svg" role="img" aria-label="{html.escape(title)}">',
        '<rect x="0" y="0" width="900" height="520" fill="#fcfdff"/>',
        f'<text x="450" y="34" font-family="Segoe UI,Arial,sans-serif" font-size="14" font-weight="bold" fill="#183b56" text-anchor="middle">{html.escape(title)}</text>',
        _svg_line(70, ground_y, 830, ground_y, "#475569", 2.4),
        f'<text x="85" y="{ground_y + 18:.1f}" font-family="Consolas,monospace" font-size="10" fill="#475569">NGL +0.00m</text>',
    ]

    # Plinth / Substructure schematic
    bw_px = b_w * scale
    if view == "section_aa":
        foot_y = ground_y + 38
        elems.append(f'<rect x="{ox + 15:.1f}" y="{ground_y:.1f}" width="38" height="38" fill="#cbd5e1" stroke="#334155"/>')
        elems.append(f'<rect x="{ox + bw_px - 53:.1f}" y="{ground_y:.1f}" width="38" height="38" fill="#cbd5e1" stroke="#334155"/>')
        elems.append(f'<text x="{ox + bw_px*0.5:.1f}" y="{foot_y + 18:.1f}" font-family="Consolas,monospace" font-size="10" fill="#7c2d12" text-anchor="middle">Substructure &amp; Footings Schematic (Requires Geotechnical Design)</text>')

    plinth_px = plinth_h * scale
    elems.append(f'<rect x="{ox:.1f}" y="{ground_y - plinth_px:.1f}" width="{bw_px:.1f}" height="{plinth_px:.1f}" fill="#cbd5e1" stroke="#183b56" stroke-width="1.5"/>')

    cur_y = ground_y - plinth_px
    cur_elev = plinth_h
    for f in floors:
        fh_px = f.floor_height_m * scale
        slab_px = f.slab_thickness_m * scale
        wall_fill = "#eef4fb" if view == "front_elevation" else "#f8fafc"
        elems.append(f'<rect x="{ox:.1f}" y="{cur_y - fh_px:.1f}" width="{bw_px:.1f}" height="{fh_px:.1f}" fill="{wall_fill}" stroke="#183b56" stroke-width="1.6"/>')
        # Slab band
        elems.append(f'<rect x="{ox:.1f}" y="{cur_y - fh_px:.1f}" width="{bw_px:.1f}" height="{slab_px:.1f}" fill="#94a3b8" stroke="#183b56" stroke-width="1.0"/>')
        # Windows / Doors facade
        if f.level_index == 0 and view == "front_elevation":
            dw = min(bw_px * 0.16, 40)
            dh = min(fh_px * 0.72, 2.1 * scale)
            elems.append(f'<rect x="{ox + bw_px*0.44:.1f}" y="{cur_y - dh:.1f}" width="{dw:.1f}" height="{dh:.1f}" fill="#c98200" stroke="#78350f"/>')
        win_w = min(bw_px * 0.18, 46)
        win_h = min(fh_px * 0.42, 1.2 * scale)
        elems.append(f'<rect x="{ox + bw_px*0.14:.1f}" y="{cur_y - fh_px*0.72:.1f}" width="{win_w:.1f}" height="{win_h:.1f}" fill="#bae6fd" stroke="#0369a1"/>')
        elems.append(f'<rect x="{ox + bw_px*0.70:.1f}" y="{cur_y - fh_px*0.72:.1f}" width="{win_w:.1f}" height="{win_h:.1f}" fill="#bae6fd" stroke="#0369a1"/>')

        cur_elev += f.floor_height_m
        elems.append(_svg_line(ox + bw_px, cur_y - fh_px, ox + bw_px + 55, cur_y - fh_px, "#0e4f7a", 1.0, "3 2"))
        elems.append(f'<text x="{ox + bw_px + 60:.1f}" y="{cur_y - fh_px + 4:.1f}" font-family="Consolas,monospace" font-size="10" fill="#0e4f7a">{html.escape(f.name)} (+{_fmt_dim(cur_elev, unit)})</text>')
        cur_y -= fh_px

    # Terrace parapet
    par_px = parapet_h * scale
    elems.append(f'<rect x="{ox:.1f}" y="{cur_y - par_px:.1f}" width="{bw_px:.1f}" height="{par_px:.1f}" fill="#e2e8f0" stroke="#183b56" stroke-width="1.3"/>')
    elems.append(f'<text x="{ox + bw_px*0.5:.1f}" y="{cur_y - par_px - 10:.1f}" font-family="Consolas,monospace" font-size="10" fill="#183b56" text-anchor="middle">PARAPET TOP (+{_fmt_dim(cur_elev + parapet_h, unit)})</text>')
    elems.append("</svg>")
    return "\n".join(elems)


def render_2d_svg(
    model: BuildingModel,
    *,
    floor_level: int = 0,
    view: str = "floor_plan",
    show_services: bool = True,
    unit: str = "ft",
) -> str:
    """Render deterministic 2D architectural SVG for floor plan, elevation, or section."""
    if view not in SUPPORTED_2D_VIEWS:
        raise DesignStudioValidationError(f"View must be one of: {', '.join(SUPPORTED_2D_VIEWS)}.")
    if not model.floors or not model.rooms:
        raise DesignStudioValidationError("Generate or edit building rooms before rendering 2D drawings.")
    unit_norm = normalize_linear_unit(unit)
    if view == "floor_plan":
        return _render_floor_plan_svg(model, floor_level=floor_level, show_services=show_services, unit=unit_norm)
    return _render_elevation_or_section_svg(model, view=view, unit=unit_norm)


def export_2d_dxf(model: BuildingModel, *, floor_level: int = 0, unit: str = "m") -> bytes:
    """Export multi-layer AutoCAD R2010 DXF compatible with AutoCAD and BuildCost DXF parser."""
    if not model.floors or not model.rooms:
        raise DesignStudioValidationError("Generate or edit building rooms before exporting DXF.")
    unit_norm = normalize_linear_unit(unit)
    factor = M_TO_FT if unit_norm == "ft" else 1.0

    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 2 if unit_norm == "ft" else 6  # 2=Feet, 6=Meters
    msp = doc.modelspace()

    for layer_name, color in DXF_LAYERS.items():
        if layer_name not in doc.layers:
            doc.layers.add(layer_name, color=color)

    plot_w = float(model.site.plot_width_m or 12.192) * factor
    plot_l = float(model.site.plot_length_m or 18.288) * factor

    # Plot boundary rectangle
    msp.add_lwpolyline([(0, 0), (plot_w, 0), (plot_w, plot_l), (0, plot_l)], close=True, dxfattribs={"layer": "PLOT_BOUNDARY"})

    # Setback rectangle
    sb = model.site.setbacks
    road = (model.site.road_direction or "north").lower()
    front = float(sb.front_m or 1.5) * factor
    rear = float(sb.rear_m or 1.5) * factor
    left = float(sb.left_m or 1.2) * factor
    right = float(sb.right_m or 1.2) * factor
    y_bot = front if ("south" in road and "north" not in road) else rear
    y_top_sb = rear if ("south" in road and "north" not in road) else front
    msp.add_lwpolyline(
        [(left, y_bot), (plot_w - right, y_bot), (plot_w - right, plot_l - y_top_sb), (left, plot_l - y_top_sb)],
        close=True,
        dxfattribs={"layer": "SETBACK"},
    )

    # Slabs
    for sl in [s for s in model.slabs if s.floor_level == floor_level]:
        x1, y1 = sl.x_m * factor, sl.y_m * factor
        x2, y2 = (sl.x_m + sl.width_m) * factor, (sl.y_m + sl.length_m) * factor
        msp.add_lwpolyline([(x1, y1), (x2, y1), (x2, y2), (x1, y2)], close=True, dxfattribs={"layer": "SLAB"})

    # Walls (matching dxf_parser WALL_EXT & WALL_INT layers!)
    wall_map: dict[str, WallSpec] = {}
    for w in [wm for wm in model.walls if wm.floor_level == floor_level]:
        wall_map[w.wall_id] = w
        layer = "WALL_EXT" if w.kind == "exterior" else "WALL_INT"
        msp.add_line((w.x1_m * factor, w.y1_m * factor), (w.x2_m * factor, w.y2_m * factor), dxfattribs={"layer": layer})

    # Columns
    for c in [cl for cl in model.columns if cl.floor_level == floor_level]:
        cx, cy = c.x_m * factor, c.y_m * factor
        hw, hd = c.width_m * factor * 0.5, c.depth_m * factor * 0.5
        msp.add_lwpolyline(
            [(cx - hw, cy - hd), (cx + hw, cy - hd), (cx + hw, cy + hd), (cx - hw, cy + hd)],
            close=True,
            dxfattribs={"layer": "COLUMN"},
        )

    # Doors & Windows
    for d in [dr for dr in model.doors if dr.floor_level == floor_level]:
        ws = wall_map.get(d.wall_id)
        if not ws:
            continue
        cxm, cym, ang, _ = _wall_line_coord(ws, d.offset_m or 1.0)
        dw = d.width_m * factor
        hx = cxm * factor - math.cos(ang) * dw * 0.5
        hy = cym * factor - math.sin(ang) * dw * 0.5
        msp.add_line((hx, hy), (hx - math.sin(ang) * dw, hy + math.cos(ang) * dw), dxfattribs={"layer": "DOOR"})
        deg = math.degrees(ang)
        msp.add_arc(center=(hx, hy), radius=dw, start_angle=deg, end_angle=deg + 90.0, dxfattribs={"layer": "DOOR"})

    for win in [wn for wn in model.windows if wn.floor_level == floor_level]:
        ws = wall_map.get(win.wall_id)
        if not ws:
            continue
        cxm, cym, ang, _ = _wall_line_coord(ws, win.offset_m or 1.0)
        ww = win.width_m * factor * 0.5
        x1, y1 = cxm * factor - math.cos(ang) * ww, cym * factor - math.sin(ang) * ww
        x2, y2 = cxm * factor + math.cos(ang) * ww, cym * factor + math.sin(ang) * ww
        msp.add_line((x1, y1), (x2, y2), dxfattribs={"layer": "WINDOW"})

    # Staircase steps
    for st in [s for s in model.stairs if s.floor_level == floor_level]:
        sx0, sy0 = st.x_m * factor, st.y_m * factor
        sx1, sy1 = (st.x_m + st.width_m) * factor, (st.y_m + st.length_m) * factor
        msp.add_lwpolyline([(sx0, sy0), (sx1, sy0), (sx1, sy1), (sx0, sy1)], close=True, dxfattribs={"layer": "STAIRCASE"})
        steps = min(14, max(6, st.risers // 2))
        for k in range(1, steps):
            yk = sy0 + ((sy1 - sy0) / steps) * k
            msp.add_line((sx0, yk), (sx1, yk), dxfattribs={"layer": "STAIRCASE"})

    # Room Labels & Schematic Electrical/Plumbing Markers
    text_h = max(0.18 * factor, 0.20)
    for r in [rm for rm in model.rooms if rm.floor_level == floor_level]:
        cx = (r.x_m + r.width_m * 0.5) * factor
        cy = (r.y_m + r.length_m * 0.5) * factor
        lbl = f"{r.name} ({r.width_m*factor:.2f}x{r.length_m*factor:.2f})"
        msp.add_text(lbl, dxfattribs={"layer": "ROOM_TEXT", "height": text_h}).set_placement((cx, cy))

    for sp in [p for p in model.service_points if p.floor_level == floor_level]:
        layer = "ELECTRICAL" if sp.discipline == "electrical" else "PLUMBING"
        px, py = sp.x_m * factor, sp.y_m * factor
        msp.add_circle((px, py), radius=0.18 * factor, dxfattribs={"layer": layer})
        msp.add_text(sp.label, dxfattribs={"layer": layer, "height": text_h * 0.85}).set_placement((px, py))

    # North Arrow & Dimensions
    msp.add_line((plot_w + 1.0 * factor, 0), (plot_w + 1.0 * factor, 2.0 * factor), dxfattribs={"layer": "NORTH_ARROW"})
    msp.add_text("N", dxfattribs={"layer": "NORTH_ARROW", "height": text_h * 1.4}).set_placement((plot_w + 0.85 * factor, 2.15 * factor))
    msp.add_text(f"PLOT {plot_w:.2f} x {plot_l:.2f} ({unit_norm})", dxfattribs={"layer": "DIMENSION", "height": text_h}).set_placement((0.0, -0.8 * factor))

    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")
