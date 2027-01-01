from datetime import datetime, timedelta, timezone
from functools import wraps
import hashlib
from io import BytesIO
import json
import math
import os
from pathlib import Path
import uuid
from zipfile import BadZipFile

import click
from dotenv import load_dotenv

from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    has_request_context,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFError, CSRFProtect
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils.exceptions import InvalidFileException
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from werkzeug.datastructures import MultiDict
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.utils import secure_filename

from calculations import (
    ALLOWED_BUILDING_TYPES,
    ALLOWED_CATEGORIES,
    ALLOWED_ITEM_TYPES,
    ALLOWED_UNITS,
    calculate_project_totals,
    calculate_total_built_up_area,
    compute_item_quantity,
    format_measurement_breakdown,
    normalize_item_type,
    optional_float,
    safe_float,
    safe_int,
    safe_percentage,
)
from quantity_engine import (
    ACTIVITIES,
    PAINTING_COEFFICIENTS,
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
from rate_engine import (
    ALLOWED_RATE_SOURCES,
    ALLOWED_RESOURCE_TYPES,
    DEMO_CATALOG_BY_KEY,
    DEMO_RESOURCE_CATALOG,
    RATE_TEMPLATES,
    aggregate_project_resources,
    compute_dual_rate_analysis,
)
from gemini_service import (
    ENGINEERING_WARNING,
    ask_construction_assistant,
    extract_building_requirements,
    extract_drawing_for_planning,
    load_gemini_config,
    prune_satisfied_missing_inputs,
)
from planning_engine import (
    build_project_plan,
    dxf_parsed_to_plan_items,
    vision_extraction_to_plan_items,
)
from demo_data import create_villa_parking_pool_demo
from design_studio import (
    DESIGN_CATEGORIES,
    DesignStudioValidationError,
    build_safe_stored_filename,
    resolve_design_storage_dir,
    resolve_stored_file_path,
)
from design_studio.building_design import (
    ZoningRulesConfig,
    apply_edited_rooms_to_model,
    calculate_building_area,
    compute_allowable_envelope,
    compute_model_area_breakdown,
    generate_preliminary_design,
)
from design_studio.building_model import (
    FloorSpec,
    SetbackSpec,
    SiteSpec,
    create_empty_building_model,
    validate_building_model,
)
from design_studio.ai_video import build_construction_animation_timeline
from design_studio.ar_visualization import build_ar_viewer_manifest
from design_studio.bim_engine import (
    compare_bim_with_boq,
    export_ifc4_text,
    extract_bim_quantities,
)
from design_studio.building_3d import (
    ARCHITECTURAL_COLOR_THEMES,
    build_threejs_scene_manifest,
    export_glb_bytes,
)
from design_studio.design_reports import (
    build_design_report_payload,
    render_ai_bim_excel_bytes,
    render_ai_bim_pdf_bytes,
)
from design_studio.rendering import RENDER_PRESETS, RENDER_PRESET_DETAILS, create_render_job_spec
from design_studio.building_services import (
    compute_services_schedule,
    derive_default_services_inputs,
)
from design_studio.estimation_bridge import (
    preview_model_cost_takeoff,
    summarize_estimable_elements,
    sync_building_model_to_boq,
)
from design_studio.structural_analysis import run_preliminary_checks
from design_studio.floor_plan import (
    SUPPORTED_2D_VIEWS,
    export_2d_dxf,
    render_2d_svg,
)
from design_studio.site_analysis import (
    ALLOWED_DIRECTIONS,
    ALLOWED_PLOT_SHAPES,
    ALLOWED_SITE_SLOPES,
    MAX_SITE_PHOTOS_PER_SURVEY,
    ROAD_CONFIGURATIONS,
    analyze_site_photos_with_gemini,
    calculate_site_and_setback_analysis,
    validate_site_photo_upload,
)
from design_studio.units import FT_TO_M, M_TO_FT, from_meters, from_sqm, to_meters, to_sqm
from design_studio.vastu_engine import (
    VASTU_TRADITIONS,
    default_vastu_placements,
    evaluate_vastu,
)
from bbs_engine import (
    ALLOWED_BAR_SHAPES,
    ALLOWED_BBS_MEMBERS,
    ALLOWED_WORK_SECTIONS,
    build_abstract_estimate,
    calculate_bbs_bar,
    infer_work_section,
    summarize_bbs,
)
from dxf_parser import (
    DEFAULT_LAYER_MAPPING,
    create_sample_dxf,
    parse_dxf_file,
)
from forecasting_engine import (
    FINISH_GRADES,
    FOUNDATION_TYPES,
    predict_project_cost,
)
from verification_engine import (
    audit_project_consistency,
    run_g2_benchmark_cross_check,
)
from security import (
    RESET_TOKEN_TTL_SECONDS,
    apply_security_headers,
    check_endpoint_rate_limit,
    check_login_rate_limit,
    clear_login_failures,
    configure_security_logging,
    generate_email_otp,
    generate_recovery_codes,
    generate_reset_token,
    get_client_ip,
    hash_email_otp,
    hash_password,
    hash_recovery_code,
    hash_reset_token,
    is_smtp_configured,
    normalize_recovery_code,
    record_failed_login,
    record_security_event,
    reset_endpoint_rate_limits,
    resolve_secret_key,
    sanitize_excel_cell,
    send_password_reset_email,
    validate_drawing_upload,
    validate_dxf_upload,
    validate_email,
    validate_password_strength,
    validate_phone,
    validate_profile_text,
    validate_username,
    validate_xlsx_upload,
    verify_password,
    verify_recovery_code,
)

BASE_DIR = Path(__file__).resolve().parent
ALLOWED_EXTENSIONS = {"xlsx"}

db = SQLAlchemy()


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
    except Exception:
        pass
    finally:
        cursor.close()


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(40), unique=True, nullable=False, index=True)
    email = db.Column(db.String(160), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), default="user", nullable=False)
    full_name = db.Column(db.String(120), default="", nullable=False)
    phone = db.Column(db.String(30), default="", nullable=False)
    organization = db.Column(db.String(140), default="", nullable=False)
    designation = db.Column(db.String(100), default="", nullable=False)
    license_id = db.Column(db.String(80), default="", nullable=False)
    location = db.Column(db.String(120), default="", nullable=False)
    bio = db.Column(db.String(300), default="", nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class LoginAttempt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(120), unique=True, nullable=False, index=True)
    failed_count = db.Column(db.Integer, default=0, nullable=False)
    window_start = db.Column(db.DateTime, nullable=False)
    locked_until = db.Column(db.DateTime, nullable=True)


class RateLimitBucket(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(120), unique=True, nullable=False, index=True)
    request_count = db.Column(db.Integer, default=0, nullable=False)
    window_start = db.Column(db.DateTime, nullable=False)


class SecurityEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    event_type = db.Column(db.String(60), nullable=False, index=True)
    actor_user_id = db.Column(db.Integer, nullable=True)
    actor_username = db.Column(db.String(60), default="", nullable=False)
    ip_address = db.Column(db.String(64), default="", nullable=False)
    target_path = db.Column(db.String(180), default="", nullable=False)
    details = db.Column(db.String(250), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


class Project(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    is_demo = db.Column(db.Boolean, default=False, nullable=False)
    name = db.Column(db.String(160), nullable=False)
    building_type = db.Column(db.String(80), default="Residential", nullable=False)
    floors = db.Column(db.Integer, default=3, nullable=False)
    location = db.Column(db.String(160), default="")
    # Built-up area per floor in m2 (column name retained for backwards compatibility with v1 DBs).
    built_up_area = db.Column(db.Float, default=0.0, nullable=False)
    total_built_up_area = db.Column(db.Float, default=0.0, nullable=False)
    active_design_version_id = db.Column(db.Integer, nullable=True)
    contingency_pct = db.Column(db.Float, default=3.0, nullable=False)
    overhead_pct = db.Column(db.Float, default=5.0, nullable=False)
    contractor_profit_pct = db.Column(db.Float, default=10.0, nullable=False)
    gst_pct = db.Column(db.Float, default=18.0, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    owner = db.relationship("User", backref=db.backref("projects", lazy=True))

    @property
    def area_per_floor(self) -> float:
        return float(self.built_up_area or 0.0)

    def sync_total_area(self) -> None:
        self.total_built_up_area = calculate_total_built_up_area(self.built_up_area, self.floors)


class EstimateItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=False)
    description = db.Column(db.String(200), nullable=False)
    category = db.Column(db.String(80), default="General", nullable=False)
    work_section = db.Column(db.String(40), default="Superstructure", nullable=False)
    item_type = db.Column(db.String(30), default="Measured", nullable=False)
    unit = db.Column(db.String(30), default="m3", nullable=False)
    nos = db.Column(db.Float, nullable=True)
    length = db.Column(db.Float, nullable=True)
    breadth = db.Column(db.Float, nullable=True)
    depth = db.Column(db.Float, nullable=True)
    measurement_notes = db.Column(db.String(250), default="")
    measurement_method = db.Column(db.String(60), default="Direct / Single", nullable=False)
    formula_summary = db.Column(db.String(300), default="")
    quantity = db.Column(db.Float, nullable=False)
    rate = db.Column(db.Float, nullable=False)
    amount = db.Column(db.Float, nullable=False)

    project = db.relationship(
        "Project",
        backref=db.backref("items", lazy=True, cascade="all, delete-orphan", order_by="EstimateItem.id"),
    )
    measurement_rows = db.relationship(
        "MeasurementRow",
        backref="item",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="MeasurementRow.id",
    )
    rate_analysis = db.relationship(
        "RateAnalysis",
        backref="item",
        uselist=False,
        lazy=True,
        cascade="all, delete-orphan",
    )

    @property
    def measurement_breakdown(self) -> str:
        if self.measurement_rows:
            return self.formula_summary or f"{len(self.measurement_rows)} MB row(s)"
        return format_measurement_breakdown(self.nos, self.length, self.breadth, self.depth)


class MeasurementRow(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("estimate_item.id"), nullable=False)
    sub_description = db.Column(db.String(200), nullable=False)
    method = db.Column(db.String(60), default="Standard (L×B×D)", nullable=False)
    is_deduction = db.Column(db.Boolean, default=False, nullable=False)
    nos = db.Column(db.Float, nullable=True)
    length = db.Column(db.Float, nullable=True)
    breadth = db.Column(db.Float, nullable=True)
    depth = db.Column(db.Float, nullable=True)
    multiplier = db.Column(db.Float, default=1.0, nullable=False)
    formula_display = db.Column(db.String(240), default="", nullable=False)
    computed_quantity = db.Column(db.Float, nullable=False)
    unit = db.Column(db.String(30), default="m3", nullable=False)
    is_rule = db.Column(db.String(200), default="")
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


class ProjectResourceRate(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=False)
    resource_key = db.Column(db.String(60), nullable=False)
    resource_name = db.Column(db.String(120), nullable=False)
    resource_type = db.Column(db.String(30), nullable=False)
    unit = db.Column(db.String(20), nullable=False)
    local_rate = db.Column(db.Float, nullable=False, default=0.0)
    sor_rate = db.Column(db.Float, nullable=False, default=0.0)
    sor_reference = db.Column(db.String(140), default="Demo Placeholder (Enter Local/Official SOR)")
    rate_source_label = db.Column(db.String(140), default="Demo Placeholder (Enter Local/AP SOR)", nullable=False)
    rate_edition_date = db.Column(db.String(30), default="", nullable=False)
    quotation_ref = db.Column(db.String(120), default="", nullable=False)
    is_demo_rate = db.Column(db.Boolean, default=True, nullable=False)

    project = db.relationship(
        "Project",
        backref=db.backref(
            "resource_rates",
            lazy=True,
            cascade="all, delete-orphan",
            order_by="ProjectResourceRate.id",
        ),
    )

    __table_args__ = (
        db.UniqueConstraint("project_id", "resource_key", name="uq_project_resource_key"),
    )


class RateAnalysis(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("estimate_item.id"), unique=True, nullable=False)
    template_key = db.Column(db.String(60), default="custom", nullable=False)
    template_name = db.Column(db.String(140), default="Custom Rate Analysis", nullable=False)
    basis_unit = db.Column(db.String(30), default="m3", nullable=False)
    rate_source = db.Column(db.String(20), default="local", nullable=False)
    rate_source_label = db.Column(db.String(140), default="Demo / User Rate", nullable=False)
    rate_edition_date = db.Column(db.String(30), default="", nullable=False)
    transport_pct = db.Column(db.Float, default=2.0, nullable=False)
    other_charges_pct = db.Column(db.Float, default=1.5, nullable=False)
    overhead_pct = db.Column(db.Float, default=0.0, nullable=False)
    profit_pct = db.Column(db.Float, default=0.0, nullable=False)
    tax_pct = db.Column(db.Float, default=0.0, nullable=False)
    sync_to_boq = db.Column(db.Boolean, default=True, nullable=False)
    notes = db.Column(db.String(250), default="")
    material_cost = db.Column(db.Float, default=0.0, nullable=False)
    labour_cost = db.Column(db.Float, default=0.0, nullable=False)
    equipment_cost = db.Column(db.Float, default=0.0, nullable=False)
    direct_cost = db.Column(db.Float, default=0.0, nullable=False)
    transport_cost = db.Column(db.Float, default=0.0, nullable=False)
    other_charges = db.Column(db.Float, default=0.0, nullable=False)
    overheads = db.Column(db.Float, default=0.0, nullable=False)
    contractor_profit = db.Column(db.Float, default=0.0, nullable=False)
    tax_amount = db.Column(db.Float, default=0.0, nullable=False)
    computed_unit_rate = db.Column(db.Float, default=0.0, nullable=False)

    components = db.relationship(
        "RateAnalysisComponent",
        backref="rate_analysis",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="RateAnalysisComponent.id",
    )


class RateAnalysisComponent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    rate_analysis_id = db.Column(db.Integer, db.ForeignKey("rate_analysis.id"), nullable=False)
    resource_key = db.Column(db.String(60), nullable=False)
    resource_name = db.Column(db.String(120), nullable=False)
    resource_type = db.Column(db.String(30), nullable=False)
    unit = db.Column(db.String(20), nullable=False)
    formula_note = db.Column(db.String(200), default="")
    base_coefficient = db.Column(db.Float, nullable=False)
    wastage_pct = db.Column(db.Float, default=0.0, nullable=False)
    effective_coefficient = db.Column(db.Float, nullable=False)
    local_rate = db.Column(db.Float, nullable=False, default=0.0)
    sor_rate = db.Column(db.Float, nullable=False, default=0.0)
    active_amount = db.Column(db.Float, nullable=False, default=0.0)


class AIInteractionLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=False)
    mode = db.Column(db.String(40), default="chat", nullable=False)
    user_prompt = db.Column(db.Text, nullable=False)
    assistant_response = db.Column(db.Text, nullable=False)
    model_used = db.Column(db.String(80), default="", nullable=False)
    tools_used = db.Column(db.Text, default="[]", nullable=False)
    date_key = db.Column(db.String(10), nullable=False, index=True)
    visible_in_chat = db.Column(db.Boolean, default=True, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    project = db.relationship(
        "Project",
        backref=db.backref(
            "ai_logs",
            lazy=True,
            cascade="all, delete-orphan",
            order_by="AIInteractionLog.id",
        ),
    )


class BarBendingRow(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=False)
    bar_mark = db.Column(db.String(120), nullable=False)
    member_type = db.Column(db.String(30), default="Beam", nullable=False)
    shape = db.Column(db.String(40), default="straight_or_u_bar", nullable=False)
    diameter_mm = db.Column(db.Float, nullable=False)
    member_count = db.Column(db.Integer, default=1, nullable=False)
    cover_mm = db.Column(db.Float, default=40.0, nullable=False)
    spacing_mm = db.Column(db.Float, nullable=True)
    dist_length_m = db.Column(db.Float, nullable=True)
    bars_per_member = db.Column(db.Integer, nullable=False)
    total_bars = db.Column(db.Integer, nullable=False)
    member_length_m = db.Column(db.Float, nullable=False)
    cutting_length_m = db.Column(db.Float, nullable=False)
    total_length_m = db.Column(db.Float, nullable=False)
    unit_weight_kg_per_m = db.Column(db.Float, nullable=False)
    total_weight_kg = db.Column(db.Float, nullable=False)
    formula_display = db.Column(db.String(260), default="", nullable=False)
    assumptions = db.Column(db.String(260), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    project = db.relationship(
        "Project",
        backref=db.backref(
            "bbs_rows",
            lazy=True,
            cascade="all, delete-orphan",
            order_by="BarBendingRow.id",
        ),
    )


class DxfImportBatch(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=False)
    original_filename = db.Column(db.String(200), nullable=False)
    stored_path = db.Column(db.String(300), nullable=False)
    insunits_code = db.Column(db.Integer, default=0, nullable=False)
    unit_label = db.Column(db.String(40), default="Unitless", nullable=False)
    scale_to_m = db.Column(db.Float, default=1.0, nullable=False)
    scale_note = db.Column(db.String(260), default="", nullable=False)
    layers_found = db.Column(db.Text, default="[]", nullable=False)
    unsupported_entities = db.Column(db.Text, default="{}", nullable=False)
    warnings = db.Column(db.Text, default="[]", nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    project = db.relationship(
        "Project",
        backref=db.backref(
            "dxf_batches",
            lazy=True,
            cascade="all, delete-orphan",
            order_by="DxfImportBatch.id.desc()",
        ),
    )
    items = db.relationship(
        "DxfExtractedItem",
        backref="batch",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="DxfExtractedItem.id",
    )


class DxfExtractedItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("dxf_import_batch.id"), nullable=False)
    role = db.Column(db.String(30), nullable=False)
    layer_name = db.Column(db.String(100), nullable=False)
    entity_count = db.Column(db.Integer, default=0, nullable=False)
    total_length_m = db.Column(db.Float, default=0.0, nullable=False)
    total_area_m2 = db.Column(db.Float, default=0.0, nullable=False)
    avg_length_m = db.Column(db.Float, nullable=True)
    avg_width_m = db.Column(db.Float, nullable=True)
    coordinates_preview = db.Column(db.String(300), default="", nullable=False)
    suggested_activity = db.Column(db.String(60), nullable=False)
    suggested_description = db.Column(db.String(200), nullable=False)
    default_unit = db.Column(db.String(20), default="m3", nullable=False)
    status = db.Column(db.String(20), default="pending", nullable=False)
    linked_item_id = db.Column(db.Integer, nullable=True)


class DrawingPlanBatch(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id"), nullable=False)
    source_type = db.Column(db.String(20), default="vision", nullable=False)
    original_filename = db.Column(db.String(200), nullable=False)
    mime_type = db.Column(db.String(80), default="application/octet-stream", nullable=False)
    stored_path = db.Column(db.String(300), default="", nullable=False)
    summary = db.Column(db.Text, default="", nullable=False)
    footprint_area_m2 = db.Column(db.Float, nullable=True)
    floors_detected = db.Column(db.Integer, nullable=True)
    rooms_json = db.Column(db.Text, default="[]", nullable=False)
    scale_note = db.Column(db.String(260), default="", nullable=False)
    assumptions_json = db.Column(db.Text, default="[]", nullable=False)
    missing_info_json = db.Column(db.Text, default="[]", nullable=False)
    warnings_json = db.Column(db.Text, default="[]", nullable=False)
    model_used = db.Column(db.String(80), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    project = db.relationship(
        "Project",
        backref=db.backref(
            "drawing_batches",
            lazy=True,
            cascade="all, delete-orphan",
            order_by="DrawingPlanBatch.id.desc()",
        ),
    )
    items = db.relationship(
        "DrawingPlanItem",
        backref="batch",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="DrawingPlanItem.id",
    )


class DrawingPlanItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("drawing_plan_batch.id"), nullable=False)
    activity_key = db.Column(db.String(60), nullable=False)
    boq_description = db.Column(db.String(200), nullable=False)
    work_section = db.Column(db.String(40), default="Superstructure", nullable=False)
    method_field = db.Column(db.String(40), default="", nullable=False)
    method_value = db.Column(db.String(60), default="", nullable=False)
    fields_json = db.Column(db.Text, default="[]", nullable=False)
    openings_json = db.Column(db.Text, default="[]", nullable=False)
    missing_inputs_json = db.Column(db.Text, default="[]", nullable=False)
    assumptions_json = db.Column(db.Text, default="[]", nullable=False)
    suggested_template_key = db.Column(db.String(60), default="", nullable=False)
    demo_unit_rate = db.Column(db.Float, default=0.0, nullable=False)
    unit = db.Column(db.String(20), default="m3", nullable=False)
    status = db.Column(db.String(20), default="pending", nullable=False)
    linked_item_id = db.Column(db.Integer, nullable=True)


class UserRecoveryCode(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    code_hash = db.Column(db.String(255), nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    user = db.relationship(
        "User",
        backref=db.backref("recovery_codes", lazy=True, cascade="all, delete-orphan"),
    )


class PasswordResetToken(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    issued_by_user_id = db.Column(db.Integer, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    user = db.relationship(
        "User",
        backref=db.backref("reset_tokens", lazy=True, cascade="all, delete-orphan"),
    )


# ---------- BUILDING DESIGN, BIM & VISUALIZATION TABLES (ADDITIVE PHASES 1-10) ----------


class SiteSurvey(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id", ondelete="CASCADE"), nullable=False, index=True)
    category = db.Column(db.String(40), default="Residential", nullable=False)
    plot_shape = db.Column(db.String(30), default="rectangular", nullable=False)
    display_unit = db.Column(db.String(10), default="ft", nullable=False)
    plot_length_m = db.Column(db.Float, nullable=True)
    plot_width_m = db.Column(db.Float, nullable=True)
    custom_plot_area_m2 = db.Column(db.Float, nullable=True)
    road_direction = db.Column(db.String(32), default="north", nullable=False)
    road_width_m = db.Column(db.Float, nullable=True)
    secondary_road_width_m = db.Column(db.Float, nullable=True)
    north_direction = db.Column(db.String(32), default="Unknown", nullable=False)
    proposed_floors = db.Column(db.Integer, default=3, nullable=False)
    intended_use = db.Column(db.String(160), default="", nullable=False)
    soil_type = db.Column(db.String(120), default="", nullable=False)
    soil_bearing_kpa = db.Column(db.Float, nullable=True)
    site_slope = db.Column(db.String(60), default="flat", nullable=False)
    groundwater_depth_m = db.Column(db.Float, nullable=True)
    seepage_observed = db.Column(db.Boolean, default=False, nullable=False)
    seepage_notes = db.Column(db.String(250), default="", nullable=False)
    existing_utilities = db.Column(db.String(250), default="", nullable=False)
    jurisdiction_authority = db.Column(db.String(120), default="", nullable=False)
    setback_front_m = db.Column(db.Float, nullable=True)
    setback_rear_m = db.Column(db.Float, nullable=True)
    setback_side_m = db.Column(db.Float, nullable=True)
    setback_left_m = db.Column(db.Float, nullable=True)
    setback_right_m = db.Column(db.Float, nullable=True)
    max_ground_coverage_pct = db.Column(db.Float, default=60.0, nullable=False)
    max_far = db.Column(db.Float, default=2.0, nullable=False)
    proposed_ground_footprint_m2 = db.Column(db.Float, nullable=True)
    program_json = db.Column(db.Text, default="{}", nullable=False)
    site_metrics_json = db.Column(db.Text, default="{}", nullable=False)
    image_paths_json = db.Column(db.Text, default="[]", nullable=False)
    ai_observations_json = db.Column(db.Text, default="{}", nullable=False)
    unknowns_json = db.Column(db.Text, default="[]", nullable=False)
    status = db.Column(db.String(20), default="draft", nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    project = db.relationship(
        "Project",
        backref=db.backref("site_surveys", lazy=True, cascade="all, delete-orphan", order_by="SiteSurvey.id.desc()"),
    )


class BuildingModelVersion(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id", ondelete="CASCADE"), nullable=False, index=True)
    site_survey_id = db.Column(db.Integer, db.ForeignKey("site_survey.id", ondelete="SET NULL"), nullable=True)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    version_num = db.Column(db.Integer, default=1, nullable=False)
    design_status = db.Column(db.String(20), default="preliminary", nullable=False)
    model_json = db.Column(db.Text, default="{}", nullable=False)
    nbc_far_check_json = db.Column(db.Text, default="{}", nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    project = db.relationship(
        "Project",
        backref=db.backref(
            "building_model_versions",
            lazy=True,
            cascade="all, delete-orphan",
            order_by="BuildingModelVersion.version_num.desc()",
        ),
    )
    floors = db.relationship(
        "BuildingFloor",
        backref="model_version",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="BuildingFloor.level_index",
    )
    materials = db.relationship(
        "BuildingMaterial",
        backref="model_version",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="BuildingMaterial.id",
    )
    elements = db.relationship(
        "BuildingElement",
        backref="model_version",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="BuildingElement.id",
    )
    assumptions = db.relationship(
        "DesignAssumption",
        backref="model_version",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="DesignAssumption.id",
    )


class BuildingFloor(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    model_version_id = db.Column(
        db.Integer, db.ForeignKey("building_model_version.id", ondelete="CASCADE"), nullable=False, index=True
    )
    level_index = db.Column(db.Integer, default=0, nullable=False)
    name = db.Column(db.String(60), default="Ground Floor", nullable=False)
    elevation_m = db.Column(db.Float, default=0.0, nullable=False)
    floor_height_m = db.Column(db.Float, default=3.0, nullable=False)
    slab_thickness_m = db.Column(db.Float, default=0.15, nullable=False)
    area_m2 = db.Column(db.Float, default=0.0, nullable=False)

    rooms = db.relationship(
        "BuildingRoom",
        backref="floor",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="BuildingRoom.id",
    )


class BuildingRoom(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    model_version_id = db.Column(
        db.Integer, db.ForeignKey("building_model_version.id", ondelete="CASCADE"), nullable=False, index=True
    )
    floor_id = db.Column(db.Integer, db.ForeignKey("building_floor.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    usage_type = db.Column(db.String(40), default="living", nullable=False)
    x_m = db.Column(db.Float, default=0.0, nullable=False)
    y_m = db.Column(db.Float, default=0.0, nullable=False)
    width_m = db.Column(db.Float, default=0.0, nullable=False)
    length_m = db.Column(db.Float, default=0.0, nullable=False)
    area_m2 = db.Column(db.Float, default=0.0, nullable=False)


class BuildingMaterial(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    model_version_id = db.Column(
        db.Integer, db.ForeignKey("building_model_version.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name = db.Column(db.String(80), nullable=False)
    category = db.Column(db.String(60), default="Concrete", nullable=False)
    concrete_grade = db.Column(db.String(40), default="", nullable=False)
    steel_grade = db.Column(db.String(40), default="", nullable=False)
    specs_json = db.Column(db.Text, default="{}", nullable=False)


class BuildingElement(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    model_version_id = db.Column(
        db.Integer, db.ForeignKey("building_model_version.id", ondelete="CASCADE"), nullable=False, index=True
    )
    floor_id = db.Column(db.Integer, db.ForeignKey("building_floor.id", ondelete="SET NULL"), nullable=True)
    ifc_guid = db.Column(db.String(40), default="", nullable=False)
    element_type = db.Column(db.String(30), nullable=False, index=True)
    geometry_json = db.Column(db.Text, default="{}", nullable=False)
    material_spec_id = db.Column(db.Integer, db.ForeignKey("building_material.id", ondelete="SET NULL"), nullable=True)
    linked_boq_item_id = db.Column(db.Integer, db.ForeignKey("estimate_item.id", ondelete="SET NULL"), nullable=True)


class DesignAssumption(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    model_version_id = db.Column(
        db.Integer, db.ForeignKey("building_model_version.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_key = db.Column(db.String(80), nullable=False)
    assumption_text = db.Column(db.String(250), nullable=False)
    source = db.Column(db.String(30), default="nbc_default", nullable=False)
    approved = db.Column(db.Boolean, default=False, nullable=False)
    approved_at = db.Column(db.DateTime, nullable=True)


class DesignFile(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id", ondelete="CASCADE"), nullable=False, index=True)
    model_version_id = db.Column(
        db.Integer, db.ForeignKey("building_model_version.id", ondelete="SET NULL"), nullable=True
    )
    file_kind = db.Column(db.String(30), nullable=False)
    stored_path = db.Column(db.String(255), nullable=False)
    sha256 = db.Column(db.String(64), default="", nullable=False)
    byte_size = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    project = db.relationship(
        "Project",
        backref=db.backref("design_files", lazy=True, cascade="all, delete-orphan", order_by="DesignFile.id.desc()"),
    )


class VisualizationJob(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id", ondelete="CASCADE"), nullable=False, index=True)
    model_version_id = db.Column(
        db.Integer, db.ForeignKey("building_model_version.id", ondelete="SET NULL"), nullable=True
    )
    job_kind = db.Column(db.String(30), nullable=False)
    provider = db.Column(db.String(60), default="local", nullable=False)
    status = db.Column(db.String(20), default="queued", nullable=False)
    prompt_summary = db.Column(db.String(300), default="", nullable=False)
    result_file_id = db.Column(db.Integer, db.ForeignKey("design_file.id", ondelete="SET NULL"), nullable=True)
    error_message = db.Column(db.String(300), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))
    completed_at = db.Column(db.DateTime, nullable=True)

    project = db.relationship(
        "Project",
        backref=db.backref(
            "visualization_jobs", lazy=True, cascade="all, delete-orphan", order_by="VisualizationJob.id.desc()"
        ),
    )


class VastuAssessment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id", ondelete="CASCADE"), nullable=False, index=True)
    site_survey_id = db.Column(db.Integer, db.ForeignKey("site_survey.id", ondelete="SET NULL"), nullable=True)
    model_version_id = db.Column(
        db.Integer, db.ForeignKey("building_model_version.id", ondelete="SET NULL"), nullable=True
    )
    tradition = db.Column(db.String(40), default="classical_indian", nullable=False)
    zone_resolution = db.Column(db.Integer, default=16, nullable=False)
    road_direction = db.Column(db.String(32), default="north", nullable=False)
    entrance_direction = db.Column(db.String(32), default="north", nullable=False)
    mandala_findings_json = db.Column(db.Text, default="{}", nullable=False)
    conflicts_json = db.Column(db.Text, default="[]", nullable=False)
    user_notes = db.Column(db.String(300), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    project = db.relationship(
        "Project",
        backref=db.backref("vastu_assessments", lazy=True, cascade="all, delete-orphan", order_by="VastuAssessment.id.desc()"),
    )


class BuildingServicesPlan(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("project.id", ondelete="CASCADE"), nullable=False, index=True)
    model_version_id = db.Column(
        db.Integer, db.ForeignKey("building_model_version.id", ondelete="SET NULL"), nullable=True
    )
    occupancy_count = db.Column(db.Integer, default=15, nullable=False)
    lpcd_rate = db.Column(db.Float, default=135.0, nullable=False)
    water_json = db.Column(db.Text, default="{}", nullable=False)
    electrical_json = db.Column(db.Text, default="{}", nullable=False)
    sewage_json = db.Column(db.Text, default="{}", nullable=False)
    stormwater_json = db.Column(db.Text, default="{}", nullable=False)
    assumptions_json = db.Column(db.Text, default="[]", nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))

    project = db.relationship(
        "Project",
        backref=db.backref(
            "building_services_plans",
            lazy=True,
            cascade="all, delete-orphan",
            order_by="BuildingServicesPlan.id.desc()",
        ),
    )


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def project_totals(project: Project) -> dict:
    return calculate_project_totals(project)


def measurement_summary(item: EstimateItem) -> dict:
    """Compute gross addition, deduction, and net quantity across an item's MB rows."""
    rows = list(item.measurement_rows)
    if not rows:
        return {
            "row_count": 0,
            "gross": round(float(item.quantity or 0.0), 4),
            "deduction": 0.0,
            "net": round(float(item.quantity or 0.0), 4),
        }
    gross = round(sum(float(r.computed_quantity or 0.0) for r in rows if not r.is_deduction), 4)
    ded = round(sum(abs(float(r.computed_quantity or 0.0)) for r in rows if r.is_deduction), 4)
    net = round(gross - ded, 4)
    return {"row_count": len(rows), "gross": gross, "deduction": ded, "net": net}


def sync_item_from_measurement_rows(item: EstimateItem) -> None:
    """Synchronize EstimateItem.quantity and amount from its MeasurementRow children."""
    summary = measurement_summary(item)
    if summary["row_count"] == 0:
        item.measurement_method = "Direct / Single"
        item.formula_summary = ""
        item.amount = round(float(item.quantity or 0.0) * float(item.rate or 0.0), 2)
        return

    if summary["net"] < 0:
        raise ValueError(
            f"Total deductions ({summary['deduction']:.3f} {item.unit}) exceed gross quantity "
            f"({summary['gross']:.3f} {item.unit})."
        )
    item.quantity = summary["net"]
    item.amount = round(summary["net"] * float(item.rate or 0.0), 2)
    item.measurement_method = "Measurement Book"
    item.nos = None
    item.length = None
    item.breadth = None
    item.depth = None
    if summary["deduction"] > 0:
        item.formula_summary = (
            f"Gross {summary['gross']:.3f} − Ded {summary['deduction']:.3f} = {summary['net']:.3f} {item.unit}"
        )
    else:
        item.formula_summary = f"{summary['row_count']} MB row(s) = {summary['net']:.3f} {item.unit}"


def ensure_project_resource_rates(project: Project) -> dict[str, ProjectResourceRate]:
    """Ensure the project has editable resource rate entries (seeded with clearly labelled demo rates)."""
    rows = ProjectResourceRate.query.filter_by(project_id=project.id).all()
    existing = {r.resource_key: r for r in rows}
    created = False
    for entry in DEMO_RESOURCE_CATALOG:
        key = entry["resource_key"]
        if key not in existing:
            rec = ProjectResourceRate(
                project_id=project.id,
                resource_key=key,
                resource_name=entry["resource_name"],
                resource_type=entry["resource_type"],
                unit=entry["unit"],
                local_rate=entry["demo_local_rate"],
                sor_rate=entry["demo_sor_rate"],
                sor_reference=entry["sor_reference"],
                is_demo_rate=True,
            )
            db.session.add(rec)
            existing[key] = rec
            created = True
    if created:
        db.session.flush()
        db.session.expire(project, ["resource_rates"])
    return existing


def recalculate_rate_analysis(ra: RateAnalysis) -> dict:
    """Recompute component effective quantities, costs, indirects, and sync BOQ item rate if enabled."""
    comp_dicts = []
    for comp in ra.components:
        comp.effective_coefficient = round(
            float(comp.base_coefficient or 0.0) * (1.0 + float(comp.wastage_pct or 0.0) / 100.0), 4
        )
        unit_rate = float(comp.sor_rate if ra.rate_source == "sor" else comp.local_rate)
        comp.active_amount = round(comp.effective_coefficient * unit_rate, 2)
        comp_dicts.append(
            {
                "resource_key": comp.resource_key,
                "resource_name": comp.resource_name,
                "resource_type": comp.resource_type,
                "unit": comp.unit,
                "base_coefficient": comp.base_coefficient,
                "wastage_pct": comp.wastage_pct,
                "local_rate": comp.local_rate,
                "sor_rate": comp.sor_rate,
                "formula_note": comp.formula_note,
            }
        )

    dual = compute_dual_rate_analysis(
        comp_dicts,
        rate_source=ra.rate_source,
        transport_pct=ra.transport_pct,
        other_charges_pct=ra.other_charges_pct,
        overhead_pct=ra.overhead_pct,
        profit_pct=ra.profit_pct,
        tax_pct=ra.tax_pct,
    )
    active = dual["active"]
    ra.material_cost = active["material_cost"]
    ra.labour_cost = active["labour_cost"]
    ra.equipment_cost = active["equipment_cost"]
    ra.direct_cost = active["direct_cost"]
    ra.transport_cost = active["transport_cost"]
    ra.other_charges = active["other_charges"]
    ra.overheads = active["overheads"]
    ra.contractor_profit = active["contractor_profit"]
    ra.tax_amount = active["tax_amount"]
    ra.computed_unit_rate = active["computed_unit_rate"]

    if ra.sync_to_boq and ra.item is not None:
        ra.item.rate = ra.computed_unit_rate
        ra.item.amount = round(float(ra.item.quantity or 0.0) * float(ra.item.rate or 0.0), 2)

    return dual


def apply_rate_template_to_item(
    item: EstimateItem,
    template_key: str,
    rate_source: str = "local",
    overhead_pct: float = 0.0,
    profit_pct: float = 0.0,
    tax_pct: float = 0.0,
) -> RateAnalysis:
    """Create or replace an EstimateItem's RateAnalysis from a standard template using project resource rates."""
    if template_key not in RATE_TEMPLATES:
        raise ValueError("Selected rate analysis template was not found.")
    if rate_source not in ALLOWED_RATE_SOURCES:
        raise ValueError("Rate source must be 'local' or 'sor'.")

    tpl = RATE_TEMPLATES[template_key]
    resource_map = ensure_project_resource_rates(item.project)

    if item.rate_analysis is None:
        ra = RateAnalysis(item_id=item.id)
        db.session.add(ra)
        db.session.flush()
    else:
        ra = item.rate_analysis
        for old_comp in list(ra.components):
            db.session.delete(old_comp)
        db.session.flush()

    ra.template_key = template_key
    ra.template_name = tpl["name"]
    ra.basis_unit = tpl["unit"]
    ra.rate_source = rate_source
    ra.transport_pct = tpl["transport_pct"]
    ra.other_charges_pct = tpl["other_charges_pct"]
    ra.overhead_pct = overhead_pct
    ra.profit_pct = profit_pct
    ra.tax_pct = tax_pct
    ra.sync_to_boq = True

    for spec in tpl["components"]:
        rkey = spec["resource_key"]
        res = resource_map.get(rkey)
        if res is None:
            meta = DEMO_CATALOG_BY_KEY[rkey]
            rname, rtype, runit = meta["resource_name"], meta["resource_type"], meta["unit"]
            lrate, srate = meta["demo_local_rate"], meta["demo_sor_rate"]
        else:
            rname, rtype, runit = res.resource_name, res.resource_type, res.unit
            lrate, srate = res.local_rate, res.sor_rate

        base_c = float(spec["base_coefficient"])
        wastage = float(spec["wastage_pct"])
        eff_c = round(base_c * (1.0 + wastage / 100.0), 4)
        db.session.add(
            RateAnalysisComponent(
                rate_analysis_id=ra.id,
                resource_key=rkey,
                resource_name=rname,
                resource_type=rtype,
                unit=runit,
                formula_note=spec["formula_note"],
                base_coefficient=base_c,
                wastage_pct=wastage,
                effective_coefficient=eff_c,
                local_rate=lrate,
                sor_rate=srate,
                active_amount=round(eff_c * (srate if rate_source == "sor" else lrate), 2),
            )
        )

    db.session.flush()
    recalculate_rate_analysis(ra)
    return ra


ALLOWED_MIGRATION_TABLES = {
    "user",
    "project",
    "estimate_item",
    "measurement_row",
    "ai_interaction_log",
    "project_resource_rate",
    "rate_analysis",
    "site_survey",
    "vastu_assessment",
    "building_services_plan",
}


def _safe_excel_row(row_values) -> list:
    return [sanitize_excel_cell(val) for val in row_values]


def _build_boq_charts(abstract: dict) -> tuple[str, str]:
    sec_chart = json.dumps(
        {
            "type": "hbar",
            "title": "Work-Section Cost Distribution",
            "items": [{"label": s["name"], "value": round(float(s["subtotal"]), 2)} for s in abstract["sections"]],
        }
    )
    cat_chart = json.dumps(
        {
            "type": "hbar",
            "title": "Top BOQ Categories",
            "items": [{"label": c["category"], "value": round(float(c["amount"]), 2)} for c in abstract["category_rows"][:7]],
        }
    )
    return sec_chart, cat_chart


def _build_resources_chart(aggregated: dict) -> str:
    s = aggregated["summary"]
    return json.dumps(
        {
            "type": "grouped_bar",
            "title": "Local Market vs Sample SOR Cost Comparison",
            "categories": ["Materials", "Labour", "Equipment", "BOQ Analysed Total"],
            "series": [
                {
                    "name": "Local Market (INR)",
                    "color": "#183b56",
                    "values": [s["local_material_cost"], s["local_labour_cost"], s["local_equipment_cost"], s["boq_local_total"]],
                },
                {
                    "name": "SOR Rates (INR)",
                    "color": "#247ba0",
                    "values": [s["sor_material_cost"], s["sor_labour_cost"], s["sor_equipment_cost"], s["boq_sor_total"]],
                },
            ],
        }
    )


def _build_forecast_charts(ml_forecast: dict) -> tuple[str, str]:
    sens = ml_forecast["material_sensitivity"]
    sens_chart = json.dumps(
        {
            "type": "line_sensitivity",
            "title": "Material Price Sensitivity (-15% to +20%)",
            "x_labels": [f"{r['pct_change']:+d}%" for r in sens],
            "series": [
                {"name": "Cement Shift Only", "color": "#247ba0", "values": [r["cement_only_total"] for r in sens]},
                {"name": "Steel Shift Only", "color": "#c98200", "values": [r["steel_only_total"] for r in sens]},
                {"name": "Cement + Steel Combined", "color": "#183b56", "values": [r["both_materials_total"] for r in sens]},
            ],
        }
    )
    metrics = ml_forecast["model_metrics"]
    model_chart = json.dumps(
        {
            "type": "grouped_bar",
            "title": "ML Hold-Out Error Comparison (Lower MAE/RMSE is better)",
            "categories": [m["model_name"] for m in metrics],
            "series": [
                {"name": "Hold-Out MAE (INR)", "color": "#2b908f", "values": [m["test_mae"] for m in metrics]},
                {"name": "Hold-Out RMSE (INR)", "color": "#183b56", "values": [m["test_rmse"] for m in metrics]},
            ],
        }
    )
    return sens_chart, model_chart


def _migrate_table_columns(conn, table_name: str, migrations: dict[str, str]) -> None:
    if table_name not in ALLOWED_MIGRATION_TABLES:
        raise ValueError(f"Unsupported migration table: {table_name}")
    existing_cols = {
        row[1] for row in conn.execute(text(f'PRAGMA table_info("{table_name}")')).fetchall()
    }
    for col, ddl in migrations.items():
        if col not in existing_cols:
            conn.execute(text(ddl))


def ensure_schema() -> None:
    """Create missing tables and non-destructively migrate legacy SQLite databases."""
    db.create_all()

    with db.engine.begin() as conn:
        _migrate_table_columns(
            conn,
            "user",
            {
                "full_name": "ALTER TABLE \"user\" ADD COLUMN full_name VARCHAR(120) NOT NULL DEFAULT ''",
                "phone": "ALTER TABLE \"user\" ADD COLUMN phone VARCHAR(30) NOT NULL DEFAULT ''",
                "organization": "ALTER TABLE \"user\" ADD COLUMN organization VARCHAR(140) NOT NULL DEFAULT ''",
                "designation": "ALTER TABLE \"user\" ADD COLUMN designation VARCHAR(100) NOT NULL DEFAULT ''",
                "license_id": "ALTER TABLE \"user\" ADD COLUMN license_id VARCHAR(80) NOT NULL DEFAULT ''",
                "location": "ALTER TABLE \"user\" ADD COLUMN location VARCHAR(120) NOT NULL DEFAULT ''",
                "bio": "ALTER TABLE \"user\" ADD COLUMN bio VARCHAR(300) NOT NULL DEFAULT ''",
                "updated_at": 'ALTER TABLE "user" ADD COLUMN updated_at DATETIME',
            },
        )
        _migrate_table_columns(
            conn,
            "project",
            {
                "owner_id": "ALTER TABLE project ADD COLUMN owner_id INTEGER",
                "is_demo": "ALTER TABLE project ADD COLUMN is_demo BOOLEAN NOT NULL DEFAULT 0",
                "total_built_up_area": "ALTER TABLE project ADD COLUMN total_built_up_area FLOAT",
                "active_design_version_id": "ALTER TABLE project ADD COLUMN active_design_version_id INTEGER",
                "contingency_pct": "ALTER TABLE project ADD COLUMN contingency_pct FLOAT NOT NULL DEFAULT 3.0",
                "overhead_pct": "ALTER TABLE project ADD COLUMN overhead_pct FLOAT NOT NULL DEFAULT 5.0",
                "contractor_profit_pct": "ALTER TABLE project ADD COLUMN contractor_profit_pct FLOAT NOT NULL DEFAULT 0.0",
                "gst_pct": "ALTER TABLE project ADD COLUMN gst_pct FLOAT NOT NULL DEFAULT 0.0",
                "created_at": "ALTER TABLE project ADD COLUMN created_at DATETIME",
                "updated_at": "ALTER TABLE project ADD COLUMN updated_at DATETIME",
            },
        )
        conn.execute(
            text(
                "UPDATE project SET is_demo = 1 "
                "WHERE owner_id IS NULL AND is_demo = 0 AND name LIKE '%Demo%'"
            )
        )
        _migrate_table_columns(
            conn,
            "ai_interaction_log",
            {
                "user_id": "ALTER TABLE ai_interaction_log ADD COLUMN user_id INTEGER",
            },
        )
        conn.execute(
            text(
                "UPDATE project "
                "SET total_built_up_area = ROUND(COALESCE(built_up_area, 0.0) * MAX(COALESCE(floors, 1), 1), 4) "
                "WHERE total_built_up_area IS NULL"
            )
        )

        _migrate_table_columns(
            conn,
            "estimate_item",
            {
                "work_section": "ALTER TABLE estimate_item ADD COLUMN work_section VARCHAR(40)",
                "item_type": "ALTER TABLE estimate_item ADD COLUMN item_type VARCHAR(30) NOT NULL DEFAULT 'Measured'",
                "nos": "ALTER TABLE estimate_item ADD COLUMN nos FLOAT",
                "length": "ALTER TABLE estimate_item ADD COLUMN length FLOAT",
                "breadth": "ALTER TABLE estimate_item ADD COLUMN breadth FLOAT",
                "depth": "ALTER TABLE estimate_item ADD COLUMN depth FLOAT",
                "measurement_notes": "ALTER TABLE estimate_item ADD COLUMN measurement_notes VARCHAR(250) DEFAULT ''",
                "measurement_method": "ALTER TABLE estimate_item ADD COLUMN measurement_method VARCHAR(60) NOT NULL DEFAULT 'Direct / Single'",
                "formula_summary": "ALTER TABLE estimate_item ADD COLUMN formula_summary VARCHAR(300) DEFAULT ''",
            },
        )
        conn.execute(
            text(
                "UPDATE estimate_item SET item_type = 'Measured' "
                "WHERE item_type IS NULL OR TRIM(item_type) = ''"
            )
        )
        rows_need_sec = conn.execute(
            text(
                "SELECT id, category, description, item_type FROM estimate_item "
                "WHERE work_section IS NULL OR TRIM(work_section) = ''"
            )
        ).fetchall()
        for rid, rcat, rdesc, rtype in rows_need_sec:
            inferred = infer_work_section(rcat or "", rdesc or "", rtype or "Measured")
            conn.execute(
                text("UPDATE estimate_item SET work_section = :sec WHERE id = :id"),
                {"sec": inferred, "id": rid},
            )

        _migrate_table_columns(
            conn,
            "measurement_row",
            {
                "created_at": "ALTER TABLE measurement_row ADD COLUMN created_at DATETIME",
            },
        )
        _migrate_table_columns(
            conn,
            "project_resource_rate",
            {
                "rate_source_label": "ALTER TABLE project_resource_rate ADD COLUMN rate_source_label VARCHAR(140) NOT NULL DEFAULT 'Demo Placeholder (Enter Local/AP SOR)'",
                "rate_edition_date": "ALTER TABLE project_resource_rate ADD COLUMN rate_edition_date VARCHAR(30) NOT NULL DEFAULT ''",
                "quotation_ref": "ALTER TABLE project_resource_rate ADD COLUMN quotation_ref VARCHAR(120) NOT NULL DEFAULT ''",
            },
        )
        _migrate_table_columns(
            conn,
            "rate_analysis",
            {
                "rate_source_label": "ALTER TABLE rate_analysis ADD COLUMN rate_source_label VARCHAR(140) NOT NULL DEFAULT 'Demo / User Rate'",
                "rate_edition_date": "ALTER TABLE rate_analysis ADD COLUMN rate_edition_date VARCHAR(30) NOT NULL DEFAULT ''",
            },
        )
        _migrate_table_columns(
            conn,
            "site_survey",
            {
                "plot_shape": "ALTER TABLE site_survey ADD COLUMN plot_shape VARCHAR(30) NOT NULL DEFAULT 'rectangular'",
                "display_unit": "ALTER TABLE site_survey ADD COLUMN display_unit VARCHAR(10) NOT NULL DEFAULT 'ft'",
                "custom_plot_area_m2": "ALTER TABLE site_survey ADD COLUMN custom_plot_area_m2 FLOAT",
                "road_direction": "ALTER TABLE site_survey ADD COLUMN road_direction VARCHAR(32) NOT NULL DEFAULT 'north'",
                "secondary_road_width_m": "ALTER TABLE site_survey ADD COLUMN secondary_road_width_m FLOAT",
                "soil_bearing_kpa": "ALTER TABLE site_survey ADD COLUMN soil_bearing_kpa FLOAT",
                "site_slope": "ALTER TABLE site_survey ADD COLUMN site_slope VARCHAR(60) NOT NULL DEFAULT 'flat'",
                "groundwater_depth_m": "ALTER TABLE site_survey ADD COLUMN groundwater_depth_m FLOAT",
                "seepage_observed": "ALTER TABLE site_survey ADD COLUMN seepage_observed BOOLEAN NOT NULL DEFAULT 0",
                "seepage_notes": "ALTER TABLE site_survey ADD COLUMN seepage_notes VARCHAR(250) NOT NULL DEFAULT ''",
                "existing_utilities": "ALTER TABLE site_survey ADD COLUMN existing_utilities VARCHAR(250) NOT NULL DEFAULT ''",
                "jurisdiction_authority": "ALTER TABLE site_survey ADD COLUMN jurisdiction_authority VARCHAR(120) NOT NULL DEFAULT ''",
                "setback_left_m": "ALTER TABLE site_survey ADD COLUMN setback_left_m FLOAT",
                "setback_right_m": "ALTER TABLE site_survey ADD COLUMN setback_right_m FLOAT",
                "max_ground_coverage_pct": "ALTER TABLE site_survey ADD COLUMN max_ground_coverage_pct FLOAT NOT NULL DEFAULT 60.0",
                "max_far": "ALTER TABLE site_survey ADD COLUMN max_far FLOAT NOT NULL DEFAULT 2.0",
                "proposed_ground_footprint_m2": "ALTER TABLE site_survey ADD COLUMN proposed_ground_footprint_m2 FLOAT",
                "program_json": "ALTER TABLE site_survey ADD COLUMN program_json TEXT NOT NULL DEFAULT '{}'",
                "site_metrics_json": "ALTER TABLE site_survey ADD COLUMN site_metrics_json TEXT NOT NULL DEFAULT '{}'",
            },
        )


def _extract_project_fields(form_data) -> dict:
    name = (form_data.get("name") or "").strip()
    if not name:
        raise ValueError("Project name is required.")
    if len(name) > 160:
        raise ValueError("Project name must not exceed 160 characters.")

    building_type = (form_data.get("building_type") or "Residential").strip()
    if building_type not in ALLOWED_BUILDING_TYPES:
        allowed = ", ".join(ALLOWED_BUILDING_TYPES)
        raise ValueError(f"Building type must be one of: {allowed}.")

    floors = safe_int(form_data.get("floors"), "Number of floors", min_value=1, max_value=200)
    location = (form_data.get("location") or "").strip()
    if len(location) > 160:
        raise ValueError("Location must not exceed 160 characters.")

    area_per_floor = safe_float(
        form_data.get("built_up_area"),
        "Built-up area per floor (m²)",
        min_value=0.0,
        max_value=1_000_000.0,
    )
    contingency_pct = safe_percentage(form_data.get("contingency_pct"), "Contingency (%)", default=3.0)
    overhead_pct = safe_percentage(form_data.get("overhead_pct"), "Overheads (%)", default=5.0)
    contractor_profit_pct = safe_percentage(
        form_data.get("contractor_profit_pct"), "Contractor profit (%)", default=10.0
    )
    gst_pct = safe_percentage(form_data.get("gst_pct"), "GST (%)", default=18.0)

    return {
        "name": name,
        "building_type": building_type,
        "floors": floors,
        "location": location,
        "built_up_area": area_per_floor,
        "total_built_up_area": calculate_total_built_up_area(area_per_floor, floors),
        "contingency_pct": contingency_pct,
        "overhead_pct": overhead_pct,
        "contractor_profit_pct": contractor_profit_pct,
        "gst_pct": gst_pct,
    }


def _extract_item_fields(form_data) -> dict:
    description = (form_data.get("description") or "").strip()
    if not description:
        raise ValueError("Item description is required.")
    if len(description) > 200:
        raise ValueError("Item description must not exceed 200 characters.")

    item_type = normalize_item_type(form_data.get("item_type"))
    category = (form_data.get("category") or "General").strip() or "General"
    if len(category) > 80:
        raise ValueError("Category must not exceed 80 characters.")
    raw_section = (form_data.get("work_section") or "").strip()
    work_section = (
        raw_section if raw_section in ALLOWED_WORK_SECTIONS else infer_work_section(category, description, item_type)
    )

    default_unit = "LS" if item_type == "Lump-Sum" else "m3"
    unit = (form_data.get("unit") or default_unit).strip() or default_unit
    if len(unit) > 30:
        raise ValueError("Unit must not exceed 30 characters.")

    measurement_notes = (form_data.get("measurement_notes") or "").strip()
    if len(measurement_notes) > 250:
        raise ValueError("Measurement notes must not exceed 250 characters.")

    quantity, nos, length, breadth, depth = compute_item_quantity(
        item_type=item_type,
        direct_quantity=form_data.get("quantity"),
        nos=form_data.get("nos"),
        length=form_data.get("length"),
        breadth=form_data.get("breadth"),
        depth=form_data.get("depth"),
    )
    rate = safe_float(form_data.get("rate"), "Rate", min_value=0.0)
    amount = round(quantity * rate, 2)

    return {
        "description": description,
        "category": category,
        "work_section": work_section,
        "item_type": item_type,
        "unit": unit,
        "nos": nos,
        "length": length,
        "breadth": breadth,
        "depth": depth,
        "measurement_notes": measurement_notes,
        "quantity": quantity,
        "rate": rate,
        "amount": amount,
    }


def _parse_openings_from_form(form_data) -> list[dict]:
    labels = form_data.getlist("opening_label[]") if hasattr(form_data, "getlist") else []
    nos_list = form_data.getlist("opening_nos[]") if hasattr(form_data, "getlist") else []
    widths = form_data.getlist("opening_width[]") if hasattr(form_data, "getlist") else []
    heights = form_data.getlist("opening_height[]") if hasattr(form_data, "getlist") else []
    total = max(len(labels), len(nos_list), len(widths), len(heights))
    openings = []
    for idx in range(total):
        openings.append(
            {
                "label": labels[idx] if idx < len(labels) else f"Opening #{idx + 1}",
                "nos": nos_list[idx] if idx < len(nos_list) else "1",
                "width": widths[idx] if idx < len(widths) else "",
                "height": heights[idx] if idx < len(heights) else "",
            }
        )
    return openings


def _run_activity_from_form(activity_key: str, form_data) -> dict:
    if activity_key not in ACTIVITIES:
        raise ValueError("Unsupported construction activity selected.")

    openings = _parse_openings_from_form(form_data)
    g = form_data.get

    if activity_key == "site_clearance":
        return calculate_site_clearance(
            nos=g("nos", "1"),
            length=g("length"),
            breadth=g("breadth"),
            extra_margin=g("extra_margin", "0"),
        )
    if activity_key == "earthwork_excavation":
        return calculate_earthwork_excavation(
            g("method", "standard"),
            nos=g("nos", "1"),
            length=g("length"),
            breadth=g("breadth"),
            depth=g("depth"),
            trench_width=g("trench_width"),
            n_long=g("n_long", "0"),
            long_cc=g("long_cc"),
            n_short=g("n_short", "0"),
            short_cc=g("short_cc"),
            total_centre_length=g("total_centre_length"),
            t_junctions=g("t_junctions", "0"),
            cross_junctions=g("cross_junctions", "0"),
        )
    if activity_key == "pcc":
        return calculate_pcc(
            g("method", "standard"),
            nos=g("nos", "1"),
            length=g("length"),
            breadth=g("breadth"),
            thickness=g("thickness"),
            trench_width=g("trench_width"),
            n_long=g("n_long", "0"),
            long_cc=g("long_cc"),
            n_short=g("n_short", "0"),
            short_cc=g("short_cc"),
            total_centre_length=g("total_centre_length"),
            t_junctions=g("t_junctions", "0"),
            cross_junctions=g("cross_junctions", "0"),
        )
    if activity_key == "rcc_footings":
        return calculate_rcc_footings(
            g("mode", "rectangular"),
            nos=g("nos", "1"),
            length=g("length"),
            breadth=g("breadth"),
            depth=g("depth"),
            top_length=g("top_length"),
            top_breadth=g("top_breadth"),
            slope_depth=g("slope_depth"),
        )
    if activity_key == "rcc_columns":
        return calculate_rcc_columns(
            g("shape", "rectangular"),
            nos=g("nos", "1"),
            breadth=g("breadth"),
            depth=g("depth"),
            height=g("height"),
            diameter=g("diameter"),
        )
    if activity_key == "rcc_beams":
        return calculate_rcc_beams(
            nos=g("nos", "1"),
            clear_span=g("clear_span"),
            breadth=g("breadth"),
            rib_depth=g("rib_depth"),
        )
    if activity_key == "rcc_slabs":
        return calculate_rcc_slabs(
            nos=g("nos", "1"),
            length=g("length"),
            breadth=g("breadth"),
            thickness=g("thickness"),
            cutouts=openings,
        )
    if activity_key == "reinforcement":
        return calculate_reinforcement(
            g("mode", "bar_length"),
            nos=g("nos", "1"),
            diameter_mm=g("diameter_mm"),
            bar_length_m=g("bar_length_m"),
            rcc_volume_m3=g("rcc_volume_m3"),
            steel_kg_per_m3=g("steel_kg_per_m3"),
        )
    if activity_key == "brick_masonry":
        return calculate_brick_masonry(
            g("method", "standard"),
            nos=g("nos", "1"),
            length=g("length"),
            wall_thickness=g("wall_thickness"),
            height=g("height"),
            n_long=g("n_long", "0"),
            long_cc=g("long_cc"),
            n_short=g("n_short", "0"),
            short_cc=g("short_cc"),
            total_centre_length=g("total_centre_length"),
            t_junctions=g("t_junctions", "0"),
            cross_junctions=g("cross_junctions", "0"),
            openings=openings,
        )
    if activity_key == "plastering":
        return calculate_plastering(
            wall_nos=g("wall_nos", "1"),
            wall_length=g("wall_length"),
            wall_height=g("wall_height"),
            faces=g("faces", "2"),
            ceiling_nos=g("ceiling_nos", "0"),
            ceiling_length=g("ceiling_length"),
            ceiling_breadth=g("ceiling_breadth"),
            deduction_mode=g("deduction_mode", "is1200"),
            reveal_width=g("reveal_width", "0"),
            frame_full_wall=bool(g("frame_full_wall")),
            openings=openings,
        )
    if activity_key == "flooring":
        return calculate_flooring(
            g("mode", "floor_area"),
            nos=g("nos", "1"),
            length=g("length"),
            breadth=g("breadth"),
            deduct_area=g("deduct_area", "0"),
            door_deduction_width=g("door_deduction_width", "0"),
            skirting_height=g("skirting_height"),
        )
    if activity_key == "painting":
        return calculate_painting(
            g("mode", "wall_ceiling"),
            nos=g("nos", "1"),
            length=g("length"),
            height=g("height"),
            faces=g("faces", "1"),
            factor=g("factor", "1.0"),
            deduction_mode=g("deduction_mode", "is1200"),
            openings=openings,
        )
    return calculate_doors_windows(
        g("mode", "shutter_area"),
        nos=g("nos", "1"),
        width=g("width"),
        height=g("height"),
        frame_width=g("frame_width"),
        frame_thickness=g("frame_thickness"),
        horn_allowance=g("horn_allowance", "0"),
        include_sill=bool(g("include_sill")),
    )


def _parse_excel_header(header_row) -> dict[str, int]:
    aliases = {
        "description": "description",
        "item description": "description",
        "particulars": "description",
        "category": "category",
        "item type": "item_type",
        "type": "item_type",
        "unit": "unit",
        "nos": "nos",
        "no": "nos",
        "no.": "nos",
        "length": "length",
        "l": "length",
        "breadth": "breadth",
        "width": "breadth",
        "b": "breadth",
        "depth": "depth",
        "height": "depth",
        "d": "depth",
        "quantity": "quantity",
        "qty": "quantity",
        "rate": "rate",
        "rate (inr)": "rate",
        "measurement notes": "measurement_notes",
        "notes": "measurement_notes",
    }
    col_map: dict[str, int] = {}
    for idx, cell_value in enumerate(header_row or []):
        if cell_value is None:
            continue
        normalized = str(cell_value).strip().lower()
        canonical = aliases.get(normalized)
        if canonical and canonical not in col_map:
            col_map[canonical] = idx
    return col_map


def create_app(test_config: dict | None = None) -> Flask:
    dotenv_file = BASE_DIR / ".env"
    if dotenv_file.exists():
        load_dotenv(dotenv_path=dotenv_file, override=False)

    application = Flask(__name__)
    data_dir = Path(os.environ["DATA_DIR"]) if os.environ.get("DATA_DIR") else BASE_DIR
    data_dir.mkdir(parents=True, exist_ok=True)
    db_uri = (os.environ.get("DATABASE_URL") or "").strip()
    if db_uri.startswith("postgres://"):
        db_uri = db_uri.replace("postgres://", "postgresql://", 1)
    if not db_uri:
        db_path = (
            Path(os.environ["SQLITE_DB_PATH"])
            if os.environ.get("SQLITE_DB_PATH")
            else (data_dir / "construction.db")
        )
        db_path.parent.mkdir(parents=True, exist_ok=True)
        db_uri = "sqlite:///" + str(db_path)

    upload_dir = (
        Path(os.environ["UPLOAD_DIR"])
        if os.environ.get("UPLOAD_DIR")
        else ((data_dir / "uploads") if os.environ.get("DATA_DIR") else (BASE_DIR / "uploads"))
    )
    is_testing = bool(test_config and test_config.get("TESTING"))
    is_https_prod = (
        os.environ.get("SESSION_COOKIE_SECURE", "").lower() in ("1", "true")
        or bool(os.environ.get("RAILWAY_ENVIRONMENT"))
    )

    application.config["SECRET_KEY"] = resolve_secret_key(data_dir, testing=is_testing)
    application.config["SQLALCHEMY_DATABASE_URI"] = db_uri
    application.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    application.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
    application.config["UPLOAD_DIR"] = upload_dir
    application.config["SESSION_COOKIE_HTTPONLY"] = True
    application.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    application.config["SESSION_COOKIE_NAME"] = "buildcost_session"
    application.config["SESSION_COOKIE_SECURE"] = is_https_prod
    application.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=60)
    application.config["WTF_CSRF_TIME_LIMIT"] = 3600
    application.config["PROPAGATE_EXCEPTIONS"] = bool(is_testing)

    if test_config:
        application.config.update(test_config)

    if not application.config.get("TESTING"):
        application.wsgi_app = ProxyFix(application.wsgi_app, x_for=1, x_proto=1, x_host=1)
    else:
        reset_endpoint_rate_limits()

    Path(application.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    design_upload_dir = Path(application.config["UPLOAD_DIR"]) / "design_studio"
    design_upload_dir.mkdir(parents=True, exist_ok=True)
    application.config["DESIGN_STUDIO_UPLOAD_DIR"] = design_upload_dir
    db.init_app(application)
    csrf = CSRFProtect(application)
    sec_logger = configure_security_logging(application)

    with application.app_context():
        ensure_schema()
        if (
            not test_config
            and not application.config.get("TESTING")
            and os.environ.get("AUTO_SEED_DEMO") == "1"
            and Project.query.count() == 0
        ):
            _seed_public_demo_project(Path(application.config["UPLOAD_DIR"]))

    def _get_gemini_runtime():
        cfg = application.config.get("GEMINI_CONFIG") or load_gemini_config()
        factory = application.config.get("GEMINI_CLIENT_FACTORY")
        today_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        usage_today = AIInteractionLog.query.filter_by(date_key=today_key).count()
        return cfg, factory, today_key, usage_today

    def _is_json_api_request() -> bool:
        return (
            request.is_json
            or request.headers.get("X-Requested-With") == "fetch"
            or request.path.endswith(
                (
                    "/assistant/ask",
                    "/assistant/extract",
                    "/assistant/approve-all",
                    "/assistant/dismiss-extraction",
                )
            )
        )

    def _is_safe_next_url(target: str | None) -> bool:
        if not target:
            return False
        t = target.strip()
        return t.startswith("/") and not t.startswith("//") and "\\" not in t

    @application.before_request
    def load_logged_in_user():
        g.current_user = None
        uid = session.get("user_id")
        if uid is None:
            return
        user = db.session.get(User, uid)
        if user is None or not user.is_active:
            session.clear()
            return
        g.current_user = user

    @application.after_request
    def add_security_headers(response):
        is_static = request.path.startswith("/static/")
        return apply_security_headers(response, cache_no_store=not is_static)

    @application.context_processor
    def inject_security_context():
        admin_exists = User.query.filter_by(role="admin").count() > 0
        has_public_demo = Project.query.filter_by(is_demo=True).first() is not None
        return {
            "current_user": getattr(g, "current_user", None),
            "admin_exists": admin_exists,
            "has_public_demo": has_public_demo,
        }

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if getattr(g, "current_user", None) is None:
                if _is_json_api_request():
                    return jsonify({"ok": False, "error_code": "AUTH_REQUIRED", "message": "Authentication required."}), 401
                flash("Please sign in to access this workspace.", "error")
                next_url = request.full_path.rstrip("?")
                return redirect(url_for("login", next=next_url))
            return view(*args, **kwargs)

        return wrapped

    def _log_audit(event_type: str, details: str = "", actor=None) -> None:
        user_obj = actor if actor is not None else getattr(g, "current_user", None)
        uid = getattr(user_obj, "id", None)
        uname = getattr(user_obj, "username", "") or ""
        ip_addr = get_client_ip() if has_request_context() else "cli-host"
        path = (request.path or "")[:180] if has_request_context() else "cli"
        record_security_event(
            db,
            SecurityEvent,
            event_type,
            actor_user_id=uid,
            actor_username=uname,
            ip_address=ip_addr,
            target_path=path,
            details=details,
        )

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = getattr(g, "current_user", None)
            if user is None:
                flash("Please sign in as Administrator.", "error")
                return redirect(url_for("login", next=request.path))
            if user.role != "admin":
                sec_logger.warning(
                    "ADMIN_ACCESS_DENIED user_id=%s ip=%s path=%s", user.id, get_client_ip(), request.path
                )
                _log_audit("ADMIN_ACCESS_DENIED", "Non-admin user attempted admin route", actor=user)
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    def _authorize_project(project: Project) -> Project:
        user = getattr(g, "current_user", None)
        if user is None:
            abort(401)
        if user.role == "admin":
            return project
        if project.owner_id is not None and project.owner_id == user.id:
            return project
        sec_logger.warning(
            "AUTHZ_DENIED user_id=%s project_id=%s ip=%s path=%s",
            user.id,
            project.id,
            get_client_ip(),
            request.path,
        )
        _log_audit("AUTHZ_DENIED", f"Denied access to project #{project.id}", actor=user)
        abort(403)

    def _get_authorized_project_or_404(project_id: int) -> Project:
        project = db.get_or_404(Project, project_id)
        return _authorize_project(project)

    @application.route("/health")
    def health_check():
        return jsonify({"status": "ok"}), 200

    @application.route("/favicon.ico")
    def favicon():
        icon_path = BASE_DIR / "static" / "favicon.svg"
        if icon_path.exists():
            return send_file(icon_path, mimetype="image/svg+xml")
        return ("", 204)

    @application.errorhandler(RequestEntityTooLarge)
    def handle_file_too_large(_err):
        flash("Uploaded file exceeds the 8 MB size limit.", "error")
        return redirect(request.referrer or url_for("index"))

    @application.errorhandler(CSRFError)
    def handle_csrf_error(_err):
        sec_logger.warning("CSRF_FAILED ip=%s path=%s", get_client_ip(), request.path)
        _log_audit("CSRF_FAILED", "Missing or invalid CSRF token")
        if _is_json_api_request():
            return jsonify({"ok": False, "error_code": "CSRF_FAILED", "message": "Invalid or missing CSRF token."}), 400
        return render_template(
            "error.html",
            code=400,
            title="Security Check Failed (CSRF)",
            message="Your form session expired or lacked a valid security token. Refresh the page and try again.",
        ), 400

    @application.errorhandler(403)
    def handle_forbidden(_err):
        if _is_json_api_request():
            return jsonify({"ok": False, "error_code": "FORBIDDEN", "message": "You do not have permission for this resource."}), 403
        return render_template(
            "error.html",
            code=403,
            title="Access Forbidden",
            message="You do not have permission to view or modify this resource.",
        ), 403

    @application.errorhandler(404)
    def handle_not_found(_err):
        if _is_json_api_request():
            return jsonify({"ok": False, "error_code": "NOT_FOUND", "message": "Requested resource not found."}), 404
        return render_template(
            "error.html",
            code=404,
            title="Page Not Found",
            message="The requested project or page does not exist.",
        ), 404

    @application.errorhandler(429)
    def handle_rate_limit(_err):
        if _is_json_api_request():
            return jsonify({"ok": False, "error_code": "RATE_LIMITED", "message": "Too many requests. Please wait and try again."}), 429
        return render_template(
            "error.html",
            code=429,
            title="Too Many Requests",
            message="Temporarily rate-limited for security. Please wait before retrying.",
        ), 429

    @application.errorhandler(500)
    def handle_server_error(err):
        sec_logger.error("INTERNAL_SERVER_ERROR path=%s err_type=%s", request.path, type(err).__name__)
        db.session.rollback()
        if _is_json_api_request():
            return jsonify({"ok": False, "error_code": "SERVER_ERROR", "message": "An unexpected internal error occurred."}), 500
        return render_template(
            "error.html",
            code=500,
            title="Unexpected Server Error",
            message="An internal error occurred while processing your request. No internal details were exposed.",
        ), 500

    # ---------- AUTHENTICATION, SINGLE-ADMIN SETUP & RBAC ----------

    def _replace_user_recovery_codes(user: User) -> list[str]:
        UserRecoveryCode.query.filter_by(user_id=user.id).delete()
        raw_codes = generate_recovery_codes()
        for raw_code in raw_codes:
            db.session.add(UserRecoveryCode(user_id=user.id, code_hash=hash_recovery_code(raw_code)))
        return raw_codes

    @application.route("/setup-admin", methods=["GET", "POST"])
    def setup_admin():
        if User.query.filter_by(role="admin").count() > 0:
            flash("Initial Admin account is already configured. This setup page is permanently locked.", "error")
            abort(403)

        if request.method == "POST":
            ip_addr = get_client_ip()
            allowed, wait_sec = check_endpoint_rate_limit(
                f"setup-admin:{ip_addr}",
                max_calls=10,
                window_seconds=300,
                db=db,
                RateLimitBucket=RateLimitBucket,
            )
            if not allowed:
                return render_template(
                    "setup_admin.html",
                    form_data=request.form,
                    error_msg=f"Too many attempts. Try again in {wait_sec}s.",
                ), 429

            try:
                username = validate_username(request.form.get("username", ""))
                email = validate_email(request.form.get("email", ""))
                pw = validate_password_strength(request.form.get("password", ""), username=username)
                confirm = request.form.get("confirm_password", "")
                if pw != confirm:
                    raise ValueError("Password and confirmation do not match.")
                if User.query.filter(db.func.lower(User.username) == username.lower()).first():
                    raise ValueError("That username is already taken.")
                if User.query.filter(db.func.lower(User.email) == email.lower()).first():
                    raise ValueError("That email is already registered.")
                if User.query.filter_by(role="admin").count() > 0:
                    abort(403)

                admin = User(
                    username=username,
                    email=email,
                    password_hash=hash_password(pw),
                    role="admin",
                    is_active=True,
                )
                db.session.add(admin)
                db.session.flush()
                # Claim any legacy unowned projects cleanly for the single admin
                Project.query.filter(Project.owner_id.is_(None)).update({"owner_id": admin.id})
                raw_codes = _replace_user_recovery_codes(admin)
                db.session.commit()

                session.clear()
                session["user_id"] = admin.id
                session["user_role"] = admin.role
                session["_new_recovery_codes"] = raw_codes
                session.permanent = True
                sec_logger.info("ADMIN_SETUP_COMPLETED admin_id=%s ip=%s", admin.id, ip_addr)
                _log_audit("ADMIN_SETUP_COMPLETED", "Single Administrator configured and setup locked", actor=admin)
                flash(f"Administrator account '{admin.username}' configured. Save your 6 emergency recovery codes shown below!", "success")
                return redirect(url_for("index"))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")
                return render_template("setup_admin.html", form_data=request.form)

        return render_template("setup_admin.html", form_data=None)

    @application.route("/register", methods=["GET", "POST"])
    def register():
        if getattr(g, "current_user", None) is not None:
            return redirect(url_for("index"))

        if request.method == "POST":
            ip_addr = get_client_ip()
            allowed, wait_sec = check_endpoint_rate_limit(
                f"register:{ip_addr}",
                max_calls=10,
                window_seconds=900,
                db=db,
                RateLimitBucket=RateLimitBucket,
            )
            if not allowed:
                flash(f"Too many registration attempts. Retry in {wait_sec} seconds.", "error")
                return render_template("register.html", form_data=request.form), 429

            try:
                username = validate_username(request.form.get("username", ""))
                email = validate_email(request.form.get("email", ""))
                pw = validate_password_strength(request.form.get("password", ""), username=username)
                confirm = request.form.get("confirm_password", "")
                if pw != confirm:
                    raise ValueError("Password and confirmation do not match.")
                if User.query.filter(db.func.lower(User.username) == username.lower()).first():
                    raise ValueError("That username is already registered.")
                if User.query.filter(db.func.lower(User.email) == email.lower()).first():
                    raise ValueError("That email address is already registered.")

                user = User(
                    username=username,
                    email=email,
                    password_hash=hash_password(pw),
                    role="user",  # Never allow role elevation during self-registration
                    is_active=True,
                )
                db.session.add(user)
                db.session.flush()
                raw_codes = _replace_user_recovery_codes(user)
                db.session.commit()

                session.clear()
                session["user_id"] = user.id
                session["user_role"] = user.role
                session["_new_recovery_codes"] = raw_codes
                session.permanent = True
                sec_logger.info("USER_REGISTERED user_id=%s ip=%s", user.id, ip_addr)
                _log_audit("USER_REGISTERED", f"New user registered: {user.username}", actor=user)
                flash(f"Account created! Welcome, {user.username}. Save your 6 emergency recovery codes below!", "success")
                return redirect(url_for("index"))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")
                return render_template("register.html", form_data=request.form)

        return render_template("register.html", form_data=None)

    @application.route("/login", methods=["GET", "POST"])
    def login():
        if getattr(g, "current_user", None) is not None:
            return redirect(url_for("index"))

        if request.method == "POST":
            username_raw = (request.form.get("username") or "").strip()
            password_raw = request.form.get("password") or ""
            ip_addr = get_client_ip()

            allowed, wait_sec = check_login_rate_limit(db, LoginAttempt, username_raw, ip_addr)
            if not allowed:
                sec_logger.warning("LOGIN_LOCKOUT ip=%s user=%s wait=%ss", ip_addr, username_raw[:40], wait_sec)
                _log_audit("LOGIN_LOCKOUT", f"Login locked for username={username_raw[:40]} wait={wait_sec}s")
                flash(
                    f"Too many failed login attempts. Temporarily locked for {max(1, (wait_sec + 59) // 60)} minute(s).",
                    "error",
                )
                return render_template("login.html", form_data={"username": username_raw}), 429

            user = User.query.filter(db.func.lower(User.username) == username_raw.lower()).first()
            if user is None or not user.is_active or not verify_password(user.password_hash, password_raw):
                record_failed_login(db, LoginAttempt, username_raw, ip_addr)
                sec_logger.warning("LOGIN_FAILED ip=%s user=%s", ip_addr, username_raw[:40])
                _log_audit("LOGIN_FAILED", f"Failed attempt for username={username_raw[:40]}")
                flash("Invalid username or password.", "error")
                return render_template("login.html", form_data={"username": username_raw}), 401

            clear_login_failures(db, LoginAttempt, username_raw, ip_addr)
            session.clear()
            session["user_id"] = user.id
            session["user_role"] = user.role
            session.permanent = True
            sec_logger.info("LOGIN_SUCCESS user_id=%s role=%s ip=%s", user.id, user.role, ip_addr)
            _log_audit("LOGIN_SUCCESS", f"Signed in role={user.role}", actor=user)

            next_url = request.args.get("next") or request.form.get("next")
            if _is_safe_next_url(next_url):
                return redirect(next_url)
            return redirect(url_for("index"))

        return render_template("login.html", form_data=None)

    @application.route("/logout", methods=["POST"])
    def logout():
        uid = session.get("user_id")
        session.clear()
        if uid is not None:
            sec_logger.info("LOGOUT user_id=%s ip=%s", uid, get_client_ip())
        flash("You have been signed out.", "success")
        return redirect(url_for("login"))

    def _build_profile_context(user: User) -> dict:
        owned_projects = Project.query.filter_by(owner_id=user.id).all()
        total_val = sum(project_totals(p)["grand_total"] for p in owned_projects)
        total_area = sum(project_totals(p)["total_built_up_area"] for p in owned_projects)
        unused_codes = UserRecoveryCode.query.filter_by(user_id=user.id, used_at=None).count()
        rec_fields = [
            ("full_name", "Full name"),
            ("designation", "Designation / title"),
            ("organization", "Organization / firm"),
            ("phone", "Contact phone"),
            ("location", "City / SOR region"),
            ("license_id", "Registration / ID"),
            ("bio", "Professional summary"),
        ]
        missing_fields = [lbl for col, lbl in rec_fields if not (getattr(user, col, "") or "").strip()]
        filled_count = len(rec_fields) - len(missing_fields)
        return {
            "project_count": len(owned_projects),
            "total_portfolio_value": total_val,
            "total_portfolio_area": total_area,
            "unused_codes": unused_codes,
            "completeness_pct": round(filled_count * 100 / len(rec_fields)),
            "missing_profile_fields": missing_fields,
        }

    @application.route("/account/profile", methods=["GET", "POST"])
    @login_required
    def account_profile():
        user = g.current_user
        ctx = _build_profile_context(user)

        if request.method == "POST":
            allowed, wait_sec = check_endpoint_rate_limit(
                f"profile-edit:{user.id}",
                max_calls=20,
                window_seconds=600,
                db=db,
                RateLimitBucket=RateLimitBucket,
            )
            if not allowed:
                flash(f"Too many profile updates. Wait {wait_sec}s.", "error")
                return render_template("profile.html", form_data=request.form, **ctx), 429

            old_username = user.username
            old_email = user.email
            cur_pw = request.form.get("current_password") or ""

            try:
                new_username = validate_username(request.form.get("username", ""))
                new_email = validate_email(request.form.get("email", ""))
                full_name = validate_profile_text(request.form.get("full_name", ""), "Full name", max_len=120)
                designation = validate_profile_text(request.form.get("designation", ""), "Designation", max_len=100)
                organization = validate_profile_text(request.form.get("organization", ""), "Organization", max_len=140)
                phone = validate_phone(request.form.get("phone", ""))
                location = validate_profile_text(request.form.get("location", ""), "City / SOR region", max_len=120)
                license_id = validate_profile_text(request.form.get("license_id", ""), "License / Roll ID", max_len=80)
                bio = validate_profile_text(request.form.get("bio", ""), "Professional bio", max_len=300, allow_newlines=True)

                username_changed = new_username != old_username
                email_changed = new_email.lower() != old_email.lower()
                if username_changed or email_changed:
                    if not cur_pw or not verify_password(user.password_hash, cur_pw):
                        _log_audit(
                            "PROFILE_IDENTITY_AUTH_FAILED",
                            f"Rejected username/email update without valid current password (user #{user.id})",
                            actor=user,
                        )
                        raise PermissionError(
                            "Enter your valid current password to change your username or registered email."
                        )

                if username_changed:
                    taken_u = User.query.filter(
                        db.func.lower(User.username) == new_username.lower(), User.id != user.id
                    ).first()
                    if taken_u:
                        raise ValueError("That username is already taken by another account.")

                if email_changed:
                    taken_e = User.query.filter(
                        db.func.lower(User.email) == new_email.lower(), User.id != user.id
                    ).first()
                    if taken_e:
                        raise ValueError("That email address is already registered to another account.")

                now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
                user.full_name = full_name
                user.designation = designation
                user.organization = organization
                user.phone = phone
                user.location = location
                user.license_id = license_id
                user.bio = bio
                user.username = new_username
                user.email = new_email
                user.updated_at = now_naive

                if email_changed:
                    PasswordResetToken.query.filter_by(user_id=user.id, used_at=None).update({"used_at": now_naive})

                db.session.commit()

                if username_changed or email_changed:
                    session.clear()
                    session["user_id"] = user.id
                    session["user_role"] = user.role
                    session.permanent = True

                if username_changed:
                    sec_logger.info("USERNAME_CHANGED user_id=%s ip=%s", user.id, get_client_ip())
                    _log_audit("USERNAME_CHANGED", f"Updated username '{old_username}' -> '{user.username}'", actor=user)
                if email_changed:
                    sec_logger.info("EMAIL_CHANGED user_id=%s ip=%s", user.id, get_client_ip())
                    _log_audit("EMAIL_CHANGED", f"Updated registered email for user #{user.id}", actor=user)
                _log_audit("PROFILE_UPDATED", f"Updated profile metadata for user #{user.id}", actor=user)

                if username_changed:
                    flash(f"Profile saved! Username updated to '{user.username}'.", "success")
                else:
                    flash("Your engineering profile details were updated.", "success")
                return redirect(url_for("account_profile"))
            except PermissionError as exc:
                db.session.rollback()
                flash(str(exc), "error")
                return render_template("profile.html", form_data=request.form, **ctx), 401
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")
                return render_template("profile.html", form_data=request.form, **ctx), 400

        return render_template("profile.html", form_data=None, **ctx)

    @application.route("/account/password", methods=["GET", "POST"])
    @login_required
    def change_password():
        user = g.current_user
        unused_codes = UserRecoveryCode.query.filter_by(user_id=user.id, used_at=None).count()
        generated_codes = session.pop("_new_recovery_codes", None)

        if request.method == "POST":
            allowed, wait_sec = check_endpoint_rate_limit(
                f"pw-change:{user.id}",
                max_calls=10,
                window_seconds=600,
                db=db,
                RateLimitBucket=RateLimitBucket,
            )
            if not allowed:
                flash(f"Too many password change attempts. Wait {wait_sec}s.", "error")
                return render_template(
                    "change_password.html",
                    unused_codes=unused_codes,
                    generated_codes=generated_codes,
                ), 429

            cur_pw = request.form.get("current_password") or ""
            new_pw = request.form.get("new_password") or ""
            confirm_pw = request.form.get("confirm_password") or ""
            try:
                if not verify_password(user.password_hash, cur_pw):
                    _log_audit("PASSWORD_CHANGE_FAILED", "Current password verification failed", actor=user)
                    raise ValueError("Current password is incorrect.")
                validate_password_strength(new_pw, username=user.username)
                if new_pw != confirm_pw:
                    raise ValueError("New password and confirmation do not match.")
                if new_pw == cur_pw:
                    raise ValueError("New password must differ from current password.")

                user.password_hash = hash_password(new_pw)
                now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
                PasswordResetToken.query.filter_by(user_id=user.id, used_at=None).update({"used_at": now_naive})
                db.session.commit()
                # Regenerate session cookie cleanly after credential change
                session.clear()
                session["user_id"] = user.id
                session["user_role"] = user.role
                session.permanent = True
                sec_logger.info("PASSWORD_CHANGED user_id=%s ip=%s", user.id, get_client_ip())
                _log_audit("PASSWORD_CHANGED", "Password updated cleanly", actor=user)
                flash("Your password was updated and your session was refreshed.", "success")
                return redirect(url_for("index"))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")
        return render_template(
            "change_password.html",
            unused_codes=unused_codes,
            generated_codes=generated_codes,
        )

    def _find_user_by_identifier(identifier: str) -> User | None:
        cleaned = (identifier or "").strip()
        if not cleaned:
            return None
        lowered = cleaned.lower()
        return User.query.filter(
            (db.func.lower(User.username) == lowered) | (db.func.lower(User.email) == lowered)
        ).first()

    def _clear_all_user_lockouts(user: User) -> None:
        uname = user.username.lower()
        uemail = (user.email or "").lower()
        LoginAttempt.query.filter(
            (LoginAttempt.key.like(f"user:{uname}:%"))
            | (LoginAttempt.key.like(f"user:recover:{uname}:%"))
            | (LoginAttempt.key.like(f"user:recover:{uemail}:%"))
        ).delete(synchronize_session=False)

    def _apply_password_reset(user: User, new_password: str) -> None:
        validate_password_strength(new_password, username=user.username)
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        user.password_hash = hash_password(new_password)
        PasswordResetToken.query.filter_by(user_id=user.id, used_at=None).update({"used_at": now_naive})
        _clear_all_user_lockouts(user)

    @application.route("/account/recovery-codes", methods=["POST"])
    @login_required
    def generate_account_recovery_codes():
        user = g.current_user
        allowed, wait_sec = check_endpoint_rate_limit(
            f"rec-codes:{user.id}",
            max_calls=8,
            window_seconds=600,
            db=db,
            RateLimitBucket=RateLimitBucket,
        )
        if not allowed:
            flash(f"Too many recovery-code requests. Wait {wait_sec}s.", "error")
            return redirect(url_for("change_password"))

        cur_pw = request.form.get("current_password") or ""
        if not verify_password(user.password_hash, cur_pw):
            _log_audit("RECOVERY_CODES_DENIED", "Current password check failed before code minting", actor=user)
            flash("Enter your current password to generate new emergency recovery codes.", "error")
            return redirect(url_for("change_password"))

        raw_codes = _replace_user_recovery_codes(user)
        db.session.commit()

        session["_new_recovery_codes"] = raw_codes
        sec_logger.info("RECOVERY_CODES_GENERATED user_id=%s ip=%s", user.id, get_client_ip())
        _log_audit("RECOVERY_CODES_GENERATED", f"Generated {len(raw_codes)} single-use hashed recovery codes", actor=user)
        flash("Generated 6 single-use recovery codes. Save or print them now — they will only be displayed once.", "success")
        return redirect(url_for("change_password"))

    @application.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if getattr(g, "current_user", None) is not None:
            return redirect(url_for("change_password"))

        smtp_enabled = is_smtp_configured()
        if request.method == "POST":
            mode = (request.form.get("mode") or "recovery_code").strip()
            identifier = (request.form.get("identifier") or "").strip()
            ip_addr = get_client_ip()
            rate_allowed, rate_wait = check_endpoint_rate_limit(
                f"forgot-pw:{ip_addr}",
                max_calls=12,
                window_seconds=900,
                db=db,
                RateLimitBucket=RateLimitBucket,
            )
            lock_allowed, lock_wait = check_login_rate_limit(
                db, LoginAttempt, f"recover:{identifier.lower()}", ip_addr
            )
            if not rate_allowed or not lock_allowed:
                wait_s = max(rate_wait, lock_wait)
                sec_logger.warning("PASSWORD_RESET_THROTTLED ip=%s user=%s", ip_addr, identifier[:40])
                _log_audit("PASSWORD_RESET_LOCKOUT", f"Recovery throttled for identifier={identifier[:40]}")
                flash(
                    f"Too many recovery attempts. Try again in {max(1, (wait_s + 59) // 60)} minute(s).",
                    "error",
                )
                return render_template("forgot_password.html", smtp_enabled=smtp_enabled, form_data=request.form), 429

            if mode in ("admin_request", "email") and not identifier:
                flash("Please enter your registered email or username first.", "error")
                return render_template("forgot_password.html", smtp_enabled=smtp_enabled, form_data=request.form), 400

            if mode == "admin_request":
                user = _find_user_by_identifier(identifier)
                if user is not None and user.is_active:
                    _log_audit(
                        "PASSWORD_RESET_REQUESTED",
                        f"User requested 15-minute reset verification from Admin (id=#{user.id})",
                        actor=user,
                    )
                session["_recovery_identifier"] = identifier[:160]
                session["_recovery_code_sent"] = False
                flash(
                    "If an active account matches that username or email, your reset verification request has been recorded for the Single Administrator.",
                    "success",
                )
                return redirect(url_for("forgot_password"))

            if mode == "email":
                user = _find_user_by_identifier(identifier)
                if not smtp_enabled:
                    flash(
                        "Cannot send email: SMTP email delivery is not configured yet on this server. "
                        "Configure SMTP_HOST, SMTP_PORT, SMTP_USER, and SMTP_PASSWORD in .env / Railway Variables, "
                        "or use a pre-saved Backup Code / Admin Reset Link.",
                        "error",
                    )
                    return render_template("forgot_password.html", smtp_enabled=smtp_enabled, form_data=request.form), 400

                if user is not None and user.is_active and user.email:
                    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
                    expires_at = now_naive + timedelta(seconds=RESET_TOKEN_TTL_SECONDS)
                    PasswordResetToken.query.filter_by(user_id=user.id, used_at=None).update({"used_at": now_naive})
                    raw_token, token_hash = generate_reset_token()
                    otp_code = generate_email_otp()
                    otp_hash = hash_email_otp(user.id, otp_code)
                    db.session.add(
                        PasswordResetToken(
                            user_id=user.id,
                            token_hash=token_hash,
                            issued_by_user_id=None,
                            expires_at=expires_at,
                        )
                    )
                    db.session.add(
                        PasswordResetToken(
                            user_id=user.id,
                            token_hash=otp_hash,
                            issued_by_user_id=None,
                            expires_at=expires_at,
                        )
                    )
                    db.session.commit()
                    reset_url = url_for("reset_password_token", token=raw_token, _external=True)
                    try:
                        send_password_reset_email(user.email, user.username, reset_url, otp_code=otp_code)
                        _log_audit("PASSWORD_RESET_EMAIL_SENT", f"Reset link & 6-digit OTP dispatched for user #{user.id}", actor=user)
                    except Exception:
                        sec_logger.warning("PASSWORD_RESET_EMAIL_ERROR user_id=%s", user.id)
                session["_recovery_identifier"] = identifier[:160]
                session["_recovery_code_sent"] = True
                flash(
                    "If an active account matching that email exists and SMTP mail is enabled, a 6-digit recovery code and 15-minute reset link have been sent.",
                    "success",
                )
                return redirect(url_for("forgot_password"))

            # Verify via either 12-char saved Backup Code OR 6-digit Email OTP code
            raw_code = request.form.get("recovery_code") or ""
            cleaned_code = normalize_recovery_code(raw_code)
            new_pw = request.form.get("new_password") or ""
            confirm_pw = request.form.get("confirm_password") or ""

            user = _find_user_by_identifier(identifier)
            matched_code = None
            matched_otp_token = None
            now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
            if user is not None and user.is_active:
                if len(cleaned_code) == 6 and cleaned_code.isdigit():
                    otp_rec = PasswordResetToken.query.filter_by(
                        user_id=user.id,
                        token_hash=hash_email_otp(user.id, cleaned_code),
                        used_at=None,
                    ).first()
                    if otp_rec is not None and otp_rec.expires_at > now_naive:
                        matched_otp_token = otp_rec
                else:
                    unused = UserRecoveryCode.query.filter_by(user_id=user.id, used_at=None).all()
                    for candidate in unused:
                        if verify_recovery_code(candidate.code_hash, raw_code):
                            matched_code = candidate
                            break

            if matched_code is None and matched_otp_token is None:
                record_failed_login(db, LoginAttempt, f"recover:{identifier.lower()}", ip_addr)
                sec_logger.warning("PASSWORD_RESET_FAILED ip=%s user=%s", ip_addr, identifier[:40])
                _log_audit("PASSWORD_RESET_FAILED", f"Failed recovery verification for identifier={identifier[:40]}")
                flash("Invalid username/email or recovery code.", "error")
                return render_template("forgot_password.html", smtp_enabled=smtp_enabled, form_data=request.form), 401

            try:
                if new_pw != confirm_pw:
                    raise ValueError("New password and confirmation do not match.")
                _apply_password_reset(user, new_pw)
                if matched_code is not None:
                    matched_code.used_at = now_naive
                    audit_evt = "PASSWORD_RESET_RECOVERY_CODE"
                    audit_msg = "Password reset verified with single-use backup code"
                else:
                    matched_otp_token.used_at = now_naive
                    audit_evt = "PASSWORD_RESET_EMAIL_OTP"
                    audit_msg = "Password reset verified with 6-digit email recovery code"
                db.session.commit()
                sec_logger.info("%s user_id=%s ip=%s", audit_evt, user.id, ip_addr)
                _log_audit(audit_evt, audit_msg, actor=user)
                flash("Identity verified with recovery code and password updated. Please sign in.", "success")
                return redirect(url_for("login"))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")
                return render_template("forgot_password.html", smtp_enabled=smtp_enabled, form_data=request.form), 400

        prefill_identifier = session.pop("_recovery_identifier", "")
        code_sent = bool(session.pop("_recovery_code_sent", False))
        return render_template(
            "forgot_password.html",
            smtp_enabled=smtp_enabled,
            form_data=None,
            prefill_identifier=prefill_identifier,
            code_sent=code_sent,
        )

    @application.route("/reset-password/<token>", methods=["GET", "POST"])
    def reset_password_token(token):
        ip_addr = get_client_ip()
        allowed, wait_sec = check_endpoint_rate_limit(
            f"reset-tok:{ip_addr}",
            max_calls=12,
            window_seconds=900,
            db=db,
            RateLimitBucket=RateLimitBucket,
        )
        if not allowed:
            flash(f"Too many password reset attempts. Retry in {wait_sec} seconds.", "error")
            return render_template("reset_password.html", token_valid=False, username=""), 429

        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        token_rec = PasswordResetToken.query.filter_by(token_hash=hash_reset_token(token)).first()
        user = token_rec.user if token_rec is not None else None
        is_valid = bool(
            token_rec is not None
            and token_rec.used_at is None
            and token_rec.expires_at > now_naive
            and user is not None
            and user.is_active
        )
        if not is_valid:
            _log_audit("PASSWORD_RESET_FAILED", "Invalid or expired reset link visited")
            return render_template("reset_password.html", token_valid=False, username=""), 400

        if request.method == "POST":
            new_pw = request.form.get("new_password") or ""
            confirm_pw = request.form.get("confirm_password") or ""
            try:
                if new_pw != confirm_pw:
                    raise ValueError("New password and confirmation do not match.")
                _apply_password_reset(user, new_pw)
                token_rec.used_at = now_naive
                db.session.commit()
                session.clear()
                sec_logger.info("PASSWORD_RESET_TOKEN_USED user_id=%s ip=%s", user.id, ip_addr)
                _log_audit("PASSWORD_RESET_TOKEN_USED", "Password reset completed via single-use token", actor=user)
                flash("Your password has been reset. Please sign in with your new password.", "success")
                return redirect(url_for("login"))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")
                return render_template("reset_password.html", token_valid=True, username=user.username), 400

        return render_template("reset_password.html", token_valid=True, username=user.username)

    @application.route("/admin/users")
    @login_required
    @admin_required
    def admin_users():
        users = User.query.order_by(User.id.asc()).all()
        projects = Project.query.order_by(Project.id.desc()).all()
        security_events = SecurityEvent.query.order_by(SecurityEvent.id.desc()).limit(50).all()
        issued_reset = session.pop("_admin_issued_reset", None)
        reset_requests = (
            SecurityEvent.query.filter_by(event_type="PASSWORD_RESET_REQUESTED")
            .order_by(SecurityEvent.id.desc())
            .limit(10)
            .all()
        )
        return render_template(
            "admin_users.html",
            users=users,
            projects=projects,
            security_events=security_events,
            issued_reset=issued_reset,
            smtp_enabled=is_smtp_configured(),
            reset_requests=reset_requests,
        )

    @application.route("/admin/users/<int:user_id>/reset-token", methods=["POST"])
    @login_required
    @admin_required
    def admin_issue_reset_token(user_id):
        target = db.get_or_404(User, user_id)
        if target.role == "admin":
            flash("Cannot issue a web reset link for the Single Administrator account; use saved recovery codes or CLI recovery.", "error")
            abort(403)
        if not target.is_active:
            flash(f"User '{target.username}' is disabled. Enable the account before issuing a reset link.", "error")
            return redirect(url_for("admin_users"))

        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        PasswordResetToken.query.filter_by(user_id=target.id, used_at=None).update({"used_at": now_naive})
        raw_token, token_hash = generate_reset_token()
        expires_at = now_naive + timedelta(seconds=RESET_TOKEN_TTL_SECONDS)
        db.session.add(
            PasswordResetToken(
                user_id=target.id,
                token_hash=token_hash,
                issued_by_user_id=g.current_user.id,
                expires_at=expires_at,
            )
        )
        db.session.commit()

        reset_url = url_for("reset_password_token", token=raw_token, _external=True)
        session["_admin_issued_reset"] = {
            "username": target.username,
            "reset_url": reset_url,
            "expires_utc": expires_at.strftime("%Y-%m-%d %H:%M UTC"),
        }
        sec_logger.info("ADMIN_RESET_TOKEN_ISSUED target_id=%s by=%s", target.id, g.current_user.id)
        _log_audit("ADMIN_RESET_TOKEN_ISSUED", f"Issued 15-min reset link for user #{target.id} ({target.username})")
        flash(f"Single-use 15-minute reset link generated for '{target.username}'. Copy and share it securely now.", "success")
        return redirect(url_for("admin_users"))

    @application.route("/admin/users/<int:user_id>/toggle", methods=["POST"])
    @login_required
    @admin_required
    def admin_toggle_user(user_id):
        target = db.get_or_404(User, user_id)
        if target.role == "admin":
            flash("The single Administrator account cannot be deactivated.", "error")
            return redirect(url_for("admin_users"))
        target.is_active = not target.is_active
        db.session.commit()
        sec_logger.info("ADMIN_TOGGLE_USER target_id=%s active=%s by=%s", target.id, target.is_active, g.current_user.id)
        _log_audit("ADMIN_TOGGLE_USER", f"Set user #{target.id} ({target.username}) active={target.is_active}")
        state = "activated" if target.is_active else "deactivated"
        flash(f"User '{target.username}' {state}.", "success")
        return redirect(url_for("admin_users"))

    # ---------- PUBLIC READ-ONLY DEMO SHOWCASE (NO LIVE AI EXECUTION) ----------

    @application.route("/demo")
    def public_demo():
        demo_project = Project.query.filter_by(is_demo=True).order_by(Project.id.asc()).first()
        if demo_project is None:
            return render_template("demo_public.html", demo_project=None)
        totals = project_totals(demo_project)
        abstract = build_abstract_estimate(demo_project, totals)
        bbs_summary = summarize_bbs(demo_project.bbs_rows)
        aggregated = aggregate_project_resources(demo_project.items)
        ml_preview = predict_project_cost(
            total_built_up_area_m2=max(10.0, totals["total_built_up_area"]),
            floors=max(1, demo_project.floors),
            boq_grand_total=totals["grand_total"],
        )
        sec_chart, cat_chart = _build_boq_charts(abstract)
        res_chart = _build_resources_chart(aggregated)
        return render_template(
            "demo_public.html",
            demo_project=demo_project,
            totals=totals,
            abstract=abstract,
            bbs_summary=bbs_summary,
            aggregated=aggregated,
            ml_preview=ml_preview,
            chart_sections_json=sec_chart,
            chart_categories_json=cat_chart,
            chart_resources_json=res_chart,
        )

    @application.route("/demo/load", methods=["POST"])
    def load_public_demo():
        existing = Project.query.filter_by(is_demo=True).first()
        if existing is None:
            _seed_public_demo_project(Path(application.config["UPLOAD_DIR"]))
            flash("Public Read-Only Demo loaded (AI features require sign-in).", "success")
        return redirect(url_for("public_demo"))

    def _build_portfolio_summary(project_cards: list[dict]) -> dict | None:
        if not project_cards:
            return None
        total_area = sum(c["totals"]["total_built_up_area"] for c in project_cards)
        total_direct = sum(c["totals"]["subtotal"] for c in project_cards)
        total_grand = sum(c["totals"]["grand_total"] for c in project_cards)
        total_markups_tax = total_grand - total_direct
        total_items = sum(len(c["project"].items) for c in project_cards)
        weighted_rate_sqm = round(total_grand / total_area, 2) if total_area > 0 else 0.0

        by_type_map: dict[str, dict] = {}
        for card in project_cards:
            btype = card["project"].building_type or "Other"
            bucket = by_type_map.setdefault(
                btype, {"building_type": btype, "count": 0, "area_m2": 0.0, "grand_total": 0.0}
            )
            bucket["count"] += 1
            bucket["area_m2"] += card["totals"]["total_built_up_area"]
            bucket["grand_total"] += card["totals"]["grand_total"]

        by_type = sorted(by_type_map.values(), key=lambda x: x["grand_total"], reverse=True)
        for row in by_type:
            row["share_pct"] = round((row["grand_total"] * 100.0 / total_grand), 1) if total_grand > 0 else 0.0

        top_projects = sorted(project_cards, key=lambda c: c["totals"]["grand_total"], reverse=True)[:8]
        chart_json = json.dumps(
            {
                "type": "hbar",
                "title": "Portfolio Cost Comparison by Project",
                "items": [
                    {"label": c["project"].name, "value": round(float(c["totals"]["grand_total"]), 2)}
                    for c in top_projects
                ],
            }
        )
        return {
            "project_count": len(project_cards),
            "total_items": total_items,
            "total_area": round(total_area, 2),
            "total_direct": round(total_direct, 2),
            "total_markups_tax": round(total_markups_tax, 2),
            "total_grand": round(total_grand, 2),
            "weighted_rate_sqm": weighted_rate_sqm,
            "by_type": by_type,
            "chart_json": chart_json,
        }

    @application.route("/")
    def index():
        user = getattr(g, "current_user", None)
        if user is None:
            demo_proj = Project.query.filter_by(is_demo=True).order_by(Project.id.asc()).first()
            demo_totals = project_totals(demo_proj) if demo_proj else None
            return render_template(
                "index.html",
                project_cards=[],
                portfolio=None,
                demo_project=demo_proj,
                demo_totals=demo_totals,
            )

        if user.role == "admin":
            projects = Project.query.order_by(Project.id.desc()).all()
        else:
            projects = Project.query.filter_by(owner_id=user.id).order_by(Project.id.desc()).all()
        project_cards = [
            {"project": project, "totals": project_totals(project)} for project in projects
        ]
        portfolio = _build_portfolio_summary(project_cards)
        unused_recovery_codes = UserRecoveryCode.query.filter_by(user_id=user.id, used_at=None).count()
        generated_codes = session.pop("_new_recovery_codes", None)
        return render_template(
            "index.html",
            project_cards=project_cards,
            portfolio=portfolio,
            demo_project=None,
            demo_totals=None,
            unused_recovery_codes=unused_recovery_codes,
            generated_codes=generated_codes,
        )

    @application.route("/assistant")
    @login_required
    def assistant_shortcut():
        user = g.current_user
        if user.role == "admin":
            latest_project = Project.query.order_by(Project.id.desc()).first()
        else:
            latest_project = Project.query.filter_by(owner_id=user.id).order_by(Project.id.desc()).first()
        if not latest_project:
            flash("Create a project or load the demo project first to chat with the AI Assistant.", "error")
            return redirect(url_for("index"))
        return redirect(url_for("ai_assistant", project_id=latest_project.id))

    @application.route("/projects/demo", methods=["POST"])
    @login_required
    def load_demo_project():
        project = create_villa_parking_pool_demo(
            db,
            Project,
            EstimateItem,
            MeasurementRow,
            sync_item_from_measurement_rows,
            apply_rate_template_to_item,
        )
        project.owner_id = g.current_user.id
        project.is_demo = False
        db.session.commit()
        flash(
            f"Demo project '{project.name}' loaded into your workspace with IS 1200 Measurement Book rows and Rate Analyses.",
            "success",
        )
        return redirect(url_for("project_detail", project_id=project.id))

    @application.route("/projects/new", methods=["GET", "POST"])
    @login_required
    def new_project():
        if request.method == "POST":
            try:
                fields = _extract_project_fields(request.form)
                project = Project(owner_id=g.current_user.id, is_demo=False, **fields)
                db.session.add(project)
                db.session.commit()
                flash("Project created. Add items manually, import Excel, or use the IS 1200 Quantity Engine.", "success")
                return redirect(url_for("project_detail", project_id=project.id))
            except (ValueError, KeyError) as exc:
                flash(str(exc), "error")
                return render_template(
                    "project_form.html",
                    project=None,
                    form_data=request.form,
                    building_types=ALLOWED_BUILDING_TYPES,
                )
        return render_template(
            "project_form.html",
            project=None,
            form_data=None,
            building_types=ALLOWED_BUILDING_TYPES,
        )

    @application.route("/projects/<int:project_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_project(project_id):
        project = _get_authorized_project_or_404(project_id)
        if request.method == "POST":
            try:
                fields = _extract_project_fields(request.form)
                for key, value in fields.items():
                    setattr(project, key, value)
                db.session.commit()
                flash("Project details and cost settings updated.", "success")
                return redirect(url_for("project_detail", project_id=project.id))
            except (ValueError, KeyError) as exc:
                flash(str(exc), "error")
                return render_template(
                    "project_form.html",
                    project=project,
                    form_data=request.form,
                    building_types=ALLOWED_BUILDING_TYPES,
                )
        return render_template(
            "project_form.html",
            project=project,
            form_data=None,
            building_types=ALLOWED_BUILDING_TYPES,
        )

    @application.route("/projects/<int:project_id>/delete", methods=["POST"])
    @login_required
    def delete_project(project_id):
        project = _get_authorized_project_or_404(project_id)
        project_name = project.name
        db.session.delete(project)
        db.session.commit()
        flash(f"Project '{project_name}' and its estimate items were deleted.", "success")
        return redirect(url_for("index"))

    @application.route("/projects/<int:project_id>/settings", methods=["POST"])
    @login_required
    def update_project_settings(project_id):
        project = _get_authorized_project_or_404(project_id)
        try:
            project.contingency_pct = safe_percentage(
                request.form.get("contingency_pct"), "Contingency (%)"
            )
            project.overhead_pct = safe_percentage(
                request.form.get("overhead_pct"), "Overheads (%)"
            )
            project.contractor_profit_pct = safe_percentage(
                request.form.get("contractor_profit_pct"), "Contractor profit (%)"
            )
            project.gst_pct = safe_percentage(request.form.get("gst_pct"), "GST (%)")
            db.session.commit()
            flash("Contingency, overheads, profit and GST settings updated.", "success")
        except ValueError as exc:
            flash(str(exc), "error")
        return redirect(url_for("project_detail", project_id=project.id))

    def _version_has_geometry(ver: BuildingModelVersion | None) -> bool:
        if not ver or not ver.model_json or ver.model_json == "{}":
            return False
        try:
            raw = json.loads(ver.model_json)
            return bool((raw.get("rooms") or []) or (raw.get("slabs") or []))
        except (json.JSONDecodeError, TypeError, AttributeError):
            return False

    def _compute_project_workflow_state(project_obj: Project, totals: dict) -> dict:
        versions, active_ver, latest_survey, bm = _resolve_planner_revision(project_obj)
        layout_versions = [v for v in versions if _version_has_geometry(v)]
        latest_vastu = VastuAssessment.query.filter_by(project_id=project_obj.id).order_by(VastuAssessment.id.desc()).first()
        latest_plan = BuildingServicesPlan.query.filter_by(project_id=project_obj.id).order_by(BuildingServicesPlan.id.desc()).first()
        has_dxf = DxfImportBatch.query.filter_by(project_id=project_obj.id).count() > 0
        has_planning = DrawingPlanBatch.query.filter_by(project_id=project_obj.id).count() > 0
        has_vis = VisualizationJob.query.filter_by(project_id=project_obj.id).count() > 0
        has_design_files = DesignFile.query.filter_by(project_id=project_obj.id).count() > 0

        items_list = list(project_obj.items or [])
        measured_cnt = sum(1 for it in items_list if (it.item_type or "Measured") == "Measured")
        priced_cnt = sum(1 for it in items_list if float(it.rate or 0.0) > 0)
        unpriced_cnt = sum(1 for it in items_list if float(it.quantity or 0.0) > 0 and float(it.rate or 0.0) <= 0)
        mb_cnt = sum(len(it.measurement_rows or []) for it in items_list)
        bbs_cnt = len(project_obj.bbs_rows or [])
        ra_cnt = sum(1 for it in items_list if it.rate_analysis is not None)
        has_synced_bim = any(
            "[AI_BIM_SYNC]" in ((it.description or "") + (it.measurement_notes or ""))
            for it in items_list
        )

        has_bim_model = bool(active_ver and (bm.rooms or bm.slabs))
        max_cov = float(latest_survey.max_ground_coverage_pct if latest_survey else 60.0)
        max_far = float(latest_survey.max_far if latest_survey else 2.0)

        bim_floors = len(bm.floors) if has_bim_model else 0
        bim_total_bua = 0.0
        bim_per_floor_bua = 0.0
        bim_total_plinth = 0.0
        bim_carpet_area = 0.0
        bim_far = 0.0
        if has_bim_model:
            try:
                ab = compute_model_area_breakdown(bm, max_far=max_far, max_coverage_pct=max_cov)
                bim_total_bua = round(float(ab["total_built_up_area"]), 2)
                bim_per_floor_bua = round(bim_total_bua / max(1, bim_floors), 2)
                bim_total_plinth = round(float(ab["total_plinth_area"]), 2)
                bim_carpet_area = round(float(ab["total_carpet_area"]), 2)
                bim_far = float(ab["achieved_far"])
            except ValueError:
                has_bim_model = False

        proj_floors = int(project_obj.floors or 0)
        proj_per_floor = round(float(totals.get("area_per_floor", 0.0) or 0.0), 2)
        proj_total_bua = round(float(totals.get("total_built_up_area", 0.0) or 0.0), 2)
        area_delta = round(bim_total_bua - proj_total_bua, 2) if has_bim_model else 0.0
        has_area_mismatch = bool(
            has_bim_model and (abs(area_delta) > 0.25 or proj_floors != bim_floors)
        )
        revision_outdated = bool(
            layout_versions and active_ver and active_ver.id != layout_versions[0].id
        )

        area_sync = {
            "versions": layout_versions,
            "active_ver": active_ver,
            "latest_ver": layout_versions[0] if layout_versions else None,
            "has_bim_model": has_bim_model,
            "bim_floors": bim_floors,
            "bim_per_floor_bua": bim_per_floor_bua,
            "bim_total_bua": bim_total_bua,
            "bim_total_plinth": bim_total_plinth,
            "bim_carpet_area": bim_carpet_area,
            "bim_far": bim_far,
            "project_floors": proj_floors,
            "project_per_floor_bua": proj_per_floor,
            "project_total_bua": proj_total_bua,
            "area_delta_m2": area_delta,
            "has_area_mismatch": has_area_mismatch,
            "revision_outdated": revision_outdated,
            "has_synced_bim": has_synced_bim,
        }

        s1_done = bool(latest_survey)
        s1_prog = bool(has_planning and not s1_done)
        s2_done = bool(has_bim_model)
        s2_prog = bool(has_dxf and not s2_done)
        s3_done = bool(has_bim_model and (bm.columns or bm.walls or bm.slabs))
        s4_done = bool(latest_plan)
        s5_done = bool((mb_cnt > 0 or bbs_cnt > 0) and measured_cnt > 0)
        s5_prog = bool(len(items_list) > 0 and not s5_done)
        s6_done = bool(len(items_list) > 0 and priced_cnt > 0 and unpriced_cnt == 0 and ra_cnt > 0)
        s6_prog = bool((len(items_list) > 0 and not s6_done) or ra_cnt > 0)
        s7_done = bool(len(items_list) > 0 and unpriced_cnt == 0 and not has_area_mismatch and float(totals.get("grand_total", 0.0) or 0.0) > 0)
        s7_prog = bool(len(items_list) > 0 and not s7_done)
        s8_done = bool((len(items_list) > 0 and float(totals.get("grand_total", 0.0) or 0.0) > 0) or has_design_files or has_vis)
        s8_prog = bool(has_bim_model and not s8_done)

        def _st(done: bool, prog: bool = False) -> tuple[str, str]:
            if done:
                return "complete", "Completed"
            if prog:
                return "in_progress", "In Progress"
            return "pending", "Pending"

        st1 = _st(s1_done, s1_prog)
        st2 = _st(s2_done, s2_prog)
        st3 = _st(s3_done, False)
        st4 = _st(s4_done, False)
        st5 = _st(s5_done, s5_prog)
        st6 = _st(s6_done, s6_prog)
        st7 = _st(s7_done, s7_prog)
        st8 = _st(s8_done, s8_prog)

        modules = [
            {
                "id": "site_planning",
                "num": 1,
                "icon": "site",
                "title": "Site & Project Planning",
                "description": "Define plot geometry, setbacks, coverage limits, Vastu layout, and drawing-based schedules.",
                "tooltip": "Plot boundaries, municipal setbacks, Indian/Telugu Vastu assessment & construction sequence.",
                "status": st1[0],
                "status_label": st1[1],
                "stat": (
                    f"{latest_survey.plot_length_m:.1f}×{latest_survey.plot_width_m:.1f} m · Vastu {'Saved' if latest_vastu else 'Optional'}"
                    if latest_survey
                    else ("Drawing plan ready" if has_planning else "Plot metrics & Vastu not set yet")
                ),
                "primary_label": "Open Site & Vastu Studio →",
                "primary_url": url_for("project_site_analysis", project_id=project_obj.id),
                "secondary_links": [
                    {"label": "Drawing Plan & Schedule", "url": url_for("project_planning", project_id=project_obj.id)},
                ],
            },
            {
                "id": "architectural_design",
                "num": 2,
                "icon": "design",
                "title": "Architectural Design",
                "description": "Generate and edit 2D floor plans, track Plinth/Carpet/Built-Up area revisions, and export CAD.",
                "tooltip": "Editable room layout revisions (v1, v2...) separating Carpet, IS 3861 Plinth, Built-Up & FAR.",
                "status": st2[0],
                "status_label": st2[1],
                "stat": (
                    f"Rev v{active_ver.version_num} · {len(bm.rooms)} rooms · {bim_total_bua:.2f} m² BUA"
                    if has_bim_model and active_ver
                    else ("CAD DXF imported" if has_dxf else "No 2D floor plan generated yet")
                ),
                "primary_label": "Open 2D Floor Planner →",
                "primary_url": url_for("project_floor_planner", project_id=project_obj.id),
                "secondary_links": [
                    {"label": "Import AutoCAD DXF", "url": url_for("project_dxf", project_id=project_obj.id)},
                ],
            },
            {
                "id": "bim_structural",
                "num": 3,
                "icon": "bim3d",
                "title": "3D BIM & Structural Modelling",
                "description": "Inspect the interactive 3D building, run IS 456/875/1893 preliminary checks, and export IFC4 / GLB.",
                "tooltip": "Conceptual structural sizing (IS 456/875/1893), IFC4 BIM export, plus AR/Render studio.",
                "status": st3[0],
                "status_label": st3[1],
                "stat": (
                    f"{len(bm.columns)} cols · {len(bm.walls)} walls · {len(bm.slabs)} slabs"
                    if s3_done
                    else "Waiting for 2D architectural layout"
                ),
                "primary_label": "Open 3D & Structural Studio →",
                "primary_url": url_for("project_studio_3d", project_id=project_obj.id),
                "secondary_links": (
                    [
                        {"label": "AR, Render & 4-Phase Animation", "url": url_for("project_visualization_studio", project_id=project_obj.id)},
                        {"label": "Export IFC4 (.ifc)", "url": url_for("project_studio_3d_ifc", project_id=project_obj.id)},
                    ]
                    if s3_done
                    else [{"label": "AR, Render & Animation", "url": url_for("project_visualization_studio", project_id=project_obj.id)}]
                ),
            },
            {
                "id": "building_services",
                "num": 4,
                "icon": "mep",
                "title": "Building Services (MEP)",
                "description": "Size water UGT/OHT/pumps, electrical connected & demand kW/kVA, sewage stacks, and RWH.",
                "tooltip": "Preliminary IS 1172 water demand, Three-Phase DB sizing, IS 2470 septic & stormwater runoff.",
                "status": st4[0],
                "status_label": st4[1],
                "stat": (
                    f"Occupancy {latest_plan.occupancy_count} · {latest_plan.lpcd_rate:.0f} LPCD saved"
                    if latest_plan
                    else "MEP water, electrical & drainage not calculated yet"
                ),
                "primary_label": "Open MEP Services →",
                "primary_url": url_for("project_services_studio", project_id=project_obj.id),
                "secondary_links": [],
            },
            {
                "id": "quantity_bbs",
                "num": 5,
                "icon": "qty",
                "title": "Quantity Estimation & BBS",
                "description": "Compute IS 1200 Measurement Book takeoffs, IS 2502 Bar Bending Schedules, or import Excel.",
                "tooltip": "Deterministic No. × L × B × D Measurement Book & d²/162 Bar Bending Schedule.",
                "status": st5[0],
                "status_label": st5[1],
                "stat": f"{mb_cnt} MB row(s) · {bbs_cnt} BBS entry(s) · {measured_cnt} measured item(s)",
                "primary_label": "Open IS 1200 Quantity Engine →",
                "primary_url": url_for("quantity_estimator", project_id=project_obj.id),
                "secondary_links": [
                    {"label": "Bar Bending Schedule (BBS)", "url": url_for("project_bbs", project_id=project_obj.id)},
                    {"label": "Manual & Excel Entry", "url": "#boq-workspace"},
                    {"label": "Sync BIM Quantities", "url": url_for("project_cost_bridge", project_id=project_obj.id)},
                ],
            },
            {
                "id": "cost_boq",
                "num": 6,
                "icon": "cost",
                "title": "Cost Estimation & BOQ",
                "description": "Apply material/labour Rate Analysis, AP SOR or market rates, markups, and view Structured BOQ.",
                "tooltip": "Resource-based unit rate costing, Substructure/Superstructure Abstract BOQ, and ML scenarios.",
                "status": st6[0],
                "status_label": st6[1],
                "stat": (
                    f"{len(items_list)} BOQ item(s) · {ra_cnt} rate-analysed"
                    if items_list
                    else "No BOQ items priced yet"
                ),
                "primary_label": "Open Structured BOQ →",
                "primary_url": url_for("structured_boq", project_id=project_obj.id),
                "secondary_links": [
                    {"label": "Rate Analysis & AP SOR", "url": url_for("project_resources", project_id=project_obj.id)},
                    {"label": "BIM Cost Bridge", "url": url_for("project_cost_bridge", project_id=project_obj.id)},
                    {"label": "ML Cost Forecast", "url": url_for("forecast", project_id=project_obj.id)},
                    {"label": "Markup & Tax Settings", "url": "#markup-settings"},
                ],
            },
            {
                "id": "validation",
                "num": 7,
                "icon": "validate",
                "title": "Project Validation",
                "description": "Audit arithmetic consistency, IS 1200 rounding rules, built-up area sync, and ML benchmarks.",
                "tooltip": "Cross-checks BOQ totals, unpriced items, G+2 benchmark accuracy, and BIM area consistency.",
                "status": st7[0],
                "status_label": st7[1],
                "stat": (
                    "Built-up area sync needed"
                    if has_area_mismatch
                    else (f"{unpriced_cnt} unpriced item(s) need rates" if unpriced_cnt else ("Ready for audit" if items_list else "Add BOQ items to audit"))
                ),
                "primary_label": "Run Verification Audit →",
                "primary_url": url_for("verification_report", project_id=project_obj.id),
                "secondary_links": [
                    {"label": "ML Benchmark Check", "url": url_for("forecast", project_id=project_obj.id)},
                    {"label": "Area Sync Check", "url": "#area-sync-panel" if has_bim_model else url_for("project_floor_planner", project_id=project_obj.id)},
                ],
            },
            {
                "id": "reports",
                "num": 8,
                "icon": "reports",
                "title": "Reports & Export",
                "description": "Download BOQ PDF/Excel, Master AI BIM PDF, 7-Sheet BIM Workbook, and AR/Render visuals.",
                "tooltip": "Export audit-ready PDF & multi-sheet Excel deliverables cleanly sanitized for Excel.",
                "status": st8[0],
                "status_label": st8[1],
                "stat": f"{len(project_obj.design_files or [])} BIM export(s) · BOQ PDF & Excel ready",
                "primary_label": "Download BOQ PDF →",
                "primary_url": url_for("export_pdf", project_id=project_obj.id),
                "secondary_links": [
                    {"label": "BOQ Excel (.xlsx)", "url": url_for("export_excel", project_id=project_obj.id)},
                    {"label": "AI BIM Master PDF", "url": url_for("project_ai_bim_pdf", project_id=project_obj.id)},
                    {"label": "7-Sheet BIM Excel", "url": url_for("project_ai_bim_excel", project_id=project_obj.id)},
                    {"label": "Visualization & AR Studio", "url": url_for("project_visualization_studio", project_id=project_obj.id)},
                ],
            },
        ]

        completed_count = sum(1 for m in modules if m["status"] == "complete")
        progress_pct = int(round((completed_count / len(modules)) * 100))
        next_stage = next((m for m in modules if m["status"] != "complete"), modules[-1])

        if not items_list and completed_count == 0:
            completeness_label = "Not Started"
            completeness_cls = ""
        elif has_area_mismatch:
            completeness_label = "Area Sync Required"
            completeness_cls = "provisional"
        elif items_list and unpriced_cnt > 0:
            completeness_label = f"In Progress ({unpriced_cnt} unpriced)"
            completeness_cls = "provisional"
        elif items_list and completed_count >= 5 and unpriced_cnt == 0:
            completeness_label = "Complete & Priced"
            completeness_cls = "add"
        else:
            completeness_label = f"In Progress ({completed_count}/8 modules)"
            completeness_cls = ""

        return {
            "modules": modules,
            "completed_count": completed_count,
            "total_stages": len(modules),
            "progress_pct": progress_pct,
            "next_stage": next_stage,
            "estimate_completeness": completeness_label,
            "completeness_badge_cls": completeness_cls,
            "area_sync": area_sync,
            "counts": {
                "items": len(items_list),
                "measured": measured_cnt,
                "priced": priced_cnt,
                "unpriced": unpriced_cnt,
                "mb_rows": mb_cnt,
                "bbs_rows": bbs_cnt,
                "rate_analyses": ra_cnt,
            },
        }

    @application.route("/projects/<int:project_id>")
    @login_required
    def project_detail(project_id):
        project = _get_authorized_project_or_404(project_id)
        totals = project_totals(project)
        workflow = _compute_project_workflow_state(project, totals)
        return render_template(
            "project_detail.html",
            project=project,
            totals=totals,
            workflow=workflow,
            item_types=ALLOWED_ITEM_TYPES,
            categories=ALLOWED_CATEGORIES,
            units=ALLOWED_UNITS,
            work_sections=ALLOWED_WORK_SECTIONS,
        )

    @application.route("/projects/<int:project_id>/sync-revision", methods=["POST"])
    @login_required
    def project_sync_revision(project_id):
        project = _get_authorized_project_or_404(project_id)
        next_target = (request.form.get("next") or "").strip()
        redirect_url = next_target if _is_safe_next_url(next_target) else url_for("project_detail", project_id=project.id)

        if request.form.get("confirm_sync") != "1":
            flash("Tick the confirmation checkbox before synchronizing Built-Up Area and BIM quantities.", "error")
            return redirect(redirect_url)

        ver_id = request.form.get("version_id", type=int)
        versions = BuildingModelVersion.query.filter_by(project_id=project.id).order_by(
            BuildingModelVersion.version_num.desc()
        ).all()
        if not versions:
            flash("No saved BIM design revision found to synchronize.", "error")
            return redirect(redirect_url)

        selected_ver = (
            next((v for v in versions if v.id == ver_id), None)
            if ver_id
            else next((v for v in versions if _version_has_geometry(v)), versions[0])
        )
        if selected_ver is None:
            flash("Selected design revision does not belong to this project.", "error")
            return redirect(redirect_url)

        try:
            bm = validate_building_model(json.loads(selected_ver.model_json or "{}"))
        except (ValueError, json.JSONDecodeError, TypeError) as exc:
            flash(f"Could not read selected BIM revision: {exc}", "error")
            return redirect(redirect_url)

        if not bm.rooms and not bm.slabs:
            flash("Selected revision has no rooms or slabs yet. Generate a layout first.", "error")
            return redirect(redirect_url)

        latest_survey = SiteSurvey.query.filter_by(project_id=project.id).order_by(SiteSurvey.id.desc()).first()
        max_cov = float(latest_survey.max_ground_coverage_pct if latest_survey else 60.0)
        max_far = float(latest_survey.max_far if latest_survey else 2.0)
        area_b = compute_model_area_breakdown(bm, max_far=max_far, max_coverage_pct=max_cov)

        floors_count = max(1, len(bm.floors))
        bim_total_bua = round(float(area_b["total_built_up_area"]), 2)
        bua_per_floor = round(bim_total_bua / floors_count, 2)

        project.active_design_version_id = selected_ver.id
        project.floors = floors_count
        project.built_up_area = bua_per_floor
        project.sync_total_area()

        has_synced_items = any(
            "[AI_BIM_SYNC]" in ((it.description or "") + (it.measurement_notes or ""))
            for it in project.items
        )
        also_sync_boq = request.form.get("sync_quantities") == "1" or has_synced_items

        if also_sync_boq:
            services_ctx = _get_services_context_for_bridge(project, bm)
            sbc_val = latest_survey.soil_bearing_kpa if latest_survey else None
            footing_side_m = 1.40
            try:
                s_chk = run_preliminary_checks(bm, soil_sbc_kpa=sbc_val, concrete_grade="M25")
                footing_side_m = round(max(1.1, math.sqrt(float(s_chk["footing_check"]["req_area_m2"]))), 2)
            except ValueError:
                footing_side_m = 1.40

            res = sync_building_model_to_boq(
                db,
                project,
                bm,
                EstimateItem=EstimateItem,
                MeasurementRow=MeasurementRow,
                BarBendingRow=BarBendingRow,
                apply_rate_template_fn=apply_rate_template_to_item,
                sync_item_fn=sync_item_from_measurement_rows,
                services_summary=services_ctx,
                footing_side_m=footing_side_m,
                concrete_grade="M25",
                rate_source="local",
                rate_source_label=f"Synchronized from Revision v{selected_ver.version_num}",
                replace_existing_synced=True,
                require_approved=False,
                active_version_id=selected_ver.id,
            )
            db.session.commit()
            flash(
                f"Confirmed Revision v{selected_ver.version_num} as source of truth: Built-Up Area synced to "
                f"{project.total_built_up_area:.2f} m² ({project.floors} × {project.built_up_area:.2f} m²) "
                f"and refreshed {res['items_synced']} BIM BOQ item(s) + {res['bbs_rows_synced']} BBS row(s) without duplicates.",
                "success",
            )
        else:
            db.session.commit()
            flash(
                f"Confirmed Revision v{selected_ver.version_num}: Built-Up Area synced to "
                f"{project.total_built_up_area:.2f} m² ({project.floors} × {project.built_up_area:.2f} m²).",
                "success",
            )
        return redirect(redirect_url)

    @application.route("/projects/<int:project_id>/items", methods=["POST"])
    @login_required
    def add_item(project_id):
        project = _get_authorized_project_or_404(project_id)
        try:
            fields = _extract_item_fields(request.form)
            item = EstimateItem(project_id=project.id, **fields)
            db.session.add(item)
            db.session.commit()
            flash(f"{item.item_type} item added.", "success")
        except ValueError as exc:
            flash(str(exc), "error")
        return redirect(url_for("project_detail", project_id=project.id))

    @application.route("/items/<int:item_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_item(item_id):
        item = db.get_or_404(EstimateItem, item_id)
        _authorize_project(item.project)
        has_mb = len(item.measurement_rows) > 0
        if request.method == "POST":
            try:
                if has_mb:
                    description = (request.form.get("description") or "").strip()
                    if not description:
                        raise ValueError("Item description is required.")
                    item.description = description[:200]
                    item.category = (request.form.get("category") or "General").strip() or "General"
                    raw_sec = (request.form.get("work_section") or "").strip()
                    if raw_sec in ALLOWED_WORK_SECTIONS:
                        item.work_section = raw_sec
                    item.unit = (request.form.get("unit") or item.unit).strip() or item.unit
                    item.rate = safe_float(request.form.get("rate"), "Rate", min_value=0.0)
                    item.measurement_notes = (request.form.get("measurement_notes") or "").strip()[:250]
                    if item.rate_analysis and item.rate_analysis.sync_to_boq and item.rate != item.rate_analysis.computed_unit_rate:
                        item.rate_analysis.sync_to_boq = False
                    sync_item_from_measurement_rows(item)
                else:
                    fields = _extract_item_fields(request.form)
                    for key, value in fields.items():
                        setattr(item, key, value)
                    if item.rate_analysis and item.rate_analysis.sync_to_boq and item.rate != item.rate_analysis.computed_unit_rate:
                        item.rate_analysis.sync_to_boq = False
                db.session.commit()
                flash("Estimate item updated.", "success")
                return redirect(url_for("project_detail", project_id=item.project_id))
            except ValueError as exc:
                flash(str(exc), "error")
                return render_template(
                    "item_form.html",
                    item=item,
                    has_mb=has_mb,
                    form_data=request.form,
                    item_types=ALLOWED_ITEM_TYPES,
                    categories=ALLOWED_CATEGORIES,
                    units=ALLOWED_UNITS,
                    work_sections=ALLOWED_WORK_SECTIONS,
                )
        return render_template(
            "item_form.html",
            item=item,
            has_mb=has_mb,
            form_data=None,
            item_types=ALLOWED_ITEM_TYPES,
            categories=ALLOWED_CATEGORIES,
            units=ALLOWED_UNITS,
            work_sections=ALLOWED_WORK_SECTIONS,
        )

    @application.route("/items/<int:item_id>/delete", methods=["POST"])
    @login_required
    def delete_item(item_id):
        item = db.get_or_404(EstimateItem, item_id)
        _authorize_project(item.project)
        project_id = item.project_id
        db.session.delete(item)
        db.session.commit()
        flash("Item deleted.", "success")
        return redirect(url_for("project_detail", project_id=project_id))

    @application.route("/items/<int:item_id>/measurements")
    @login_required
    def item_measurements(item_id):
        item = db.get_or_404(EstimateItem, item_id)
        _authorize_project(item.project)
        summary = measurement_summary(item)
        return render_template("measurement_book.html", item=item, summary=summary)

    @application.route("/items/<int:item_id>/measurements/seed", methods=["POST"])
    @login_required
    def seed_measurement_row(item_id):
        item = db.get_or_404(EstimateItem, item_id)
        _authorize_project(item.project)
        if item.measurement_rows:
            flash("Measurement Book already has rows for this item.", "error")
            return redirect(url_for("item_measurements", item_id=item.id))

        breakdown = format_measurement_breakdown(item.nos, item.length, item.breadth, item.depth)
        formula = f"{breakdown} = {item.quantity:.3f} {item.unit}" if breakdown else f"{item.quantity:.3f} {item.unit}"
        row = MeasurementRow(
            item_id=item.id,
            sub_description=item.measurement_notes or item.description,
            method="Imported from item entry",
            is_deduction=False,
            nos=item.nos if item.nos is not None else 1.0,
            length=item.length if item.length is not None else (item.quantity if not breakdown else None),
            breadth=item.breadth,
            depth=item.depth,
            multiplier=1.0,
            formula_display=formula,
            computed_quantity=round(item.quantity, 4),
            unit=item.unit,
            is_rule="Initial single-entry measurement",
        )
        db.session.add(row)
        db.session.flush()
        sync_item_from_measurement_rows(item)
        db.session.commit()
        flash("Initial measurement converted into Measurement Book Row 1.", "success")
        return redirect(url_for("item_measurements", item_id=item.id))

    @application.route("/items/<int:item_id>/measurements/add", methods=["POST"])
    @login_required
    def add_measurement_row(item_id):
        item = db.get_or_404(EstimateItem, item_id)
        _authorize_project(item.project)
        if item.item_type != "Measured":
            flash("Measurement Book rows can only be added to Measured items.", "error")
            return redirect(url_for("item_measurements", item_id=item.id))

        try:
            sub_desc = (request.form.get("sub_description") or "").strip()
            if not sub_desc:
                raise ValueError("Sub-description is required for each Measurement Book row.")

            is_deduction = (request.form.get("row_sign") or "add").strip().lower() == "deduct"
            nos_val = optional_float(request.form.get("nos"), "Nos", min_value=0.0)
            length_val = optional_float(request.form.get("length"), "Length", min_value=0.0)
            breadth_val = optional_float(request.form.get("breadth"), "Breadth", min_value=0.0)
            depth_val = optional_float(request.form.get("depth"), "Depth / Height", min_value=0.0)
            multiplier = safe_float(
                request.form.get("multiplier") if (request.form.get("multiplier") or "").strip() else "1.0",
                "Factor / Multiplier",
                min_value=0.0001,
            )

            if all(v is None for v in (nos_val, length_val, breadth_val, depth_val)):
                raise ValueError("Enter at least Nos or one dimension (Length, Breadth, Depth).")

            qty = nos_val if nos_val is not None else 1.0
            for dim in (length_val, breadth_val, depth_val):
                if dim is not None:
                    qty *= dim
            qty = round(qty * multiplier, 4)

            factors = []
            if nos_val is not None:
                factors.append(f"{round(nos_val, 4):g}")
            for dim in (length_val, breadth_val, depth_val):
                if dim is not None:
                    factors.append(f"{round(dim, 4):g}")
            if multiplier != 1.0:
                factors.append(f"{round(multiplier, 4):g}")
            expr = " × ".join(factors)
            signed_qty = -qty if is_deduction else qty
            formula_display = (
                f"- ({expr}) = -{qty:.3f} {item.unit}" if is_deduction else f"{expr} = {qty:.3f} {item.unit}"
            )

            method = (request.form.get("method") or "Standard (L×B×D)").strip()
            is_rule = (request.form.get("is_rule") or "").strip()[:200]

            row = MeasurementRow(
                item_id=item.id,
                sub_description=sub_desc[:200],
                method="Deduction" if is_deduction and method == "Standard (L×B×D)" else method[:60],
                is_deduction=is_deduction,
                nos=nos_val,
                length=length_val,
                breadth=breadth_val,
                depth=depth_val,
                multiplier=multiplier,
                formula_display=formula_display[:240],
                computed_quantity=signed_qty,
                unit=item.unit,
                is_rule=is_rule,
            )
            db.session.add(row)
            db.session.flush()
            sync_item_from_measurement_rows(item)
            db.session.commit()
            flash("Measurement row saved and BOQ quantity updated.", "success")
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "error")
        return redirect(url_for("item_measurements", item_id=item.id))

    @application.route("/measurements/<int:row_id>/delete", methods=["POST"])
    @login_required
    def delete_measurement_row(row_id):
        row = db.get_or_404(MeasurementRow, row_id)
        item = row.item
        _authorize_project(item.project)
        item_id = item.id
        try:
            db.session.delete(row)
            db.session.flush()
            sync_item_from_measurement_rows(item)
            db.session.commit()
            flash("Measurement row deleted and BOQ quantity updated.", "success")
        except ValueError as exc:
            db.session.rollback()
            flash(f"Cannot delete row: {exc}", "error")
        return redirect(url_for("item_measurements", item_id=item_id))

    @application.route("/projects/<int:project_id>/estimator", methods=["GET", "POST"])
    @login_required
    def quantity_estimator(project_id):
        project = _get_authorized_project_or_404(project_id)
        measured_items = [i for i in project.items if i.item_type == "Measured"]
        active_activity = (request.values.get("activity") or "earthwork_excavation").strip()
        if active_activity not in ACTIVITIES:
            active_activity = "earthwork_excavation"

        preview = None
        form_data = None
        submitted_openings = []

        if request.method == "POST":
            form_data = request.form
            submitted_openings = [
                op for op in _parse_openings_from_form(request.form)
                if any(str(op.get(k, "")).strip() for k in ("width", "height"))
                or (op.get("label") and not op["label"].startswith("Opening #"))
            ]
            action = (request.form.get("action") or "preview").strip()
            try:
                preview = _run_activity_from_form(active_activity, request.form)
                if action == "save":
                    target_item_id = (request.form.get("target_item_id") or "").strip()
                    custom_desc = (request.form.get("boq_description") or "").strip()
                    rate_raw = (request.form.get("rate") or "").strip()
                    rate_val = safe_float(rate_raw if rate_raw != "" else "0", "Rate", min_value=0.0)

                    if target_item_id:
                        target_item = EstimateItem.query.filter_by(
                            id=int(target_item_id), project_id=project.id, item_type="Measured"
                        ).first()
                        if not target_item:
                            raise ValueError("Selected target BOQ item was not found in this project.")
                        if target_item.unit != preview["unit"]:
                            raise ValueError(
                                f"Unit mismatch: target BOQ item uses '{target_item.unit}' while calculation produces '{preview['unit']}'. Create a new BOQ item instead."
                            )
                        item = target_item
                        if rate_raw != "":
                            item.rate = rate_val
                    else:
                        item_desc = custom_desc or preview["activity_name"]
                        raw_sec = (request.form.get("work_section") or "").strip()
                        sec = (
                            raw_sec
                            if raw_sec in ALLOWED_WORK_SECTIONS
                            else infer_work_section(preview["category"], item_desc, "Measured")
                        )
                        item = EstimateItem(
                            project_id=project.id,
                            description=item_desc[:200],
                            category=preview["category"],
                            work_section=sec,
                            item_type="Measured",
                            unit=preview["unit"],
                            measurement_notes=preview["is_code"][:250],
                            quantity=0.0,
                            rate=rate_val,
                            amount=0.0,
                        )
                        db.session.add(item)
                        db.session.flush()

                    for row_dict in preview["rows"]:
                        db.session.add(MeasurementRow(item_id=item.id, **row_dict))
                    db.session.flush()
                    sync_item_from_measurement_rows(item)
                    db.session.commit()
                    flash(
                        f"Saved {len(preview['rows'])} measurement row(s) to '{item.description}' "
                        f"(Net: {item.quantity:.3f} {item.unit}).",
                        "success",
                    )
                    return redirect(url_for("item_measurements", item_id=item.id))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")

        return render_template(
            "quantity_estimator.html",
            project=project,
            activities=ACTIVITIES,
            active_activity=active_activity,
            measured_items=measured_items,
            painting_coefficients=PAINTING_COEFFICIENTS,
            preview=preview,
            form_data=form_data,
            submitted_openings=submitted_openings,
        )

    @application.route("/projects/<int:project_id>/resources", methods=["GET", "POST"])
    @login_required
    def project_resources(project_id):
        project = _get_authorized_project_or_404(project_id)
        resource_map = ensure_project_resource_rates(project)
        db.session.commit()

        if request.method == "POST":
            action = (request.form.get("action") or "save_rates").strip()
            try:
                if action in ("switch_local", "switch_sor"):
                    new_source = "sor" if action == "switch_sor" else "local"
                    updated_items = 0
                    for item in project.items:
                        if item.rate_analysis:
                            item.rate_analysis.rate_source = new_source
                            recalculate_rate_analysis(item.rate_analysis)
                            updated_items += 1
                    db.session.commit()
                    label = "SOR rates" if new_source == "sor" else "Local Market rates"
                    flash(f"Switched {updated_items} rate-analysed item(s) to {label}.", "success")
                    return redirect(url_for("project_resources", project_id=project.id))

                if action == "add_custom_resource":
                    rname = (request.form.get("new_resource_name") or "").strip()
                    if not rname:
                        raise ValueError("Resource name is required.")
                    rtype = (request.form.get("new_resource_type") or "Material").strip()
                    if rtype not in ALLOWED_RESOURCE_TYPES:
                        raise ValueError("Resource type must be Material, Labour, or Equipment.")
                    runit = (request.form.get("new_resource_unit") or "unit").strip() or "unit"
                    lrate = safe_float(request.form.get("new_local_rate"), "Local market rate", min_value=0.0)
                    srate = safe_float(
                        request.form.get("new_sor_rate") if (request.form.get("new_sor_rate") or "").strip() else "0",
                        "SOR rate",
                        min_value=0.0,
                    )
                    sor_ref = (request.form.get("new_sor_reference") or "").strip() or "User-defined rate"
                    slug = "".join(ch if ch.isalnum() else "_" for ch in rname.lower()).strip("_")[:48] or "custom"
                    rkey = slug
                    suffix = 2
                    while rkey in resource_map:
                        rkey = f"{slug}_{suffix}"
                        suffix += 1
                    db.session.add(
                        ProjectResourceRate(
                            project_id=project.id,
                            resource_key=rkey,
                            resource_name=rname[:120],
                            resource_type=rtype,
                            unit=runit[:20],
                            local_rate=lrate,
                            sor_rate=srate,
                            sor_reference=sor_ref[:140],
                            is_demo_rate=False,
                        )
                    )
                    db.session.commit()
                    flash(f"Added custom resource '{rname}'.", "success")
                    return redirect(url_for("project_resources", project_id=project.id))

                if action == "tag_ap_sor":
                    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                    for res in project.resource_rates:
                        res.rate_source_label = "Andhra Pradesh SSR (Enter Verified Circle Rate)"
                        res.rate_edition_date = res.rate_edition_date or today_iso
                        res.sor_reference = res.rate_source_label
                    for item in project.items:
                        if item.rate_analysis:
                            item.rate_analysis.rate_source_label = "Andhra Pradesh SSR (Enter Verified Circle Rate)"
                            item.rate_analysis.rate_edition_date = item.rate_analysis.rate_edition_date or today_iso
                    db.session.commit()
                    flash("Applied configurable dated Andhra Pradesh SSR labels; enter your official circle rates below.", "success")
                    return redirect(url_for("project_resources", project_id=project.id))

                # Default: save all editable project resource rates and cascade to RateAnalysis components
                for res in project.resource_rates:
                    l_raw = request.form.get(f"local_rate_{res.id}")
                    s_raw = request.form.get(f"sor_rate_{res.id}")
                    ref_raw = (request.form.get(f"sor_ref_{res.id}") or "").strip()
                    date_raw = (request.form.get(f"rate_date_{res.id}") or "").strip()
                    quote_raw = (request.form.get(f"quote_ref_{res.id}") or "").strip()
                    new_local = safe_float(l_raw, f"{res.resource_name} local rate", min_value=0.0)
                    new_sor = safe_float(s_raw, f"{res.resource_name} SOR rate", min_value=0.0)
                    changed = (
                        new_local != res.local_rate
                        or new_sor != res.sor_rate
                        or (ref_raw and ref_raw != res.sor_reference)
                    )
                    res.local_rate = new_local
                    res.sor_rate = new_sor
                    if ref_raw:
                        res.sor_reference = ref_raw[:140]
                        res.rate_source_label = ref_raw[:140]
                    if date_raw:
                        res.rate_edition_date = date_raw[:30]
                    res.quotation_ref = quote_raw[:120]
                    if changed:
                        res.is_demo_rate = False

                    for item in project.items:
                        if item.rate_analysis:
                            if date_raw:
                                item.rate_analysis.rate_edition_date = date_raw[:30]
                            if ref_raw:
                                item.rate_analysis.rate_source_label = ref_raw[:140]
                            for comp in item.rate_analysis.components:
                                if comp.resource_key == res.resource_key:
                                    comp.local_rate = new_local
                                    comp.sor_rate = new_sor

                for item in project.items:
                    if item.rate_analysis:
                        recalculate_rate_analysis(item.rate_analysis)

                db.session.commit()
                flash("Project resource rates updated and all linked Rate Analyses & BOQ rates recalculated.", "success")
                return redirect(url_for("project_resources", project_id=project.id))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")

        aggregated = aggregate_project_resources(project.items)
        return render_template(
            "project_resources.html",
            project=project,
            resource_rates=project.resource_rates,
            aggregated=aggregated,
            resource_types=ALLOWED_RESOURCE_TYPES,
            chart_resources_json=_build_resources_chart(aggregated),
        )

    @application.route("/items/<int:item_id>/rate-analysis", methods=["GET", "POST"])
    @login_required
    def item_rate_analysis(item_id):
        item = db.get_or_404(EstimateItem, item_id)
        project = _authorize_project(item.project)
        resource_map = ensure_project_resource_rates(project)
        db.session.commit()

        if request.method == "POST":
            action = (request.form.get("action") or "save_analysis").strip()
            try:
                if action == "apply_template":
                    tpl_key = (request.form.get("template_key") or "").strip()
                    source = (request.form.get("rate_source") or "local").strip()
                    oh_pct = safe_percentage(request.form.get("overhead_pct"), "Overheads (%)", default=0.0)
                    pr_pct = safe_percentage(request.form.get("profit_pct"), "Contractor profit (%)", default=0.0)
                    tx_pct = safe_percentage(request.form.get("tax_pct"), "Tax (%)", default=0.0)
                    ra = apply_rate_template_to_item(
                        item,
                        tpl_key,
                        rate_source=source,
                        overhead_pct=oh_pct,
                        profit_pct=pr_pct,
                        tax_pct=tx_pct,
                    )
                    db.session.commit()
                    flash(
                        f"Applied '{ra.template_name}'. Computed unit rate: ₹{ra.computed_unit_rate:,.2f} / {item.unit}.",
                        "success",
                    )
                    return redirect(url_for("item_rate_analysis", item_id=item.id))

                # Ensure RateAnalysis container exists for custom/manual editing
                ra = item.rate_analysis
                if ra is None:
                    ra = RateAnalysis(
                        item_id=item.id,
                        template_key="custom",
                        template_name=f"Custom Rate Analysis ({item.description[:60]})",
                        basis_unit=item.unit,
                    )
                    db.session.add(ra)
                    db.session.flush()

                if action == "add_component":
                    rkey_choice = (request.form.get("catalog_resource_key") or "").strip()
                    if rkey_choice and rkey_choice != "__custom__":
                        res = resource_map.get(rkey_choice)
                        if res is None:
                            raise ValueError("Selected resource was not found in project library.")
                        rkey = res.resource_key
                        rname = res.resource_name
                        rtype = res.resource_type
                        runit = res.unit
                        default_local = res.local_rate
                        default_sor = res.sor_rate
                    else:
                        rname = (request.form.get("custom_name") or "").strip()
                        if not rname:
                            raise ValueError("Resource name is required for custom component.")
                        rtype = (request.form.get("custom_type") or "Material").strip()
                        if rtype not in ALLOWED_RESOURCE_TYPES:
                            raise ValueError("Resource type must be Material, Labour, or Equipment.")
                        runit = (request.form.get("custom_unit") or "unit").strip() or "unit"
                        rkey = "custom_" + ("".join(c if c.isalnum() else "_" for c in rname.lower()).strip("_")[:40] or "res")
                        default_local = 0.0
                        default_sor = 0.0

                    base_c = safe_float(request.form.get("base_coefficient"), "Base coefficient", min_value=0.0)
                    wastage = safe_percentage(request.form.get("wastage_pct"), "Wastage (%)", default=0.0)
                    lrate = safe_float(
                        request.form.get("comp_local_rate")
                        if (request.form.get("comp_local_rate") or "").strip() != ""
                        else str(default_local),
                        "Local market rate",
                        min_value=0.0,
                    )
                    srate = safe_float(
                        request.form.get("comp_sor_rate")
                        if (request.form.get("comp_sor_rate") or "").strip() != ""
                        else str(default_sor),
                        "SOR rate",
                        min_value=0.0,
                    )
                    formula_note = (request.form.get("formula_note") or "").strip()[:200]
                    eff_c = round(base_c * (1.0 + wastage / 100.0), 4)
                    db.session.add(
                        RateAnalysisComponent(
                            rate_analysis_id=ra.id,
                            resource_key=rkey,
                            resource_name=rname[:120],
                            resource_type=rtype,
                            unit=runit[:20],
                            formula_note=formula_note,
                            base_coefficient=base_c,
                            wastage_pct=wastage,
                            effective_coefficient=eff_c,
                            local_rate=lrate,
                            sor_rate=srate,
                            active_amount=round(eff_c * (srate if ra.rate_source == "sor" else lrate), 2),
                        )
                    )
                    db.session.flush()
                    recalculate_rate_analysis(ra)
                    db.session.commit()
                    flash(f"Added resource component '{rname}'.", "success")
                    return redirect(url_for("item_rate_analysis", item_id=item.id))

                # Save component table + indirect percentages + rate source
                source = (request.form.get("rate_source") or "local").strip()
                if source not in ALLOWED_RATE_SOURCES:
                    raise ValueError("Rate source must be 'local' or 'sor'.")

                ra.rate_source = source
                ra.transport_pct = safe_percentage(request.form.get("transport_pct"), "Transportation (%)", default=0.0)
                ra.other_charges_pct = safe_percentage(request.form.get("other_charges_pct"), "Other charges (%)", default=0.0)
                ra.overhead_pct = safe_percentage(request.form.get("overhead_pct"), "Overheads (%)", default=0.0)
                ra.profit_pct = safe_percentage(request.form.get("profit_pct"), "Contractor profit (%)", default=0.0)
                ra.tax_pct = safe_percentage(request.form.get("tax_pct"), "Tax (%)", default=0.0)
                ra.sync_to_boq = bool(request.form.get("sync_to_boq"))
                ra.notes = (request.form.get("notes") or "").strip()[:250]

                for comp in ra.components:
                    comp.base_coefficient = safe_float(
                        request.form.get(f"base_coeff_{comp.id}"),
                        f"{comp.resource_name} base coefficient",
                        min_value=0.0,
                    )
                    comp.wastage_pct = safe_percentage(
                        request.form.get(f"wastage_{comp.id}"),
                        f"{comp.resource_name} wastage (%)",
                        default=0.0,
                    )
                    comp.local_rate = safe_float(
                        request.form.get(f"local_rate_{comp.id}"),
                        f"{comp.resource_name} local rate",
                        min_value=0.0,
                    )
                    comp.sor_rate = safe_float(
                        request.form.get(f"sor_rate_{comp.id}"),
                        f"{comp.resource_name} SOR rate",
                        min_value=0.0,
                    )
                    fnote = request.form.get(f"formula_note_{comp.id}")
                    if fnote is not None:
                        comp.formula_note = fnote.strip()[:200]

                recalculate_rate_analysis(ra)
                db.session.commit()
                flash("Rate analysis saved and BOQ unit rate updated.", "success")
                return redirect(url_for("item_rate_analysis", item_id=item.id))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")

        dual = None
        if item.rate_analysis:
            dual = recalculate_rate_analysis(item.rate_analysis)

        return render_template(
            "rate_analysis.html",
            item=item,
            project=project,
            ra=item.rate_analysis,
            dual=dual,
            templates=RATE_TEMPLATES,
            resource_rates=project.resource_rates,
            resource_types=ALLOWED_RESOURCE_TYPES,
        )

    @application.route("/rate-components/<int:comp_id>/delete", methods=["POST"])
    @login_required
    def delete_rate_component(comp_id):
        comp = db.get_or_404(RateAnalysisComponent, comp_id)
        ra = comp.rate_analysis
        _authorize_project(ra.item.project)
        item_id = ra.item_id
        db.session.delete(comp)
        db.session.flush()
        recalculate_rate_analysis(ra)
        db.session.commit()
        flash("Resource component deleted and unit rate recalculated.", "success")
        return redirect(url_for("item_rate_analysis", item_id=item_id))

    @application.route("/projects/<int:project_id>/import", methods=["POST"])
    @login_required
    def import_excel(project_id):
        project = _get_authorized_project_or_404(project_id)
        file = request.files.get("measurement_file")
        try:
            validate_xlsx_upload(file)
        except ValueError as exc:
            sec_logger.warning("XLSX_UPLOAD_REJECTED user_id=%s project_id=%s reason=%s", g.current_user.id, project.id, exc)
            flash(str(exc), "error")
            return redirect(url_for("project_detail", project_id=project.id))

        safe_name = secure_filename(file.filename) or "import.xlsx"
        path = Path(application.config["UPLOAD_DIR"]) / f"{uuid.uuid4().hex}_{safe_name}"
        file.save(path)
        workbook = None
        try:
            workbook = load_workbook(path, data_only=True, read_only=True)
            sheet = workbook.active
            header_row = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), None)
            if not header_row:
                raise ValueError("The Excel sheet is empty. Row 1 must contain column headings.")
            if len(header_row) > 50:
                raise ValueError("Excel sheet exceeds the 50-column safety limit.")

            col_map = _parse_excel_header(header_row)
            has_dim_cols = any(k in col_map for k in ("nos", "length", "breadth", "depth"))
            if "description" not in col_map or "rate" not in col_map or (
                "quantity" not in col_map and not has_dim_cols
            ):
                raise ValueError(
                    "Row 1 must include 'Description', 'Rate', and 'Quantity' (or dimension columns)."
                )

            def cell(row_vals, key, default=None):
                idx = col_map.get(key)
                if idx is None or idx >= len(row_vals):
                    return default
                return row_vals[idx]

            rows_added = 0
            max_import_rows = 2000
            for row_num, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
                if row_num - 1 > max_import_rows:
                    raise ValueError(f"Excel import exceeds the {max_import_rows:,}-row limit per file.")
                if not row or all(v is None or str(v).strip() == "" for v in row):
                    continue
                try:
                    row_payload = {
                        "description": cell(row, "description", ""),
                        "category": cell(row, "category", "General"),
                        "item_type": cell(row, "item_type", "Measured"),
                        "unit": cell(row, "unit", ""),
                        "quantity": cell(row, "quantity", ""),
                        "nos": cell(row, "nos", ""),
                        "length": cell(row, "length", ""),
                        "breadth": cell(row, "breadth", ""),
                        "depth": cell(row, "depth", ""),
                        "rate": cell(row, "rate", ""),
                        "measurement_notes": cell(row, "measurement_notes", ""),
                    }
                    fields = _extract_item_fields(row_payload)
                except ValueError as row_exc:
                    raise ValueError(f"Row {row_num}: {row_exc}") from row_exc

                db.session.add(EstimateItem(project_id=project.id, **fields))
                rows_added += 1

            if rows_added == 0:
                raise ValueError("No valid measurement rows were found below row 1.")

            db.session.commit()
            flash(f"Imported {rows_added} estimate item(s).", "success")
        except (BadZipFile, InvalidFileException):
            db.session.rollback()
            flash("Import failed: file is not a valid .xlsx Excel workbook.", "error")
        except ValueError as exc:
            db.session.rollback()
            flash(f"Import failed: {exc}", "error")
        except Exception:
            db.session.rollback()
            sec_logger.warning("XLSX_IMPORT_ERROR user_id=%s project_id=%s", g.current_user.id, project.id)
            flash("Import failed: could not process the uploaded spreadsheet.", "error")
        finally:
            if workbook is not None:
                try:
                    workbook.close()
                except Exception:
                    pass
            path.unlink(missing_ok=True)
        return redirect(url_for("project_detail", project_id=project.id))

    @application.route("/projects/<int:project_id>/export.xlsx")
    @login_required
    def export_excel(project_id):
        project = _get_authorized_project_or_404(project_id)
        totals = project_totals(project)
        wb = Workbook()
        ws = wb.active
        ws.title = "Detailed Estimate"

        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill("solid", fgColor="183B56")
        bold_font = Font(bold=True)

        ws.append(_safe_excel_row(["Project", project.name]))
        ws.append(_safe_excel_row(["Building type", project.building_type]))
        ws.append(_safe_excel_row(["Location", project.location or "Not specified"]))
        ws.append(["Floors", project.floors])
        ws.append(["Area per floor (m2)", totals["area_per_floor"]])
        ws.append(["Total built-up area (m2)", totals["total_built_up_area"]])
        ws.append([])

        headers = [
            "S.No.",
            "Description",
            "Item Type",
            "Category",
            "Measurement Breakdown",
            "Unit",
            "Quantity",
            "Rate (INR)",
            "Amount (INR)",
        ]
        ws.append(headers)
        header_row_idx = ws.max_row
        for cell in ws[header_row_idx]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center")

        for i, item in enumerate(project.items, 1):
            ws.append(
                _safe_excel_row(
                    [
                        i,
                        item.description,
                        item.item_type,
                        item.category,
                        item.measurement_breakdown or "-",
                        item.unit,
                        item.quantity,
                        item.rate,
                        item.amount,
                    ]
                )
            )

        ws.append([])
        summary_rows = [
            ("Measured items subtotal", totals["measured_total"]),
            ("Provisional items subtotal", totals["provisional_total"]),
            ("Lump-sum items subtotal", totals["lump_sum_total"]),
            ("Direct items subtotal", totals["subtotal"]),
            (f"Contingency ({totals['contingency_pct']:.2f}%)", totals["contingency"]),
            (f"Overheads ({totals['overhead_pct']:.2f}%)", totals["overheads"]),
            (f"Contractor profit ({totals['contractor_profit_pct']:.2f}%)", totals["contractor_profit"]),
            ("Pre-tax estimated total", totals["pre_tax_total"]),
            (f"GST ({totals['gst_pct']:.2f}%)", totals["gst_amount"]),
            ("Grand total (INR)", totals["grand_total"]),
            ("Cost per m2 (total built-up area)", totals["cost_per_sqm"]),
        ]
        for label, value in summary_rows:
            ws.append(["", "", "", "", "", "", "", label, value])
            if label in ("Direct items subtotal", "Pre-tax estimated total", "Grand total (INR)"):
                ws.cell(row=ws.max_row, column=8).font = bold_font
                ws.cell(row=ws.max_row, column=9).font = bold_font

        widths = [8, 34, 14, 16, 30, 10, 12, 30, 16]
        for idx, width in enumerate(widths, start=1):
            col_letter = ws.cell(row=1, column=idx).column_letter
            ws.column_dimensions[col_letter].width = width

        # Sheet 2: Detailed Measurement Book
        mb_ws = wb.create_sheet("Measurement Book")
        mb_headers = [
            "BOQ #",
            "BOQ Item",
            "Sub-Description",
            "Method",
            "Add / Deduct",
            "Nos",
            "Length",
            "Breadth",
            "Depth",
            "Factor",
            "Formula",
            "Computed Qty",
            "Unit",
            "IS 1200 Rule",
        ]
        mb_ws.append(mb_headers)
        for cell in mb_ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center")

        for item_idx, item in enumerate(project.items, 1):
            for row in item.measurement_rows:
                mb_ws.append(
                    _safe_excel_row(
                        [
                            item_idx,
                            item.description,
                            row.sub_description,
                            row.method,
                            "Deduct" if row.is_deduction else "Add",
                            row.nos,
                            row.length,
                            row.breadth,
                            row.depth,
                            row.multiplier,
                            row.formula_display,
                            row.computed_quantity,
                            row.unit,
                            row.is_rule,
                        ]
                    )
                )
        mb_widths = [8, 28, 30, 22, 12, 8, 10, 10, 10, 10, 34, 14, 8, 38]
        for idx, width in enumerate(mb_widths, start=1):
            col_letter = mb_ws.cell(row=1, column=idx).column_letter
            mb_ws.column_dimensions[col_letter].width = width

        # Sheet 3: Rate Analysis Breakdown
        ra_ws = wb.create_sheet("Rate Analysis")
        ra_headers = [
            "BOQ #",
            "BOQ Item",
            "Template / Method",
            "Resource",
            "Type",
            "Formula / Note",
            "Unit",
            "Base Coeff",
            "Wastage (%)",
            "Effective Coeff",
            "Local Rate (INR)",
            "SOR Rate (INR)",
            "Active Line Cost (INR)",
            "Computed Unit Rate (INR)",
        ]
        ra_ws.append(ra_headers)
        for cell in ra_ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center")

        for item_idx, item in enumerate(project.items, 1):
            ra = item.rate_analysis
            if not ra:
                continue
            for comp in ra.components:
                ra_ws.append(
                    _safe_excel_row(
                        [
                            item_idx,
                            item.description,
                            ra.template_name,
                            comp.resource_name,
                            comp.resource_type,
                            comp.formula_note or "-",
                            comp.unit,
                            comp.base_coefficient,
                            comp.wastage_pct,
                            comp.effective_coefficient,
                            comp.local_rate,
                            comp.sor_rate,
                            comp.active_amount,
                            ra.computed_unit_rate,
                        ]
                    )
                )
            ra_ws.append(
                [
                    item_idx,
                    item.description,
                    f"Indirects ({ra.rate_source.upper()})",
                    "Transport + Other + Overheads + Profit + Tax",
                    "Markup",
                    f"T:{ra.transport_pct}% O:{ra.other_charges_pct}% OH:{ra.overhead_pct}% P:{ra.profit_pct}% Tax:{ra.tax_pct}%",
                    item.unit,
                    None,
                    None,
                    None,
                    None,
                    None,
                    round(ra.transport_cost + ra.other_charges + ra.overheads + ra.contractor_profit + ra.tax_amount, 2),
                    ra.computed_unit_rate,
                ]
            )
        ra_widths = [8, 28, 28, 30, 12, 34, 10, 12, 12, 14, 16, 16, 18, 20]
        for idx, width in enumerate(ra_widths, start=1):
            col_letter = ra_ws.cell(row=1, column=idx).column_letter
            ra_ws.column_dimensions[col_letter].width = width

        # Sheet 4: Aggregated Total Material, Labour & Equipment Requirement Statement
        res_ws = wb.create_sheet("Resource Statement")
        res_headers = [
            "Resource",
            "Category",
            "Unit",
            "Total Required Quantity",
            "Quantity (Tonnes if Steel)",
            "Local Rate (INR)",
            "Local Cost (INR)",
            "SOR Rate (INR)",
            "SOR Cost (INR)",
        ]
        res_ws.append(res_headers)
        for cell in res_ws[1]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center")

        agg = aggregate_project_resources(project.items)
        for res_row in agg["resources"]:
            res_ws.append(
                [
                    res_row["resource_name"],
                    res_row["resource_type"],
                    res_row["unit"],
                    res_row["total_quantity"],
                    res_row["tonnes"] if res_row["tonnes"] is not None else "-",
                    res_row["local_rate"],
                    res_row["local_cost"],
                    res_row["sor_rate"],
                    res_row["sor_cost"],
                ]
            )
        res_ws.append([])
        res_ws.append(["", "", "", "", "Direct Resource Total", "", agg["summary"]["local_direct_total"], "", agg["summary"]["sor_direct_total"]])
        res_widths = [34, 14, 10, 22, 24, 16, 16, 16, 16]
        for idx, width in enumerate(res_widths, start=1):
            col_letter = res_ws.cell(row=1, column=idx).column_letter
            res_ws.column_dimensions[col_letter].width = width

        # Sheet 5 (when BBS rows exist): Bar Bending Schedule
        if project.bbs_rows:
            bbs_ws = wb.create_sheet("Bar Bending Schedule")
            bbs_headers = [
                "S.No.",
                "Bar Mark",
                "Member",
                "Shape",
                "Dia (mm)",
                "Members",
                "Bars/Member",
                "Total Bars",
                "Cutting Length (m)",
                "Total Length (m)",
                "Unit Wt (kg/m)",
                "Total Wt (kg)",
                "Formula",
                "Assumptions",
            ]
            bbs_ws.append(bbs_headers)
            for cell in bbs_ws[1]:
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal="center")

            for idx, r in enumerate(project.bbs_rows, 1):
                bbs_ws.append(
                    _safe_excel_row(
                        [
                            idx,
                            r.bar_mark,
                            r.member_type,
                            r.shape,
                            r.diameter_mm,
                            r.member_count,
                            r.bars_per_member,
                            r.total_bars,
                            r.cutting_length_m,
                            r.total_length_m,
                            r.unit_weight_kg_per_m,
                            r.total_weight_kg,
                            r.formula_display,
                            r.assumptions,
                        ]
                    )
                )
            bbs_sum = summarize_bbs(project.bbs_rows)
            bbs_ws.append([])
            bbs_ws.append(["", "", "", "", "", "", "", "", "", "", "Total (kg)", bbs_sum["total_weight_kg"]])
            bbs_ws.append(["", "", "", "", "", "", "", "", "", "", "Total (tonnes)", bbs_sum["total_weight_tonnes"]])
            bbs_widths = [8, 24, 12, 20, 10, 10, 12, 12, 18, 16, 14, 14, 38, 42]
            for idx, width in enumerate(bbs_widths, start=1):
                col_letter = bbs_ws.cell(row=1, column=idx).column_letter
                bbs_ws.column_dimensions[col_letter].width = width

        output = BytesIO()
        wb.save(output)
        output.seek(0)
        return send_file(
            output,
            as_attachment=True,
            download_name=f"project_{project.id}_estimate.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    @application.route("/projects/<int:project_id>/export.pdf")
    @login_required
    def export_pdf(project_id):
        project = _get_authorized_project_or_404(project_id)
        totals = project_totals(project)
        output = BytesIO()
        doc = SimpleDocTemplate(
            output, pagesize=landscape(A4), rightMargin=28, leftMargin=28, topMargin=28, bottomMargin=28
        )
        styles = getSampleStyleSheet()
        story = [
            Paragraph("Construction Cost Estimate & Measurement Book", styles["Title"]),
            Paragraph(project.name, styles["Heading2"]),
            Paragraph(
                f"Type: {project.building_type} | Location: {project.location or 'Not specified'} | "
                f"Floors: {project.floors} | Area/floor: {totals['area_per_floor']:.2f} m² | "
                f"Total built-up area: {totals['total_built_up_area']:.2f} m² | "
                f"Cost/m²: INR {totals['cost_per_sqm']:,.2f}",
                styles["Normal"],
            ),
            Spacer(1, 12),
        ]

        data = [
            ["S.No.", "Description", "Type", "Category", "Breakdown / Summary", "Unit", "Quantity", "Rate (INR)", "Amount (INR)"]
        ]
        for i, item in enumerate(project.items, 1):
            data.append(
                [
                    str(i),
                    Paragraph(item.description, styles["Normal"]),
                    item.item_type,
                    item.category,
                    Paragraph(item.measurement_breakdown or "-", styles["Normal"]),
                    item.unit,
                    f"{item.quantity:.3f}",
                    f"{item.rate:,.2f}",
                    f"{item.amount:,.2f}",
                ]
            )

        data.extend(
            [
                ["", "", "", "", "", "", "", "Measured items subtotal", f"{totals['measured_total']:,.2f}"],
                ["", "", "", "", "", "", "", "Provisional items subtotal", f"{totals['provisional_total']:,.2f}"],
                ["", "", "", "", "", "", "", "Lump-sum items subtotal", f"{totals['lump_sum_total']:,.2f}"],
                ["", "", "", "", "", "", "", "Direct items subtotal", f"{totals['subtotal']:,.2f}"],
                ["", "", "", "", "", "", "", f"Contingency ({totals['contingency_pct']:.2f}%)", f"{totals['contingency']:,.2f}"],
                ["", "", "", "", "", "", "", f"Overheads ({totals['overhead_pct']:.2f}%)", f"{totals['overheads']:,.2f}"],
                ["", "", "", "", "", "", "", f"Contractor profit ({totals['contractor_profit_pct']:.2f}%)", f"{totals['contractor_profit']:,.2f}"],
                ["", "", "", "", "", "", "", "Pre-tax estimated total", f"{totals['pre_tax_total']:,.2f}"],
                ["", "", "", "", "", "", "", f"GST ({totals['gst_pct']:.2f}%)", f"{totals['gst_amount']:,.2f}"],
                ["", "", "", "", "", "", "", "Grand total (INR)", f"{totals['grand_total']:,.2f}"],
                ["", "", "", "", "", "", "", "Cost / m² (total built-up area)", f"{totals['cost_per_sqm']:,.2f}"],
            ]
        )

        col_widths = [32, 180, 62, 74, 125, 38, 55, 120, 95]
        table = Table(data, colWidths=col_widths, repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183B56")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("PADDING", (0, 0), (-1, -1), 5),
                    ("ALIGN", (6, 1), (-1, -1), "RIGHT"),
                    ("FONTNAME", (7, -2), (-1, -2), "Helvetica-Bold"),
                ]
            )
        )
        story.append(table)

        mb_rows_present = any(item.measurement_rows for item in project.items)
        if mb_rows_present:
            story.append(Spacer(1, 16))
            story.append(Paragraph("Detailed Measurement Book (IS 1200)", styles["Heading2"]))
            mb_data = [["BOQ #", "Item / Sub-Description", "Method", "Formula", "Qty", "Unit", "Rule Reference"]]
            for item_idx, item in enumerate(project.items, 1):
                for row in item.measurement_rows:
                    mb_data.append(
                        [
                            str(item_idx),
                            Paragraph(f"<b>{item.description}</b><br/>{row.sub_description}", styles["Normal"]),
                            row.method,
                            Paragraph(row.formula_display, styles["Normal"]),
                            f"{row.computed_quantity:.3f}",
                            row.unit,
                            Paragraph(row.is_rule or "-", styles["Normal"]),
                        ]
                    )
            mb_table = Table(mb_data, colWidths=[34, 175, 95, 185, 52, 34, 206], repeatRows=1)
            mb_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#247BA0")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("PADDING", (0, 0), (-1, -1), 4),
                        ("ALIGN", (4, 1), (4, -1), "RIGHT"),
                    ]
                )
            )
            story.append(mb_table)

        agg = aggregate_project_resources(project.items)
        if agg["resources"]:
            story.append(Spacer(1, 16))
            story.append(Paragraph("Total Material, Labour & Equipment Requirement Statement", styles["Heading2"]))
            res_data = [["Resource", "Type", "Unit", "Total Qty", "Local Rate", "Local Cost (INR)", "SOR Rate", "SOR Cost (INR)"]]
            for r in agg["resources"]:
                qty_label = f"{r['total_quantity']:,.3f}"
                if r["tonnes"] is not None:
                    qty_label += f" ({r['tonnes']:.3f} t)"
                res_data.append(
                    [
                        Paragraph(r["resource_name"], styles["Normal"]),
                        r["resource_type"],
                        r["unit"],
                        qty_label,
                        f"{r['local_rate']:,.2f}",
                        f"{r['local_cost']:,.2f}",
                        f"{r['sor_rate']:,.2f}",
                        f"{r['sor_cost']:,.2f}",
                    ]
                )
            res_data.append(
                [
                    "",
                    "",
                    "",
                    "Direct Total",
                    "",
                    f"{agg['summary']['local_direct_total']:,.2f}",
                    "",
                    f"{agg['summary']['sor_direct_total']:,.2f}",
                ]
            )
            res_table = Table(res_data, colWidths=[200, 62, 42, 105, 80, 106, 80, 106], repeatRows=1)
            res_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183B56")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("PADDING", (0, 0), (-1, -1), 4),
                        ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
                        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                    ]
                )
            )
            story.append(res_table)

        if project.bbs_rows:
            bbs_sum = summarize_bbs(project.bbs_rows)
            story.append(Spacer(1, 16))
            story.append(
                Paragraph(
                    f"Bar Bending Schedule Summary (Total: {bbs_sum['total_weight_kg']:,.3f} kg / {bbs_sum['total_weight_tonnes']:.4f} t)",
                    styles["Heading2"],
                )
            )
            bbs_data = [["Bar Mark", "Member", "Dia (mm)", "Total Bars", "Cut Len (m)", "Total Len (m)", "Weight (kg)", "Formula"]]
            for r in project.bbs_rows:
                bbs_data.append(
                    [
                        Paragraph(r.bar_mark, styles["Normal"]),
                        r.member_type,
                        f"{r.diameter_mm:g}",
                        str(r.total_bars),
                        f"{r.cutting_length_m:.3f}",
                        f"{r.total_length_m:.3f}",
                        f"{r.total_weight_kg:.3f}",
                        Paragraph(r.formula_display, styles["Normal"]),
                    ]
                )
            bbs_table = Table(bbs_data, colWidths=[125, 65, 48, 56, 62, 68, 65, 292], repeatRows=1)
            bbs_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183B56")),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("PADDING", (0, 0), (-1, -1), 4),
                        ("ALIGN", (2, 1), (6, -1), "RIGHT"),
                    ]
                )
            )
            story.append(bbs_table)

        story.append(Spacer(1, 12))
        story.append(
            Paragraph(
                "Note: Measured quantities, provisional allowances, lump-sum items, markups and GST percentages are "
                "project-configurable assumptions. Verify drawings, specifications and applicable SOR before procurement.",
                styles["Italic"],
            )
        )
        doc.build(story)
        output.seek(0)
        return send_file(
            output,
            as_attachment=True,
            download_name=f"project_{project.id}_estimate.pdf",
            mimetype="application/pdf",
        )

    @application.route("/projects/<int:project_id>/forecast", methods=["GET", "POST"])
    @login_required
    def forecast(project_id):
        project = _get_authorized_project_or_404(project_id)
        totals = project_totals(project)
        # Transparent what-if rate sensitivity arithmetic on verified BOQ items
        scenarios = []
        for label, factor in (
            ("Rates decrease by 5%", 0.95),
            ("Current estimate", 1.00),
            ("Rates increase by 5%", 1.05),
            ("Rates increase by 10%", 1.10),
        ):
            scaled_grand = round(totals["grand_total"] * factor, 2)
            scaled_per_sqm = (
                round(scaled_grand / totals["total_built_up_area"], 2)
                if totals["total_built_up_area"] > 0
                else 0.0
            )
            scenarios.append({"label": label, "value": scaled_grand, "cost_per_sqm": scaled_per_sqm})

        # Explainable scikit-learn early-stage cost forecasting (benchmark prototype)
        default_area = totals["total_built_up_area"] if totals["total_built_up_area"] >= 10.0 else 120.0
        form_vals = {
            "total_built_up_area_m2": str(default_area),
            "floors": str(project.floors),
            "location_cost_index": "1.00",
            "foundation_type": "Isolated Footing",
            "finish_grade": "Standard",
            "cement_price_index": "1.00",
            "steel_price_index": "1.00",
            "model_name": "",
        }
        if request.method == "POST":
            for k in form_vals:
                if request.form.get(k) is not None:
                    form_vals[k] = request.form.get(k).strip()

        ml_forecast = None
        benchmark_ran = False
        forecast_error = None
        try:
            ml_forecast = predict_project_cost(
                total_built_up_area_m2=form_vals["total_built_up_area_m2"],
                floors=form_vals["floors"],
                location_cost_index=form_vals["location_cost_index"],
                foundation_type=form_vals["foundation_type"],
                finish_grade=form_vals["finish_grade"],
                cement_price_index=form_vals["cement_price_index"],
                steel_price_index=form_vals["steel_price_index"],
                model_name=form_vals["model_name"] or None,
                boq_grand_total=totals["grand_total"],
            )
            if request.method == "POST":
                benchmark_ran = True
                flash(
                    f"ML cost benchmark updated using {ml_forecast['selected_model']}: "
                    f"₹{ml_forecast['predicted_total']:,.2f} "
                    f"({form_vals['total_built_up_area_m2']} m², {form_vals['floors']} floor(s), "
                    f"{form_vals['foundation_type']}, {form_vals['finish_grade']}).",
                    "success",
                )
        except ValueError as exc:
            forecast_error = str(exc)
            flash(forecast_error, "error")
            safe_floors = max(1, min(200, int(project.floors or 1)))
            ml_forecast = predict_project_cost(
                total_built_up_area_m2=default_area,
                floors=safe_floors,
                boq_grand_total=totals["grand_total"],
            )

        sens_chart, model_chart = _build_forecast_charts(ml_forecast)
        return render_template(
            "forecast.html",
            project=project,
            scenarios=scenarios,
            totals=totals,
            ml_forecast=ml_forecast,
            form_vals=form_vals,
            foundation_types=FOUNDATION_TYPES,
            finish_grades=FINISH_GRADES,
            chart_sensitivity_json=sens_chart,
            chart_models_json=model_chart,
            benchmark_ran=benchmark_ran,
            forecast_error=forecast_error,
        )

    # ---------- STEP 4: BAR BENDING SCHEDULE (BBS) & STRUCTURED BOQ / ABSTRACT ----------

    @application.route("/projects/<int:project_id>/boq")
    @login_required
    def structured_boq(project_id):
        project = _get_authorized_project_or_404(project_id)
        totals = project_totals(project)
        abstract = build_abstract_estimate(project, totals)
        bbs_summary = summarize_bbs(project.bbs_rows)
        sec_chart, cat_chart = _build_boq_charts(abstract)
        return render_template(
            "structured_boq.html",
            project=project,
            totals=totals,
            abstract=abstract,
            bbs_summary=bbs_summary,
            chart_sections_json=sec_chart,
            chart_categories_json=cat_chart,
        )

    @application.route("/projects/<int:project_id>/verification")
    @login_required
    def verification_report(project_id):
        project = _get_authorized_project_or_404(project_id)
        totals = project_totals(project)
        abstract = build_abstract_estimate(project, totals)
        aggregated = aggregate_project_resources(project.items)
        project_audit = audit_project_consistency(project, totals, abstract, aggregated)
        g2_checks = run_g2_benchmark_cross_check()
        return render_template(
            "verification.html",
            project=project,
            totals=totals,
            project_audit=project_audit,
            g2_checks=g2_checks,
        )

    @application.route("/projects/<int:project_id>/verification.pdf")
    @login_required
    def export_verification_pdf(project_id):
        project = _get_authorized_project_or_404(project_id)
        totals = project_totals(project)
        abstract = build_abstract_estimate(project, totals)
        aggregated = aggregate_project_resources(project.items)
        project_audit = audit_project_consistency(project, totals, abstract, aggregated)
        g2_checks = run_g2_benchmark_cross_check()

        output = BytesIO()
        doc = SimpleDocTemplate(
            output, pagesize=landscape(A4), rightMargin=28, leftMargin=28, topMargin=28, bottomMargin=28
        )
        styles = getSampleStyleSheet()
        story = [
            Paragraph("Verification & Calculation Audit Report (IS 1200 / IS 2502)", styles["Title"]),
            Paragraph(f"Project: {project.name} ({totals['total_built_up_area']:.2f} m2 built-up)", styles["Heading2"]),
            Spacer(1, 8),
            Paragraph("1. Active Project Consistency Audit", styles["Heading3"]),
        ]
        audit_rows = [["Audit Check", "Expected", "Observed", "Status"]]
        for row in project_audit:
            audit_rows.append(
                [
                    Paragraph(row["check"], styles["Normal"]),
                    Paragraph(row["expected"], styles["Normal"]),
                    Paragraph(row["actual"], styles["Normal"]),
                    "PASS" if row["passed"] else "REVIEW",
                ]
            )
        t1 = Table(audit_rows, colWidths=[180, 240, 290, 70], repeatRows=1)
        t1.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183B56")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("PADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.extend([t1, Spacer(1, 14), Paragraph("2. Standard G+2 Benchmark (12m x 10m x 3 = 360 m2): Manual vs Engine", styles["Heading3"])])
        g2_rows = [["Activity", "Standard", "Manual Formula", "Manual", "Software", "Unit", "Diff", "Status"]]
        for c in g2_checks:
            g2_rows.append(
                [
                    Paragraph(c["activity"], styles["Normal"]),
                    c["is_code"],
                    Paragraph(c["formula"], styles["Normal"]),
                    f"{c['manual_value']:.4f}",
                    f"{c['software_value']:.4f}",
                    c["unit"],
                    f"{c['diff']:+.4f}",
                    c["status"],
                ]
            )
        t2 = Table(g2_rows, colWidths=[150, 95, 220, 62, 62, 40, 60, 56], repeatRows=1)
        t2.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183B56")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("PADDING", (0, 0), (-1, -1), 4),
                    ("ALIGN", (3, 1), (6, -1), "RIGHT"),
                ]
            )
        )
        story.append(t2)
        doc.build(story)
        output.seek(0)
        return send_file(
            output,
            as_attachment=True,
            download_name=f"project_{project.id}_verification_report.pdf",
            mimetype="application/pdf",
        )

    @application.route("/projects/<int:project_id>/bbs", methods=["GET", "POST"])
    @login_required
    def project_bbs(project_id):
        project = _get_authorized_project_or_404(project_id)
        form_data = None
        if request.method == "POST":
            form_data = request.form
            try:
                calc = calculate_bbs_bar(
                    bar_mark=request.form.get("bar_mark", ""),
                    member_type=request.form.get("member_type", "Beam"),
                    shape=request.form.get("shape", "straight_or_u_bar"),
                    diameter_mm=request.form.get("diameter_mm"),
                    member_count=request.form.get("member_count", "1"),
                    cover_mm=request.form.get("cover_mm", "40"),
                    member_length=request.form.get("member_length"),
                    cover_ends=request.form.get("cover_ends", "2"),
                    end_leg_1=request.form.get("end_leg_1", "0"),
                    end_leg_2=request.form.get("end_leg_2", "0"),
                    member_width=request.form.get("member_width"),
                    member_depth=request.form.get("member_depth"),
                    crank_count=request.form.get("crank_count", "1"),
                    crank_depth_mm=request.form.get("crank_depth_mm", "0"),
                    n_hooks=request.form.get("n_hooks", "0"),
                    hook_d_factor=request.form.get("hook_d_factor", "10"),
                    lap_count=request.form.get("lap_count", "0"),
                    lap_d_factor=request.form.get("lap_d_factor", "50"),
                    bends_45=request.form.get("bends_45", "0"),
                    bends_90=request.form.get("bends_90", "0"),
                    bends_135=request.form.get("bends_135", "0"),
                    bars_per_member=request.form.get("bars_per_member") or None,
                    dist_length_m=request.form.get("dist_length_m"),
                    spacing_mm=request.form.get("spacing_mm"),
                    deduct_cover_from_dist=bool(request.form.get("deduct_cover_from_dist")),
                )
                row = BarBendingRow(project_id=project.id, **calc)
                db.session.add(row)
                db.session.commit()
                flash(
                    f"Added BBS bar '{row.bar_mark}' ({row.total_bars} bars, {row.total_weight_kg:.3f} kg).",
                    "success",
                )
                return redirect(url_for("project_bbs", project_id=project.id))
            except ValueError as exc:
                db.session.rollback()
                flash(str(exc), "error")

        bbs_summary = summarize_bbs(project.bbs_rows)
        return render_template(
            "bbs.html",
            project=project,
            bbs_rows=project.bbs_rows,
            bbs_summary=bbs_summary,
            member_types=ALLOWED_BBS_MEMBERS,
            bar_shapes=ALLOWED_BAR_SHAPES,
            form_data=form_data,
        )

    @application.route("/bbs/<int:row_id>/delete", methods=["POST"])
    @login_required
    def delete_bbs_row(row_id):
        row = db.get_or_404(BarBendingRow, row_id)
        _authorize_project(row.project)
        pid = row.project_id
        db.session.delete(row)
        db.session.commit()
        flash("BBS entry deleted.", "success")
        return redirect(url_for("project_bbs", project_id=pid))

    @application.route("/projects/<int:project_id>/bbs/sync-boq", methods=["POST"])
    @login_required
    def sync_bbs_to_boq(project_id):
        project = _get_authorized_project_or_404(project_id)
        if not project.bbs_rows:
            flash("Add at least one BBS bar entry before syncing to BOQ.", "error")
            return redirect(url_for("project_bbs", project_id=project.id))

        rate_raw = (request.form.get("steel_rate") or "").strip()
        try:
            item = EstimateItem.query.filter_by(
                project_id=project.id,
                category="Steel",
                description="Reinforcement Steel (from Bar Bending Schedule)",
            ).first()

            if item is None:
                rate_val = safe_float(rate_raw if rate_raw != "" else "72", "Steel rate (INR/kg)", min_value=0.0)
                item = EstimateItem(
                    project_id=project.id,
                    description="Reinforcement Steel (from Bar Bending Schedule)",
                    category="Steel",
                    work_section="Superstructure",
                    item_type="Measured",
                    unit="kg",
                    measurement_notes="IS 2502 / SP 34 Bar Bending Schedule synced to BOQ",
                    quantity=0.0,
                    rate=rate_val,
                    amount=0.0,
                )
                db.session.add(item)
                db.session.flush()
            else:
                if rate_raw != "":
                    item.rate = safe_float(rate_raw, "Steel rate (INR/kg)", min_value=0.0)
                for old_mb in list(item.measurement_rows):
                    db.session.delete(old_mb)
                db.session.flush()

            for bbs in project.bbs_rows:
                db.session.add(
                    MeasurementRow(
                        item_id=item.id,
                        sub_description=f"{bbs.member_type}: {bbs.bar_mark} (Ø{bbs.diameter_mm:g} mm)",
                        method="BBS (IS 2502 / d²/162)",
                        is_deduction=False,
                        nos=float(bbs.total_bars),
                        length=float(bbs.cutting_length_m),
                        multiplier=float(bbs.unit_weight_kg_per_m),
                        formula_display=f"{bbs.total_bars} × {bbs.cutting_length_m:.3f} m × {bbs.unit_weight_kg_per_m:.4f} kg/m = {bbs.total_weight_kg:.3f} kg",
                        computed_quantity=round(float(bbs.total_weight_kg), 4),
                        unit="kg",
                        is_rule=bbs.assumptions[:200],
                    )
                )
            db.session.flush()
            sync_item_from_measurement_rows(item)
            if item.rate_analysis:
                recalculate_rate_analysis(item.rate_analysis)
            db.session.commit()
            flash(
                f"Synced {len(project.bbs_rows)} BBS rows ({item.quantity:.3f} kg) to BOQ & Measurement Book.",
                "success",
            )
            return redirect(url_for("project_detail", project_id=project.id))
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "error")
            return redirect(url_for("project_bbs", project_id=project.id))

    @application.route("/projects/<int:project_id>/bbs.xlsx")
    @login_required
    def export_bbs_excel(project_id):
        project = _get_authorized_project_or_404(project_id)
        bbs_sum = summarize_bbs(project.bbs_rows)
        wb = Workbook()
        ws = wb.active
        ws.title = "Bar Bending Schedule"
        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill("solid", fgColor="183B56")

        ws.append(_safe_excel_row(["Project", project.name]))
        ws.append(["Standard", "IS 2502 / SP 34 (Unit weight = d²/162 kg/m)"])
        ws.append([])
        ws.append(
            [
                "S.No.",
                "Bar Mark",
                "Member",
                "Shape",
                "Dia (mm)",
                "Members",
                "Bars/Member",
                "Total Bars",
                "Cutting Length (m)",
                "Total Length (m)",
                "Unit Wt (kg/m)",
                "Total Weight (kg)",
                "Formula",
                "Assumptions",
            ]
        )
        for cell in ws[ws.max_row]:
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center")

        for idx, r in enumerate(project.bbs_rows, 1):
            ws.append(
                _safe_excel_row(
                    [
                        idx,
                        r.bar_mark,
                        r.member_type,
                        r.shape,
                        r.diameter_mm,
                        r.member_count,
                        r.bars_per_member,
                        r.total_bars,
                        r.cutting_length_m,
                        r.total_length_m,
                        r.unit_weight_kg_per_m,
                        r.total_weight_kg,
                        r.formula_display,
                        r.assumptions,
                    ]
                )
            )
        ws.append([])
        ws.append(["", "", "", "", "", "", "", "", "", "", "Total (kg)", bbs_sum["total_weight_kg"]])
        ws.append(["", "", "", "", "", "", "", "", "", "", "Total (tonnes)", bbs_sum["total_weight_tonnes"]])
        output = BytesIO()
        wb.save(output)
        output.seek(0)
        return send_file(
            output,
            as_attachment=True,
            download_name=f"project_{project.id}_bbs.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    @application.route("/projects/<int:project_id>/bbs.pdf")
    @login_required
    def export_bbs_pdf(project_id):
        project = _get_authorized_project_or_404(project_id)
        bbs_sum = summarize_bbs(project.bbs_rows)
        output = BytesIO()
        doc = SimpleDocTemplate(
            output, pagesize=landscape(A4), rightMargin=28, leftMargin=28, topMargin=28, bottomMargin=28
        )
        styles = getSampleStyleSheet()
        story = [
            Paragraph("Bar Bending Schedule (IS 2502 / SP 34)", styles["Title"]),
            Paragraph(project.name, styles["Heading2"]),
            Paragraph(
                f"Total Bars: {bbs_sum['total_bars']} | Total Length: {bbs_sum['total_length_m']:,.3f} m | "
                f"Total Weight: {bbs_sum['total_weight_kg']:,.3f} kg ({bbs_sum['total_weight_tonnes']:.4f} tonnes)",
                styles["Normal"],
            ),
            Spacer(1, 12),
        ]
        data = [["#", "Bar Mark", "Member", "Dia (mm)", "Members", "Total Bars", "Cut Len (m)", "Total Len (m)", "Wt (kg)", "Formula"]]
        for idx, r in enumerate(project.bbs_rows, 1):
            data.append(
                [
                    str(idx),
                    Paragraph(r.bar_mark, styles["Normal"]),
                    r.member_type,
                    f"{r.diameter_mm:g}",
                    str(r.member_count),
                    str(r.total_bars),
                    f"{r.cutting_length_m:.3f}",
                    f"{r.total_length_m:.3f}",
                    f"{r.total_weight_kg:.3f}",
                    Paragraph(r.formula_display, styles["Normal"]),
                ]
            )
        tbl = Table(data, colWidths=[26, 120, 60, 46, 52, 56, 62, 68, 62, 230], repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183B56")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("PADDING", (0, 0), (-1, -1), 4),
                    ("ALIGN", (3, 1), (8, -1), "RIGHT"),
                ]
            )
        )
        story.append(tbl)
        doc.build(story)
        output.seek(0)
        return send_file(
            output,
            as_attachment=True,
            download_name=f"project_{project.id}_bbs.pdf",
            mimetype="application/pdf",
        )

    # ---------- STEP 5: AUTOCAD DXF DRAWING INTEGRATION ----------

    @application.route("/projects/<int:project_id>/dxf/sample.dxf")
    @login_required
    def download_sample_dxf(project_id):
        _get_authorized_project_or_404(project_id)
        dxf_dir = Path(application.config["UPLOAD_DIR"]) / "dxf_samples"
        sample_path = create_sample_dxf(dxf_dir / "sample_g2_plan.dxf")
        return send_file(sample_path, as_attachment=True, download_name="sample_g2_plan.dxf")

    @application.route("/projects/<int:project_id>/dxf", methods=["GET", "POST"])
    @login_required
    def project_dxf(project_id):
        project = _get_authorized_project_or_404(project_id)
        layer_mapping = dict(DEFAULT_LAYER_MAPPING)

        if request.method == "POST":
            for role in DEFAULT_LAYER_MAPPING:
                val = (request.form.get(f"layer_{role}") or "").strip()
                if val:
                    layer_mapping[role] = val[:80]

            scale_raw = (request.form.get("scale_to_m") or "").strip()
            file = request.files.get("dxf_file")
            try:
                validate_dxf_upload(file)
            except ValueError as exc:
                sec_logger.warning("DXF_UPLOAD_REJECTED user_id=%s project_id=%s reason=%s", g.current_user.id, project.id, exc)
                flash(str(exc), "error")
                return redirect(url_for("project_dxf", project_id=project.id))

            try:
                override_scale = safe_float(scale_raw, "Scale factor (m/unit)", min_value=0.00001) if scale_raw else None
                dxf_dir = Path(application.config["UPLOAD_DIR"]) / "dxf" / f"project_{project.id}"
                dxf_dir.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
                safe_name = secure_filename(file.filename) or "drawing.dxf"
                stored = dxf_dir / f"{stamp}_{uuid.uuid4().hex[:10]}_{safe_name}"
                file.save(stored)

                parsed = parse_dxf_file(
                    stored,
                    layer_mapping=layer_mapping,
                    override_scale_to_m=override_scale,
                )
                batch = DxfImportBatch(
                    project_id=project.id,
                    original_filename=safe_name,
                    stored_path=str(stored),
                    insunits_code=parsed["insunits_code"],
                    unit_label=parsed["unit_label"],
                    scale_to_m=parsed["scale_to_m"],
                    scale_note=parsed["scale_note"],
                    layers_found=json.dumps(parsed["layers_found"]),
                    unsupported_entities=json.dumps(parsed["unsupported_entities"]),
                    warnings=json.dumps(parsed["warnings"]),
                )
                db.session.add(batch)
                db.session.flush()

                for ex in parsed["extracted_items"]:
                    db.session.add(DxfExtractedItem(batch_id=batch.id, **ex))

                db.session.commit()
                flash(
                    f"Extracted {len(parsed['extracted_items'])} layer group(s) from '{safe_name}'. Review & approve before transferring to Measurement Book.",
                    "success",
                )
                return redirect(url_for("project_dxf", project_id=project.id))
            except ValueError as exc:
                db.session.rollback()
                flash(f"DXF validation error: {exc}", "error")
            except Exception:
                db.session.rollback()
                sec_logger.warning("DXF_PARSE_ERROR user_id=%s project_id=%s", g.current_user.id, project.id)
                flash("DXF parsing failed: invalid or corrupted CAD drawing file.", "error")

        batches_view = []
        for b in project.dxf_batches:
            batches_view.append(
                {
                    "batch": b,
                    "layers_found": json.loads(b.layers_found or "[]"),
                    "unsupported": json.loads(b.unsupported_entities or "{}"),
                    "warnings": json.loads(b.warnings or "[]"),
                }
            )
        return render_template(
            "dxf_import.html",
            project=project,
            layer_mapping=layer_mapping,
            batches=batches_view,
            work_sections=ALLOWED_WORK_SECTIONS,
        )

    @application.route("/dxf-items/<int:dxf_item_id>/approve", methods=["POST"])
    @login_required
    def approve_dxf_item(dxf_item_id):
        dxf_item = db.get_or_404(DxfExtractedItem, dxf_item_id)
        project = _authorize_project(dxf_item.batch.project)
        if dxf_item.status == "approved":
            flash("This DXF extraction row was already approved and transferred.", "error")
            return redirect(url_for("project_dxf", project_id=project.id))

        try:
            activity = (request.form.get("activity") or dxf_item.suggested_activity).strip()
            boq_desc = (request.form.get("boq_description") or dxf_item.suggested_description).strip()
            rate_raw = (request.form.get("rate") or "").strip()
            rate_val = safe_float(rate_raw if rate_raw != "" else "0", "Rate (INR)", min_value=0.0)

            calc = _run_activity_from_form(activity, request.form)
            raw_sec = (request.form.get("work_section") or "").strip()
            work_sec = raw_sec if raw_sec in ALLOWED_WORK_SECTIONS else infer_work_section(calc["category"], boq_desc, "Measured")

            item = EstimateItem(
                project_id=project.id,
                description=boq_desc[:200],
                category=calc["category"],
                work_section=work_sec,
                item_type="Measured",
                unit=calc["unit"],
                measurement_notes=f"Approved DXF import ({dxf_item.batch.original_filename}, layer {dxf_item.layer_name})"[:250],
                quantity=0.0,
                rate=rate_val,
                amount=0.0,
            )
            db.session.add(item)
            db.session.flush()
            for rdict in calc["rows"]:
                db.session.add(MeasurementRow(item_id=item.id, **rdict))
            db.session.flush()
            sync_item_from_measurement_rows(item)

            dxf_item.status = "approved"
            dxf_item.linked_item_id = item.id
            db.session.commit()
            flash(
                f"Approved DXF layer '{dxf_item.layer_name}' → saved '{item.description}' ({item.quantity:.3f} {item.unit}) to Measurement Book & BOQ.",
                "success",
            )
        except ValueError as exc:
            db.session.rollback()
            flash(f"DXF approval blocked: {exc}", "error")
        return redirect(url_for("project_dxf", project_id=project.id))

    @application.route("/dxf-items/<int:dxf_item_id>/reject", methods=["POST"])
    @login_required
    def reject_dxf_item(dxf_item_id):
        dxf_item = db.get_or_404(DxfExtractedItem, dxf_item_id)
        _authorize_project(dxf_item.batch.project)
        pid = dxf_item.batch.project_id
        dxf_item.status = "rejected"
        db.session.commit()
        flash(f"Rejected DXF extraction '{dxf_item.role}' ({dxf_item.layer_name}); nothing transferred to Measurement Book.", "success")
        return redirect(url_for("project_dxf", project_id=pid))

    # ---------- STEP 8: DRAWING-TO-PLANNING & COST ANALYSIS ----------

    def _serialize_plan_batch(batch: DrawingPlanBatch) -> dict:
        items_view = []
        for it in batch.items:
            fields = json.loads(it.fields_json or "[]")
            openings = json.loads(it.openings_json or "[]")
            missing_inputs = json.loads(it.missing_inputs_json or "[]")
            assumptions = json.loads(it.assumptions_json or "[]")
            items_view.append(
                {
                    "item": it,
                    "activity_name": ACTIVITIES.get(it.activity_key, {}).get("name", it.activity_key),
                    "fields": fields,
                    "openings": openings,
                    "missing_inputs": missing_inputs,
                    "assumptions": assumptions,
                }
            )
        return {
            "batch": batch,
            "rooms": json.loads(batch.rooms_json or "[]"),
            "assumptions": json.loads(batch.assumptions_json or "[]"),
            "missing_info": json.loads(batch.missing_info_json or "[]"),
            "warnings": json.loads(batch.warnings_json or "[]"),
            "items": items_view,
            "pending_count": sum(1 for x in items_view if x["item"].status == "pending"),
            "approved_count": sum(1 for x in items_view if x["item"].status == "approved"),
        }

    def _persist_drawing_plan_items(batch: DrawingPlanBatch, proposed_items: list[dict]) -> None:
        for pitem in proposed_items:
            db.session.add(
                DrawingPlanItem(
                    batch_id=batch.id,
                    activity_key=pitem["activity_key"],
                    boq_description=pitem["boq_description"][:200],
                    work_section=pitem.get("work_section") or "Superstructure",
                    method_field=pitem.get("method_field") or "",
                    method_value=pitem.get("method_value") or "",
                    fields_json=json.dumps(pitem.get("fields") or []),
                    openings_json=json.dumps(pitem.get("openings") or []),
                    missing_inputs_json=json.dumps(pitem.get("missing_inputs") or []),
                    assumptions_json=json.dumps(pitem.get("assumptions") or []),
                    suggested_template_key=pitem.get("suggested_template_key") or "",
                    demo_unit_rate=float(pitem.get("demo_unit_rate") or 0.0),
                    unit=pitem.get("unit") or "m3",
                    status="pending",
                )
            )

    def _compute_planning_context(project: Project, crew_factor: float = 1.0) -> tuple[dict, dict, dict, dict]:
        totals = project_totals(project)
        abstract = build_abstract_estimate(project, totals)
        aggregated = aggregate_project_resources(project.items)
        ml_benchmark = None
        if totals["total_built_up_area"] >= 10.0:
            try:
                ml_benchmark = predict_project_cost(
                    total_built_up_area_m2=totals["total_built_up_area"],
                    floors=max(1, min(200, int(project.floors or 1))),
                    boq_grand_total=totals["grand_total"],
                )
            except Exception:
                ml_benchmark = None
        plan = build_project_plan(
            project,
            totals,
            abstract,
            aggregated,
            ml_benchmark=ml_benchmark,
            crew_factor=crew_factor,
        )
        return totals, abstract, aggregated, plan

    @application.route("/projects/<int:project_id>/planning", methods=["GET", "POST"])
    @login_required
    def project_planning(project_id):
        project = _get_authorized_project_or_404(project_id)
        cfg, factory, today_key, usage_today = _get_gemini_runtime()
        layer_mapping = dict(DEFAULT_LAYER_MAPPING)

        if request.method == "POST":
            allowed_rate, retry_after = check_endpoint_rate_limit(
                f"planning-draw:{g.current_user.id}",
                max_calls=20,
                window_seconds=300,
                db=db,
                RateLimitBucket=RateLimitBucket,
            )
            if not allowed_rate:
                flash(f"Too many drawing analysis requests. Wait {retry_after}s and retry.", "error")
                return redirect(url_for("project_planning", project_id=project.id))

            use_sample_dxf = request.form.get("use_sample_dxf") == "1"
            scale_raw = (request.form.get("scale_to_m") or "").strip()
            scale_hint = (request.form.get("scale_hint") or "").strip()
            floor_hint_raw = (request.form.get("floor_hint") or "").strip()
            drawing_notes = (request.form.get("drawing_notes") or "").strip()

            try:
                floors_hint = (
                    safe_int(floor_hint_raw, "Floors hint", min_value=1, max_value=200)
                    if floor_hint_raw
                    else max(1, int(project.floors or 1))
                )
                override_scale = safe_float(scale_raw, "Scale factor (m/unit)", min_value=0.00001) if scale_raw else None
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(url_for("project_planning", project_id=project.id))

            plan_dir = Path(application.config["UPLOAD_DIR"]) / "planning" / f"project_{project.id}"
            plan_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")

            if use_sample_dxf:
                stored = plan_dir / f"{stamp}_{uuid.uuid4().hex[:8]}_sample_g2_plan.dxf"
                create_sample_dxf(stored)
                parsed = parse_dxf_file(stored, layer_mapping=layer_mapping, override_scale_to_m=override_scale)
                proposed = dxf_parsed_to_plan_items(parsed, floors_hint=floors_hint)
                batch = DrawingPlanBatch(
                    project_id=project.id,
                    source_type="dxf",
                    original_filename="sample_g2_plan.dxf",
                    mime_type="application/dxf",
                    stored_path=str(stored),
                    summary=f"Sample G+2 residential CAD floor plan ({len(proposed)} structural/architectural layer groups).",
                    floors_detected=floors_hint,
                    scale_note=parsed["scale_note"],
                    assumptions_json=json.dumps(
                        ["CAD layers parsed deterministically via ezdxf; enter missing depths, thicknesses & heights before approving."]
                    ),
                    missing_info_json=json.dumps(
                        ["2D CAD drawings do not carry slab thickness, footing depth, or wall/column heights — verify every highlighted input."]
                    ),
                    warnings_json=json.dumps(parsed["warnings"]),
                    model_used="ezdxf",
                )
                db.session.add(batch)
                db.session.flush()
                _persist_drawing_plan_items(batch, proposed)
                db.session.commit()
                flash(
                    f"Loaded sample G+2 CAD plan: {len(proposed)} construction component(s) staged for verification & costing.",
                    "success",
                )
                return redirect(url_for("project_planning", project_id=project.id))

            file = request.files.get("drawing_file")
            try:
                ext, mime_type = validate_drawing_upload(file)
            except ValueError as exc:
                sec_logger.warning("PLANNING_DRAWING_REJECTED user_id=%s project_id=%s reason=%s", g.current_user.id, project.id, exc)
                flash(str(exc), "error")
                return redirect(url_for("project_planning", project_id=project.id))

            safe_name = secure_filename(file.filename) or f"drawing.{ext}"
            stored = plan_dir / f"{stamp}_{uuid.uuid4().hex[:10]}_{safe_name}"

            if ext == "dxf":
                try:
                    file.save(stored)
                    parsed = parse_dxf_file(stored, layer_mapping=layer_mapping, override_scale_to_m=override_scale)
                    proposed = dxf_parsed_to_plan_items(parsed, floors_hint=floors_hint)
                    if not proposed:
                        flash("No mapped CAD geometry layers found in this DXF file. Verify layer names (WALL_EXT, WALL_INT, COLUMN, FOOTING, DOOR, WINDOW, SLAB).", "error")
                        return redirect(url_for("project_planning", project_id=project.id))

                    batch = DrawingPlanBatch(
                        project_id=project.id,
                        source_type="dxf",
                        original_filename=safe_name[:200],
                        mime_type=mime_type,
                        stored_path=str(stored),
                        summary=f"AutoCAD DXF takeoff from '{safe_name}' ({len(proposed)} layer group(s)).",
                        floors_detected=floors_hint,
                        scale_note=parsed["scale_note"],
                        assumptions_json=json.dumps(
                            [f"Parsed DXF units: {parsed['unit_label']} ({parsed['scale_to_m']} m/unit); floor count hint = {floors_hint}."]
                        ),
                        missing_info_json=json.dumps(
                            ["Verify wall height, wall thickness, slab thickness, and footing pad depth before approving."]
                        ),
                        warnings_json=json.dumps(parsed["warnings"]),
                        model_used="ezdxf",
                    )
                    db.session.add(batch)
                    db.session.flush()
                    _persist_drawing_plan_items(batch, proposed)
                    db.session.commit()
                    flash(
                        f"Read DXF drawing '{safe_name}' → staged {len(proposed)} item(s). Review & fill missing depths/heights below to generate Cost Analysis.",
                        "success",
                    )
                    return redirect(url_for("project_planning", project_id=project.id))
                except ValueError as exc:
                    db.session.rollback()
                    flash(f"DXF validation error: {exc}", "error")
                    return redirect(url_for("project_planning", project_id=project.id))
                except Exception:
                    db.session.rollback()
                    sec_logger.warning("PLANNING_DXF_PARSE_ERROR user_id=%s project_id=%s", g.current_user.id, project.id)
                    flash("Could not parse uploaded DXF file. Confirm it is a valid AutoCAD ASCII/binary .dxf.", "error")
                    return redirect(url_for("project_planning", project_id=project.id))

            # Image or PDF architectural/structural drawing via Gemini Vision
            raw_bytes = file.read()
            stored.write_bytes(raw_bytes)
            result = extract_drawing_for_planning(
                raw_bytes,
                mime_type=mime_type,
                filename=safe_name,
                scale_hint=scale_hint,
                floor_hint=str(floors_hint),
                notes=drawing_notes,
                usage_count_today=usage_today,
                config=cfg,
                client_factory=factory,
            )
            if not result.get("ok"):
                flash(
                    f"Could not read drawing via Gemini Vision ({result.get('error_code')}): {result.get('message')} "
                    "You can also upload an AutoCAD .dxf drawing offline without an AI key.",
                    "error",
                )
                return redirect(url_for("project_planning", project_id=project.id))

            ext_data = result["extraction"]
            proposed = vision_extraction_to_plan_items(ext_data)
            log_entry = AIInteractionLog(
                project_id=project.id,
                user_id=g.current_user.id,
                mode="drawing_plan",
                user_prompt=f"Drawing takeoff: {safe_name}",
                assistant_response=json.dumps(ext_data),
                model_used=result["model"],
                tools_used="[]",
                date_key=today_key,
                visible_in_chat=False,
            )
            db.session.add(log_entry)

            batch = DrawingPlanBatch(
                project_id=project.id,
                source_type="vision",
                original_filename=safe_name[:200],
                mime_type=mime_type,
                stored_path=str(stored),
                summary=ext_data.get("summary") or f"Floor plan analysis for '{safe_name}'",
                footprint_area_m2=ext_data.get("building_footprint_area_m2"),
                floors_detected=ext_data.get("floors_detected"),
                rooms_json=json.dumps(ext_data.get("rooms_detected") or []),
                scale_note=ext_data.get("drawing_scale_note") or "",
                assumptions_json=json.dumps(ext_data.get("assumptions_made") or []),
                missing_info_json=json.dumps(ext_data.get("missing_information_and_uncertainty") or []),
                warnings_json=json.dumps([]),
                model_used=result["model"],
            )
            db.session.add(batch)
            db.session.flush()
            _persist_drawing_plan_items(batch, proposed)
            db.session.commit()
            flash(
                f"Gemini Vision ({result['model']}) read '{safe_name}' → staged {len(proposed)} item(s). "
                "Verify highlighted missing dimensions below and click Approve to compute Cost Analysis.",
                "success",
            )
            return redirect(url_for("project_planning", project_id=project.id))

        # GET: compute live construction plan, timeline, cash-flow S-curve, and cost analysis
        crew_raw = (request.args.get("crew_factor") or "1.0").strip()
        try:
            crew_factor = safe_float(crew_raw, "Crew productivity factor", min_value=0.5, max_value=3.0)
        except ValueError:
            crew_factor = 1.0

        totals, abstract, aggregated, plan = _compute_planning_context(project, crew_factor=crew_factor)
        batches_view = [_serialize_plan_batch(b) for b in project.drawing_batches]
        return render_template(
            "planning.html",
            project=project,
            totals=totals,
            abstract=abstract,
            aggregated=aggregated,
            plan=plan,
            batches=batches_view,
            work_sections=ALLOWED_WORK_SECTIONS,
            ai_configured=cfg.is_configured,
            ai_model=cfg.model,
            usage_today=usage_today,
            daily_limit=cfg.daily_limit,
            crew_factor=crew_factor,
            engineering_warning=ENGINEERING_WARNING,
        )

    @application.route("/planning-batches/<int:batch_id>/approve", methods=["POST"])
    @login_required
    def approve_drawing_plan_batch(batch_id):
        batch = db.get_or_404(DrawingPlanBatch, batch_id)
        project = _authorize_project(batch.project)
        selected_ids = {int(x) for x in request.form.getlist("approve_item_id[]") if str(x).isdigit()}
        apply_demo_rates = request.form.get("apply_demo_rates") == "1"

        if not selected_ids:
            flash("Select at least one pending drawing item checkbox to approve.", "error")
            return redirect(url_for("project_planning", project_id=project.id))

        pending_map = {it.id: it for it in batch.items if it.status == "pending"}
        targets = [pending_map[iid] for iid in pending_map if iid in selected_ids]
        if not targets:
            flash("No eligible pending items were selected in this batch.", "error")
            return redirect(url_for("project_planning", project_id=project.id))

        approved_count = 0
        try:
            for plan_item in targets:
                pid = plan_item.id
                desc = (request.form.get(f"desc_{pid}") or plan_item.boq_description).strip()[:200]
                raw_sec = (request.form.get(f"work_section_{pid}") or plan_item.work_section).strip()
                work_sec = raw_sec if raw_sec in ALLOWED_WORK_SECTIONS else infer_work_section(
                    ACTIVITIES.get(plan_item.activity_key, {}).get("category", "General"), desc, "Measured"
                )
                rate_raw = (request.form.get(f"rate_{pid}") or "").strip()
                custom_rate = safe_float(rate_raw if rate_raw != "" else "0", f"{desc} unit rate", min_value=0.0)

                item_form = {}
                if plan_item.method_field:
                    mval = (request.form.get(f"method_{pid}") or plan_item.method_value).strip()
                    item_form[plan_item.method_field] = mval
                for fspec in json.loads(plan_item.fields_json or "[]"):
                    fname = fspec["name"]
                    val_str = request.form.get(f"field_{pid}_{fname}")
                    if val_str is not None and str(val_str).strip() != "":
                        item_form[fname] = str(val_str).strip()
                    elif fspec.get("value") is not None:
                        item_form[fname] = str(fspec["value"])

                # Build a temporary MultiDict-like wrapper supporting .get and .getlist
                openings = [
                    op
                    for op in json.loads(plan_item.openings_json or "[]")
                    if op.get("width") is not None and op.get("height") is not None
                ]

                class _FormAdapter(dict):
                    def getlist(self, key):
                        mapping = {
                            "opening_label[]": [str(op.get("label", "Opening")) for op in openings],
                            "opening_nos[]": [str(op.get("nos", 1)) for op in openings],
                            "opening_width[]": [str(op.get("width")) for op in openings],
                            "opening_height[]": [str(op.get("height")) for op in openings],
                        }
                        return mapping.get(key, [])

                calc = _run_activity_from_form(plan_item.activity_key, _FormAdapter(item_form))
                est = EstimateItem(
                    project_id=project.id,
                    description=desc or calc["activity_name"][:200],
                    category=calc["category"],
                    work_section=work_sec,
                    item_type="Measured",
                    unit=calc["unit"],
                    measurement_notes=f"Approved drawing plan ({batch.original_filename}, {batch.source_type})"[:250],
                    quantity=0.0,
                    rate=custom_rate,
                    amount=0.0,
                )
                db.session.add(est)
                db.session.flush()
                for rdict in calc["rows"]:
                    db.session.add(MeasurementRow(item_id=est.id, **rdict))
                db.session.flush()
                sync_item_from_measurement_rows(est)

                demo_default = float(plan_item.demo_unit_rate or 0.0)
                if apply_demo_rates and plan_item.suggested_template_key and plan_item.suggested_template_key in RATE_TEMPLATES:
                    ra = apply_rate_template_to_item(est, plan_item.suggested_template_key, rate_source="local")
                    if custom_rate > 0 and abs(custom_rate - demo_default) > 0.05:
                        ra.sync_to_boq = False
                        est.rate = custom_rate
                        est.amount = round(float(est.quantity or 0.0) * custom_rate, 2)
                else:
                    effective_rate = 0.0 if (not apply_demo_rates and abs(custom_rate - demo_default) <= 0.05) else custom_rate
                    est.rate = effective_rate
                    est.amount = round(float(est.quantity or 0.0) * effective_rate, 2)

                plan_item.status = "approved"
                plan_item.linked_item_id = est.id
                approved_count += 1

            db.session.commit()
            flash(
                f"Approved {approved_count} drawing item(s) into Measurement Book & BOQ — Project Plan and Cost Analysis updated.",
                "success",
            )
        except ValueError as exc:
            db.session.rollback()
            flash(f"Approval blocked — enter required dimensions first: {exc}", "error")
        return redirect(url_for("project_planning", project_id=project.id))

    @application.route("/planning-batches/<int:batch_id>/reject", methods=["POST"])
    @login_required
    def reject_drawing_plan_batch(batch_id):
        batch = db.get_or_404(DrawingPlanBatch, batch_id)
        project = _authorize_project(batch.project)
        for it in batch.items:
            if it.status == "pending":
                it.status = "rejected"
        db.session.commit()
        flash(f"Rejected pending takeoff items in '{batch.original_filename}'.", "success")
        return redirect(url_for("project_planning", project_id=project.id))

    @application.route("/projects/<int:project_id>/planning.pdf")
    @login_required
    def export_planning_pdf(project_id):
        project = _get_authorized_project_or_404(project_id)
        totals, abstract, aggregated, plan = _compute_planning_context(project, crew_factor=1.0)

        output = BytesIO()
        doc = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=28, leftMargin=28, topMargin=28, bottomMargin=28)
        styles = getSampleStyleSheet()
        story = [
            Paragraph(f"Construction Project Plan & Cost Analysis — {project.name}", styles["Title"]),
            Paragraph(
                f"Floors: {project.floors} | Total Area: {totals['total_built_up_area']:.2f} m2 | "
                f"Duration: {plan['total_duration_weeks']} weeks ({plan['total_duration_days']} days) | "
                f"Grand Total: INR {totals['grand_total']:,.2f} (INR {totals['cost_per_sqm']:,.2f}/m2)",
                styles["Normal"],
            ),
            Spacer(1, 10),
            Paragraph("1. Phase-Wise Construction Plan & Cost Allocation", styles["Heading3"]),
        ]
        phase_rows = [["Phase", "Items", "Start-End (Day)", "Duration", "Labour Days", "Direct Cost (INR)", "Alloc. Total (INR)", "Share %"]]
        for p in plan["phases"]:
            span = f"D{p['start_day']}-D{p['end_day']}" if p["duration_days"] else "-"
            phase_rows.append(
                [
                    Paragraph(p["name"], styles["Normal"]),
                    str(p["item_count"]),
                    span,
                    f"{p['duration_days']}d ({p['duration_weeks']}w)",
                    f"{p['labour_days']:.1f}",
                    f"{p['direct_cost']:,.2f}",
                    f"{p['allocated_total']:,.2f}",
                    f"{p['pct_share']:.1f}%",
                ]
            )
        t_phase = Table(phase_rows, colWidths=[215, 42, 85, 78, 68, 95, 102, 52], repeatRows=1)
        t_phase.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#183B56")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                ]
            )
        )
        story.extend([t_phase, Spacer(1, 12), Paragraph("2. Key Material & Labour Cost Summary", styles["Heading3"])])
        res_rows = [["Resource", "Type", "Unit", "Total Qty", "Local Cost (INR)", "SOR Cost (INR)"]]
        for r in aggregated["resources"][:16]:
            res_rows.append(
                [
                    Paragraph(r["resource_name"], styles["Normal"]),
                    r["resource_type"],
                    r["unit"],
                    f"{r['total_quantity']:,.2f}",
                    f"{r['local_cost']:,.2f}",
                    f"{r['sor_cost']:,.2f}",
                ]
            )
        t_res = Table(res_rows, colWidths=[250, 75, 55, 95, 110, 110], repeatRows=1)
        t_res.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#247BA0")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
                ]
            )
        )
        story.append(t_res)
        doc.build(story)
        output.seek(0)
        return send_file(
            output,
            as_attachment=True,
            download_name=f"project_{project.id}_planning_cost_analysis.pdf",
            mimetype="application/pdf",
        )

    def _payload_to_multidict(raw_data: dict) -> MultiDict:
        md = MultiDict()
        for k, v in (raw_data or {}).items():
            if k in ("csrf_token", "extract_log_id", "card_index", "openings"):
                continue
            if isinstance(v, list):
                for entry in v:
                    if entry is not None:
                        md.add(str(k), str(entry))
            elif v is not None:
                md.add(str(k), str(v))
        for idx, op in enumerate(raw_data.get("openings") or [], start=1):
            if not isinstance(op, dict):
                continue
            md.add("opening_label[]", str(op.get("label") or f"Opening #{idx}"))
            md.add("opening_nos[]", str(op.get("nos") if op.get("nos") is not None else "1"))
            md.add("opening_width[]", "" if op.get("width") is None else str(op.get("width")))
            md.add("opening_height[]", "" if op.get("height") is None else str(op.get("height")))
        return md

    def _get_latest_active_extract_log(project: Project):
        latest_ext = (
            AIInteractionLog.query.filter_by(project_id=project.id, mode="extract")
            .order_by(AIInteractionLog.id.desc())
            .first()
        )
        if not latest_ext:
            return None, None
        try:
            payload = json.loads(latest_ext.assistant_response)
        except (json.JSONDecodeError, TypeError):
            return None, None
        if not isinstance(payload, dict) or payload.get("dismissed"):
            return None, None
        existing_item_ids = {it.id for it in project.items}
        for card in payload.get("proposed_items") or []:
            app_id = card.get("approved_item_id")
            if card.get("approved") and app_id not in existing_item_ids:
                card["approved"] = False
                card.pop("approved_item_id", None)
                card.pop("approved_quantity", None)
                card.pop("approved_amount", None)
                card.pop("measurements_url", None)
            if card.get("ready_for_python_engine") and card.get("missing_inputs"):
                card["missing_inputs"] = prune_satisfied_missing_inputs(
                    card.get("fields") or [], card.get("missing_inputs") or []
                )
        return latest_ext, payload

    def _approve_extracted_item_to_boq(
        project: Project,
        form_or_md,
        *,
        extract_log=None,
        card_index=None,
    ) -> tuple[EstimateItem, dict]:
        g_fn = form_or_md.get
        activity_key = str(g_fn("activity") or "").strip()
        custom_desc = str(g_fn("boq_description") or "").strip()
        rate_raw = str(g_fn("rate") or "").strip()

        ext_payload = None
        parsed_idx = None
        if extract_log is not None and extract_log.project_id == project.id and card_index is not None:
            try:
                parsed_idx = int(card_index)
                ext_payload = json.loads(extract_log.assistant_response)
                proposed = ext_payload.get("proposed_items") or []
                if 0 <= parsed_idx < len(proposed):
                    card_obj = proposed[parsed_idx]
                    existing_ids = {it.id for it in project.items}
                    if card_obj.get("approved") and card_obj.get("approved_item_id") in existing_ids:
                        raise ValueError("This extracted item was already approved and added to the BOQ.")
                else:
                    parsed_idx = None
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                if "already approved" in str(exc):
                    raise
                ext_payload = None
                parsed_idx = None

        rate_val = safe_float(rate_raw if rate_raw != "" else "0", "Unit rate", min_value=0.0)
        calc = _run_activity_from_form(activity_key, form_or_md)

        item = EstimateItem(
            project_id=project.id,
            description=(custom_desc or calc["activity_name"])[:200],
            category=calc["category"],
            work_section=infer_work_section(calc["category"], custom_desc or calc["activity_name"], "Measured"),
            item_type="Measured",
            unit=calc["unit"],
            measurement_notes=f"Engineer-approved from NL extraction ({calc['is_code']})"[:250],
            quantity=0.0,
            rate=rate_val,
            amount=0.0,
        )
        db.session.add(item)
        db.session.flush()

        for row_dict in calc["rows"]:
            db.session.add(MeasurementRow(item_id=item.id, **row_dict))
        db.session.flush()
        sync_item_from_measurement_rows(item)

        item_payload = {
            "id": item.id,
            "description": item.description,
            "category": item.category,
            "unit": item.unit,
            "quantity": round(float(item.quantity or 0.0), 4),
            "rate": round(float(item.rate or 0.0), 2),
            "amount": round(float(item.amount or 0.0), 2),
            "measurements_url": url_for("item_measurements", item_id=item.id),
        }

        if ext_payload is not None and parsed_idx is not None:
            card_obj = ext_payload["proposed_items"][parsed_idx]
            card_obj["approved"] = True
            card_obj["approved_item_id"] = item.id
            card_obj["approved_description"] = item.description
            card_obj["approved_quantity"] = item_payload["quantity"]
            card_obj["approved_unit"] = item.unit
            card_obj["approved_rate"] = item_payload["rate"]
            card_obj["approved_amount"] = item_payload["amount"]
            card_obj["measurements_url"] = item_payload["measurements_url"]
            if card_obj.get("method_field"):
                mv = str(g_fn(card_obj["method_field"]) or "").strip()
                if mv:
                    card_obj["method_value"] = mv
            for f_spec in card_obj.get("fields") or []:
                raw_v = str(g_fn(f_spec["name"]) or "").strip()
                if raw_v != "":
                    try:
                        f_spec["value"] = float(raw_v)
                    except ValueError:
                        pass
            extract_log.assistant_response = json.dumps(ext_payload)

        return item, item_payload

    @application.route("/projects/<int:project_id>/assistant")
    @login_required
    def ai_assistant(project_id):
        project = _get_authorized_project_or_404(project_id)
        totals = project_totals(project)
        cfg, _factory, _today_key, usage_today = _get_gemini_runtime()

        visible_logs = AIInteractionLog.query.filter_by(
            project_id=project.id, visible_in_chat=True
        ).order_by(AIInteractionLog.id.asc()).all()

        rendered_logs = []
        for log in visible_logs:
            try:
                payload = json.loads(log.assistant_response)
            except (json.JSONDecodeError, TypeError):
                payload = {"answer": log.assistant_response, "engineering_warning": ENGINEERING_WARNING}
            rendered_logs.append(
                {
                    "id": log.id,
                    "mode": log.mode,
                    "user_prompt": log.user_prompt,
                    "model_used": log.model_used,
                    "payload": payload,
                }
            )

        latest_ext_log, latest_extraction = _get_latest_active_extract_log(project)

        return render_template(
            "ai_assistant.html",
            project=project,
            totals=totals,
            ai_configured=cfg.is_configured,
            ai_model=cfg.model,
            usage_today=usage_today,
            daily_limit=cfg.daily_limit,
            logs=rendered_logs,
            activities=ACTIVITIES,
            engineering_warning=ENGINEERING_WARNING,
            latest_extract_log_id=latest_ext_log.id if latest_ext_log else None,
            latest_extraction_json=json.dumps(latest_extraction) if latest_extraction else "",
        )

    @application.route("/projects/<int:project_id>/assistant/ask", methods=["POST"])
    @login_required
    def ai_assistant_ask(project_id):
        project = _get_authorized_project_or_404(project_id)
        allowed, wait_sec = check_endpoint_rate_limit(
            f"ai-ask:{g.current_user.id}",
            max_calls=20,
            window_seconds=60,
            db=db,
            RateLimitBucket=RateLimitBucket,
        )
        if not allowed:
            return jsonify({"ok": False, "error_code": "RATE_LIMITED", "message": f"Too many AI queries. Wait {wait_sec}s."}), 429
        data = request.get_json(silent=True) or request.form
        prompt_text = (data.get("prompt") or "").strip()
        mode = (data.get("mode") or "chat").strip()
        if mode not in ("chat", "cost_analysis", "summary", "audit"):
            mode = "chat"

        cfg, factory, today_key, usage_today = _get_gemini_runtime()

        recent_logs = AIInteractionLog.query.filter_by(
            project_id=project.id, visible_in_chat=True
        ).order_by(AIInteractionLog.id.desc()).limit(4).all()
        history = []
        for lg in reversed(recent_logs):
            try:
                ans = json.loads(lg.assistant_response).get("answer", "")
            except (json.JSONDecodeError, TypeError):
                ans = ""
            history.append({"user_prompt": lg.user_prompt, "assistant_summary": ans})

        result = ask_construction_assistant(
            project,
            prompt_text,
            mode=mode,
            history=history,
            usage_count_today=usage_today,
            config=cfg,
            client_factory=factory,
        )
        if not result.get("ok"):
            err_code = result.get("error_code")
            status = 400 if err_code == "EMPTY_PROMPT" else (429 if err_code in ("USAGE_LIMIT_EXCEEDED", "RATE_LIMIT_EXCEEDED") else 503)
            return jsonify(result), status

        log_entry = AIInteractionLog(
            project_id=project.id,
            user_id=g.current_user.id,
            mode=mode,
            user_prompt=prompt_text,
            assistant_response=json.dumps(result["reply"]),
            model_used=result["model"],
            tools_used=json.dumps(result.get("tools_called") or []),
            date_key=today_key,
            visible_in_chat=True,
        )
        db.session.add(log_entry)
        db.session.commit()

        return jsonify(
            {
                "ok": True,
                "model": result["model"],
                "usage_today": usage_today + 1,
                "daily_limit": cfg.daily_limit,
                "tools_called": result.get("tools_called") or [],
                "reply": result["reply"],
            }
        )

    @application.route("/projects/<int:project_id>/assistant/extract", methods=["POST"])
    @login_required
    def ai_assistant_extract(project_id):
        project = _get_authorized_project_or_404(project_id)
        allowed, wait_sec = check_endpoint_rate_limit(
            f"ai-ext:{g.current_user.id}",
            max_calls=20,
            window_seconds=60,
            db=db,
            RateLimitBucket=RateLimitBucket,
        )
        if not allowed:
            return jsonify({"ok": False, "error_code": "RATE_LIMITED", "message": f"Too many extraction requests. Wait {wait_sec}s."}), 429
        data = request.get_json(silent=True) or request.form
        desc_text = (data.get("description") or "").strip()

        cfg, factory, today_key, usage_today = _get_gemini_runtime()
        result = extract_building_requirements(
            desc_text,
            usage_count_today=usage_today,
            config=cfg,
            client_factory=factory,
        )
        if not result.get("ok"):
            err_code = result.get("error_code")
            status = 400 if err_code in ("EMPTY_PROMPT", "NO_RECOGNIZED_ACTIVITIES") else (429 if err_code in ("USAGE_LIMIT_EXCEEDED", "RATE_LIMIT_EXCEEDED") else 503)
            return jsonify(result), status

        log_entry = AIInteractionLog(
            project_id=project.id,
            user_id=g.current_user.id,
            mode="extract",
            user_prompt=desc_text,
            assistant_response=json.dumps(result["extraction"]),
            model_used=result["model"],
            tools_used="[]",
            date_key=today_key,
            visible_in_chat=False,
        )
        db.session.add(log_entry)
        db.session.commit()

        return jsonify(
            {
                "ok": True,
                "model": result["model"],
                "usage_today": usage_today + 1,
                "daily_limit": cfg.daily_limit,
                "extract_log_id": log_entry.id,
                "extraction": result["extraction"],
            }
        )

    @application.route("/projects/<int:project_id>/assistant/approve", methods=["POST"])
    @login_required
    def ai_assistant_approve(project_id):
        project = _get_authorized_project_or_404(project_id)
        wants_json = bool(request.is_json or request.headers.get("X-Requested-With") == "fetch")
        raw_json = request.get_json(silent=True) if request.is_json else None
        payload_data = _payload_to_multidict(raw_json) if raw_json is not None else request.form

        ext_log_id = (raw_json or {}).get("extract_log_id") if raw_json else request.form.get("extract_log_id")
        card_idx = (raw_json or {}).get("card_index") if raw_json else request.form.get("card_index")
        extract_log = None
        if ext_log_id:
            try:
                cand = db.session.get(AIInteractionLog, int(ext_log_id))
                if cand and cand.project_id == project.id and cand.mode == "extract":
                    extract_log = cand
            except (TypeError, ValueError):
                extract_log = None

        try:
            item, item_payload = _approve_extracted_item_to_boq(
                project,
                payload_data,
                extract_log=extract_log,
                card_index=card_idx,
            )
            db.session.commit()
            if wants_json:
                db.session.refresh(project)
                return jsonify(
                    {
                        "ok": True,
                        "item": item_payload,
                        "totals": project_totals(project),
                        "items_count": len(project.items),
                    }
                ), 200
            flash(
                f"Approved & calculated '{item.description}' via Python IS 1200 engine "
                f"(Net: {item.quantity:.3f} {item.unit}).",
                "success",
            )
            return redirect(url_for("item_measurements", item_id=item.id))
        except ValueError as exc:
            db.session.rollback()
            if wants_json:
                return jsonify({"ok": False, "message": str(exc)}), 400
            flash(f"Approval blocked — Python engine validation: {exc}", "error")
            return redirect(url_for("ai_assistant", project_id=project.id))

    @application.route("/projects/<int:project_id>/assistant/approve-all", methods=["POST"])
    @login_required
    def ai_assistant_approve_all(project_id):
        project = _get_authorized_project_or_404(project_id)
        data = request.get_json(silent=True) or {}
        items_list = data.get("items") or []
        if not isinstance(items_list, list) or not items_list:
            return jsonify({"ok": False, "message": "Select or provide at least one extracted item to approve."}), 400
        if len(items_list) > 50:
            return jsonify({"ok": False, "message": "Maximum 50 extracted items can be approved in a single batch."}), 400

        ext_log_id = data.get("extract_log_id")
        extract_log = None
        if ext_log_id:
            try:
                cand = db.session.get(AIInteractionLog, int(ext_log_id))
                if cand and cand.project_id == project.id and cand.mode == "extract":
                    extract_log = cand
            except (TypeError, ValueError):
                extract_log = None

        results = []
        approved_count = 0
        failed_count = 0
        for raw_entry in items_list:
            if not isinstance(raw_entry, dict):
                continue
            card_idx = raw_entry.get("card_index")
            md = _payload_to_multidict(raw_entry)
            try:
                with db.session.begin_nested():
                    _item, item_payload = _approve_extracted_item_to_boq(
                        project,
                        md,
                        extract_log=extract_log,
                        card_index=card_idx,
                    )
                approved_count += 1
                results.append({"card_index": card_idx, "ok": True, "item": item_payload})
            except ValueError as exc:
                failed_count += 1
                results.append({"card_index": card_idx, "ok": False, "message": str(exc)})

        db.session.commit()
        db.session.refresh(project)
        msg = f"Approved & calculated {approved_count} item(s) via Python IS 1200 engine"
        if failed_count:
            msg += f"; {failed_count} item(s) still need missing/valid inputs."
        else:
            msg += "."
        return jsonify(
            {
                "ok": True,
                "approved_count": approved_count,
                "failed_count": failed_count,
                "results": results,
                "totals": project_totals(project),
                "items_count": len(project.items),
                "message": msg,
            }
        ), 200

    @application.route("/projects/<int:project_id>/assistant/dismiss-extraction", methods=["POST"])
    @login_required
    def ai_assistant_dismiss_extraction(project_id):
        project = _get_authorized_project_or_404(project_id)
        data = request.get_json(silent=True) or {}
        ext_log_id = data.get("extract_log_id")
        target = None
        if ext_log_id:
            try:
                cand = db.session.get(AIInteractionLog, int(ext_log_id))
                if cand and cand.project_id == project.id and cand.mode == "extract":
                    target = cand
            except (TypeError, ValueError):
                target = None
        if target is None:
            target = (
                AIInteractionLog.query.filter_by(project_id=project.id, mode="extract")
                .order_by(AIInteractionLog.id.desc())
                .first()
            )
        if target is not None:
            try:
                payload = json.loads(target.assistant_response)
                if isinstance(payload, dict):
                    payload["dismissed"] = True
                    target.assistant_response = json.dumps(payload)
                    db.session.commit()
            except (json.JSONDecodeError, TypeError):
                pass
        return jsonify({"ok": True}), 200

    @application.route("/projects/<int:project_id>/assistant/clear", methods=["POST"])
    @login_required
    def ai_assistant_clear(project_id):
        project = _get_authorized_project_or_404(project_id)
        AIInteractionLog.query.filter_by(project_id=project.id, visible_in_chat=True).update(
            {"visible_in_chat": False}
        )
        db.session.commit()
        flash("Assistant chat history cleared from view.", "success")
        return redirect(url_for("ai_assistant", project_id=project.id))

    @application.route("/projects/<int:project_id>/site-analysis", methods=["GET", "POST"])
    @login_required
    def project_site_analysis(project_id):
        project = _get_authorized_project_or_404(project_id)
        cfg, factory, today_key, usage_today = _get_gemini_runtime()

        latest_survey = SiteSurvey.query.filter_by(project_id=project.id).order_by(SiteSurvey.id.desc()).first()
        latest_vastu = VastuAssessment.query.filter_by(project_id=project.id).order_by(VastuAssessment.id.desc()).first()

        def _default_form_vals() -> dict:
            if latest_survey and latest_survey.plot_length_m and latest_survey.plot_width_m:
                u = latest_survey.display_unit if latest_survey.display_unit in ("ft", "m") else "ft"
                prog = json.loads(latest_survey.program_json or "{}")
                def_vastu = default_vastu_placements(latest_survey.road_direction or "north")
                v_map = dict(def_vastu)
                if latest_vastu:
                    try:
                        parsed_v = json.loads(latest_vastu.mandala_findings_json or "{}")
                        for f in parsed_v.get("findings") or []:
                            if f.get("element_key"):
                                v_map[f["element_key"]] = f.get("zone") or v_map.get(f["element_key"], "north")
                    except (json.JSONDecodeError, TypeError):
                        pass
                return {
                    "display_unit": u,
                    "category": latest_survey.category or project.building_type,
                    "plot_length": f"{from_meters(latest_survey.plot_length_m, u):.2f}".rstrip("0").rstrip("."),
                    "plot_width": f"{from_meters(latest_survey.plot_width_m, u):.2f}".rstrip("0").rstrip("."),
                    "plot_shape": latest_survey.plot_shape or "rectangular",
                    "custom_plot_area": (
                        f"{from_sqm(latest_survey.custom_plot_area_m2, 'sqft' if u == 'ft' else 'm2'):.2f}"
                        if latest_survey.custom_plot_area_m2
                        else ""
                    ),
                    "road_direction": latest_survey.road_direction or "north",
                    "road_width": (
                        f"{from_meters(latest_survey.road_width_m, u):.1f}" if latest_survey.road_width_m else "30"
                    ),
                    "secondary_road_width": (
                        f"{from_meters(latest_survey.secondary_road_width_m, u):.1f}"
                        if latest_survey.secondary_road_width_m
                        else ""
                    ),
                    "north_direction": latest_survey.north_direction or "North",
                    "proposed_floors": str(latest_survey.proposed_floors or project.floors),
                    "intended_use": latest_survey.intended_use or f"{project.building_type} building",
                    "jurisdiction_authority": latest_survey.jurisdiction_authority or "",
                    "front_setback": f"{from_meters(latest_survey.setback_front_m or 1.5, u, allow_zero=True):.2f}",
                    "rear_setback": f"{from_meters(latest_survey.setback_rear_m or 1.5, u, allow_zero=True):.2f}",
                    "left_setback": f"{from_meters(latest_survey.setback_left_m or 1.2, u, allow_zero=True):.2f}",
                    "right_setback": f"{from_meters(latest_survey.setback_right_m or 1.2, u, allow_zero=True):.2f}",
                    "max_ground_coverage_pct": str(latest_survey.max_ground_coverage_pct or 60.0),
                    "max_far": str(latest_survey.max_far or 2.0),
                    "proposed_ground_footprint": (
                        f"{from_sqm(latest_survey.proposed_ground_footprint_m2, 'sqft' if u == 'ft' else 'm2'):.2f}"
                        if latest_survey.proposed_ground_footprint_m2
                        else ""
                    ),
                    "site_slope": latest_survey.site_slope or "flat",
                    "soil_type": latest_survey.soil_type or "",
                    "soil_bearing_kpa": str(latest_survey.soil_bearing_kpa) if latest_survey.soil_bearing_kpa else "",
                    "groundwater_depth_m": (
                        str(latest_survey.groundwater_depth_m) if latest_survey.groundwater_depth_m is not None else ""
                    ),
                    "seepage_observed": bool(latest_survey.seepage_observed),
                    "seepage_notes": latest_survey.seepage_notes or "",
                    "existing_utilities": latest_survey.existing_utilities or "",
                    "bedrooms_per_floor": str(prog.get("bedrooms_per_floor", 3)),
                    "bathrooms_per_floor": str(prog.get("bathrooms_per_floor", 2)),
                    "kitchen_per_floor": str(prog.get("kitchen_per_floor", 1)),
                    "living_dining": str(prog.get("living_dining", 1)),
                    "pooja_room": str(prog.get("pooja_room", 1)),
                    "parking_spaces": str(prog.get("parking_spaces", 2)),
                    "balcony": str(prog.get("balcony", 2)),
                    "staircase": str(prog.get("staircase", 1)),
                    "lift_required": str(prog.get("lift_required", "0")),
                    "utility_room": str(prog.get("utility_room", 1)),
                    "terrace": str(prog.get("terrace", "1")),
                    "tradition": latest_vastu.tradition if latest_vastu else "classical_indian",
                    "zone_resolution": str(latest_vastu.zone_resolution if latest_vastu else 16),
                    "entrance_zone": v_map.get("entrance", "north"),
                    "kitchen_zone": v_map.get("kitchen", "southeast"),
                    "master_bedroom_zone": v_map.get("master_bedroom", "southwest"),
                    "bedrooms_zone": v_map.get("bedrooms", "northwest"),
                    "pooja_zone": v_map.get("pooja", "northeast"),
                    "toilets_zone": v_map.get("toilets", "northwest"),
                    "staircase_zone": v_map.get("staircase", "south"),
                    "ugt_zone": v_map.get("ugt", "northeast"),
                    "oht_zone": v_map.get("oht", "southwest"),
                    "septic_zone": v_map.get("septic_tank", "northwest"),
                    "user_notes": latest_vastu.user_notes if latest_vastu else "",
                }
            def_v = default_vastu_placements("north")
            return {
                "display_unit": "ft",
                "category": project.building_type if project.building_type in DESIGN_CATEGORIES else "Residential",
                "plot_length": "60",
                "plot_width": "40",
                "plot_shape": "rectangular",
                "custom_plot_area": "",
                "road_direction": "north",
                "road_width": "30",
                "secondary_road_width": "",
                "north_direction": "North",
                "proposed_floors": str(project.floors or 3),
                "intended_use": f"{project.building_type} building",
                "jurisdiction_authority": project.location or "",
                "front_setback": "5",
                "rear_setback": "5",
                "left_setback": "4",
                "right_setback": "4",
                "max_ground_coverage_pct": "60",
                "max_far": "2.0",
                "proposed_ground_footprint": "1200",
                "site_slope": "flat",
                "soil_type": "",
                "soil_bearing_kpa": "",
                "groundwater_depth_m": "",
                "seepage_observed": False,
                "seepage_notes": "",
                "existing_utilities": "Municipal water & grid connection",
                "bedrooms_per_floor": "3",
                "bathrooms_per_floor": "2",
                "kitchen_per_floor": "1",
                "living_dining": "1",
                "pooja_room": "1",
                "parking_spaces": "2",
                "balcony": "2",
                "staircase": "1",
                "lift_required": "0",
                "utility_room": "1",
                "terrace": "1",
                "tradition": "classical_indian",
                "zone_resolution": "16",
                "entrance_zone": def_v["entrance"],
                "kitchen_zone": def_v["kitchen"],
                "master_bedroom_zone": def_v["master_bedroom"],
                "bedrooms_zone": def_v["bedrooms"],
                "pooja_zone": def_v["pooja"],
                "toilets_zone": def_v["toilets"],
                "staircase_zone": def_v["staircase"],
                "ugt_zone": def_v["ugt"],
                "oht_zone": def_v["oht"],
                "septic_zone": def_v["septic_tank"],
                "user_notes": "",
            }

        form_vals = _default_form_vals()

        if request.method == "POST":
            form_vals.update({k: request.form.get(k, v) for k, v in form_vals.items() if k != "seepage_observed"})
            form_vals["seepage_observed"] = request.form.get("seepage_observed") == "1"

            try:
                cat = (request.form.get("category") or "Residential").strip()
                if cat not in DESIGN_CATEGORIES:
                    raise DesignStudioValidationError(f"Building category must be one of: {', '.join(DESIGN_CATEGORIES)}.")

                unit = (request.form.get("display_unit") or "ft").strip().lower()
                plot_len = safe_float(request.form.get("plot_length"), "Plot length", min_value=0.1, max_value=5000.0)
                plot_wid = safe_float(request.form.get("plot_width"), "Plot width", min_value=0.1, max_value=5000.0)
                plot_shape = (request.form.get("plot_shape") or "rectangular").strip().lower()
                custom_area = optional_float(request.form.get("custom_plot_area"), "Surveyed plot area", min_value=0.1)
                road_dir = (request.form.get("road_direction") or "north").strip()
                road_w = safe_float(request.form.get("road_width"), "Primary road width", min_value=1.0, max_value=500.0)
                sec_road_w = optional_float(request.form.get("secondary_road_width"), "Secondary road width", min_value=1.0, max_value=500.0)
                north_dir = (request.form.get("north_direction") or "Unknown").strip()
                if north_dir not in ALLOWED_DIRECTIONS:
                    raise DesignStudioValidationError("Invalid survey North direction.")
                prop_floors = safe_int(request.form.get("proposed_floors"), "Proposed floors", min_value=1, max_value=100)
                front_sb = safe_float(request.form.get("front_setback") or "0", "Front setback", min_value=0.0, max_value=300.0)
                rear_sb = safe_float(request.form.get("rear_setback") or "0", "Rear setback", min_value=0.0, max_value=300.0)
                left_sb = safe_float(request.form.get("left_setback") or "0", "Left setback", min_value=0.0, max_value=300.0)
                right_sb = safe_float(request.form.get("right_setback") or "0", "Right setback", min_value=0.0, max_value=300.0)
                max_cov = safe_float(request.form.get("max_ground_coverage_pct") or "60", "Max coverage (%)", min_value=5.0, max_value=100.0)
                max_far = safe_float(request.form.get("max_far") or "2.0", "Permissible FAR", min_value=0.1, max_value=20.0)
                prop_fp = optional_float(request.form.get("proposed_ground_footprint"), "Proposed ground plinth", min_value=1.0)
                soil_sbc = optional_float(request.form.get("soil_bearing_kpa"), "Soil bearing capacity (kPa)", min_value=10.0, max_value=5000.0)
                gw_depth = optional_float(request.form.get("groundwater_depth_m"), "Groundwater depth (m)", min_value=0.0, max_value=200.0)
                seepage_obs = request.form.get("seepage_observed") == "1"
                site_slope = (request.form.get("site_slope") or "flat").strip()
                if site_slope not in ALLOWED_SITE_SLOPES:
                    site_slope = "flat"

                site_res = calculate_site_and_setback_analysis(
                    length=plot_len,
                    width=plot_wid,
                    unit=unit,
                    road_direction=road_dir,
                    road_width=road_w,
                    secondary_road_width=sec_road_w,
                    plot_shape=plot_shape,
                    custom_area=custom_area,
                    front_setback=front_sb,
                    rear_setback=rear_sb,
                    left_setback=left_sb,
                    right_setback=right_sb,
                    setback_unit=unit,
                    proposed_floors=prop_floors,
                    max_ground_coverage_pct=max_cov,
                    max_far=max_far,
                    proposed_ground_footprint=prop_fp,
                    soil_bearing_kpa=soil_sbc,
                    groundwater_depth_m=gw_depth,
                    seepage_observed=seepage_obs,
                    site_slope=site_slope,
                    jurisdiction_authority=(request.form.get("jurisdiction_authority") or "").strip()[:120],
                )

                tradition = (request.form.get("tradition") or "classical_indian").strip()
                zone_res = safe_int(request.form.get("zone_resolution") or "16", "Zone resolution", min_value=8, max_value=32)
                placements = {
                    "entrance": (request.form.get("entrance_zone") or "north").strip(),
                    "kitchen": (request.form.get("kitchen_zone") or "southeast").strip(),
                    "master_bedroom": (request.form.get("master_bedroom_zone") or "southwest").strip(),
                    "bedrooms": (request.form.get("bedrooms_zone") or "northwest").strip(),
                    "pooja": (request.form.get("pooja_zone") or "northeast").strip(),
                    "toilets": (request.form.get("toilets_zone") or "northwest").strip(),
                    "staircase": (request.form.get("staircase_zone") or "south").strip(),
                    "ugt": (request.form.get("ugt_zone") or "northeast").strip(),
                    "oht": (request.form.get("oht_zone") or "southwest").strip(),
                    "septic_tank": (request.form.get("septic_zone") or "northwest").strip(),
                }
                vastu_res = evaluate_vastu(
                    road_direction=road_dir,
                    tradition=tradition,
                    zone_resolution=zone_res,
                    placements=placements,
                    corner_plot=site_res["plot"]["is_corner_plot"],
                    setbacks_m=site_res["setbacks_m"],
                    groundwater_depth_m=gw_depth,
                    seepage_observed=seepage_obs,
                )

                program_data = {
                    "bedrooms_per_floor": safe_int(request.form.get("bedrooms_per_floor") or "0", "Bedrooms/floor", min_value=0, max_value=50),
                    "bathrooms_per_floor": safe_int(request.form.get("bathrooms_per_floor") or "0", "Bathrooms/floor", min_value=0, max_value=50),
                    "kitchen_per_floor": safe_int(request.form.get("kitchen_per_floor") or "0", "Kitchens/floor", min_value=0, max_value=20),
                    "living_dining": safe_int(request.form.get("living_dining") or "0", "Living/dining", min_value=0, max_value=20),
                    "pooja_room": safe_int(request.form.get("pooja_room") or "0", "Pooja room", min_value=0, max_value=10),
                    "parking_spaces": safe_int(request.form.get("parking_spaces") or "0", "Parking bays", min_value=0, max_value=200),
                    "balcony": safe_int(request.form.get("balcony") or "0", "Balconies", min_value=0, max_value=20),
                    "staircase": safe_int(request.form.get("staircase") or "1", "Staircases", min_value=1, max_value=10),
                    "lift_required": "1" if request.form.get("lift_required") == "1" else "0",
                    "utility_room": safe_int(request.form.get("utility_room") or "0", "Utility rooms", min_value=0, max_value=20),
                    "terrace": "1" if request.form.get("terrace") == "1" else "0",
                }

                # Optional empty-site photographs
                uploaded_files = [f for f in request.files.getlist("site_photos") if f and f.filename]
                if len(uploaded_files) > MAX_SITE_PHOTOS_PER_SURVEY:
                    raise DesignStudioValidationError(
                        f"Upload at most {MAX_SITE_PHOTOS_PER_SURVEY} site photographs per analysis."
                    )

                photo_blobs: list[tuple[bytes, str, str]] = []
                saved_photo_refs: list[dict] = []
                storage_dir = resolve_design_storage_dir(application.config["UPLOAD_DIR"], project.id)
                for uf in uploaded_files:
                    ext, mime_type = validate_site_photo_upload(uf)
                    raw_bytes = uf.read()
                    safe_fn = build_safe_stored_filename(uf.filename, ext)
                    target = storage_dir / safe_fn
                    target.write_bytes(raw_bytes)
                    rel_path = f"project_{project.id}/{safe_fn}"
                    digest = hashlib.sha256(raw_bytes).hexdigest()
                    saved_photo_refs.append(
                        {"stored_path": rel_path, "mime_type": mime_type, "byte_size": len(raw_bytes), "sha256": digest, "filename": safe_fn}
                    )
                    photo_blobs.append((raw_bytes, mime_type, safe_fn))

                ai_obs_payload: dict = {}
                if photo_blobs and request.form.get("run_photo_ai") == "1":
                    summary_txt = f"{cat} plot {plot_len}x{plot_wid} {unit}, {site_res['plot']['road_label']}, {prop_floors} floor(s)."
                    ai_res = analyze_site_photos_with_gemini(
                        photo_blobs,
                        survey_summary=summary_txt,
                        usage_count_today=usage_today,
                        config=cfg,
                        client_factory=factory,
                    )
                    if ai_res.get("ok"):
                        ai_obs_payload = ai_res["observations"]
                        db.session.add(
                            AIInteractionLog(
                                project_id=project.id,
                                user_id=g.current_user.id,
                                mode="site_vision",
                                user_prompt=summary_txt[:400],
                                assistant_response=json.dumps(ai_obs_payload),
                                model_used=ai_res["model"],
                                tools_used="[]",
                                date_key=today_key,
                                visible_in_chat=False,
                            )
                        )
                    else:
                        flash(
                            f"Deterministic site & Vastu analysis saved cleanly, but Gemini site photo inspection reported: {ai_res.get('message')}",
                            "error",
                        )

                p_res = site_res["plot"]
                sb_m = site_res["setbacks_m"]
                env = site_res["envelope"]

                survey = SiteSurvey(
                    project_id=project.id,
                    category=cat,
                    plot_shape=p_res["plot"]["plot_shape"],
                    display_unit=unit,
                    plot_length_m=p_res["length_m"],
                    plot_width_m=p_res["width_m"],
                    custom_plot_area_m2=p_res["area_sqm"] if p_res["plot"]["plot_shape"] == "irregular" else None,
                    road_direction=p_res["road_direction"],
                    road_width_m=round(to_meters(road_w, unit, "Primary road width"), 3),
                    secondary_road_width_m=(
                        round(to_meters(sec_road_w, unit, "Secondary road width"), 3) if sec_road_w else None
                    ),
                    north_direction=north_dir,
                    proposed_floors=prop_floors,
                    intended_use=(request.form.get("intended_use") or "").strip()[:160],
                    soil_type=(request.form.get("soil_type") or "").strip()[:120],
                    soil_bearing_kpa=soil_sbc,
                    site_slope=site_slope,
                    groundwater_depth_m=gw_depth,
                    seepage_observed=seepage_obs,
                    seepage_notes=(request.form.get("seepage_notes") or "").strip()[:250],
                    existing_utilities=(request.form.get("existing_utilities") or "").strip()[:250],
                    jurisdiction_authority=(request.form.get("jurisdiction_authority") or "").strip()[:120],
                    setback_front_m=sb_m["front"],
                    setback_rear_m=sb_m["rear"],
                    setback_side_m=sb_m["left"],
                    setback_left_m=sb_m["left"],
                    setback_right_m=sb_m["right"],
                    max_ground_coverage_pct=max_cov,
                    max_far=max_far,
                    proposed_ground_footprint_m2=env["proposed_ground_plinth_m2"],
                    program_json=json.dumps(program_data),
                    site_metrics_json=json.dumps(site_res),
                    image_paths_json=json.dumps(saved_photo_refs),
                    ai_observations_json=json.dumps(ai_obs_payload),
                    unknowns_json=json.dumps(site_res["warnings"]),
                    status="confirmed",
                )
                db.session.add(survey)
                db.session.flush()

                next_ver = (
                    db.session.query(db.func.coalesce(db.func.max(BuildingModelVersion.version_num), 0))
                    .filter_by(project_id=project.id)
                    .scalar()
                    + 1
                )
                bm = create_empty_building_model(
                    project_type=cat,
                    building_type=f"G+{prop_floors - 1}" if prop_floors > 1 else "Ground",
                    plot_width_m=p_res["width_m"],
                    plot_length_m=p_res["length_m"],
                    road_width_m=survey.road_width_m,
                    orientation=north_dir,
                )
                bm.site = SiteSpec(
                    plot_width_m=p_res["width_m"],
                    plot_length_m=p_res["length_m"],
                    plot_shape=p_res["plot"]["plot_shape"],
                    custom_plot_area_m2=survey.custom_plot_area_m2,
                    road_direction=p_res["road_direction"],
                    secondary_road_direction=ROAD_CONFIGURATIONS[p_res["road_direction"]].get("secondary_road"),
                    road_width_m=survey.road_width_m,
                    secondary_road_width_m=survey.secondary_road_width_m,
                    display_unit=unit,
                    orientation=north_dir,
                    site_slope=site_slope,
                    soil_bearing_kpa=soil_sbc,
                    groundwater_depth_m=gw_depth,
                    seepage_observed=seepage_obs,
                    seepage_notes=survey.seepage_notes,
                    jurisdiction_authority=survey.jurisdiction_authority,
                    existing_utilities=survey.existing_utilities,
                    setbacks=SetbackSpec(
                        front_m=sb_m["front"],
                        rear_m=sb_m["rear"],
                        left_m=sb_m["left"],
                        right_m=sb_m["right"],
                    ),
                )
                bm.floors = [
                    FloorSpec(
                        level_index=idx,
                        name="Ground Floor" if idx == 0 else f"Floor {idx}",
                        elevation_m=round(idx * 3.0, 2),
                    )
                    for idx in range(prop_floors)
                ]
                bm.program = program_data
                bm.vastu = {
                    "tradition": vastu_res["tradition"],
                    "zone_resolution": vastu_res["zone_resolution"],
                    "summary": vastu_res["summary"],
                }

                model_ver = BuildingModelVersion(
                    project_id=project.id,
                    site_survey_id=survey.id,
                    created_by_user_id=g.current_user.id,
                    version_num=next_ver,
                    design_status="preliminary",
                    model_json=bm.model_dump_json(),
                    nbc_far_check_json=json.dumps(env),
                )
                db.session.add(model_ver)
                db.session.flush()

                for pref in saved_photo_refs:
                    db.session.add(
                        DesignFile(
                            project_id=project.id,
                            model_version_id=model_ver.id,
                            file_kind="site_photo",
                            stored_path=pref["stored_path"],
                            sha256=pref["sha256"],
                            byte_size=pref["byte_size"],
                        )
                    )

                db.session.add(
                    VastuAssessment(
                        project_id=project.id,
                        site_survey_id=survey.id,
                        model_version_id=model_ver.id,
                        tradition=tradition,
                        zone_resolution=zone_res,
                        road_direction=p_res["road_direction"],
                        entrance_direction=vastu_res["findings"][0]["zone"] if vastu_res["findings"] else "north",
                        mandala_findings_json=json.dumps(vastu_res),
                        conflicts_json=json.dumps(vastu_res["conflicts"]),
                        user_notes=(request.form.get("user_notes") or "").strip()[:300],
                    )
                )
                db.session.commit()
                flash(
                    f"Saved Site & Vastu Analysis ({p_res['area_sqft']:,.1f} sq.ft / {p_res['area_sqm']:.2f} m² plot; "
                    f"{vastu_res['summary']['aligned']}/{vastu_res['summary']['total_checked']} Vastu aligned).",
                    "success",
                )
                return redirect(url_for("project_site_analysis", project_id=project.id))
            except ValueError as exc:
                db.session.rollback()
                flash(f"Site & Vastu validation error: {exc}", "error")

        analysis_ctx = None
        ai_obs_ctx = None
        if latest_survey and latest_survey.site_metrics_json and latest_survey.site_metrics_json != "{}" and latest_vastu:
            try:
                analysis_ctx = {
                    "site": json.loads(latest_survey.site_metrics_json),
                    "vastu": json.loads(latest_vastu.mandala_findings_json or "{}"),
                }
            except (json.JSONDecodeError, TypeError):
                analysis_ctx = None
        if latest_survey and latest_survey.ai_observations_json and latest_survey.ai_observations_json != "{}":
            try:
                ai_obs_ctx = json.loads(latest_survey.ai_observations_json)
            except (json.JSONDecodeError, TypeError):
                ai_obs_ctx = None

        site_photos = DesignFile.query.filter_by(project_id=project.id, file_kind="site_photo").order_by(DesignFile.id.desc()).all()

        return render_template(
            "studio/site_analysis.html",
            project=project,
            form_vals=form_vals,
            analysis=analysis_ctx,
            ai_obs=ai_obs_ctx,
            site_photos=site_photos,
            design_categories=DESIGN_CATEGORIES,
            road_configs=ROAD_CONFIGURATIONS,
            allowed_directions=ALLOWED_DIRECTIONS,
            slope_types=ALLOWED_SITE_SLOPES,
            vastu_traditions=VASTU_TRADITIONS,
            max_photos=MAX_SITE_PHOTOS_PER_SURVEY,
            ai_configured=cfg.is_configured,
        )

    @application.route("/projects/<int:project_id>/site-files/<int:file_id>")
    @login_required
    def project_site_file(project_id, file_id):
        project = _get_authorized_project_or_404(project_id)
        dfile = DesignFile.query.filter_by(id=file_id, project_id=project.id).first_or_404()
        try:
            resolved = resolve_stored_file_path(application.config["UPLOAD_DIR"], dfile.stored_path)
        except DesignStudioValidationError:
            abort(404)
        if not resolved.is_file():
            abort(404)
        resp = send_file(resolved, conditional=False)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    def _persist_building_revision(
        project_obj: Project,
        survey_id: int | None,
        user_id: int,
        bm,
        area_summary: dict,
        design_status: str = "preliminary",
    ) -> BuildingModelVersion:
        next_ver = (
            db.session.query(db.func.coalesce(db.func.max(BuildingModelVersion.version_num), 0))
            .filter_by(project_id=project_obj.id)
            .scalar()
            + 1
        )
        bm.design_status = design_status
        mv = BuildingModelVersion(
            project_id=project_obj.id,
            site_survey_id=survey_id,
            created_by_user_id=user_id,
            version_num=next_ver,
            design_status=design_status,
            model_json=bm.model_dump_json(),
            nbc_far_check_json=json.dumps(area_summary),
        )
        db.session.add(mv)
        db.session.flush()

        floor_row_map: dict[int, BuildingFloor] = {}
        for fl in bm.floors:
            fl_area = next(
                (float(x.get("plinth_area", 0.0)) for x in area_summary.get("floors_detailed", []) if x.get("level_index") == fl.level_index),
                0.0,
            )
            bf = BuildingFloor(
                model_version_id=mv.id,
                level_index=fl.level_index,
                name=fl.name[:60],
                elevation_m=fl.elevation_m,
                floor_height_m=fl.floor_height_m,
                slab_thickness_m=fl.slab_thickness_m,
                area_m2=fl_area,
            )
            db.session.add(bf)
            db.session.flush()
            floor_row_map[fl.level_index] = bf

        for mat in bm.materials:
            db.session.add(
                BuildingMaterial(
                    model_version_id=mv.id,
                    name=mat.specification[:80],
                    category=mat.category[:60],
                    concrete_grade=mat.grade[:40],
                    specs_json=json.dumps(mat.model_dump()),
                )
            )

        for rm in bm.rooms:
            bf = floor_row_map.get(rm.floor_level)
            db.session.add(
                BuildingRoom(
                    model_version_id=mv.id,
                    floor_id=bf.id if bf else None,
                    name=rm.name[:80],
                    usage_type=rm.usage[:40],
                    x_m=rm.x_m,
                    y_m=rm.y_m,
                    width_m=rm.width_m,
                    length_m=rm.length_m,
                    area_m2=round(rm.width_m * rm.length_m, 3),
                )
            )

        for el_type, coll in (
            ("wall", bm.walls),
            ("column", bm.columns),
            ("slab", bm.slabs),
            ("door", bm.doors),
            ("window", bm.windows),
            ("stair", bm.stairs),
        ):
            for el in coll:
                bf = floor_row_map.get(el.floor_level)
                db.session.add(
                    BuildingElement(
                        model_version_id=mv.id,
                        floor_id=bf.id if bf else None,
                        element_type=el_type,
                        geometry_json=json.dumps(el.model_dump()),
                    )
                )

        for asmp in bm.assumptions:
            db.session.add(
                DesignAssumption(
                    model_version_id=mv.id,
                    field_key=asmp.field_key[:80],
                    assumption_text=asmp.note[:250],
                    source=asmp.source[:30],
                    approved=bool(asmp.approved),
                )
            )
        return mv

    def _resolve_planner_revision(project_obj: Project):
        versions = BuildingModelVersion.query.filter_by(project_id=project_obj.id).order_by(
            BuildingModelVersion.version_num.desc()
        ).all()
        req_ver_id = request.values.get("version_id", type=int)
        active_ver = None
        if req_ver_id:
            active_ver = next((v for v in versions if v.id == req_ver_id), None)
        if active_ver is None and getattr(project_obj, "active_design_version_id", None):
            active_ver = next((v for v in versions if v.id == project_obj.active_design_version_id), None)
        if active_ver is None and versions:
            active_ver = next((v for v in versions if _version_has_geometry(v)), versions[0])

        latest_survey = SiteSurvey.query.filter_by(project_id=project_obj.id).order_by(SiteSurvey.id.desc()).first()
        if active_ver and active_ver.model_json and active_ver.model_json != "{}":
            bm = validate_building_model(json.loads(active_ver.model_json))
        else:
            p_cat = project_obj.building_type if project_obj.building_type in DESIGN_CATEGORIES else "Residential"
            bm = create_empty_building_model(
                project_type=p_cat,
                building_type=f"G+{max(0, int(project_obj.floors or 3) - 1)}",
                plot_width_m=round(40.0 * FT_TO_M, 3),
                plot_length_m=round(60.0 * FT_TO_M, 3),
                road_width_m=round(30.0 * FT_TO_M, 3),
                orientation="North",
            )
            bm.floors = [
                FloorSpec(level_index=i, name="Ground Floor" if i == 0 else f"Floor {i}", elevation_m=round(i * 3.0, 2))
                for i in range(max(1, int(project_obj.floors or 3)))
            ]
        return versions, active_ver, latest_survey, bm

    @application.route("/projects/<int:project_id>/floor-planner", methods=["GET", "POST"])
    @login_required
    def project_floor_planner(project_id):
        project = _get_authorized_project_or_404(project_id)
        versions, active_ver, latest_survey, bm = _resolve_planner_revision(project)

        view_mode = (request.values.get("view") or "floor_plan").strip()
        if view_mode not in SUPPORTED_2D_VIEWS:
            view_mode = "floor_plan"
        disp_unit = (request.values.get("unit") or bm.site.display_unit or "ft").strip().lower()
        if disp_unit not in ("ft", "m"):
            disp_unit = "ft"
        floor_level = request.values.get("floor", type=int)
        if floor_level is None:
            floor_level = bm.floors[0].level_index if bm.floors else 0
        show_services = request.values.get("services", "1") != "0"

        max_cov = float(latest_survey.max_ground_coverage_pct if latest_survey else 60.0)
        max_far = float(latest_survey.max_far if latest_survey else 2.0)

        if request.method == "POST":
            action = (request.form.get("action") or "generate_layout").strip()
            try:
                if action == "generate_layout":
                    fh = safe_float(request.form.get("floor_height_m") or "3.0", "Floor height (m)", min_value=2.4, max_value=6.0)
                    st = safe_float(request.form.get("slab_thickness_m") or "0.15", "Slab thickness (m)", min_value=0.10, max_value=0.45)
                    ew = safe_float(request.form.get("ext_wall_m") or "0.23", "External wall thickness (m)", min_value=0.10, max_value=0.60)
                    iw = safe_float(request.form.get("int_wall_m") or "0.115", "Internal wall thickness (m)", min_value=0.075, max_value=0.35)
                    fp_raw = optional_float(request.form.get("target_ground_footprint"), "Target ground plinth area", min_value=1.0)
                    fp_m2 = (
                        to_sqm(fp_raw, "sqft" if disp_unit == "ft" else "m2", "Target ground plinth")
                        if fp_raw
                        else (latest_survey.proposed_ground_footprint_m2 if latest_survey else None)
                    )
                    prog = dict(bm.program or {})
                    if latest_survey and latest_survey.program_json:
                        try:
                            prog.update(json.loads(latest_survey.program_json))
                        except (json.JSONDecodeError, TypeError):
                            pass
                    for pkey in ("bedrooms_per_floor", "bathrooms_per_floor", "kitchen_per_floor", "parking_spaces", "pooja_room", "balcony"):
                        if request.form.get(pkey) not in (None, ""):
                            prog[pkey] = safe_int(request.form.get(pkey), pkey, min_value=0, max_value=50)
                    if "lift_required" in request.form:
                        prog["lift_required"] = "1" if request.form.get("lift_required") == "1" else "0"

                    bm = generate_preliminary_design(
                        bm,
                        program=prog,
                        floor_height_m=fh,
                        slab_thickness_m=st,
                        target_ground_footprint_m2=fp_m2,
                        ext_wall_m=ew,
                        int_wall_m=iw,
                    )
                    area_summary = compute_model_area_breakdown(bm, max_far=max_far, max_coverage_pct=max_cov)
                    new_ver = _persist_building_revision(
                        project,
                        latest_survey.id if latest_survey else None,
                        g.current_user.id,
                        bm,
                        area_summary,
                        design_status="preliminary",
                    )
                    project.active_design_version_id = new_ver.id
                    db.session.commit()
                    flash(
                        f"Generated & saved Revision v{new_ver.version_num} ({len(bm.rooms)} rooms, {len(bm.walls)} walls, "
                        f"Plinth {area_summary['total_plinth_area']:.2f} m² / Built-up {area_summary['total_built_up_area']:.2f} m² / FAR {area_summary['achieved_far']:.2f}).",
                        "success",
                    )
                    return redirect(url_for("project_floor_planner", project_id=project.id, version_id=new_ver.id, unit=disp_unit, floor=floor_level))

                if action == "save_edited_rooms":
                    edit_unit = (request.form.get("edit_unit") or disp_unit).strip().lower()
                    target_lvl = safe_int(request.form.get("active_floor_level"), "Target floor level", min_value=-3, max_value=100)
                    ew = safe_float(request.form.get("ext_wall_m") or "0.23", "External wall thickness (m)", min_value=0.10, max_value=0.60)
                    iw = safe_float(request.form.get("int_wall_m") or "0.115", "Internal wall thickness (m)", min_value=0.075, max_value=0.35)

                    r_ids = request.form.getlist("room_id[]")
                    r_names = request.form.getlist("room_name[]")
                    r_usages = request.form.getlist("room_usage[]")
                    r_xs = request.form.getlist("room_x[]")
                    r_ys = request.form.getlist("room_y[]")
                    r_ws = request.form.getlist("room_width[]")
                    r_ls = request.form.getlist("room_length[]")
                    r_zones = request.form.getlist("room_zone[]")
                    r_enc = request.form.getlist("room_enclosed[]")

                    edited_list = []
                    for i, rid in enumerate(r_ids):
                        x_v = safe_float(r_xs[i], f"Room {i+1} X", min_value=0.0, max_value=5000.0)
                        y_v = safe_float(r_ys[i], f"Room {i+1} Y", min_value=0.0, max_value=5000.0)
                        w_v = safe_float(r_ws[i], f"Room {i+1} Width", min_value=0.4, max_value=500.0)
                        l_v = safe_float(r_ls[i], f"Room {i+1} Length", min_value=0.4, max_value=500.0)
                        if edit_unit == "ft":
                            x_v = to_meters(x_v, "ft", allow_zero=True)
                            y_v = to_meters(y_v, "ft", allow_zero=True)
                            w_v = to_meters(w_v, "ft")
                            l_v = to_meters(l_v, "ft")
                        edited_list.append(
                            {
                                "room_id": rid.strip(),
                                "name": r_names[i].strip(),
                                "usage": r_usages[i].strip(),
                                "x_m": round(x_v, 3),
                                "y_m": round(y_v, 3),
                                "width_m": round(w_v, 3),
                                "length_m": round(l_v, 3),
                                "vastu_zone": r_zones[i].strip() if i < len(r_zones) else "",
                                "is_enclosed": (r_enc[i] == "1") if i < len(r_enc) else True,
                            }
                        )

                    bm = apply_edited_rooms_to_model(bm, target_lvl, edited_list, ext_wall_m=ew, int_wall_m=iw)
                    area_summary = compute_model_area_breakdown(bm, max_far=max_far, max_coverage_pct=max_cov)
                    new_ver = _persist_building_revision(
                        project,
                        latest_survey.id if latest_survey else None,
                        g.current_user.id,
                        bm,
                        area_summary,
                        design_status="reviewed",
                    )
                    project.active_design_version_id = new_ver.id
                    db.session.commit()
                    flash(
                        f"Saved Edited Floor Revision v{new_ver.version_num} (Floor {target_lvl}; "
                        f"Carpet Area {area_summary['total_carpet_area']:.2f} m² / Built-up {area_summary['total_built_up_area']:.2f} m²).",
                        "success",
                    )
                    return redirect(url_for("project_floor_planner", project_id=project.id, version_id=new_ver.id, unit=disp_unit, floor=target_lvl))

                if action == "update_status" and active_ver is not None:
                    new_status = (request.form.get("design_status") or "reviewed").strip()
                    if new_status not in ("preliminary", "reviewed", "approved"):
                        raise DesignStudioValidationError("Design status must be preliminary, reviewed, or approved.")
                    active_ver.design_status = new_status
                    bm.design_status = new_status
                    for a in bm.assumptions:
                        if new_status == "approved":
                            a.approved = True
                    active_ver.model_json = bm.model_dump_json()
                    for row_a in active_ver.assumptions:
                        if new_status == "approved":
                            row_a.approved = True
                    db.session.commit()
                    flash(f"Revision v{active_ver.version_num} marked as '{new_status}'.", "success")
                    return redirect(url_for("project_floor_planner", project_id=project.id, version_id=active_ver.id, unit=disp_unit, floor=floor_level))
            except ValueError as exc:
                db.session.rollback()
                flash(f"Building Planner validation error: {exc}", "error")

        area_summary = None
        if bm.rooms:
            area_summary = compute_model_area_breakdown(bm, max_far=max_far, max_coverage_pct=max_cov)

        active_rooms = [r for r in bm.rooms if r.floor_level == floor_level]
        active_doors = [d for d in bm.doors if d.floor_level == floor_level]
        active_windows = [w for w in bm.windows if w.floor_level == floor_level]
        active_stairs = [s for s in bm.stairs if s.floor_level == floor_level]

        default_target_fp = (
            f"{from_sqm(latest_survey.proposed_ground_footprint_m2, 'sqft' if disp_unit == 'ft' else 'm2'):.1f}"
            if latest_survey and latest_survey.proposed_ground_footprint_m2
            else ("1200" if disp_unit == "ft" else "111.5")
        )

        return render_template(
            "studio/floor_planner.html",
            project=project,
            versions=versions,
            active_ver=active_ver,
            bm=bm,
            area_summary=area_summary,
            active_rooms=active_rooms,
            active_doors=active_doors,
            active_windows=active_windows,
            active_stairs=active_stairs,
            floor_level=floor_level,
            view_mode=view_mode,
            disp_unit=disp_unit,
            show_services=show_services,
            m_to_ft=M_TO_FT,
            default_target_fp=default_target_fp,
            max_far=max_far,
            max_cov=max_cov,
            latest_survey=latest_survey,
        )

    @application.route("/projects/<int:project_id>/floor-planner/plan.svg")
    @login_required
    def project_floor_plan_svg(project_id):
        project = _get_authorized_project_or_404(project_id)
        _versions, _active_ver, _survey, bm = _resolve_planner_revision(project)
        floor_level = request.args.get("floor", default=0, type=int)
        view_mode = (request.args.get("view") or "floor_plan").strip()
        disp_unit = (request.args.get("unit") or "ft").strip().lower()
        show_services = request.args.get("services", "1") != "0"
        if not bm.rooms:
            abort(404)
        svg_text = render_2d_svg(
            bm,
            floor_level=floor_level,
            view=view_mode if view_mode in SUPPORTED_2D_VIEWS else "floor_plan",
            show_services=show_services,
            unit=disp_unit if disp_unit in ("ft", "m") else "ft",
        )
        as_dl = request.args.get("download") == "1"
        headers = {"X-Content-Type-Options": "nosniff"}
        if as_dl:
            headers["Content-Disposition"] = f'attachment; filename="project_{project.id}_floor_{floor_level}_{view_mode}.svg"'
        return Response(svg_text, mimetype="image/svg+xml", headers=headers)

    @application.route("/projects/<int:project_id>/floor-planner/export.dxf")
    @login_required
    def project_floor_plan_dxf(project_id):
        project = _get_authorized_project_or_404(project_id)
        _versions, active_ver, _survey, bm = _resolve_planner_revision(project)
        floor_level = request.args.get("floor", default=0, type=int)
        disp_unit = (request.args.get("unit") or "m").strip().lower()
        if disp_unit not in ("ft", "m"):
            disp_unit = "m"
        if not bm.rooms:
            flash("Generate a preliminary 2D floor plan before exporting AutoCAD DXF.", "error")
            return redirect(url_for("project_floor_planner", project_id=project.id))

        dxf_bytes = export_2d_dxf(bm, floor_level=floor_level, unit=disp_unit)
        storage_dir = resolve_design_storage_dir(application.config["UPLOAD_DIR"], project.id)
        safe_fn = build_safe_stored_filename(f"floor_{floor_level}_{disp_unit}.dxf", "dxf")
        (storage_dir / safe_fn).write_bytes(dxf_bytes)
        db.session.add(
            DesignFile(
                project_id=project.id,
                model_version_id=active_ver.id if active_ver else None,
                file_kind="dxf",
                stored_path=f"project_{project.id}/{safe_fn}",
                sha256=hashlib.sha256(dxf_bytes).hexdigest(),
                byte_size=len(dxf_bytes),
            )
        )
        db.session.commit()
        return send_file(
            BytesIO(dxf_bytes),
            as_attachment=True,
            download_name=f"AI_BIM_Project_{project.id}_Floor_{floor_level}_{disp_unit}.dxf",
            mimetype="application/dxf",
        )

    @application.route("/projects/<int:project_id>/services", methods=["GET", "POST"])
    @login_required
    def project_services_studio(project_id):
        project = _get_authorized_project_or_404(project_id)
        _versions, active_ver, latest_survey, bm = _resolve_planner_revision(project)
        latest_plan = BuildingServicesPlan.query.filter_by(project_id=project.id).order_by(
            BuildingServicesPlan.id.desc()
        ).first()

        site_area = float(project.built_up_area or 111.5)
        plot_area = round(site_area * 1.8, 2)
        gw_depth = latest_survey.groundwater_depth_m if latest_survey else None
        seepage_obs = bool(latest_survey.seepage_observed) if latest_survey else False
        slope_val = latest_survey.site_slope if latest_survey else "flat"
        if latest_survey and latest_survey.plot_length_m and latest_survey.plot_width_m:
            plot_area = round(float(latest_survey.custom_plot_area_m2 or (latest_survey.plot_length_m * latest_survey.plot_width_m)), 2)

        defaults = derive_default_services_inputs(
            bm if bm.rooms else None,
            category=project.building_type,
            floors_count=project.floors,
            building_area_m2=site_area,
            plot_area_m2=plot_area,
        )
        form_vals = {
            "occupancy_count": str(latest_plan.occupancy_count if latest_plan else defaults["occupancy_count"]),
            "lpcd_rate": str(latest_plan.lpcd_rate if latest_plan else defaults["lpcd_rate"]),
            "ugt_days": str(defaults["ugt_days"]),
            "oht_days": str(defaults["oht_days"]),
            "water_source": "Municipal Water Connection + Borewell Backup",
            "lighting_points": str(defaults["lighting_points"]),
            "fan_points": str(defaults["fan_points"]),
            "socket_6a_points": str(defaults["socket_6a_points"]),
            "power_16a_points": str(defaults["power_16a_points"]),
            "ac_points": str(defaults["ac_points"]),
            "lift_kw": str(defaults["lift_kw"]),
            "diversity_factor": str(defaults["diversity_factor"]),
            "power_factor": str(defaults["power_factor"]),
            "return_factor": str(defaults["return_factor"]),
            "wc_fixtures": str(defaults["wc_fixtures"]),
            "sewage_mode": defaults["sewage_mode"],
            "roof_area_sqm": str(defaults["roof_area_sqm"]),
            "open_area_sqm": str(defaults["open_area_sqm"]),
            "rainfall_mm_per_hr": str(defaults["rainfall_mm_per_hr"]),
            "annual_rainfall_mm": str(defaults["annual_rainfall_mm"]),
            "runoff_coefficient": str(defaults["runoff_coefficient"]),
        }

        if latest_plan:
            try:
                w_saved = json.loads(latest_plan.water_json or "{}")
                e_saved = json.loads(latest_plan.electrical_json or "{}")
                s_saved = json.loads(latest_plan.sewage_json or "{}")
                r_saved = json.loads(latest_plan.stormwater_json or "{}")
                form_vals["ugt_days"] = str(w_saved.get("ugt_sump", {}).get("days", form_vals["ugt_days"]))
                form_vals["oht_days"] = str(w_saved.get("oht_tank", {}).get("days", form_vals["oht_days"]))
                form_vals["water_source"] = str(w_saved.get("water_source", form_vals["water_source"]))
                form_vals["diversity_factor"] = str(e_saved.get("diversity_factor", form_vals["diversity_factor"]))
                form_vals["power_factor"] = str(e_saved.get("power_factor", form_vals["power_factor"]))
                form_vals["return_factor"] = str(s_saved.get("return_factor", form_vals["return_factor"]))
                form_vals["sewage_mode"] = str(s_saved.get("sewage_mode", form_vals["sewage_mode"]))
                form_vals["roof_area_sqm"] = str(r_saved.get("roof_area_sqm", form_vals["roof_area_sqm"]))
                form_vals["open_area_sqm"] = str(r_saved.get("open_area_sqm", form_vals["open_area_sqm"]))
                form_vals["rainfall_mm_per_hr"] = str(r_saved.get("rainfall_mm_per_hour", form_vals["rainfall_mm_per_hr"]))
                form_vals["runoff_coefficient"] = str(r_saved.get("runoff_coefficient", form_vals["runoff_coefficient"]))
            except (json.JSONDecodeError, TypeError):
                pass

        if request.method == "POST":
            for k in form_vals:
                if k in request.form:
                    form_vals[k] = request.form.get(k, form_vals[k])
            try:
                occ = safe_int(request.form.get("occupancy_count"), "Occupancy count", min_value=1, max_value=50000)
                lpcd = safe_float(request.form.get("lpcd_rate"), "Water demand rate (LPCD)", min_value=10.0, max_value=1000.0)
                ugt_days = safe_float(request.form.get("ugt_days") or "1.5", "UGT days", min_value=0.25, max_value=7.0)
                oht_days = safe_float(request.form.get("oht_days") or "0.75", "OHT days", min_value=0.25, max_value=3.0)
                l_pts = safe_int(request.form.get("lighting_points") or "8", "Lighting points", min_value=0, max_value=10000)
                f_pts = safe_int(request.form.get("fan_points") or "4", "Fan points", min_value=0, max_value=10000)
                s6_pts = safe_int(request.form.get("socket_6a_points") or "6", "6A sockets", min_value=0, max_value=10000)
                s16_pts = safe_int(request.form.get("power_16a_points") or "3", "16A power sockets", min_value=0, max_value=5000)
                ac_pts = safe_int(request.form.get("ac_points") or "2", "AC points", min_value=0, max_value=5000)
                lift_kw = safe_float(request.form.get("lift_kw") or "0", "Lift motor (kW)", min_value=0.0, max_value=500.0)
                div_f = safe_float(request.form.get("diversity_factor") or "0.60", "Diversity factor", min_value=0.2, max_value=1.0)
                pf = safe_float(request.form.get("power_factor") or "0.85", "Power factor", min_value=0.7, max_value=1.0)
                ret_f = safe_float(request.form.get("return_factor") or "0.80", "Sewage return factor", min_value=0.05, max_value=1.0)
                wc_cnt = safe_int(request.form.get("wc_fixtures") or "4", "WC fixtures", min_value=1, max_value=5000)
                sew_mode = (request.form.get("sewage_mode") or "municipal_sewer").strip()
                if sew_mode not in ("municipal_sewer", "septic_tank"):
                    sew_mode = "municipal_sewer"
                roof_a = safe_float(request.form.get("roof_area_sqm"), "Roof area (m²)", min_value=1.0, max_value=1_000_000.0)
                open_a = safe_float(request.form.get("open_area_sqm") or "0", "Open area (m²)", min_value=0.0, max_value=1_000_000.0)
                rain_i = safe_float(request.form.get("rainfall_mm_per_hr") or "50", "Peak rainfall (mm/hr)", min_value=0.0, max_value=500.0)
                ann_r = safe_float(request.form.get("annual_rainfall_mm") or "900", "Annual rainfall (mm)", min_value=0.0, max_value=15000.0)
                r_coeff = safe_float(request.form.get("runoff_coefficient") or "0.85", "Runoff coefficient", min_value=0.0, max_value=1.0)

                sched = compute_services_schedule(
                    population=occ,
                    lpcd_rate=lpcd,
                    floors_count=len(bm.floors) if bm.floors else project.floors,
                    floor_height_m=bm.floors[0].floor_height_m if bm.floors else 3.0,
                    ugt_storage_days=ugt_days,
                    oht_storage_days=oht_days,
                    lighting_points=l_pts,
                    fan_points=f_pts,
                    socket_6a_points=s6_pts,
                    power_16a_points=s16_pts,
                    ac_points=ac_pts,
                    lift_kw=lift_kw,
                    diversity_factor=div_f,
                    power_factor=pf,
                    return_factor=ret_f,
                    wc_fixtures=wc_cnt,
                    sewage_mode=sew_mode,
                    roof_area_sqm=roof_a,
                    open_area_sqm=open_a,
                    rainfall_mm_per_hour=rain_i,
                    annual_rainfall_mm=ann_r,
                    runoff_coefficient=r_coeff,
                    site_slope=slope_val,
                    groundwater_depth_m=gw_depth,
                    seepage_observed=seepage_obs,
                    water_source=(request.form.get("water_source") or "Municipal Water Connection").strip()[:140],
                )

                plan_row = BuildingServicesPlan(
                    project_id=project.id,
                    model_version_id=active_ver.id if active_ver else None,
                    occupancy_count=occ,
                    lpcd_rate=lpcd,
                    water_json=json.dumps(sched["water"]),
                    electrical_json=json.dumps(sched["electrical"]),
                    sewage_json=json.dumps(sched["sewage"]),
                    stormwater_json=json.dumps(sched["stormwater"]),
                    assumptions_json=json.dumps(sched["assumptions"]),
                )
                db.session.add(plan_row)
                if active_ver is not None:
                    bm.services_summary = sched["summary"]
                    active_ver.model_json = bm.model_dump_json()
                db.session.commit()
                flash(
                    f"Saved Building Services Schedule (Water: {sched['summary']['daily_water_kl']:.2f} kL/day · "
                    f"Electrical Demand: {sched['summary']['max_demand_kw']:.2f} kW · "
                    f"Sewage: {sched['summary']['sewage_litres_per_day']:.0f} L/day · "
                    f"Roof Runoff: {sched['summary']['roof_runoff_m3_hr']:.2f} m³/hr).",
                    "success",
                )
                return redirect(url_for("project_services_studio", project_id=project.id))
            except ValueError as exc:
                db.session.rollback()
                flash(f"Building Services validation error: {exc}", "error")

        schedule_ctx = None
        if latest_plan:
            try:
                w_d = json.loads(latest_plan.water_json or "{}")
                e_d = json.loads(latest_plan.electrical_json or "{}")
                s_d = json.loads(latest_plan.sewage_json or "{}")
                r_d = json.loads(latest_plan.stormwater_json or "{}")
                a_d = json.loads(latest_plan.assumptions_json or "[]")
                if w_d and e_d and s_d and r_d:
                    schedule_ctx = {
                        "water": w_d,
                        "electrical": e_d,
                        "sewage": s_d,
                        "stormwater": r_d,
                        "assumptions": a_d,
                    }
            except (json.JSONDecodeError, TypeError):
                schedule_ctx = None

        return render_template(
            "studio/building_services.html",
            project=project,
            form_vals=form_vals,
            schedule=schedule_ctx,
            gw_depth=gw_depth,
            seepage_obs=seepage_obs,
            slope_val=slope_val,
            active_ver=active_ver,
        )

    @application.route("/projects/<int:project_id>/studio-3d", methods=["GET", "POST"])
    @login_required
    def project_studio_3d(project_id):
        project = _get_authorized_project_or_404(project_id)
        versions, active_ver, latest_survey, bm = _resolve_planner_revision(project)
        latest_plan = BuildingServicesPlan.query.filter_by(project_id=project.id).order_by(
            BuildingServicesPlan.id.desc()
        ).first()
        if latest_plan and not bm.services_summary:
            try:
                w_d = json.loads(latest_plan.water_json or "{}")
                if w_d.get("oht_tank", {}).get("water_weight_kn"):
                    bm.services_summary = {"oht_weight_kn": w_d["oht_tank"]["water_weight_kn"]}
            except (json.JSONDecodeError, TypeError):
                pass

        struct_inputs = {
            "concrete_grade": request.values.get("concrete_grade") or "M25",
            "steel_grade": request.values.get("steel_grade") or "Fe500D",
            "seismic_zone": request.values.get("seismic_zone") or "III",
            "live_load_kn_m2": request.values.get("live_load_kn_m2") or "",
            "soil_sbc_kpa": request.values.get("soil_sbc_kpa")
            or (str(latest_survey.soil_bearing_kpa) if latest_survey and latest_survey.soil_bearing_kpa else ""),
            "theme": request.values.get("theme") or "modern_sandstone",
        }

        bim_data = None
        boq_comparison = []
        structural_res = None
        if bm.rooms or bm.slabs:
            try:
                bim_data = extract_bim_quantities(bm)
                boq_comparison = compare_bim_with_boq(bm, project.items)
                ll_val = optional_float(struct_inputs["live_load_kn_m2"], "Live load (kN/m²)", min_value=0.5, max_value=25.0)
                sbc_val = optional_float(struct_inputs["soil_sbc_kpa"], "Soil SBC (kPa)", min_value=20.0, max_value=5000.0)
                structural_res = run_preliminary_checks(
                    bm,
                    live_load_kn_m2=ll_val,
                    soil_sbc_kpa=sbc_val,
                    concrete_grade=struct_inputs["concrete_grade"],
                    steel_grade=struct_inputs["steel_grade"],
                    seismic_zone=struct_inputs["seismic_zone"],
                )
            except ValueError as exc:
                flash(f"3D/Structural input warning: {exc}", "error")

        return render_template(
            "studio/studio_3d_bim.html",
            project=project,
            versions=versions,
            active_ver=active_ver,
            bm=bm,
            themes=ARCHITECTURAL_COLOR_THEMES,
            struct_inputs=struct_inputs,
            bim_data=bim_data,
            boq_comparison=boq_comparison,
            structural_res=structural_res,
        )

    @application.route("/projects/<int:project_id>/studio-3d/scene.json")
    @login_required
    def project_studio_3d_scene(project_id):
        project = _get_authorized_project_or_404(project_id)
        _versions, _active_ver, _survey, bm = _resolve_planner_revision(project)
        theme = (request.args.get("theme") or "modern_sandstone").strip()
        try:
            manifest = build_threejs_scene_manifest(bm, theme=theme)
        except DesignStudioValidationError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(manifest)

    @application.route("/projects/<int:project_id>/studio-3d/model.glb")
    @login_required
    def project_studio_3d_glb(project_id):
        project = _get_authorized_project_or_404(project_id)
        _versions, active_ver, _survey, bm = _resolve_planner_revision(project)
        theme = (request.args.get("theme") or "modern_sandstone").strip()
        if not bm.rooms and not bm.slabs:
            flash("Generate a 2D/3D layout before exporting a GLB model.", "error")
            return redirect(url_for("project_studio_3d", project_id=project.id))
        glb_bytes = export_glb_bytes(bm, theme=theme)
        storage_dir = resolve_design_storage_dir(application.config["UPLOAD_DIR"], project.id)
        safe_fn = build_safe_stored_filename(f"model_{theme}.glb", "glb")
        (storage_dir / safe_fn).write_bytes(glb_bytes)
        db.session.add(
            DesignFile(
                project_id=project.id,
                model_version_id=active_ver.id if active_ver else None,
                file_kind="glb",
                stored_path=f"project_{project.id}/{safe_fn}",
                sha256=hashlib.sha256(glb_bytes).hexdigest(),
                byte_size=len(glb_bytes),
            )
        )
        db.session.commit()
        return send_file(
            BytesIO(glb_bytes),
            as_attachment=True,
            download_name=f"AI_BIM_Project_{project.id}_{theme}.glb",
            mimetype="model/gltf-binary",
        )

    @application.route("/projects/<int:project_id>/studio-3d/model.ifc")
    @login_required
    def project_studio_3d_ifc(project_id):
        project = _get_authorized_project_or_404(project_id)
        _versions, active_ver, _survey, bm = _resolve_planner_revision(project)
        if not bm.rooms and not bm.slabs:
            flash("Generate a 2D/3D layout before exporting an IFC4 file.", "error")
            return redirect(url_for("project_studio_3d", project_id=project.id))
        ifc_bytes = export_ifc4_text(bm, project_name=project.name).encode("utf-8")
        storage_dir = resolve_design_storage_dir(application.config["UPLOAD_DIR"], project.id)
        safe_fn = build_safe_stored_filename("bim_model.ifc", "ifc")
        (storage_dir / safe_fn).write_bytes(ifc_bytes)
        db.session.add(
            DesignFile(
                project_id=project.id,
                model_version_id=active_ver.id if active_ver else None,
                file_kind="ifc",
                stored_path=f"project_{project.id}/{safe_fn}",
                sha256=hashlib.sha256(ifc_bytes).hexdigest(),
                byte_size=len(ifc_bytes),
            )
        )
        db.session.commit()
        return send_file(
            BytesIO(ifc_bytes),
            as_attachment=True,
            download_name=f"AI_BIM_Project_{project.id}.ifc",
            mimetype="application/x-step",
        )

    def _get_services_context_for_bridge(project_obj: Project, bm) -> dict:
        latest_plan = BuildingServicesPlan.query.filter_by(project_id=project_obj.id).order_by(
            BuildingServicesPlan.id.desc()
        ).first()
        services_ctx = dict(bm.services_summary or {})
        if latest_plan and not services_ctx:
            try:
                w_d = json.loads(latest_plan.water_json or "{}")
                e_d = json.loads(latest_plan.electrical_json or "{}")
                services_ctx = {
                    "ugt_litres": w_d.get("ugt_sump", {}).get("capacity_litres", 3000.0),
                    "oht_litres": w_d.get("oht_tank", {}).get("capacity_litres", 1500.0),
                    "oht_weight_kn": w_d.get("oht_tank", {}).get("water_weight_kn", 15.0),
                    "pump_kw": w_d.get("pump_sizing", {}).get("motor_kw", 0.75),
                    "connected_load_kw": e_d.get("connected_load_kw", 12.0),
                }
            except (json.JSONDecodeError, TypeError):
                pass
        return services_ctx

    @application.route("/projects/<int:project_id>/cost-bridge", methods=["GET", "POST"])
    @login_required
    def project_cost_bridge(project_id):
        project = _get_authorized_project_or_404(project_id)
        versions, active_ver, latest_survey, bm = _resolve_planner_revision(project)
        services_ctx = _get_services_context_for_bridge(project, bm)

        sbc_val = latest_survey.soil_bearing_kpa if latest_survey else None
        concrete_grade = "M25"
        footing_side_m = 1.40
        if bm.rooms or bm.slabs:
            try:
                s_chk = run_preliminary_checks(bm, soil_sbc_kpa=sbc_val, concrete_grade=concrete_grade)
                req_a = float(s_chk["footing_check"]["req_area_m2"])
                footing_side_m = round(max(1.1, math.sqrt(req_a)), 2)
            except ValueError:
                footing_side_m = 1.40

        if request.method == "POST":
            action = (request.form.get("action") or "sync_boq").strip()
            try:
                if action == "sync_boq":
                    if not bm.rooms and not bm.slabs:
                        raise DesignStudioValidationError("Generate a 2D/3D Building Layout before syncing to BOQ.")

                    approve_flag = request.form.get("approve_assumptions") == "1"
                    if approve_flag:
                        bm.design_status = "approved"
                        for a in bm.assumptions:
                            a.approved = True
                        if active_ver is not None:
                            active_ver.design_status = "approved"
                            active_ver.model_json = bm.model_dump_json()
                            for ra_row in active_ver.assumptions:
                                ra_row.approved = True

                    rate_source = (request.form.get("rate_source") or "local").strip().lower()
                    if rate_source not in ALLOWED_RATE_SOURCES:
                        rate_source = "local"
                    rate_label = (request.form.get("rate_source_label") or "").strip()[:140]
                    rate_date = (request.form.get("rate_edition_date") or "").strip()[:30]
                    c_grade = (request.form.get("concrete_grade") or "M25").strip()

                    res = sync_building_model_to_boq(
                        db,
                        project,
                        bm,
                        EstimateItem=EstimateItem,
                        MeasurementRow=MeasurementRow,
                        BarBendingRow=BarBendingRow,
                        apply_rate_template_fn=apply_rate_template_to_item,
                        sync_item_fn=sync_item_from_measurement_rows,
                        services_summary=services_ctx,
                        footing_side_m=footing_side_m,
                        concrete_grade=c_grade,
                        rate_source=rate_source,
                        rate_source_label=rate_label,
                        rate_edition_date=rate_date,
                        replace_existing_synced=True,
                        require_approved=True,
                        active_version_id=active_ver.id if active_ver else None,
                    )
                    db.session.commit()
                    flash(
                        f"Synchronized {res['items_synced']} BIM/Services BOQ items & {res['bbs_rows_synced']} BBS entries "
                        f"({res['total_steel_kg']:.1f} kg steel) and synced Built-Up Area ({res['bim_total_built_up_area_m2']:.2f} m²) cleanly.",
                        "success",
                    )
                    return redirect(url_for("project_cost_bridge", project_id=project.id, version_id=active_ver.id if active_ver else ""))
            except ValueError as exc:
                db.session.rollback()
                flash(f"Cost Bridge blocked: {exc}", "error")

        preview = None
        bridge_status = summarize_estimable_elements(bm)
        if bm.rooms or bm.slabs:
            try:
                preview = preview_model_cost_takeoff(
                    bm,
                    services_summary=services_ctx,
                    footing_side_m=footing_side_m,
                    concrete_grade=concrete_grade,
                    allow_unapproved=True,
                )
            except ValueError:
                preview = None

        totals = project_totals(project)
        aggregated = aggregate_project_resources(project.items)
        layout_versions = [v for v in versions if _version_has_geometry(v)] or versions
        return render_template(
            "studio/cost_bridge.html",
            project=project,
            versions=layout_versions,
            active_ver=active_ver,
            bm=bm,
            bridge_status=bridge_status,
            preview=preview,
            totals=totals,
            aggregated=aggregated,
            today_iso=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        )

    def _assemble_full_report_context(project_obj: Project):
        _versions, active_ver, latest_survey, bm = _resolve_planner_revision(project_obj)
        latest_vastu = VastuAssessment.query.filter_by(project_id=project_obj.id).order_by(VastuAssessment.id.desc()).first()
        latest_plan = BuildingServicesPlan.query.filter_by(project_id=project_obj.id).order_by(
            BuildingServicesPlan.id.desc()
        ).first()

        site_dict = json.loads(latest_survey.site_metrics_json or "{}") if latest_survey else {}
        vastu_dict = json.loads(latest_vastu.mandala_findings_json or "{}") if latest_vastu else {}
        services_dict = {}
        if latest_plan:
            try:
                services_dict = {
                    "water": json.loads(latest_plan.water_json or "{}"),
                    "electrical": json.loads(latest_plan.electrical_json or "{}"),
                    "sewage": json.loads(latest_plan.sewage_json or "{}"),
                    "stormwater": json.loads(latest_plan.stormwater_json or "{}"),
                }
            except (json.JSONDecodeError, TypeError):
                services_dict = {}

        struct_dict = None
        if bm.rooms or bm.slabs:
            try:
                struct_dict = run_preliminary_checks(
                    bm,
                    soil_sbc_kpa=latest_survey.soil_bearing_kpa if latest_survey else None,
                )
            except ValueError:
                struct_dict = None

        payload = build_design_report_payload(
            bm,
            project_name=project_obj.name,
            location=project_obj.location or "",
            site_analysis=site_dict,
            vastu=vastu_dict,
            services=services_dict,
            structural=struct_dict,
            boq_totals=project_totals(project_obj),
            boq_items=project_obj.items,
            bbs_rows=project_obj.bbs_rows,
        )
        return active_ver, bm, payload

    @application.route("/projects/<int:project_id>/visualization", methods=["GET", "POST"])
    @login_required
    def project_visualization_studio(project_id):
        project = _get_authorized_project_or_404(project_id)
        _versions, active_ver, _survey, bm = _resolve_planner_revision(project)
        preset = (request.values.get("preset") or "daylight_exterior").strip()
        if preset not in RENDER_PRESETS:
            preset = "daylight_exterior"
        theme = (request.values.get("theme") or "modern_sandstone").strip()
        if theme not in ARCHITECTURAL_COLOR_THEMES:
            theme = "modern_sandstone"

        if request.method == "POST":
            action = (request.form.get("action") or "create_render_job").strip()
            try:
                if action == "create_render_job":
                    spec = create_render_job_spec(bm, preset=preset, theme=theme)
                    db.session.add(
                        VisualizationJob(
                            project_id=project.id,
                            model_version_id=active_ver.id if active_ver else None,
                            job_kind="render",
                            provider="local_pbr_canvas",
                            status="completed",
                            prompt_summary=spec["prompt_summary"][:300],
                            completed_at=datetime.now(timezone.utc).replace(tzinfo=None),
                        )
                    )
                    db.session.commit()
                    flash(f"Configured & logged render preset: {spec['preset_label']} ({spec['theme_label']}).", "success")
                elif action == "create_anim_job":
                    tl = build_construction_animation_timeline(bm)
                    db.session.add(
                        VisualizationJob(
                            project_id=project.id,
                            model_version_id=active_ver.id if active_ver else None,
                            job_kind="phase_anim",
                            provider="local_timeline_4stage",
                            status="completed",
                            prompt_summary=tl["ai_video_prompt_summary"][:300],
                            completed_at=datetime.now(timezone.utc).replace(tzinfo=None),
                        )
                    )
                    db.session.commit()
                    flash(f"Generated 4-phase construction timeline ({tl['total_duration_days']} estimated work days).", "success")
                return redirect(url_for("project_visualization_studio", project_id=project.id, preset=preset, theme=theme))
            except ValueError as exc:
                db.session.rollback()
                flash(f"Visualization error: {exc}", "error")

        timeline = None
        render_spec = None
        ar_manifest = build_ar_viewer_manifest(
            project.id,
            active_ver.id if active_ver else 0,
            glb_url=url_for("project_studio_3d_glb", project_id=project.id, theme=theme),
            plot_width_m=bm.site.plot_width_m,
            plot_length_m=bm.site.plot_length_m,
        )
        if bm.rooms or bm.slabs:
            timeline = build_construction_animation_timeline(bm)
            render_spec = create_render_job_spec(bm, preset=preset, theme=theme)

        jobs = VisualizationJob.query.filter_by(project_id=project.id).order_by(VisualizationJob.id.desc()).limit(10).all()
        return render_template(
            "studio/visualization.html",
            project=project,
            active_ver=active_ver,
            bm=bm,
            preset=preset,
            theme=theme,
            presets=RENDER_PRESET_DETAILS,
            themes=ARCHITECTURAL_COLOR_THEMES,
            render_spec=render_spec,
            ar_manifest=ar_manifest,
            timeline=timeline,
            jobs=jobs,
        )

    @application.route("/projects/<int:project_id>/ai-bim-report.pdf")
    @login_required
    def project_ai_bim_pdf(project_id):
        project = _get_authorized_project_or_404(project_id)
        try:
            active_ver, bm, payload = _assemble_full_report_context(project)
            pdf_bytes = render_ai_bim_pdf_bytes(bm, payload, boq_items=project.items)
        except DesignStudioValidationError as exc:
            flash(f"Cannot build PDF report yet: {exc}", "error")
            return redirect(url_for("project_site_analysis", project_id=project.id))

        storage_dir = resolve_design_storage_dir(application.config["UPLOAD_DIR"], project.id)
        safe_fn = build_safe_stored_filename(f"ai_bim_report_{project.id}.pdf", "pdf")
        (storage_dir / safe_fn).write_bytes(pdf_bytes)
        db.session.add(
            DesignFile(
                project_id=project.id,
                model_version_id=active_ver.id if active_ver else None,
                file_kind="design_pdf",
                stored_path=f"project_{project.id}/{safe_fn}",
                sha256=hashlib.sha256(pdf_bytes).hexdigest(),
                byte_size=len(pdf_bytes),
            )
        )
        db.session.commit()
        return send_file(
            BytesIO(pdf_bytes),
            as_attachment=True,
            download_name=f"AI_BIM_VISION_Report_{project.id}.pdf",
            mimetype="application/pdf",
        )

    @application.route("/projects/<int:project_id>/ai-bim-report.xlsx")
    @login_required
    def project_ai_bim_excel(project_id):
        project = _get_authorized_project_or_404(project_id)
        try:
            _active_ver, bm, payload = _assemble_full_report_context(project)
            xlsx_bytes = render_ai_bim_excel_bytes(bm, payload, boq_items=project.items)
        except DesignStudioValidationError as exc:
            flash(f"Cannot build Excel report yet: {exc}", "error")
            return redirect(url_for("project_site_analysis", project_id=project.id))
        return send_file(
            BytesIO(xlsx_bytes),
            as_attachment=True,
            download_name=f"AI_BIM_VISION_Workbook_{project.id}.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    @application.cli.command("reset-password")
    @click.argument("username")
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    def cli_reset_password(username, password):
        """Emergency host-side password reset for Admin or user accounts."""
        user = User.query.filter(db.func.lower(User.username) == username.strip().lower()).first()
        if user is None:
            raise click.ClickException(f"User '{username}' was not found.")
        try:
            _apply_password_reset(user, password)
            db.session.commit()
            _log_audit("CLI_PASSWORD_RESET", f"Host CLI password reset for user #{user.id}", actor=user)
            click.echo(f"Password updated cleanly for '{user.username}' (role={user.role}) and lockouts cleared.")
        except ValueError as exc:
            db.session.rollback()
            raise click.ClickException(str(exc))

    return application


def _seed_public_demo_project(upload_dir: Path) -> None:
    """Populate Demo Project #1 (plus BBS & sample DXF) when AUTO_SEED_DEMO=1 on fresh deployments."""
    proj = create_villa_parking_pool_demo(
        db,
        Project,
        EstimateItem,
        MeasurementRow,
        sync_item_from_measurement_rows,
        apply_rate_template_to_item,
    )
    proj.is_demo = True
    bbs_inputs = [
        dict(
            bar_mark="F1 Footing Bottom Mesh (Both Ways)",
            member_type="Footing",
            shape="straight_or_u_bar",
            diameter_mm=12,
            member_count=24,
            cover_mm=50,
            member_length=1.50,
            cover_ends=2,
            end_leg_1=0.15,
            end_leg_2=0.15,
            bends_90=2,
            dist_length_m=1.50,
            spacing_mm=150,
            deduct_cover_from_dist=True,
        ),
        dict(
            bar_mark="C1 Column Main Vertical Bars",
            member_type="Column",
            shape="straight_or_u_bar",
            diameter_mm=16,
            member_count=12,
            cover_mm=40,
            member_length=6.80,
            cover_ends=1,
            end_leg_1=0.30,
            end_leg_2=0.0,
            bends_90=1,
            lap_count=1,
            lap_d_factor=50,
            bars_per_member=6,
        ),
        dict(
            bar_mark="C1 Column Lateral Ties (Stirrups)",
            member_type="Column",
            shape="rectangular_stirrup",
            diameter_mm=8,
            member_count=12,
            cover_mm=40,
            member_width=0.30,
            member_depth=0.45,
            n_hooks=2,
            hook_d_factor=10,
            bends_90=3,
            bends_135=2,
            bars_per_member=42,
        ),
        dict(
            bar_mark="S1 Roof & Floor Slab Main Cranked Bars",
            member_type="Slab",
            shape="cranked_slab_bar",
            diameter_mm=10,
            member_count=2,
            cover_mm=20,
            member_length=10.0,
            cover_ends=2,
            crank_count=1,
            crank_depth_mm=80,
            bends_45=2,
            dist_length_m=12.0,
            spacing_mm=150,
            deduct_cover_from_dist=True,
        ),
    ]
    for kwargs in bbs_inputs:
        db.session.add(BarBendingRow(project_id=proj.id, **calculate_bbs_bar(**kwargs)))

    dxf_path = create_sample_dxf(upload_dir / "dxf" / f"project_{proj.id}" / "villa_floor_plan_sample.dxf")
    parsed = parse_dxf_file(dxf_path)
    batch = DxfImportBatch(
        project_id=proj.id,
        original_filename="villa_floor_plan_sample.dxf",
        stored_path=str(dxf_path),
        insunits_code=parsed["insunits_code"],
        unit_label=parsed["unit_label"],
        scale_to_m=parsed["scale_to_m"],
        scale_note=parsed["scale_note"],
        layers_found=json.dumps(parsed["layers_found"]),
        unsupported_entities=json.dumps(parsed["unsupported_entities"]),
        warnings=json.dumps(parsed["warnings"]),
    )
    db.session.add(batch)
    db.session.flush()
    for ex in parsed["extracted_items"]:
        db.session.add(DxfExtractedItem(batch_id=batch.id, **ex))
    db.session.commit()


app = create_app()

if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", 5000)),
        debug=os.environ.get("FLASK_DEBUG", "0") == "1",
    )
