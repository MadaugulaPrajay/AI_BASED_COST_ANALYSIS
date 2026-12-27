"""Phase 7 Active Module: Unified AI BIM VISION Engineering Report Package (PDF & Excel).

Compiles Site Survey, Indian/Telugu Vastu, Floor-Wise Plinth/Carpet/FAR, Embedded 2D Floor Plan,
Preliminary Structural Check, Building Services (Water/Electrical/Sewage/Stormwater),
BIM Quantities, Cost BOQ Totals, and Assumptions/Warnings into A4 PDF and 7-Sheet Excel outputs.
"""

from io import BytesIO
from typing import Any, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from security import sanitize_excel_cell

from . import DESIGN_DISCLAIMER, DesignStudioValidationError, build_module_descriptor
from .bim_engine import extract_bim_quantities
from .building_design import compute_model_area_breakdown
from .building_model import BuildingModel, compute_model_metrics
from .structural_analysis import STRUCTURAL_WARNING

MODULE_INFO = build_module_descriptor(
    name="design_reports",
    phase=7,
    milestone="Unified AI BIM VISION Engineering PDF & Multi-Sheet Excel Report",
    status="active",
    summary="Exports full Site+Vastu+2D Plan+MEP+BIM+Cost engineering reports to PDF and Excel.",
)


def build_design_report_payload(
    model: BuildingModel,
    *,
    project_name: str = "BuildCost AI BIM Project",
    location: str = "",
    site_analysis: Optional[dict] = None,
    vastu: Optional[dict] = None,
    services: Optional[dict] = None,
    structural: Optional[dict] = None,
    boq_totals: Optional[dict] = None,
    boq_items: Optional[list] = None,
    bbs_rows: Optional[list] = None,
) -> dict[str, Any]:
    """Assemble verified cross-phase AI BIM VISION summary payload for UI, PDF & Excel export."""
    if not model or not model.floors:
        raise DesignStudioValidationError("BuildingModel must contain floors to compile engineering design report.")

    metrics = compute_model_metrics(model)
    area_breakdown = compute_model_area_breakdown(model) if (model.rooms or model.slabs) and model.site.plot_width_m else None
    bim_q = extract_bim_quantities(model) if (model.rooms or model.slabs or model.walls) else None

    assumptions_log = [f"[{a.source}] {a.note} ({'Approved' if a.approved else 'Pending Approval'})" for a in model.assumptions]
    unknowns_log = list(model.unknowns or [])

    warnings_all = [
        DESIGN_DISCLAIMER,
        STRUCTURAL_WARNING,
    ]
    if site_analysis and site_analysis.get("warnings"):
        warnings_all.extend(site_analysis["warnings"])
    if structural and structural.get("advisories"):
        warnings_all.extend(structural["advisories"])
    if vastu and vastu.get("conflicts"):
        warnings_all.extend(vastu["conflicts"])

    return {
        "project_name": project_name,
        "location": location or "Location Not Set",
        "project_type": model.project_type,
        "building_type": model.building_type,
        "design_status": model.design_status,
        "metrics": metrics,
        "site_analysis": site_analysis or {},
        "vastu": vastu or {},
        "area_breakdown": area_breakdown or {},
        "services": services or {},
        "structural": structural or {},
        "bim_quantities": bim_q or {},
        "boq_totals": boq_totals or {},
        "boq_items_count": len(boq_items or []),
        "bbs_rows_count": len(bbs_rows or []),
        "assumptions_log": assumptions_log,
        "unknowns_log": unknowns_log,
        "warnings": list(dict.fromkeys(warnings_all)),
    }


