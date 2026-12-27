"""Phase 5 Active Module: ISO-10303-21 IFC4 BIM Exporter & Model Quantity Extractor.

Generates deterministic IFC4 STEP text files (`IfcProject -> IfcSite -> IfcBuilding ->
IfcBuildingStorey -> IfcSpace / IfcWall / IfcColumn / IfcSlab / IfcDoor / IfcWindow /
IfcStair / IfcFooting`) with element properties and computes BIM-to-BOQ element quantities.
"""

from datetime import datetime, timezone
import hashlib
import math
from typing import Any, Iterable

from . import DesignStudioValidationError, build_module_descriptor
from .building_model import BuildingModel

MODULE_INFO = build_module_descriptor(
    name="bim_engine",
    phase=5,
    milestone="BIM IFC4 STEP exporter & element quantity extractor",
    status="active",
    summary="Exports BuildingModel to ISO-10303-21 IFC4 text and extracts element volumes/areas for BOQ audit.",
)

IFC_ENTITY_MAP = {
    "wall": "IfcWall",
    "column": "IfcColumn",
    "beam": "IfcBeam",
    "slab": "IfcSlab",
    "footing": "IfcFooting",
    "door": "IfcDoor",
    "window": "IfcWindow",
    "stair": "IfcStair",
    "space": "IfcSpace",
}

_IFC_B64 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"


def _ifc_guid(seed: str) -> str:
    """Create a deterministic 22-char IFC base64 GlobalId from an element identifier."""
    digest = hashlib.md5(seed.encode("utf-8"), usedforsecurity=False).digest()
    val = int.from_bytes(digest, "big")
    chars = []
    for _ in range(22):
        chars.append(_IFC_B64[val & 63])
        val >>= 6
    return "".join(reversed(chars))


def _ifc_escape(text: str) -> str:
    return (text or "").replace("'", "''")


def extract_bim_quantities(model: BuildingModel) -> dict[str, Any]:
    """Extract deterministic architectural & structural BIM quantities from BuildingModel."""
    if not model or not model.floors or (not model.rooms and not model.walls and not model.slabs):
        raise DesignStudioValidationError("BuildingModel must contain floors and elements before BIM extraction.")

    ext_wall_area = 0.0
    int_wall_area = 0.0
    ext_wall_vol = 0.0
    int_wall_vol = 0.0
    ext_wall_len = 0.0
    int_wall_len = 0.0

    for w in model.walls:
        seg = math.hypot(w.x2_m - w.x1_m, w.y2_m - w.y1_m)
        area = seg * w.height_m
        vol = area * w.thickness_m
        if w.kind == "exterior":
            ext_wall_len += seg
            ext_wall_area += area
            ext_wall_vol += vol
        else:
            int_wall_len += seg
            int_wall_area += area
            int_wall_vol += vol

    door_area = sum(d.width_m * d.height_m for d in model.doors)
    window_area = sum(w.width_m * w.height_m for w in model.windows)
    net_wall_area = max(0.0, (ext_wall_area + int_wall_area) - door_area - window_area)

    slab_area = sum(s.width_m * s.length_m for s in model.slabs)
    slab_vol = sum(s.width_m * s.length_m * s.thickness_m for s in model.slabs)
    col_vol = sum(c.width_m * c.depth_m * c.height_m for c in model.columns)
    beam_vol = sum(math.hypot(b.x2_m - b.x1_m, b.y2_m - b.y1_m) * b.width_m * b.depth_m for b in model.beams)
    footing_vol = sum(f.length_m * f.width_m * f.depth_m for f in model.footings)
    if footing_vol == 0.0 and model.columns:
        g_lvl = min(f.level_index for f in model.floors)
        g_cols = [c for c in model.columns if c.floor_level == g_lvl]
        footing_vol = len(g_cols) * (1.35 * 1.35 * 0.40)

    floor_space_area = sum(r.width_m * r.length_m for r in model.rooms)
    total_rcc_vol = slab_vol + col_vol + beam_vol + footing_vol

    return {
        "counts": {
            "floors": len(model.floors),
            "rooms": len(model.rooms),
            "walls": len(model.walls),
            "columns": len(model.columns),
            "slabs": len(model.slabs),
            "doors": len(model.doors),
            "windows": len(model.windows),
            "stairs": len(model.stairs),
        },
        "quantities": {
            "exterior_wall_length_m": round(ext_wall_len, 3),
            "interior_wall_length_m": round(int_wall_len, 3),
            "exterior_masonry_vol_m3": round(ext_wall_vol, 3),
            "interior_masonry_vol_m3": round(int_wall_vol, 3),
            "gross_wall_area_m2": round(ext_wall_area + int_wall_area, 3),
            "opening_deduction_area_m2": round(door_area + window_area, 3),
            "net_plaster_masonry_area_m2": round(net_wall_area, 3),
            "slab_area_m2": round(slab_area, 3),
            "slab_concrete_vol_m3": round(slab_vol, 3),
            "column_concrete_vol_m3": round(col_vol, 3),
            "beam_concrete_vol_m3": round(beam_vol, 3),
            "footing_concrete_vol_m3": round(footing_vol, 3),
            "total_rcc_vol_m3": round(total_rcc_vol, 3),
            "doors_area_m2": round(door_area, 3),
            "windows_area_m2": round(window_area, 3),
            "room_space_area_m2": round(floor_space_area, 3),
        },
    }


