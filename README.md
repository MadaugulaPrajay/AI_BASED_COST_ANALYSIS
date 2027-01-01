# AI-Based Construction Estimation & Cost Analysis System

A Flask + SQLite civil engineering and **AI BIM VISION** web application featuring an 8-module project workflow dashboard, IS 1200 Measurement Book quantity takeoff, resource-based rate analysis, IS 2502 Bar Bending Schedule (BBS), AutoCAD `.dxf` extraction, Explainable ML cost forecasting (`scikit-learn`), an Explainable Gemini AI Construction Assistant, and integrated Site/Vastu, 2D Floor Planning, MEP Services, and Interactive 3D/IFC4 BIM modeling.

## Requirements
- Python 3.10 or newer
- Internet connection for package installation and optional Gemini AI features
- Google Gemini API key (optional, for AI Assistant — get one from Google AI Studio)

## Run on Windows
1. Clone the repository and open the project folder:
   ```powershell
   git clone https://github.com/MadaugulaPrajay/AI_BASED_COST_ANALYSIS.git
   cd AI_BASED_COST_ANALYSIS
   ```
   *(If running from the downloaded archive locally, open PowerShell inside `construction_cost_analysis`.)*
2. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .venv\Scripts\activate
   ```
3. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
4. Configure environment variables for the Gemini AI Assistant (optional for offline engineering modules):
   ```powershell
   copy .env.example .env
   ```
   Edit `.env` and replace `your_gemini_api_key_here` with your real API key (`.env` is gitignored and never committed). To enable email OTPs and reset links locally, optionally configure `BREVO_API_KEY` + `EMAIL_FROM`, `RESEND_API_KEY`, or `SMTP_*` as documented in `.env.example`.
5. Start the application:
   ```powershell
   python app.py
   ```
6. Open `http://127.0.0.1:5000` in your browser.

## Run automated tests
```powershell
.venv\Scripts\python.exe -m pytest -v
```

## Excel import template
Use `static/sample_measurements.xlsx`. Row 1 must contain at least:
`Description | Category | Unit | Quantity | Rate`
Optional columns matched by heading name:
`Item Type | Nos | Length | Breadth | Depth | Notes`
The application currently accepts `.xlsx` files only.

## Current calculation conventions
- Total built-up area = `built_up_area (per floor) × floors`.
- Item amount = `quantity × rate`. For `Measured` items with breakdown dimensions (`Nos`, `Length`, `Breadth`, `Depth`), `quantity` is computed from the entered dimensions.
- Items are separated into **Measured**, **Provisional**, and **Lump-Sum** subtotals, summed to **Direct items subtotal**.
- Contingency %, Overheads %, and Contractor profit % are configurable per project (defaults: `3%`, `5%`, `10%` of direct items subtotal).
- GST % is configurable per project (default: `18%` on the pre-tax total: `subtotal + contingency + overheads + contractor profit`).
- Cost per m² = `grand_total / total_built_up_area`.

## Implemented engineering modules (Stages 1 to 10)
- **Stage 1 — Project & BOQ foundation:** Total built-up area (`area_per_floor × floors`), configurable Contingency / Overheads / Contractor Profit / GST, separated `Measured`, `Provisional`, and `Lump-Sum` subtotals, Excel import/export, and PDF export.
- **Stage 2 — IS 1200 Measurement Book & Quantity Estimation Engine (`/projects/<id>/estimator`, `/items/<id>/measurements`):**
  - Multi-row Measurement Book stored in SQLite (`measurement_row`) and synced automatically to BOQ item quantities and amounts.
  - Covers all 13 activities: Site clearance, Earthwork excavation, PCC, RCC footings (rectangular & sloped frustum), RCC columns (rectangular & circular), RCC beams, RCC slabs (with cutout deductions), Reinforcement (`d²/162` & preliminary `kg/m³`), Brick masonry (Standard, Long-Wall/Short-Wall, Centre-Line, Half-brick, `>0.10 m²` deductions), Plastering (`IS 1200 Part 12` three-tier opening rules), Flooring & skirting, Painting (`IS 1200 Part 15` coefficients), and Doors & windows (shutter area, count, timber frames).
