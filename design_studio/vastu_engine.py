"""Phase 2 Active Module: Indian Vastu Shastram & Traditional Telugu Vastu Engine.

Implements deterministic directional analysis across 8, 16, and 32 directional zones,
Vastu Purusha Mandala (9-zone grid), all 4 principal roads and all 4 corner plots,
switchable rule sets (Classical Indian Vastu vs. Traditional Telugu Vastu), and explicit
conflict separation from mandatory engineering & local municipal setback regulations.

Never labels South- or West-facing plots universally unsuitable.
"""

from typing import Any, Optional

from . import DesignStudioValidationError, build_module_descriptor
from .site_analysis import ROAD_CONFIGURATIONS, normalize_road_direction

MODULE_INFO = build_module_descriptor(
    name="vastu_engine",
    phase=2,
    milestone="Classical & Telugu Vastu Shastram (8/16/32 zones & Mandala)",
    status="active",
    summary="Rule-attributed Indian & Telugu Vastu evaluation separating traditional preferences from bylaws.",
)

VASTU_TRADITIONS: dict[str, dict[str, str]] = {
    "classical_indian": {
        "label": "Classical Indian Vastu Shastram",
        "source": "Classical Vastu Purusha Mandala / Vishwakarma Prakash & Samarangana Sutradhara Tradition",
        "summary": "Balances Panchamahabhuta and Devata Pada zones across all 4 cardinal directions & 4 corners.",
    },
    "telugu_vastu": {
        "label": "Traditional Telugu Vastu Shastram",
        "source": "Traditional Telugu Griha Vasthu / Manushyalaya Chandrika Regional Practice",
        "summary": "Applies Uchcha/Neecha Pada entrance zones, Veethi Shoola awareness & Telugu domestic placement conventions.",
    },
}

DIRECTIONS_8: dict[str, dict[str, Any]] = {
    "north": {"angle": 0.0, "code": "N", "sanskrit": "Uttara (Kubera)", "element": "Water / Finance"},
    "northeast": {"angle": 45.0, "code": "NE", "sanskrit": "Ishanya (Eshan)", "element": "Water & Light"},
    "east": {"angle": 90.0, "code": "E", "sanskrit": "Purva (Indra)", "element": "Air & Sunrise"},
    "southeast": {"angle": 135.0, "code": "SE", "sanskrit": "Agneya (Agni)", "element": "Fire & Thermal"},
    "south": {"angle": 180.0, "code": "S", "sanskrit": "Dakshina (Yama)", "element": "Earth / Stability"},
    "southwest": {"angle": 225.0, "code": "SW", "sanskrit": "Nairutya (Nirriti)", "element": "Earth / Mass"},
    "west": {"angle": 270.0, "code": "W", "sanskrit": "Paschima (Varuna)", "element": "Water / Wind"},
    "northwest": {"angle": 315.0, "code": "NW", "sanskrit": "Vayavya (Vayu)", "element": "Air / Movement"},
}

ZONES_16: tuple[dict[str, Any], ...] = (
    {"code": "N", "name": "North", "angle": 0.0, "parent8": "north"},
    {"code": "NNE", "name": "North-North-East", "angle": 22.5, "parent8": "north"},
    {"code": "NE", "name": "North-East (Ishanya)", "angle": 45.0, "parent8": "northeast"},
    {"code": "ENE", "name": "East-North-East", "angle": 67.5, "parent8": "east"},
    {"code": "E", "name": "East", "angle": 90.0, "parent8": "east"},
    {"code": "ESE", "name": "East-South-East", "angle": 112.5, "parent8": "east"},
    {"code": "SE", "name": "South-East (Agneya)", "angle": 135.0, "parent8": "southeast"},
    {"code": "SSE", "name": "South-South-East", "angle": 157.5, "parent8": "south"},
    {"code": "S", "name": "South", "angle": 180.0, "parent8": "south"},
    {"code": "SSW", "name": "South-South-West", "angle": 202.5, "parent8": "south"},
    {"code": "SW", "name": "South-West (Nairutya)", "angle": 225.0, "parent8": "southwest"},
    {"code": "WSW", "name": "West-South-West", "angle": 247.5, "parent8": "west"},
    {"code": "W", "name": "West", "angle": 270.0, "parent8": "west"},
    {"code": "WNW", "name": "West-North-West", "angle": 292.5, "parent8": "west"},
    {"code": "NW", "name": "North-West (Vayavya)", "angle": 315.0, "parent8": "northwest"},
    {"code": "NNW", "name": "North-North-West", "angle": 337.5, "parent8": "north"},
)

