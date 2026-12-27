"""Phase 5 Active Module: Interactive 3D Building Geometry & Pure-Python glTF 2.0 (.glb) Exporter.

Builds floor-by-floor 3D architectural/structural primitives (plot ground, plinth, walls,
doors, windows, slabs, columns, stepped stairs, roof parapet, overhead tank, and schematic
footings) directly from canonical BuildingModel and exports spec-compliant binary .glb.
"""

import json
import math
import struct
from typing import Any

from . import DESIGN_DISCLAIMER, DesignStudioValidationError, build_module_descriptor
from .building_model import BuildingModel, WallSpec

MODULE_INFO = build_module_descriptor(
    name="building_3d",
    phase=5,
    milestone="Interactive 3D building viewer & binary glTF 2.0 (.glb) export",
    status="active",
    summary="Extrudes floors, rooms, walls, columns, slabs, openings, stairs & OHT into 3D scenes and binary .glb.",
)

THREE_VIEWER_CSP_ASSETS = (
    "static/vendor/three/three.min.js",
    "static/vendor/three/OrbitControls.js",
)

ARCHITECTURAL_COLOR_THEMES: dict[str, dict[str, str]] = {
    "modern_sandstone": {
        "label": "Modern Limestone & Warm Sandstone",
        "plot": "#dbe6d5",
        "plinth": "#94a3b8",
        "wall_ext": "#ede4d3",
        "wall_int": "#f4efe6",
        "column": "#64748b",
        "slab": "#cbd5e1",
        "parapet": "#dfd5c3",
        "door": "#8b5a2b",
        "window": "#38bdf8",
        "stair": "#b7791f",
        "oht": "#0284c7",
        "footing": "#475569",
    },
    "terracotta_classic": {
        "label": "Classical Terracotta & Cream Stucco",
        "plot": "#dce8d5",
        "plinth": "#78716c",
        "wall_ext": "#f3e5d8",
        "wall_int": "#faf3eb",
        "column": "#a8573d",
        "slab": "#d6d3d1",
        "parapet": "#d97757",
        "door": "#6b3e26",
        "window": "#0ea5e9",
        "stair": "#c27803",
        "oht": "#0369a1",
        "footing": "#57534e",
    },
    "coastal_slate": {
        "label": "Coastal White & Deep Slate Trim",
        "plot": "#d8eae2",
        "plinth": "#475569",
        "wall_ext": "#f8fafc",
        "wall_int": "#f1f5f9",
        "column": "#334155",
        "slab": "#94a3b8",
        "parapet": "#64748b",
        "door": "#78350f",
        "window": "#22d3ee",
        "stair": "#b45309",
        "oht": "#0ea5e9",
        "footing": "#334155",
    },
    "brick_heritage": {
        "label": "Exposed Clay Brick & Concrete Bands",
        "plot": "#dce3d3",
        "plinth": "#71717a",
        "wall_ext": "#b8543d",
        "wall_int": "#efe7de",
        "column": "#52525b",
        "slab": "#d4d4d8",
        "parapet": "#9a3412",
        "door": "#451a03",
        "window": "#60a5fa",
        "stair": "#a16207",
        "oht": "#0284c7",
        "footing": "#3f3f46",
    },
}


def _hex_to_rgba(hex_color: str, alpha: float = 1.0) -> list[float]:
    cleaned = hex_color.lstrip("#")
    r = int(cleaned[0:2], 16) / 255.0
    g = int(cleaned[2:4], 16) / 255.0
    b = int(cleaned[4:6], 16) / 255.0
    return [round(r, 4), round(g, 4), round(b, 4), round(alpha, 4)]


def _wall_center_and_angle(ws: WallSpec, offset_m: float) -> tuple[float, float, float]:
    dx = ws.x2_m - ws.x1_m
    dy = ws.y2_m - ws.y1_m
    seg = max(0.01, math.hypot(dx, dy))
    t = max(0.1, min(0.9, offset_m / seg))
    return ws.x1_m + dx * t, ws.y1_m + dy * t, math.atan2(dy, dx)