def compare_bim_with_boq(model: BuildingModel, boq_items: Iterable) -> list[dict[str, Any]]:
    """Compare extracted BIM model quantities against live SQLite BOQ item categories."""
    q = extract_bim_quantities(model)["quantities"]
    boq_by_cat: dict[str, float] = {}
    for item in boq_items or []:
        cat = (getattr(item, "category", "") or "").lower()
        unit = (getattr(item, "unit", "") or "").lower()
        qty = float(getattr(item, "quantity", 0.0) or 0.0)
        key = f"{cat}:{unit}"
        boq_by_cat[key] = boq_by_cat.get(key, 0.0) + qty

    rows = [
        {
            "element": "RCC Slabs + Columns Concrete",
            "unit": "m3",
            "bim_qty": round(q["slab_concrete_vol_m3"] + q["column_concrete_vol_m3"], 3),
            "boq_qty": round(boq_by_cat.get("rcc:m3", 0.0), 3),
        },
        {
            "element": "Brick / Block Masonry (Ext + Int)",
            "unit": "m3",
            "bim_qty": round(q["exterior_masonry_vol_m3"] + q["interior_masonry_vol_m3"], 3),
            "boq_qty": round(boq_by_cat.get("masonry:m3", 0.0), 3),
        },
        {
            "element": "Flooring / Room Space Area",
            "unit": "m2",
            "bim_qty": round(q["room_space_area_m2"], 3),
            "boq_qty": round(boq_by_cat.get("flooring:m2", 0.0), 3),
        },
        {
            "element": "Doors & Windows Openings",
            "unit": "m2",
            "bim_qty": round(q["doors_area_m2"] + q["windows_area_m2"], 3),
            "boq_qty": round(boq_by_cat.get("doors & windows:m2", 0.0), 3),
        },
    ]
    for r in rows:
        r["delta"] = round(r["bim_qty"] - r["boq_qty"], 3)
    return rows