# 32 outer Ekashiti-Pada perimeter zones clockwise starting from North-East corner edge
PADAS_32: tuple[dict[str, Any], ...] = (
    {"pada_no": 1, "code": "E1", "devata": "Shikhi (Eshan)", "side": "East", "parent8": "northeast"},
    {"pada_no": 2, "code": "E2", "devata": "Parjanya", "side": "East", "parent8": "northeast"},
    {"pada_no": 3, "code": "E3", "devata": "Jayanta", "side": "East", "parent8": "east"},
    {"pada_no": 4, "code": "E4", "devata": "Mahendra (Indra)", "side": "East", "parent8": "east"},
    {"pada_no": 5, "code": "E5", "devata": "Surya", "side": "East", "parent8": "east"},
    {"pada_no": 6, "code": "E6", "devata": "Satya", "side": "East", "parent8": "east"},
    {"pada_no": 7, "code": "E7", "devata": "Bhrisha", "side": "East", "parent8": "southeast"},
    {"pada_no": 8, "code": "E8", "devata": "Antariksha", "side": "East", "parent8": "southeast"},
    {"pada_no": 9, "code": "S1", "devata": "Agni (Anala)", "side": "South", "parent8": "southeast"},
    {"pada_no": 10, "code": "S2", "devata": "Pusha", "side": "South", "parent8": "southeast"},
    {"pada_no": 11, "code": "S3", "devata": "Vitatha", "side": "South", "parent8": "south"},
    {"pada_no": 12, "code": "S4", "devata": "Grihakshata", "side": "South", "parent8": "south"},
    {"pada_no": 13, "code": "S5", "devata": "Yama", "side": "South", "parent8": "south"},
    {"pada_no": 14, "code": "S6", "devata": "Gandharva", "side": "South", "parent8": "south"},
    {"pada_no": 15, "code": "S7", "devata": "Bhringraj", "side": "South", "parent8": "southwest"},
    {"pada_no": 16, "code": "S8", "devata": "Mriga", "side": "South", "parent8": "southwest"},
    {"pada_no": 17, "code": "W1", "devata": "Pitra (Nirriti)", "side": "West", "parent8": "southwest"},
    {"pada_no": 18, "code": "W2", "devata": "Dauvarika", "side": "West", "parent8": "southwest"},
    {"pada_no": 19, "code": "W3", "devata": "Sugriva", "side": "West", "parent8": "west"},
    {"pada_no": 20, "code": "W4", "devata": "Pushpadanta", "side": "West", "parent8": "west"},
    {"pada_no": 21, "code": "W5", "devata": "Varuna", "side": "West", "parent8": "west"},
    {"pada_no": 22, "code": "W6", "devata": "Asura", "side": "West", "parent8": "west"},
    {"pada_no": 23, "code": "W7", "devata": "Shosha", "side": "West", "parent8": "northwest"},
    {"pada_no": 24, "code": "W8", "devata": "Papayakshma (Roga)", "side": "West", "parent8": "northwest"},
    {"pada_no": 25, "code": "N1", "devata": "Roga (Naga)", "side": "North", "parent8": "northwest"},
    {"pada_no": 26, "code": "N2", "devata": "Ahi / Nag", "side": "North", "parent8": "northwest"},
    {"pada_no": 27, "code": "N3", "devata": "Mukhya", "side": "North", "parent8": "north"},
    {"pada_no": 28, "code": "N4", "devata": "Bhallata", "side": "North", "parent8": "north"},
    {"pada_no": 29, "code": "N5", "devata": "Soma (Kubera)", "side": "North", "parent8": "north"},
    {"pada_no": 30, "code": "N6", "devata": "Bhujaga", "side": "North", "parent8": "north"},
    {"pada_no": 31, "code": "N7", "devata": "Aditi", "side": "North", "parent8": "northeast"},
    {"pada_no": 32, "code": "N8", "devata": "Diti", "side": "North", "parent8": "northeast"},
)