def build_threejs_scene_manifest(model: BuildingModel, *, theme: str = "modern_sandstone") -> dict[str, Any]:
    """Serialize BuildingModel into right-handed 3D oriented box primitives for interactive Web/GLB viewing."""
    if not model or not model.floors or (not model.rooms and not model.walls and not model.slabs):
        raise DesignStudioValidationError("Generate a multi-floor building layout before building the 3D model.")

    palette = ARCHITECTURAL_COLOR_THEMES.get(theme) or ARCHITECTURAL_COLOR_THEMES["modern_sandstone"]
    theme_key = theme if theme in ARCHITECTURAL_COLOR_THEMES else "modern_sandstone"

    plot_w = float(model.site.plot_width_m or 12.192)
    plot_l = float(model.site.plot_length_m or 18.288)
    cx_off = plot_w * 0.5
    cz_off = plot_l * 0.5

    def to_world_xz(xm: float, ym: float) -> tuple[float, float]:
        # World X = East (+), World Z = South (+, plot Y points North so Z = plot_l - ym)
        return round(xm - cx_off, 4), round((plot_l - ym) - cz_off, 4)

    elements: list[dict[str, Any]] = []

    def add_box(
        *,
        role: str,
        label: str,
        wx: float,
        wy: float,
        wz: float,
        sx: float,
        sy: float,
        sz: float,
        angle_y: float = 0.0,
        floor_level: int = 0,
        opacity: float = 1.0,
    ):
        elements.append(
            {
                "role": role,
                "label": label,
                "floor_level": int(floor_level),
                "x": round(wx, 4),
                "y": round(wy, 4),
                "z": round(wz, 4),
                "sx": round(max(0.02, sx), 4),
                "sy": round(max(0.02, sy), 4),
                "sz": round(max(0.02, sz), 4),
                "angle_y": round(angle_y, 5),
                "color": palette.get(role, "#cbd5e1"),
                "opacity": opacity,
            }
        )

    # 1. Plot ground surface pad (-0.12 to 0.0)
    add_box(role="plot", label="Plot Ground", wx=0.0, wy=-0.06, wz=0.0, sx=plot_w, sy=0.12, sz=plot_l, floor_level=-1)

    floors = sorted(model.floors, key=lambda f: f.level_index)
    plinth_h = 0.60
    floor_elev_map: dict[int, float] = {}
    running_y = plinth_h
    for f in floors:
        floor_elev_map[f.level_index] = running_y
        running_y += f.floor_height_m
    total_top_y = running_y

    # Plinth base under Ground floor footprint
    g_slabs = [s for s in model.slabs if s.floor_level == floors[0].level_index]
    for idx, sl in enumerate(g_slabs, 1):
        wx, wz = to_world_xz(sl.x_m + sl.width_m * 0.5, sl.y_m + sl.length_m * 0.5)
        add_box(
            role="plinth",
            label=f"Plinth Base {idx}",
            wx=wx,
            wy=plinth_h * 0.5,
            wz=wz,
            sx=sl.width_m,
            sy=plinth_h,
            sz=sl.length_m,
            floor_level=floors[0].level_index,
        )

    # Schematic foundation footings below columns (visible in X-Ray mode)
    g_cols = [c for c in model.columns if c.floor_level == floors[0].level_index]
    for idx, c in enumerate(g_cols, 1):
        wx, wz = to_world_xz(c.x_m, c.y_m)
        add_box(
            role="footing",
            label=f"Footing Pad {idx}",
            wx=wx,
            wy=-0.95,
            wz=wz,
            sx=1.35,
            sy=0.40,
            sz=1.35,
            floor_level=-1,
        )

    # Build floor-by-floor architecture & framing
    wall_map = {w.wall_id: w for w in model.walls}
    for f in floors:
        base_y = floor_elev_map[f.level_index]
        # Roof/ceiling slab at top of floor
        for sl in [s for s in model.slabs if s.floor_level == f.level_index]:
            wx, wz = to_world_xz(sl.x_m + sl.width_m * 0.5, sl.y_m + sl.length_m * 0.5)
            add_box(
                role="slab",
                label=f"{f.name} Slab",
                wx=wx,
                wy=base_y + f.floor_height_m - sl.thickness_m * 0.5,
                wz=wz,
                sx=sl.width_m,
                sy=sl.thickness_m,
                sz=sl.length_m,
                floor_level=f.level_index,
            )

        # Columns
        for c in [cl for cl in model.columns if cl.floor_level == f.level_index]:
            wx, wz = to_world_xz(c.x_m, c.y_m)
            add_box(
                role="column",
                label=c.column_id,
                wx=wx,
                wy=base_y + f.floor_height_m * 0.5,
                wz=wz,
                sx=c.width_m,
                sy=f.floor_height_m,
                sz=c.depth_m,
                floor_level=f.level_index,
            )

        # Walls (Exterior & Interior)
        for w in [wm for wm in model.walls if wm.floor_level == f.level_index]:
            dx = w.x2_m - w.x1_m
            dy = w.y2_m - w.y1_m
            seg = math.hypot(dx, dy)
            if seg < 0.05:
                continue
            wx, wz = to_world_xz((w.x1_m + w.x2_m) * 0.5, (w.y1_m + w.y2_m) * 0.5)
            # In world XZ, dX = dx and dZ = -dy => rotation around Y = atan2(-dZ, dX) = atan2(dy, dx)
            ang = math.atan2(dy, dx)
            add_box(
                role="wall_ext" if w.kind == "exterior" else "wall_int",
                label=w.wall_id,
                wx=wx,
                wy=base_y + w.height_m * 0.5,
                wz=wz,
                sx=seg,
                sy=w.height_m,
                sz=w.thickness_m,
                angle_y=ang,
                floor_level=f.level_index,
            )

        # Doors & Windows positioned along host wall
        for d in [dr for dr in model.doors if dr.floor_level == f.level_index]:
            ws = wall_map.get(d.wall_id)
            if not ws:
                continue
            cxm, cym, ang = _wall_center_and_angle(ws, d.offset_m or 1.0)
            wx, wz = to_world_xz(cxm, cym)
            add_box(
                role="door",
                label=d.opening_id,
                wx=wx,
                wy=base_y + d.height_m * 0.5,
                wz=wz,
                sx=d.width_m,
                sy=d.height_m,
                sz=ws.thickness_m + 0.05,
                angle_y=ang,
                floor_level=f.level_index,
            )

        for win in [wn for wn in model.windows if wn.floor_level == f.level_index]:
            ws = wall_map.get(win.wall_id)
            if not ws:
                continue
            cxm, cym, ang = _wall_center_and_angle(ws, win.offset_m or 1.0)
            wx, wz = to_world_xz(cxm, cym)
            add_box(
                role="window",
                label=win.opening_id,
                wx=wx,
                wy=base_y + win.sill_height_m + win.height_m * 0.5,
                wz=wz,
                sx=win.width_m,
                sy=win.height_m,
                sz=ws.thickness_m + 0.05,
                angle_y=ang,
                floor_level=f.level_index,
                opacity=0.68,
            )

        # Stepped 3D Staircase flights inside StairSpec bounding boxes
        for st in [s for s in model.stairs if s.floor_level == f.level_index]:
            n_steps = min(10, max(5, st.risers // 2))
            step_len = st.length_m / n_steps
            for step_i in range(n_steps):
                step_h = ((step_i + 1) / n_steps) * (f.floor_height_m - f.slab_thickness_m)
                sy_mid = st.y_m + (step_i + 0.5) * step_len
                wx, wz = to_world_xz(st.x_m + st.width_m * 0.5, sy_mid)
                add_box(
                    role="stair",
                    label=f"{st.stair_id} Step {step_i+1}",
                    wx=wx,
                    wy=base_y + step_h * 0.5,
                    wz=wz,
                    sx=st.width_m * 0.88,
                    sy=step_h,
                    sz=step_len * 0.96,
                    floor_level=f.level_index,
                )

    # Top Terrace Parapet & Overhead Water Tank (OHT)
    top_slabs = [s for s in model.slabs if s.floor_level == floors[-1].level_index]
    parapet_h = 0.90
    top_lvl = floors[-1].level_index + 1
    for sl in top_slabs:
        par_walls = [
            (sl.x_m + sl.width_m * 0.5, sl.y_m + 0.08, sl.width_m, 0.15),
            (sl.x_m + sl.width_m * 0.5, sl.y_m + sl.length_m - 0.08, sl.width_m, 0.15),
            (sl.x_m + 0.08, sl.y_m + sl.length_m * 0.5, 0.15, sl.length_m),
            (sl.x_m + sl.width_m - 0.08, sl.y_m + sl.length_m * 0.5, 0.15, sl.length_m),
        ]
        for pxm, pym, pwx, pwl in par_walls:
            wx, wz = to_world_xz(pxm, pym)
            add_box(
                role="parapet",
                label="Terrace Parapet",
                wx=wx,
                wy=total_top_y + parapet_h * 0.5,
                wz=wz,
                sx=pwx,
                sy=parapet_h,
                sz=pwl,
                floor_level=top_lvl,
            )

        # Place Overhead Tank over South-West roof corner (matching Vastu SW / Services)
        oht_x = sl.x_m + min(2.2, sl.width_m * 0.22)
        oht_y = sl.y_m + min(2.2, sl.length_m * 0.22)
        wx, wz = to_world_xz(oht_x, oht_y)
        add_box(
            role="oht",
            label="Overhead Water Tank (OHT)",
            wx=wx,
            wy=total_top_y + 1.05,
            wz=wz,
            sx=1.80,
            sy=1.50,
            sz=1.40,
            floor_level=top_lvl,
        )

    return {
        "schema": "ai_bim_3d_v1",
        "theme": theme_key,
        "themes_available": {k: v["label"] for k, v in ARCHITECTURAL_COLOR_THEMES.items()},
        "plot_width_m": round(plot_w, 3),
        "plot_length_m": round(plot_l, 3),
        "total_height_m": round(total_top_y + parapet_h + 0.9, 3),
        "floors": [
            {"level_index": f.level_index, "name": f.name, "elevation_m": floor_elev_map[f.level_index]} for f in floors
        ]
        + [{"level_index": top_lvl, "name": "Terrace & OHT", "elevation_m": total_top_y}],
        "elements": elements,
        "disclaimer": DESIGN_DISCLAIMER,
    }


def _box_vertices_normals_indices(
    el: dict[str, Any],
    base_vertex_idx: int,
) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]], list[int]]:
    """Build 24 vertices (flat face normals) + 36 triangle indices for an oriented box."""
    hx, hy, hz = el["sx"] * 0.5, el["sy"] * 0.5, el["sz"] * 0.5
    ang = float(el["angle_y"])
    ca, sa = math.cos(ang), math.sin(ang)
    cx, cy, cz = el["x"], el["y"], el["z"]

    def xform(lx: float, ly: float, lz: float) -> tuple[float, float, float]:
        # Rotate around +Y (standard right-handed yaw: +Z rotates toward +X when ang>0 -> adjust for canvas Z-down)
        rx = lx * ca + lz * sa
        rz = -lx * sa + lz * ca
        return (cx + rx, cy + ly, cz + rz)

    def xform_n(nx: float, ny: float, nz: float) -> tuple[float, float, float]:
        rx = nx * ca + nz * sa
        rz = -nx * sa + nz * ca
        return (rx, ny, rz)

    faces = [
        # (normal, 4 CCW local corners)
        ((0.0, 0.0, 1.0), [(-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]),
        ((0.0, 0.0, -1.0), [(hx, -hy, -hz), (-hx, -hy, -hz), (-hx, hy, -hz), (hx, hy, -hz)]),
        ((1.0, 0.0, 0.0), [(hx, -hy, hz), (hx, -hy, -hz), (hx, hy, -hz), (hx, hy, hz)]),
        ((-1.0, 0.0, 0.0), [(-hx, -hy, -hz), (-hx, -hy, hz), (-hx, hy, hz), (-hx, hy, -hz)]),
        ((0.0, 1.0, 0.0), [(-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz), (-hx, hy, -hz)]),
        ((0.0, -1.0, 0.0), [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz)]),
    ]

    verts: list[tuple[float, float, float]] = []
    norms: list[tuple[float, float, float]] = []
    indices: list[int] = []
    v_cur = base_vertex_idx

    for n_local, quad in faces:
        n_world = xform_n(*n_local)
        for pt in quad:
            verts.append(xform(*pt))
            norms.append(n_world)
        indices.extend([v_cur, v_cur + 1, v_cur + 2, v_cur, v_cur + 2, v_cur + 3])
        v_cur += 4

    return verts, norms, indices