def export_ifc4_text(model: BuildingModel, *, project_name: str = "BuildCost AI BIM Project") -> str:
    """Serialize BuildingModel into a standards-structured ISO-10303-21 IFC4 STEP Physical File."""
    if not model or not model.floors or (not model.rooms and not model.walls and not model.slabs):
        raise DesignStudioValidationError("BuildingModel must contain floors and building elements for IFC4 export.")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    safe_proj = _ifc_escape(project_name)
    lines: list[str] = [
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('ViewDefinition [CoordinationView_V2.0]'),'2;1');",
        f"FILE_NAME('{safe_proj}.ifc','{stamp}',('AI BIM VISION'),('BuildCost Estimation Suite'),'BuildCost IFC4 Engine','BuildCost','');",
        "FILE_SCHEMA(('IFC4'));",
        "ENDSEC;",
        "DATA;",
        "#1=IFCPERSON($,$,'Engineer',$,$,$,$,$);",
        "#2=IFCORGANIZATION($,'BuildCost AI BIM VISION',$,$,$);",
        "#3=IFCPERSONANDORGANIZATION(#1,#2,$);",
        "#4=IFCAPPLICATION(#2,'1.0','BuildCost AI BIM VISION','BuildCost');",
        "#5=IFCOWNERHISTORY(#3,#4,$,.READWRITE.,$,$,$,0);",
        "#6=IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.);",
        "#7=IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.);",
        "#8=IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.);",
        "#9=IFCUNITASSIGNMENT((#6,#7,#8));",
        "#10=IFCCARTESIANPOINT((0.,0.,0.));",
        "#11=IFCDIRECTION((0.,0.,1.));",
        "#12=IFCDIRECTION((1.,0.,0.));",
        "#13=IFCAXIS2PLACEMENT3D(#10,#11,#12);",
        "#14=IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.0E-5,#13,$);",
        f"#15=IFCPROJECT('{_ifc_guid(safe_proj + '_proj')}',#5,'{safe_proj}','Preliminary AI BIM VISION Model',$,$,$,(#14),#9);",
        "#16=IFCLOCALPLACEMENT($,#13);",
        f"#20=IFCSITE('{_ifc_guid(safe_proj + '_site')}',#5,'Construction Plot',$,$,#16,$,$,.ELEMENT.,$,$,$,$,$);",
        "#21=IFCLOCALPLACEMENT(#16,#13);",
        f"#30=IFCBUILDING('{_ifc_guid(safe_proj + '_bldg')}',#5,'{_ifc_escape(model.project_type)} {_ifc_escape(model.building_type)}',$,$,#21,$,$,.ELEMENT.,$,$,$);",
        f"#31=IFCRELAGGREGATES('{_ifc_guid('agg_proj_site')}',#5,$,$,#15,(#20));",
        f"#32=IFCRELAGGREGATES('{_ifc_guid('agg_site_bldg')}',#5,$,$,#20,(#30));",
    ]

    eid = 100
    storey_ids: list[int] = []
    storey_map: dict[int, int] = {}

    for fl in sorted(model.floors, key=lambda x: x.level_index):
        st_place = eid
        eid += 1
        st_id = eid
        eid += 1
        lines.append(f"#{st_place}=IFCLOCALPLACEMENT(#21,#13);")
        lines.append(
            f"#{st_id}=IFCBUILDINGSTOREY('{_ifc_guid(f'storey_{fl.level_index}')}',#5,'{_ifc_escape(fl.name)}',$,$,#{st_place},$,$,.ELEMENT.,{fl.elevation_m:.3f});"
        )
        storey_ids.append(st_id)
        storey_map[fl.level_index] = st_id

    lines.append(
        f"#33=IFCRELAGGREGATES('{_ifc_guid('agg_bldg_storeys')}',#5,$,$,#30,({','.join(f'#{sid}' for sid in storey_ids)}));"
    )

    # Spatial containment buckets per storey
    storey_children: dict[int, list[int]] = {lvl: [] for lvl in storey_map}

    for r in model.rooms:
        sid = eid
        eid += 1
        lines.append(
            f"#{sid}=IFCSPACE('{_ifc_guid(r.room_id)}',#5,'{_ifc_escape(r.name)}','{_ifc_escape(r.usage)}',$,$,$,$,.ELEMENT.,.INTERNAL.,$);"
        )
        if r.floor_level in storey_children:
            storey_children[r.floor_level].append(sid)

    for w in model.walls:
        wid = eid
        eid += 1
        seg = math.hypot(w.x2_m - w.x1_m, w.y2_m - w.y1_m)
        lines.append(
            f"#{wid}=IFCWALL('{_ifc_guid(w.wall_id)}',#5,'{w.wall_id}','{w.kind} wall L={seg:.2f}m t={w.thickness_m:.3f}m h={w.height_m:.2f}m',$,$,$,$,$,.STANDARD.);"
        )
        if w.floor_level in storey_children:
            storey_children[w.floor_level].append(wid)

    for c in model.columns:
        cid = eid
        eid += 1
        lines.append(
            f"#{cid}=IFCCOLUMN('{_ifc_guid(c.column_id)}',#5,'{c.column_id}','{c.width_m:.2f}x{c.depth_m:.2f}x{c.height_m:.2f}m',$,$,$,$,$,.COLUMN.);"
        )
        if c.floor_level in storey_children:
            storey_children[c.floor_level].append(cid)

    for s in model.slabs:
        slid = eid
        eid += 1
        lines.append(
            f"#{slid}=IFCSLAB('{_ifc_guid(s.slab_id)}',#5,'{s.slab_id}','{s.width_m:.2f}x{s.length_m:.2f}m t={s.thickness_m:.3f}m',$,$,$,$,$,.FLOOR.);"
        )
        if s.floor_level in storey_children:
            storey_children[s.floor_level].append(slid)

    for d in model.doors:
        did = eid
        eid += 1
        lines.append(
            f"#{did}=IFCDOOR('{_ifc_guid(d.opening_id)}',#5,'{d.opening_id}','Host {d.wall_id}',$,$,$,$,{d.height_m:.3f},{d.width_m:.3f},.DOOR.,.SINGLE_SWING_LEFT.,$);"
        )
        if d.floor_level in storey_children:
            storey_children[d.floor_level].append(did)

    for wn in model.windows:
        wnid = eid
        eid += 1
        lines.append(
            f"#{wnid}=IFCWINDOW('{_ifc_guid(wn.opening_id)}',#5,'{wn.opening_id}','Host {wn.wall_id}',$,$,$,$,{wn.height_m:.3f},{wn.width_m:.3f},.WINDOW.,.SINGLE_PANEL.,$);"
        )
        if wn.floor_level in storey_children:
            storey_children[wn.floor_level].append(wnid)

    for st in model.stairs:
        stid = eid
        eid += 1
        lines.append(
            f"#{stid}=IFCSTAIR('{_ifc_guid(st.stair_id)}',#5,'{st.stair_id}','{st.risers} risers',$,$,$,$,$,.STRAIGHT_RUN_STAIR.);"
        )
        if st.floor_level in storey_children:
            storey_children[st.floor_level].append(stid)

    for lvl, child_ids in storey_children.items():
        if child_ids:
            rel_id = eid
            eid += 1
            lines.append(
                f"#{rel_id}=IFCRELCONTAINEDINSPATIALSTRUCTURE('{_ifc_guid(f'rel_cont_{lvl}')}',#5,$,$,({','.join(f'#{cid}' for cid in child_ids)}),#{storey_map[lvl]});"
            )

    lines.extend(["ENDSEC;", "END-ISO-10303-21;"])
    return "\n".join(lines)