- **Stage 3 — Material, Labour & Resource-Based Rate Analysis (`/items/<id>/rate-analysis`, `/projects/<id>/resources`):**
  - Per-item resource breakup for Material (cement bags, sand m³, coarse aggregate m³, steel kg/tonnes, bricks nos., etc.), Labour (mason, helper, bar bender, bhisti, carpenter, painter), and Equipment, with wastage %, transportation, other charges, overheads, contractor profit, and separately configurable taxes.
  - Editable project Local Market Rates and SOR Rates (sample defaults are clearly marked as demonstration placeholders until local/official SOR rates are entered).
  - Project-wide **Total Material, Labour & Equipment Requirement Statement** aggregated across all rate-analysed BOQ items and exported in Excel (4 core worksheets, plus a 5th `Bar Bending Schedule` worksheet when BBS entries exist) and PDF.
- **Stage 3B — Explainable Gemini AI Assistant (`/projects/<id>/assistant`):**
  - Uses the official `google-genai` SDK reading `GEMINI_API_KEY` and `GEMINI_MODEL` securely from `.env` (`load_dotenv()`), with configurable daily usage limits (`GEMINI_DAILY_LIMIT`) and error handling.
  - Predefined allowlisted function calling (`ai_tools.py`) to inspect live SQLite BOQ, Measurement Book, resource requirements, Local vs. SOR comparison, and Python `quantity_engine` previews without arbitrary SQL/code execution.
  - Natural-language building extraction requires explicit engineer review and approval before computing/saving via the Python IS 1200 engine. Every response displays information used, assumptions, reasoning, missing information/uncertainty, and an advisory warning.
- **Stage 4 — Bar Bending Schedule (BBS) & Structured BOQ / Abstract Estimate (`/projects/<id>/bbs`, `/projects/<id>/boq`):**
  - IS 2502 / SP 34 bar cutting length calculations (cover deductions, 45°=1d, 90°=2d, 135°=3d bend deductions, hooks, laps, cranked slab bars `0.42 × crank_depth`, and `d²/162` kg/m unit weight) across Footings, Columns, Beams, and Slabs, with diameter-wise and member-wise summaries.
  - Syncs verified BBS total steel weight (`kg`) into the project's Reinforcement BOQ & Measurement Book, and exports standalone BBS Excel (`.xlsx`) and PDF reports.
  - Structured BOQ and Abstract Estimate separating **Substructure**, **Superstructure**, **Site & External**, and **MEP & Provisional** sections alongside category-wise cost summaries.
- **Stage 5 — AutoCAD DXF Drawing Integration (`/projects/<id>/dxf`):**
  - Powered by `ezdxf` with configurable layer mapping (`WALL_EXT`, `WALL_INT`, `COLUMN`, `FOOTING`, `DOOR`, `WINDOW`, `SLAB`), `$INSUNITS` detection / explicit scale override, and warnings for unitless drawings or unsupported entities.
  - Requires explicit engineer review (Approve / Reject per extracted item) before creating Measurement Book rows and BOQ items. Includes a downloadable sample G+2 floor plan `.dxf` for testing.
- **Stage 6 — Explainable AI / ML Cost Forecasting (`/projects/<id>/forecast`):**
  - Trains and compares 3 `scikit-learn` regression models (`Ridge Regression`, `Random Forest`, `Gradient Boosting`) on a documented normative Indian residential benchmark dataset (`data/residential_benchmark_cost_data.csv`, 80/20 hold-out test split reporting `MAE`, `RMSE`, and `R²`).
  - **Honest Dataset Disclosure:** The bundled CSV is an engineered synthetic normative benchmark dataset for demonstration and early-stage budgeting — it is *not* private historical contractor tender data.
  - Displays ±1.96×RMSE uncertainty bounds, feature factor impacts, cement/steel price what-if sensitivity, and side-by-side comparison against the project's verified Python BOQ grand total.