def export_glb_bytes(model: BuildingModel, *, theme: str = "modern_sandstone") -> bytes:
    """Export BuildingModel 3D scene directly into spec-compliant binary glTF 2.0 (.glb) bytes."""
    manifest = build_threejs_scene_manifest(model, theme=theme)
    palette = ARCHITECTURAL_COLOR_THEMES.get(manifest["theme"], ARCHITECTURAL_COLOR_THEMES["modern_sandstone"])

    grouped: dict[str, list[dict[str, Any]]] = {}
    for el in manifest["elements"]:
        grouped.setdefault(el["role"], []).append(el)

    bin_chunks = bytearray()
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    primitives: list[dict[str, Any]] = []

    for mat_idx, (role, items) in enumerate(grouped.items()):
        is_window = role == "window"
        mat_def: dict[str, Any] = {
            "name": role,
            "pbrMetallicRoughness": {
                "baseColorFactor": _hex_to_rgba(palette.get(role, "#cbd5e1"), 0.55 if is_window else 1.0),
                "metallicFactor": 0.1 if is_window else 0.05,
                "roughnessFactor": 0.15 if is_window else 0.82,
            },
            "doubleSided": True,
        }
        if is_window:
            mat_def["alphaMode"] = "BLEND"
        materials.append(mat_def)

        verts_all: list[tuple[float, float, float]] = []
        norms_all: list[tuple[float, float, float]] = []
        idx_all: list[int] = []
        v_cursor = 0
        for el in items:
            v, n, idx = _box_vertices_normals_indices(el, v_cursor)
            verts_all.extend(v)
            norms_all.extend(n)
            idx_all.extend(idx)
            v_cursor += len(v)

        xs = [p[0] for p in verts_all]
        ys = [p[1] for p in verts_all]
        zs = [p[2] for p in verts_all]

        # Pack POSITIONS
        pos_offset = len(bin_chunks)
        for p in verts_all:
            bin_chunks.extend(struct.pack("<3f", *p))
        pos_len = len(bin_chunks) - pos_offset
        while len(bin_chunks) % 4 != 0:
            bin_chunks.append(0)
        pos_bv = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": pos_offset, "byteLength": pos_len, "target": 34962})
        pos_acc = len(accessors)
        accessors.append(
            {
                "bufferView": pos_bv,
                "componentType": 5126,
                "count": len(verts_all),
                "type": "VEC3",
                "min": [min(xs), min(ys), min(zs)],
                "max": [max(xs), max(ys), max(zs)],
            }
        )

        # Pack NORMALS
        nrm_offset = len(bin_chunks)
        for n in norms_all:
            bin_chunks.extend(struct.pack("<3f", *n))
        nrm_len = len(bin_chunks) - nrm_offset
        while len(bin_chunks) % 4 != 0:
            bin_chunks.append(0)
        nrm_bv = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": nrm_offset, "byteLength": nrm_len, "target": 34962})
        nrm_acc = len(accessors)
        accessors.append(
            {
                "bufferView": nrm_bv,
                "componentType": 5126,
                "count": len(norms_all),
                "type": "VEC3",
            }
        )

        # Pack INDICES
        idx_offset = len(bin_chunks)
        for ix in idx_all:
            bin_chunks.extend(struct.pack("<I", ix))
        idx_len = len(bin_chunks) - idx_offset
        while len(bin_chunks) % 4 != 0:
            bin_chunks.append(0)
        idx_bv = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": idx_offset, "byteLength": idx_len, "target": 34963})
        idx_acc = len(accessors)
        accessors.append(
            {
                "bufferView": idx_bv,
                "componentType": 5125,
                "count": len(idx_all),
                "type": "SCALAR",
            }
        )

        primitives.append(
            {
                "attributes": {"POSITION": pos_acc, "NORMAL": nrm_acc},
                "indices": idx_acc,
                "material": mat_idx,
            }
        )

    gltf_doc = {
        "asset": {"version": "2.0", "generator": "BuildCost AI BIM VISION 3D Engine"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": f"AI_BIM_{model.project_type}_{model.building_type}"}],
        "meshes": [{"name": "BuildingGeometry", "primitives": primitives}],
        "materials": materials,
        "buffers": [{"byteLength": len(bin_chunks)}],
        "bufferViews": buffer_views,
        "accessors": accessors,
    }

    json_bytes = json.dumps(gltf_doc, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "
    while len(bin_chunks) % 4 != 0:
        bin_chunks.append(0)

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_chunks)
    out = bytearray()
    out.extend(struct.pack("<4sII", b"glTF", 2, total_len))
    out.extend(struct.pack("<I4s", len(json_bytes), b"JSON"))
    out.extend(json_bytes)
    out.extend(struct.pack("<I4s", len(bin_chunks), b"BIN\x00"))
    out.extend(bin_chunks)
    return bytes(out)