ROAD_FACING_GUIDANCE: dict[str, dict[str, Any]] = {
    "north": {
        "preferred_padas": ("N3 Mukhya", "N4 Bhallata", "N5 Soma"),
        "recommended_entrance_zones": ("north", "northeast"),
        "classification": "North-Facing Road",
        "classical_note": "Classical Vastu favours North-side entry within Mukhya (N3), Bhallata (N4), or Soma (N5) Padas while preserving open Northeast (Ishanya) light.",
        "telugu_note": "Telugu Vastu classifies Ishanya-adjacent North entries (Uchcha segment toward NE) as traditional preferred door bands.",
    },
    "east": {
        "preferred_padas": ("E3 Jayanta", "E4 Mahendra", "E5 Surya"),
        "recommended_entrance_zones": ("east", "northeast"),
        "classification": "East-Facing Road",
        "classical_note": "East-side entries aligned to Jayanta (E3) and Mahendra (E4) welcome morning solar ingress while avoiding SE corner fire conflict.",
        "telugu_note": "Telugu Vastu prioritizes East-Northeast (Purva-Ishanya Uchcha band) over East-Southeast corners.",
    },
    "south": {
        "preferred_padas": ("S3 Vitatha", "S4 Grihakshata"),
        "recommended_entrance_zones": ("south", "southeast"),
        "classification": "South-Facing Road (Suitable via Pada Placement)",
        "classical_note": "South-facing plots are fully usable when main entry is positioned within Vitatha (S3) or Grihakshata (S4) Padas rather than SW Nairutya.",
        "telugu_note": "Telugu Vastu treats South plots favourably when the main door stays in the eastern half (Dakshina-Agneya / Grihakshata band) with wider North/East setbacks.",
    },
    "west": {
        "preferred_padas": ("W4 Pushpadanta", "W5 Varuna"),
        "recommended_entrance_zones": ("west", "northwest"),
        "classification": "West-Facing Road (Suitable via Pada Placement)",
        "classical_note": "West-facing plots are fully usable when main entry is aligned with Pushpadanta (W4) or Varuna (W5) rather than extreme SW.",
        "telugu_note": "Telugu Vastu recommends locating a West main door in the northern half (Paschima-Vayavya Uchcha zone) paired with proper shading for afternoon heat.",
    },
    "northeast": {
        "preferred_padas": ("N4 Bhallata", "N5 Soma", "E3 Jayanta", "E4 Mahendra"),
        "recommended_entrance_zones": ("northeast", "north", "east"),
        "classification": "North-East Corner Plot (Two Road Boundaries: North & East)",
        "classical_note": "Dual road access on North & East creates abundant daylight; place primary entry at N4/N5 or E3/E4 slightly away from the exact corner junction.",
        "telugu_note": "Considered highly adaptable in Telugu Vastu; respect Veethi Shoola / junction sightlines and municipal corner chamfer setbacks.",
    },
    "southeast": {
        "preferred_padas": ("E3 Jayanta", "E4 Mahendra", "S3 Vitatha", "S4 Grihakshata"),
        "recommended_entrance_zones": ("east", "south", "southeast"),
        "classification": "South-East Corner Plot (Two Road Boundaries: South & East)",
        "classical_note": "Dual road access lets the entrance take East (E3/E4) or South-center (S3/S4) while keeping Agneya corner for kitchen.",
        "telugu_note": "Telugu Vastu favours orienting primary pedestrian access to East (E3/E4) or center-South while keeping corner visibility setback clear.",
    },
    "northwest": {
        "preferred_padas": ("N3 Mukhya", "N4 Bhallata", "N5 Soma", "W4 Pushpadanta", "W5 Varuna"),
        "recommended_entrance_zones": ("north", "west", "northwest"),
        "classification": "North-West Corner Plot (Two Road Boundaries: North & West)",
        "classical_note": "Dual road access on North & West allows placing primary entry on North (N3–N5) or West Varuna (W4–W5).",
        "telugu_note": "Prefer North Uchcha segment for primary residence entry and West side for parking/secondary service access.",
    },
    "southwest": {
        "preferred_padas": ("S3 Vitatha", "S4 Grihakshata", "W4 Pushpadanta", "W5 Varuna"),
        "recommended_entrance_zones": ("south", "west"),
        "classification": "South-West Corner Plot (Two Road Boundaries: South & West)",
        "classical_note": "Usable corner configuration: place door in central-South (S3/S4) or mid-West (W4/W5), keeping the exact SW junction enclosed and massed appropriately.",
        "telugu_note": "Telugu Vastu specifically recommends placing the main entrance away from the SW vertex towards W4/W5 or S3/S4, while maintaining local corner setback rules.",
    },
}