- **Security Layer (`security.py`, `/setup-admin`, `/login`, `/register`, `/account/profile`, `/account/password`, `/admin/users`, `/demo`):**
  - **Single-Admin One-Time Setup (`/setup-admin`):** Zero hardcoded admin passwords. Visit `/setup-admin` once on first deployment to create the single Administrator account (`role='admin'`); setup permanently locks (`403`) once configured and assigns orphaned legacy projects to the Admin.
  - **Authentication, Profile & Username Management, Password Recovery & RBAC:** Werkzeug PBKDF2-SHA256 password hashing, login/registration/logout, **Engineering Profile & Identity Editor** (`/account/profile` for full name, designation, organization, contact phone, city/SOR region, license/roll ID, bio, portfolio summary, plus password-verified username & email updates), `/account/password` with session refresh, **OWASP-aligned Password Recovery** (`/forgot-password`, `/reset-password/<token>`) supporting auto-minted 6 PBKDF2-hashed single-use backup recovery codes, 6-digit email OTPs & 15-minute reset links over HTTPS (`BREVO_API_KEY` / `RESEND_API_KEY` + `EMAIL_FROM`) or local `SMTP_HOST`, user reset verification requests (`mode="admin_request"`) queued in `/admin/users`, Admin-issued 15-minute SHA-256 single-use reset links (`/admin/users/<id>/reset-token`), and host-only CLI `flask --app app reset-password <username>`, plus project ownership enforcement across every endpoint (`403` against cross-user IDOR).
  - **Public Read-Only Demo (`/demo`):** Allows unauthenticated visitors to view the demo estimate without exposing live Gemini AI execution, while clearly indicating that AI features unlock after signing in.
  - **Session, CSRF, Brute-Force, Audit Log & Upload Defense:** Global `Flask-WTF` CSRF tokens on all POST forms and AJAX JSON calls, `HttpOnly`/`SameSite=Lax`/`Secure` (HTTPS) session cookies with 60-min expiration and `session.clear()` fixation defense, SQLite-backed `LoginAttempt` lockout, SQLite `RateLimitBucket` throttling, `SecurityEvent` audit log, strict `script-src 'self'` CSP + HTTP security headers, `.xlsx` ZIP magic-byte + row-cap validation, `.dxf` content/entity limits, Excel formula-injection neutralization, and secret-redacting logs.
- **Stage 7 — Viva Analytics & Verification Audit (`verification_engine.py`, `static/js/charts.js`, `/projects/<id>/verification`):**
  - Zero-CDN local SVG cost visualization charts on **Structured BOQ** (Work-Section split & Category breakdown), **Resource Statement** (Local Market vs. SOR grouped comparison), **ML Forecasting** (Hold-out MAE/RMSE & Cement/Steel sensitivity curves), and **Public Demo**.
  - **Verification & Rounding Audit (`/projects/<id>/verification`, `/projects/<id>/verification.pdf`):** Live project arithmetic reconciliation plus side-by-side manual vs. Python engine cross-check for a G+2 Residential benchmark (`12 m × 10 m × 3 floors = 360 m²`), exportable as PDF.
- **Stage 8 — Drawing-Driven Project Planning & Cost Analysis (`planning_engine.py`, `/projects/<id>/planning`, `/projects/<id>/planning.pdf`):**
  - Unified drawing ingestion supporting **Floor Plan Images / PDFs** (`.png`, `.jpg`, `.jpeg`, `.webp`, `.pdf` via Gemini Vision with magic-byte upload checks and explicit missing-dimension flags) as well as **AutoCAD `.dxf` drawings** (`ezdxf` offline + 1-click Sample G+2 CAD loader).
  - Stages extracted components in an editable engineering review table with pre-filled demonstration Local Market rates (optional/toggleable for unpriced takeoff) before running Python's IS 1200 & Rate Analysis engines.
  - Generates 4-phase construction sequencing (Site & Substructure → RCC Frame & Masonry → Plastering, Flooring & Openings → Finishing & MEP), labour-driven Gantt timeline, cumulative weekly cash-flow S-curve (`charts.js`), material/labour cost summary, ML benchmark cross-check, and Planning PDF export.