def _build_pdf_floor_drawing(model: BuildingModel, floor_level: int = 0) -> Optional[Drawing]:
    """Generate a crisp scaled ReportLab vector floor plan drawing for PDF embedding."""
    fl_rooms = [r for r in model.rooms if r.floor_level == floor_level]
    if not fl_rooms:
        return None
    pw = float(model.site.plot_width_m or max(r.x_m + r.width_m for r in fl_rooms) + 2.0)
    pl = float(model.site.plot_length_m or max(r.y_m + r.length_m for r in fl_rooms) + 2.0)

    box_w, box_h = 460.0, 230.0
    scale = min((box_w - 40.0) / max(1.0, pw), (box_h - 30.0) / max(1.0, pl))
    ox = (box_w - pw * scale) * 0.5
    oy = (box_h - pl * scale) * 0.5

    d = Drawing(box_w, box_h)
    d.add(Rect(ox, oy, pw * scale, pl * scale, strokeColor=colors.HexColor("#183B56"), fillColor=colors.HexColor("#FAFCFF"), strokeWidth=1.2))
    for r in fl_rooms:
        rx = ox + r.x_m * scale
        ry = oy + r.y_m * scale
        rw = r.width_m * scale
        rl = r.length_m * scale
        fill = colors.HexColor("#EEF5FC") if r.is_enclosed else colors.HexColor("#ECFDF5")
        d.add(Rect(rx, ry, rw, rl, strokeColor=colors.HexColor("#476B8E"), fillColor=fill, strokeWidth=0.7))
        if rw > 32 and rl > 18:
            d.add(String(rx + rw * 0.5, ry + rl * 0.5 + 2, r.name[:18], fontSize=6.5, textAnchor="middle", fillColor=colors.HexColor("#183B56")))
            d.add(String(rx + rw * 0.5, ry + rl * 0.5 - 7, f"{r.width_m:.1f}x{r.length_m:.1f}m", fontSize=5.8, textAnchor="middle", fillColor=colors.HexColor("#335577")))
    for w in [wm for wm in model.walls if wm.floor_level == floor_level]:
        d.add(
            Line(
                ox + w.x1_m * scale,
                oy + w.y1_m * scale,
                ox + w.x2_m * scale,
                oy + w.y2_m * scale,
                strokeColor=colors.HexColor("#0F233A"),
                strokeWidth=1.4 if w.kind == "exterior" else 0.8,
            )
        )
    return d