ELEMENT_RULE_SPECS: dict[str, dict[str, Any]] = {
    "kitchen": {
        "label": "Kitchen",
        "classical_indian": {
            "rule_id": "IND-KIT-01",
            "preferred": ("southeast", "northwest"),
            "avoid": ("northeast", "southwest", "center"),
            "explanation": "Agneya (SE) aligns thermal cooking activity with morning eastern sun; Vayavya (NW) is a classical secondary alternative.",
            "alternative": "Shift cooking hob facing East in SE zone or use NW with proper exhaust ventilation.",
        },
        "telugu_vastu": {
            "rule_id": "TEL-KIT-01",
            "preferred": ("southeast", "northwest"),
            "avoid": ("northeast", "southwest", "north", "center"),
            "explanation": "Telugu Vastu strongly designates Agneya (SE) as primary cooking corner with East-facing stove; NW is secondary.",
            "alternative": "Keep SE kitchen clear of overhead water storage and check chimney/gas-line safety clearances.",
        },
        "engineering_note": "Verify gas-line safety, fire separation, exhaust ducting, and sink greywater trap gradient.",
    },
    "master_bedroom": {
        "label": "Master Bedroom",
        "classical_indian": {
            "rule_id": "IND-MBR-01",
            "preferred": ("southwest", "south", "west"),
            "avoid": ("northeast", "southeast", "center"),
            "explanation": "Nairutya (SW) supports grounded structural mass and shaded sleeping comfort away from high-activity Ishanya.",
            "alternative": "Use South or West zone with cross-ventilation and sun-shading on west glazing.",
        },
        "telugu_vastu": {
            "rule_id": "TEL-MBR-01",
            "preferred": ("southwest", "west"),
            "avoid": ("northeast", "southeast", "center"),
            "explanation": "Telugu Vastu prefers Nairutya (SW) for primary bedroom with slightly higher plinth/wall solidity.",
            "alternative": "Ensure western facade glazing uses overhangs/louvers for afternoon solar heat control.",
        },
        "engineering_note": "Ensure bedroom minimum area/width & natural window ventilation area (>= 10% floor area) per NBC.",
    },
    "bedrooms": {
        "label": "Secondary / Children / Guest Bedrooms",
        "classical_indian": {
            "rule_id": "IND-BED-02",
            "preferred": ("west", "northwest", "south", "north"),
            "avoid": ("center", "southeast"),
            "explanation": "NW/W suit guest or children's rooms, leveraging evening breezes and separating private quarters from entry.",
            "alternative": "Place study desk facing North or East for daylight glare-free orientation.",
        },
        "telugu_vastu": {
            "rule_id": "TEL-BED-02",
            "preferred": ("northwest", "west", "south"),
            "avoid": ("center", "southeast"),
            "explanation": "Telugu Vastu favours Vayavya (NW) or West bedrooms for secondary occupants and visiting guests.",
            "alternative": "Check acoustic separation from street noise and staircase lobby.",
        },
        "engineering_note": "Maintain natural daylighting and corridor circulation clearance (minimum 1.0–1.2 m).",
    },
    "pooja": {
        "label": "Pooja / Prayer Room",
        "classical_indian": {
            "rule_id": "IND-POO-01",
            "preferred": ("northeast", "east", "north"),
            "avoid": ("south", "southwest", "southeast"),
            "explanation": "Ishanya (NE) brings soft morning light and quiet separation away from toilets or stair undercroft.",
            "alternative": "Compact meditation alcove on North or East living-room wall if dedicated room is omitted.",
        },
        "telugu_vastu": {
            "rule_id": "TEL-POO-01",
            "preferred": ("northeast", "east"),
            "avoid": ("south", "southwest", "center"),
            "explanation": "Telugu Vastu treats Ishanya (NE) as primary prayer zone; avoid sharing common partition wall with WC closets.",
            "alternative": "Keep oil-lamp ventilation clear of low timber shelves and electrical switchboards.",
        },
        "engineering_note": "Ensure openable ventilation / smoke-safe finish if oil lamps/incense are used indoors.",
    },
    "toilets": {
        "label": "Toilets & Bathrooms",
        "classical_indian": {
            "rule_id": "IND-WCS-01",
            "preferred": ("northwest", "west", "south"),
            "avoid": ("northeast", "center", "southwest", "southeast"),
            "explanation": "NW or West edges align wet drainage shafts away from sacred NE and central Brahmasthana.",
            "alternative": "Cluster attached bathrooms along common vertical plumbing shafts in W/NW.",
        },
        "telugu_vastu": {
            "rule_id": "TEL-WCS-01",
            "preferred": ("northwest", "west"),
            "avoid": ("northeast", "center", "southeast", "southwest"),
            "explanation": "Telugu Vastu prefers NW/West sanitary zones and keeps NE corner dry and slope-drained.",
            "alternative": "Prioritize shortest gravity slope to inspection chambers over literal corner offset.",
        },
        "engineering_note": "Plumbing slope (min 1:40–1:60), waterproof sunken slab, and ventilation shaft opening are mandatory.",
    },
    "staircase": {
        "label": "Staircase",
        "classical_indian": {
            "rule_id": "IND-STR-01",
            "preferred": ("south", "west", "southwest", "northwest"),
            "avoid": ("northeast", "center"),
            "explanation": "Heavy vertical stair cores sit naturally along S, W, or NW zones without blocking NE daylight.",
            "alternative": "Keep stair shaft well-ventilated with external louver window and clockwise ascending flight.",
        },
        "telugu_vastu": {
            "rule_id": "TEL-STR-01",
            "preferred": ("south", "west", "northwest", "southeast"),
            "avoid": ("northeast", "center"),
            "explanation": "Telugu Vastu prefers placing staircases along South/West external bays clockwise ascending, avoiding NE headroom.",
            "alternative": "Match riser/tread geometry cleanly across floor heights before structural core sizing.",
        },
        "engineering_note": "NBC/Fire safety governs width, riser (<= 175–190 mm), tread (>= 250 mm), handrail & safe egress travel distance.",
    },
    "ugt": {
        "label": "Underground Water Sump (UGT)",
        "classical_indian": {
            "rule_id": "IND-UGT-01",
            "preferred": ("northeast", "north", "east"),
            "avoid": ("southwest", "southeast", "south", "center"),
            "explanation": "Sub-surface water storage aligns with NE/N/E water zones away from SW earth zone.",
            "alternative": "Keep sump inside open setback only with structural clearance from footing influence line.",
        },
        "telugu_vastu": {
            "rule_id": "TEL-UGT-01",
            "preferred": ("northeast", "north", "east"),
            "avoid": ("southwest", "southeast", "west", "center"),
            "explanation": "Telugu Vastu places UGT sump & borewell strictly in NE/N/E open setback, avoiding NW/SW corners.",
            "alternative": "Maintain horizontal structural clearance from column footings and >= 15 m separation from septic tank.",
        },
        "engineering_note": "Conflict check: Sump excavation must stay outside footing pressure bulb (45 deg line) and clear municipal utilities.",
    },
    "oht": {
        "label": "Overhead Water Tank (OHT)",
        "classical_indian": {
            "rule_id": "IND-OHT-01",
            "preferred": ("southwest", "west", "south"),
            "avoid": ("northeast", "center"),
            "explanation": "Elevated dead load mass of roof tank is traditionally sited on SW/W/S terrace bays rather than NE.",
            "alternative": "Center tank directly over RCC stair/column core if SW cantilever increases seismic eccentricity.",
        },
        "telugu_vastu": {
            "rule_id": "TEL-OHT-01",
            "preferred": ("southwest", "west"),
            "avoid": ("northeast", "southeast", "center"),
            "explanation": "Telugu Vastu places OHT on SW/West roof slab; structural engineer must place beams under tank walls.",
            "alternative": "Support tank directly over four structural columns rather than floating unbraced brick walls.",
        },
        "engineering_note": "Conflict check: Concentrating water mass at SW corner can introduce torsional eccentricity under IS 1893 seismic loads.",
    },
    "septic_tank": {
        "label": "Septic Tank & Drainage Discharge",
        "classical_indian": {
            "rule_id": "IND-SEP-01",
            "preferred": ("northwest", "north", "west"),
            "avoid": ("northeast", "southwest", "southeast", "center"),
            "explanation": "NW/NNW allows sanitary containment without disturbing NE UGT/borewell or central house air.",
            "alternative": "Prefer direct municipal sewer connection at lowest street invert where available.",
        },
        "telugu_vastu": {
            "rule_id": "TEL-SEP-01",
            "preferred": ("northwest", "north"),
            "avoid": ("northeast", "southwest", "southeast", "center"),
            "explanation": "Telugu Vastu sites septic/soak pit in NW (avoiding exact corner vertex) separated from NE sump.",
            "alternative": "Keep municipal sewer or NW septic offset strictly downstream of UGT potable water piping.",
        },
        "engineering_note": "Conflict check: Check groundwater depth, soil percolation, seepage, and minimum separation from potable water/setbacks.",
    },
}