- **Stage 9 — AI BIM VISION (`design_studio/`, `/projects/<id>/site-analysis`, `/floor-planner`, `/services`, `/studio-3d`, `/cost-bridge`, `/visualization`):**
  - **Site, Setbacks & Indian Vastu (`/projects/<id>/site-analysis`):** Plot geometry (`ft`/`m`), road-facing configuration, setbacks, FAR/ground coverage checks, and Classical / Telugu Vastu directional analysis.
  - **Editable 2D Floor Planner & AutoCAD DXF (`/projects/<id>/floor-planner`):** Parametric layout generation, interactive room editing with saved design revisions (`BuildingModelVersion`), live SVG floor plan, and AutoCAD `.dxf` export.
  - **Building Services / MEP (`/projects/<id>/services`):** Domestic water supply (`lpcd`), UGT/OHT sizing, connected/diversity electrical load, sewage/septic, and stormwater rainwater harvesting calculations.
  - **3D BIM, Structural & Cost Bridge (`/projects/<id>/studio-3d`, `/cost-bridge`, `/visualization`):** Three.js 3D viewer, binary GLB & IFC4 STEP export, IS 456/875/1893 preliminary checks, approval-gated BIM/Services-to-BOQ/MB/BBS bridge with AP SOR / Local Market rates, rendering presets, AR `.glb` viewer (`model-viewer`), 4-phase construction animation timeline, and unified AI BIM PDF/Excel reports.
- **Stage 10 — 8-Module Project Workflow Dashboard, Area Sync & Batch AI Approvals (`/projects/<id>`, `/projects/<id>/sync-revision`):**
  - Organizes all routes into **8 guided workflow stages** with completion progress, contextual `Continue Project` navigation, topbar **Account Menu**, **Project Settings** danger-zone delete confirmation, and a persistent **AI Assistant** shortcut across project pages.
  - Resolves built-up area mismatches via user-confirmed revision synchronization (`POST /projects/<id>/sync-revision`), updating project built-up area from the selected saved geometry revision and recalculating dependent BIM/BBS/MB/BOQ items cleanly without duplicate rows.
  - Supports multi-item inline/batch approvals and persistent extraction state in the Gemini AI Construction Assistant.

## Project structure
```text
├── app.py                   # Flask app factory, SQLAlchemy models, routes, Excel/PDF exports
├── security.py              # Auth validation, brute-force & DB rate limits, upload checks, audit log
├── verification_engine.py   # G+2 manual-vs-software cross-check & project arithmetic audit
├── calculations.py          # Validation helpers, totals, markups, GST, cost/m²
├── quantity_engine.py       # IS 1200 13-activity quantity takeoff engine
├── rate_engine.py           # Material/labour/equipment rate analysis & resource aggregation
├── bbs_engine.py            # IS 2502 / SP 34 BBS calculator & Substructure/Superstructure BOQ abstract
├── dxf_parser.py            # AutoCAD .dxf parser (ezdxf) & sample G+2 plan generator
├── planning_engine.py       # 4-phase construction planning, Gantt/S-curve & drawing takeoff mapper
├── forecasting_engine.py    # Explainable scikit-learn regression suite & sensitivity analysis
├── gemini_service.py        # Google Gen AI SDK (google-genai) assistant & structured extraction
├── ai_tools.py              # Allowlisted deterministic tool functions for Gemini function calling
├── demo_data.py             # 2-Storey Villa + Parking & Swimming Pool demonstration seeder
├── design_studio/           # Modular AI BIM VISION suite (Site/Plot, Vastu, 2D DXF, Services, 3D GLB/IFC4, Structural, Cost Bridge, AR/Reports)
├── data/                    # Normative residential cost benchmark CSV
├── templates/               # Jinja2 HTML views
├── static/                  # CSS, CSP-safe JS (SVG charts, 3D canvas, theme toggle), vendored assets, Excel template
├── tests/                   # Comprehensive pytest suite (Steps 1–17 covering estimation, security & AI BIM VISION; 91 tests)
├── .env.example             # Environment variable template (copy to .env)
├── .gitignore               # Excludes .env, .venv, construction.db, uploads/*
└── requirements.txt
```

## Engineering limitations
This is a software prototype, not a certified estimating package. Validate all measurement rules, drawings, specifications, rates, taxes and SOR entries with your department's prescribed standards and a qualified engineer. Structural design is outside this application's scope.