def render_ai_bim_pdf_bytes(
    model: BuildingModel,
    payload: dict[str, Any],
    *,
    boq_items: Optional[list] = None,
) -> bytes:
    """Compile complete AI BIM VISION Engineering Summary into A4 PDF bytes."""
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=32, rightMargin=32, topMargin=32, bottomMargin=32)
    styles = getSampleStyleSheet()

    def _tbl(data: list[list[Any]], col_widths: list[int]):
        t = Table(data, colWidths=col_widths, repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183B56")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C5D3E2")),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("PADDING", (0, 0), (-1, -1), 5),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        return t

    story: list[Any] = [
        Paragraph("AI BIM VISION · Integrated Engineering, Vastu & Cost Package", styles["Title"]),
        Paragraph(
            f"<b>Project:</b> {payload['project_name']} | <b>Category:</b> {payload['project_type']} ({payload['building_type']}) "
            f"| <b>Location:</b> {payload['location']} | <b>Status:</b> {payload['design_status'].upper()}",
            styles["Normal"],
        ),
        Spacer(1, 10),
    ]

    # 1. Site & Area Summary
    story.append(Paragraph("1. Site Envelope, Plinth, Carpet & FAR Summary", styles["Heading2"]))
    ab = payload.get("area_breakdown") or {}
    sa = payload.get("site_analysis") or {}
    pl_meta = sa.get("plot", {})
    site_rows = [
        ["Metric", "Value", "Engineering Basis / Notes"],
        ["Plot Dimensions", f"{model.site.plot_length_m or '-'} m × {model.site.plot_width_m or '-'} m", f"Road: {model.site.road_direction.upper()}"],
        ["Total Plot Area", f"{pl_meta.get('area_sqft', ab.get('plot_area_sqft', '-'))} sq.ft ({ab.get('plot_area_m2', '-')} m2)", "Survey / user-confirmed area"],
        ["Ground Plinth Footprint", f"{ab.get('ground_floor_footprint_sqft', '-')} sq.ft ({ab.get('ground_floor_footprint', '-')} m2)", f"Coverage: {ab.get('ground_coverage_percent', '-')}%"],
        ["Total Carpet Area", f"{ab.get('total_carpet_area_sqft', '-')} sq.ft ({ab.get('total_carpet_area', '-')} m2)", "Usable floor area excluding walls"],
        ["Total Built-Up & FAR", f"{ab.get('total_built_up_area_sqft', '-')} sq.ft ({ab.get('total_built_up_area', '-')} m2)", f"Achieved FAR: {ab.get('achieved_far', '-')} (Limit {ab.get('permissible_far', '-')})"],
    ]
    story.append(_tbl(site_rows, [145, 195, 190]))
    story.append(Spacer(1, 10))

    # 2. Vector 2D Ground Floor Diagram
    dwg = _build_pdf_floor_drawing(model, floor_level=model.floors[0].level_index)
    if dwg is not None:
        story.append(Paragraph("2. Ground Floor Preliminary Architectural Plan (Schematic)", styles["Heading2"]))
        story.append(dwg)
        story.append(Spacer(1, 10))

    # 3. Vastu Summary
    va = payload.get("vastu") or {}
    if va.get("findings"):
        story.append(Paragraph(f"3. Indian Vastu Evaluation ({va.get('tradition_label', 'Vastu')})", styles["Heading2"]))
        v_rows = [["Rule ID", "Space / Service", "Zone", "Status", "Engineering Exception / Note"]]
        for f in va["findings"][:10]:
            v_rows.append(
                [
                    f.get("rule_id", ""),
                    f.get("element_label", ""),
                    str(f.get("zone", "")).upper(),
                    str(f.get("status", "")).replace("_", " ").title(),
                    Paragraph(str(f.get("exceptions_and_conflicts", ""))[:110], styles["Normal"]),
                ]
            )
        story.append(_tbl(v_rows, [65, 115, 70, 90, 190]))
        story.append(Spacer(1, 10))

    # 4. Structural & Building Services Summary
    srv = payload.get("services") or {}
    st = payload.get("structural") or {}
    if srv or st:
        story.append(Paragraph("4. Structural Checks (IS 456/875/1893) & Building Services (MEP)", styles["Heading2"]))
        comb = [["Discipline", "Key Preliminary Output", "Notes / Standard"]]
        if st:
            comb.append(["Gravity Load", f"Service: {st['gravity_loads_kn']['total_service_load']} kN | Factored: {st['gravity_loads_kn']['total_factored_load']} kN", "IS 875 Dead + Imposed"])
            comb.append(["Column / Footing", f"Util: {st['column_check']['utilization_pct']}% | Pad: {st['footing_check']['suggested_pad_m']}", f"SBC {st['inputs']['soil_sbc_kpa']} kPa ({'Assumed' if st['inputs']['sbc_assumed'] else 'Confirmed'})"])
        if srv:
            w = srv.get("water", {})
            e = srv.get("electrical", {})
            sw = srv.get("sewage", {})
            rm = srv.get("stormwater", {})
            comb.append(["Water Supply", f"{w.get('daily_demand_kl', '-')} kL/d | UGT {w.get('ugt_sump', {}).get('capacity_litres', '-')} L | OHT {w.get('oht_tank', {}).get('capacity_litres', '-')} L", f"Pump {w.get('pump_sizing', {}).get('motor_kw', '-')} kW"])
            comb.append(["Electrical Load", f"Connected {e.get('connected_load_kw', '-')} kW | Demand {e.get('maximum_demand_kw', '-')} kW", str(e.get("recommended_supply", ""))])
            comb.append(["Sewage & Storm", f"Sewage {sw.get('sewage_flow_litres_per_day', '-')} L/d | Roof Runoff {rm.get('runoff_m3_per_hour', '-')} m3/hr", "Strictly separated systems"])
        story.append(_tbl(comb, [110, 240, 180]))
        story.append(Spacer(1, 10))

    # 5. Cost Estimation & BOQ Summary
    bt = payload.get("boq_totals") or {}
    story.append(Paragraph("5. Cost Estimation & BOQ Summary (BuildCost Verified Engine)", styles["Heading2"]))
    cost_rows = [
        ["Cost Component", "Amount (INR)"],
        ["Direct Items Subtotal", f"INR {bt.get('subtotal', 0.0):,.2f}"],
        [f"Contingency ({bt.get('contingency_pct', 0.0):.1f}%)", f"INR {bt.get('contingency', 0.0):,.2f}"],
        [f"Overheads + Profit ({bt.get('overhead_pct', 0.0) + bt.get('contractor_profit_pct', 0.0):.1f}%)", f"INR {bt.get('overheads', 0.0) + bt.get('contractor_profit', 0.0):,.2f}"],
        [f"GST ({bt.get('gst_pct', 0.0):.1f}%)", f"INR {bt.get('gst_amount', 0.0):,.2f}"],
        ["Grand Estimated Project Cost", f"INR {bt.get('grand_total', 0.0):,.2f}"],
        ["Unit Cost / m2 Built-Up Area", f"INR {bt.get('cost_per_sqm', 0.0):,.2f} / m2"],
    ]
    story.append(_tbl(cost_rows, [320, 210]))
    story.append(Spacer(1, 10))

    # 6. Disclaimers & Assumptions
    story.append(Paragraph("6. Engineering Assumptions, Warnings & Professional Limitations", styles["Heading2"]))
    for warn in payload.get("warnings", [])[:8]:
        story.append(Paragraph(f"• {warn}", styles["Normal"]))
    for asp in payload.get("assumptions_log", [])[:6]:
        story.append(Paragraph(f"• Assumption: {asp}", styles["Normal"]))
    for unk in payload.get("unknowns_log", [])[:6]:
        story.append(Paragraph(f"• Unknown: {unk}", styles["Normal"]))

    doc.build(story)
    return buf.getvalue()