def normalize_vastu_zone(raw_zone: Optional[str]) -> str:
    """Normalize any 8, 16, or 32 Pada notation back to canonical 8-direction or center token."""
    cleaned = (raw_zone or "").strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    if not cleaned or cleaned in ("none", "notspecified", "unspecified", "na"):
        return "not_specified"
    if cleaned in ("center", "centre", "brahmasthana", "middle"):
        return "center"
    if cleaned in DIRECTIONS_8:
        return cleaned

    for z in ZONES_16:
        if cleaned == z["code"].lower():
            return z["parent8"]
    for p in PADAS_32:
        if cleaned == p["code"].lower() or cleaned == p["devata"].lower().replace(" ", "").split("(")[0]:
            return p["parent8"]

    aliases = {
        "n": "north",
        "ne": "northeast",
        "e": "east",
        "se": "southeast",
        "s": "south",
        "sw": "southwest",
        "w": "west",
        "nw": "northwest",
        "ishanya": "northeast",
        "agneya": "southeast",
        "nairutya": "southwest",
        "vayavya": "northwest",
    }
    if cleaned in aliases:
        return aliases[cleaned]
    raise DesignStudioValidationError(f"Unrecognized Vastu directional zone '{raw_zone}'.")


def default_vastu_placements(road_direction: str) -> dict[str, str]:
    """Return sensible Vastu-informed default room/utility placements for a plot road direction."""
    road_key = normalize_road_direction(road_direction)
    default_entrance = ROAD_FACING_GUIDANCE[road_key]["recommended_entrance_zones"][0]
    return {
        "entrance": default_entrance,
        "kitchen": "southeast",
        "master_bedroom": "southwest",
        "bedrooms": "northwest",
        "pooja": "northeast",
        "toilets": "northwest",
        "staircase": "south",
        "ugt": "northeast",
        "oht": "southwest",
        "septic_tank": "northwest",
    }


def analyse_plot(road_direction: str, entrance_direction: Optional[str] = None) -> dict:
    """Directional classification entrypoint supporting all 4 principal + 4 corner roads."""
    road_key = normalize_road_direction(road_direction)
    guidance = ROAD_FACING_GUIDANCE[road_key]
    road_meta = ROAD_CONFIGURATIONS[road_key]
    res: dict[str, Any] = {
        "road_direction": road_key,
        "road_analysis": {
            "road_boundaries": list(road_meta["road_boundaries"]),
            "classification": guidance["classification"],
            "preferred_padas": list(guidance["preferred_padas"]),
            "recommended_entrance_zones": list(guidance["recommended_entrance_zones"]),
            "note": guidance["classical_note"],
        },
        "traditional_review_required": True,
        "all_road_directions_supported": True,
    }
    if entrance_direction:
        ent_zone = normalize_vastu_zone(entrance_direction)
        if ent_zone in DIRECTIONS_8:
            res["entrance_direction"] = ent_zone
            res["entrance_angle"] = DIRECTIONS_8[ent_zone]["angle"]
    res["notice"] = (
        "Directional classification only — no road-facing direction is declared unsuitable. "
        "Apply chosen Vastu rule set alongside mandatory setback, sightline, and building code requirements."
    )
    return res