def render_ai_bim_excel_bytes(
    model: BuildingModel,
    payload: dict[str, Any],
    *,
    boq_items: Optional[list] = None,
) -> bytes:
    """Export unified AI BIM VISION 7-worksheet engineering workbook (.xlsx)."""
    wb = Workbook()
    head_fill = PatternFill(start_color="183B56", end_color="183B56", fill_type="solid")
    head_font = Font(bold=True, color="FFFFFF")

    def style_header(ws):
        for cell in ws[1]:
            cell.fill = head_fill
            cell.font = head_font
            cell.alignment = Alignment(horizontal="left")

    # Sheet 1: Overview & Site
    ws1 = wb.active
    ws1.title = "Overview & Site"
    ws1.append(["Parameter", "Value"])
    ab = payload.get("area_breakdown") or {}
    for k, v in (
        ("Project Name", payload["project_name"]),
        ("Building Type", f"{payload['project_type']} · {payload['building_type']}"),
        ("Design Status", payload["design_status"].upper()),
        ("Plot Length x Width (m)", f"{model.site.plot_length_m or '-'} x {model.site.plot_width_m or '-'}"),
        ("Road Direction", model.site.road_direction),
        ("Total Plot Area (sq.ft / m2)", f"{ab.get('plot_area_sqft', '-')} / {ab.get('plot_area_m2', '-')}"),
        ("Ground Coverage (%)", ab.get("ground_coverage_percent", "-")),
        ("Achieved FAR", ab.get("achieved_far", "-")),
        ("Estimated Grand Cost (INR)", (payload.get("boq_totals") or {}).get("grand_total", 0.0)),
    ):
        ws1.append([sanitize_excel_cell(k), sanitize_excel_cell(v)])
    style_header(ws1)

    # Sheet 2: Vastu Assessment
    ws2 = wb.create_sheet("Vastu Assessment")
    ws2.append(["Rule ID", "Space / Service", "Zone", "Status", "Traditional Source", "Exceptions & Alternatives"])
    for f in (payload.get("vastu") or {}).get("findings", []):
        ws2.append(
            [sanitize_excel_cell(x) for x in (
                f.get("rule_id"),
                f.get("element_label"),
                f.get("zone"),
                f.get("status"),
                f.get("traditional_source"),
                f"{f.get('exceptions_and_conflicts', '')} | Alt: {f.get('suggested_alternative', '')}",
            )]
        )
    style_header(ws2)

    # Sheet 3: Plinth, Carpet & Rooms
    ws3 = wb.create_sheet("Plinth Carpet & Rooms")
    ws3.append(["Floor Level", "Room Name", "Usage", "Vastu Zone", "Width (m)", "Length (m)", "Area (m2)", "Enclosed"])
    for r in model.rooms:
        ws3.append(
            [sanitize_excel_cell(x) for x in (
                r.floor_level,
                r.name,
                r.usage,
                r.vastu_zone,
                r.width_m,
                r.length_m,
                round(r.width_m * r.length_m, 3),
                "Yes" if r.is_enclosed else "Open/Balcony",
            )]
        )
    style_header(ws3)

    # Sheet 4: Building Services (MEP)
    ws4 = wb.create_sheet("Building Services (MEP)")
    ws4.append(["Discipline", "Item / Parameter", "Value", "Engineering Notes"])
    srv = payload.get("services") or {}
    if srv:
        w = srv.get("water", {})
        e = srv.get("electrical", {})
        sw = srv.get("sewage", {})
        rm = srv.get("stormwater", {})
        for row in (
            ("Water Supply", "Daily Demand (kL/day)", w.get("daily_demand_kl"), f"LPCD {w.get('unit_rate_lpcd')}"),
            ("Water Supply", "UGT Sump Capacity (L)", w.get("ugt_sump", {}).get("capacity_litres"), w.get("ugt_sump", {}).get("prelim_size_m")),
            ("Water Supply", "OHT Tank Capacity (L)", w.get("oht_tank", {}).get("capacity_litres"), w.get("oht_tank", {}).get("prelim_size_m")),
            ("Water Supply", "Pump Motor (kW)", w.get("pump_sizing", {}).get("motor_kw"), f"Head {w.get('pump_sizing', {}).get('total_head_m')}m"),
            ("Electrical", "Connected / Demand kW", f"{e.get('connected_load_kw')} / {e.get('maximum_demand_kw')}", e.get("recommended_supply")),
            ("Sewage", "Daily Flow (L/day)", sw.get("sewage_flow_litres_per_day"), sw.get("separation_notice")),
            ("Stormwater", "Roof Runoff (m3/hr)", rm.get("runoff_m3_per_hour"), rm.get("downpipe_spec")),
        ):
            ws4.append([sanitize_excel_cell(x) for x in row])
    style_header(ws4)

    # Sheet 5: BIM & Structural
    ws5 = wb.create_sheet("BIM & Structural")
    ws5.append(["Metric / Element", "Value", "Unit / Notes"])
    bq = (payload.get("bim_quantities") or {}).get("quantities", {})
    for k, v in bq.items():
        ws5.append([sanitize_excel_cell(k.replace("_", " ").title()), sanitize_excel_cell(v), "BIM Extracted"])
    st = payload.get("structural") or {}
    if st:
        ws5.append(["Factored Gravity Load (IS 875)", sanitize_excel_cell(st["gravity_loads_kn"]["total_factored_load"]), "kN"])
        ws5.append(["Column Utilization (IS 456)", sanitize_excel_cell(st["column_check"]["utilization_pct"]), "%"])
        ws5.append(["Preliminary Footing Size", sanitize_excel_cell(st["footing_check"]["suggested_pad_m"]), st["footing_check"]["status"]])
    style_header(ws5)

    # Sheet 6: BOQ Items
    ws6 = wb.create_sheet("BOQ Items")
    ws6.append(["Section", "Description", "Type", "Category", "Unit", "Quantity", "Rate (INR)", "Amount (INR)"])
    for it in boq_items or []:
        ws6.append(
            [sanitize_excel_cell(x) for x in (
                getattr(it, "work_section", ""),
                getattr(it, "description", ""),
                getattr(it, "item_type", ""),
                getattr(it, "category", ""),
                getattr(it, "unit", ""),
                getattr(it, "quantity", 0.0),
                getattr(it, "rate", 0.0),
                getattr(it, "amount", 0.0),
            )]
        )
    style_header(ws6)

    # Sheet 7: Assumptions & Limits
    ws7 = wb.create_sheet("Assumptions & Limits")
    ws7.append(["Category", "Statement"])
    for wtxt in payload.get("warnings", []):
        ws7.append(["Warning / Limitation", sanitize_excel_cell(wtxt)])
    for atxt in payload.get("assumptions_log", []):
        ws7.append(["Assumption", sanitize_excel_cell(atxt)])
    for utxt in payload.get("unknowns_log", []):
        ws7.append(["Unknown", sanitize_excel_cell(utxt)])
    style_header(ws7)

    out = BytesIO()
    wb.save(out)
    return out.getvalue()