def evaluate_vastu(
    *,
    road_direction: str = "north",
    tradition: str = "classical_indian",
    zone_resolution: int = 16,
    placements: Optional[dict[str, str]] = None,
    corner_plot: Optional[bool] = None,
    setbacks_m: Optional[dict[str, float]] = None,
    groundwater_depth_m: Optional[float] = None,
    seepage_observed: bool = False,
) -> dict:
    """Evaluate complete site & building layout under selected Vastu tradition and grid resolution."""
    trad_key = (tradition or "classical_indian").strip().lower()
    if trad_key not in VASTU_TRADITIONS:
        allowed = ", ".join(VASTU_TRADITIONS.keys())
        raise DesignStudioValidationError(f"Unsupported Vastu tradition '{tradition}'. Allowed: {allowed}.")
    if zone_resolution not in (8, 16, 32):
        raise DesignStudioValidationError("Zone resolution must be 8, 16, or 32 directional zones.")

    road_key = normalize_road_direction(road_direction)
    road_meta = ROAD_CONFIGURATIONS[road_key]
    road_guide = ROAD_FACING_GUIDANCE[road_key]
    is_corner = road_meta["is_corner"] if corner_plot is None else bool(corner_plot)

    user_map = dict(default_vastu_placements(road_key))
    if placements:
        for k, v in placements.items():
            if k in ELEMENT_RULE_SPECS or k == "entrance":
                user_map[k] = str(v)

    trad_meta = VASTU_TRADITIONS[trad_key]
    findings: list[dict[str, Any]] = []
    conflicts: list[str] = []

    # 1. Entrance Assessment against road boundary & Pada recommendations
    ent_raw = user_map.get("entrance", road_guide["recommended_entrance_zones"][0])
    ent_zone = normalize_vastu_zone(ent_raw)
    pref_entrances = road_guide["recommended_entrance_zones"]
    if ent_zone == "not_specified":
        ent_status = "not_specified"
    elif ent_zone in pref_entrances:
        ent_status = "aligned"
    elif ent_zone in road_guide["recommended_entrance_zones"] or any(
        b.lower() == ent_zone for b in road_meta["road_boundaries"]
    ):
        ent_status = "acceptable_with_adaptation"
    else:
        ent_status = "advisory_conflict"

    ent_exceptions: list[str] = []
    if is_corner:
        ent_exceptions.append(
            "Corner plot: confirm main pedestrian/vehicle entrance respects local municipal junction visibility splay & curb cuts."
        )
    if setbacks_m and min(setbacks_m.values()) < 1.0:
        ent_exceptions.append("Narrow boundary setback (< 1.0 m) restricts covered porch/veranda projection.")
    if ent_zone != "not_specified" and not any(
        b.lower() in ent_zone or ent_zone in road_guide["recommended_entrance_zones"]
        for b in road_meta["road_boundaries"]
    ):
        msg = f"Entrance zone '{ent_zone}' does not front the abutting road boundary ({'/'.join(road_meta['road_boundaries'])})."
        ent_exceptions.append(msg)
        conflicts.append(msg)

    findings.append(
        {
            "rule_id": f"{'TEL' if trad_key == 'telugu_vastu' else 'IND'}-ENT-{road_key[:2].upper()}",
            "tradition": trad_meta["label"],
            "traditional_source": trad_meta["source"],
            "element_key": "entrance",
            "element_label": "Main Entrance & Road Approach",
            "zone": ent_zone,
            "raw_zone_input": ent_raw,
            "recommended_zones": list(pref_entrances),
            "preferred_padas": list(road_guide["preferred_padas"]),
            "status": ent_status,
            "explanation": road_guide["telugu_note"] if trad_key == "telugu_vastu" else road_guide["classical_note"],
            "applicability": f"{road_guide['classification']} ({zone_resolution}-zone analysis)",
            "exceptions_and_conflicts": " | ".join(ent_exceptions)
            if ent_exceptions
            else "Subject to front setback & gate swing clearance within plot line.",
            "suggested_alternative": f"Align threshold within {', '.join(road_guide['preferred_padas'])} on abutting road edge.",
        }
    )

    # 2. Functional Room & Infrastructure Service Rules
    ugt_zone = normalize_vastu_zone(user_map.get("ugt"))
    septic_zone = normalize_vastu_zone(user_map.get("septic_tank"))

    for key, spec in ELEMENT_RULE_SPECS.items():
        raw_val = user_map.get(key, "not_specified")
        assigned = normalize_vastu_zone(raw_val)
        rule_cfg = spec[trad_key]
        pref = rule_cfg["preferred"]
        avoid = rule_cfg["avoid"]

        if assigned == "not_specified":
            status = "not_specified"
        elif assigned in pref:
            status = "aligned"
        elif assigned not in avoid:
            status = "acceptable_with_adaptation"
        else:
            status = "advisory_conflict"

        exc_notes = [spec["engineering_note"]]
        if key == "oht" and assigned == "southwest":
            exc_notes.append("Structural advisory: balance OHT roof framing over supporting columns to avoid torsional mass concentration.")
        if key in ("ugt", "septic_tank") and ugt_zone != "not_specified" and ugt_zone == septic_zone:
            conflict_txt = f"Engineering sanitation conflict: Potable UGT Sump and Septic Tank cannot share the same '{ugt_zone}' zone."
            exc_notes.append(conflict_txt)
            if conflict_txt not in conflicts:
                conflicts.append(conflict_txt)
            status = "advisory_conflict"
        if key == "septic_tank" and (seepage_observed or (groundwater_depth_m is not None and groundwater_depth_m <= 2.5)):
            gw_txt = "High water table / seepage warning: use sealed watertight anaerobic unit or municipal sewer instead of soak pit."
            exc_notes.append(gw_txt)
            if gw_txt not in conflicts:
                conflicts.append(gw_txt)
        if status == "advisory_conflict":
            cmsg = f"{spec['label']} placed in {assigned.upper()} conflicts with {trad_meta['label']} preference ({'/'.join(z.upper() for z in pref)})."
            if cmsg not in conflicts:
                conflicts.append(cmsg)

        findings.append(
            {
                "rule_id": rule_cfg["rule_id"],
                "tradition": trad_meta["label"],
                "traditional_source": trad_meta["source"],
                "element_key": key,
                "element_label": spec["label"],
                "zone": assigned,
                "raw_zone_input": raw_val,
                "recommended_zones": list(pref),
                "avoid_zones": list(avoid),
                "status": status,
                "explanation": rule_cfg["explanation"],
                "applicability": f"Applies to {zone_resolution}-zone Vastu Purusha Mandala zoning for residential/mixed layouts.",
                "exceptions_and_conflicts": " | ".join(exc_notes),
                "suggested_alternative": rule_cfg["alternative"],
            }
        )

    # 3. Build 3x3 Vastu Purusha Mandala Zone Matrix for visualization & UI
    mandala_order = ("northwest", "north", "northeast", "west", "center", "east", "southwest", "south", "southeast")
    mandala_cells = []
    for cell_zone in mandala_order:
        assigned_items = [
            {"element": f["element_label"], "status": f["status"], "rule_id": f["rule_id"]}
            for f in findings
            if f["zone"] == cell_zone
        ]
        meta = DIRECTIONS_8.get(
            cell_zone,
            {"angle": None, "code": "CTR", "sanskrit": "Brahmasthana", "element": "Open Light / Courtyard"},
        )
        mandala_cells.append(
            {
                "zone": cell_zone,
                "code": meta["code"],
                "sanskrit": meta["sanskrit"],
                "element": meta["element"],
                "is_road_edge": any(b.lower() == cell_zone for b in road_meta["road_boundaries"]),
                "items": assigned_items,
            }
        )

    aligned_count = sum(1 for f in findings if f["status"] == "aligned")
    conflict_count = sum(1 for f in findings if f["status"] == "advisory_conflict")

    zone_catalog = (
        [{"code": v["code"], "name": k.title(), "angle": v["angle"]} for k, v in DIRECTIONS_8.items()]
        if zone_resolution == 8
        else ([dict(z) for z in ZONES_16] if zone_resolution == 16 else [dict(p) for p in PADAS_32])
    )

    return {
        "tradition": trad_key,
        "tradition_label": trad_meta["label"],
        "tradition_source": trad_meta["source"],
        "zone_resolution": zone_resolution,
        "zone_catalog": zone_catalog,
        "road_direction": road_key,
        "road_classification": road_guide["classification"],
        "is_corner_plot": is_corner,
        "preferred_padas": list(road_guide["preferred_padas"]),
        "findings": findings,
        "mandala_grid": mandala_cells,
        "conflicts": conflicts,
        "summary": {
            "total_checked": len(findings),
            "aligned": aligned_count,
            "acceptable_with_adaptation": sum(1 for f in findings if f["status"] == "acceptable_with_adaptation"),
            "advisory_conflict": conflict_count,
        },
        "separation_notice": (
            "Traditional Vastu guidance is advisory and kept strictly separate from mandatory civil engineering, "
            "structural safety (IS 456 / IS 1893), NBC fire/ventilation, plumbing slope, and local municipal setback laws. "
            "No road direction (North, South, East, West, or Corner) is treated as universally unsuitable."
        ),
    }
