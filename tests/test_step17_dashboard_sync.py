"""Verification tests for Redesigned 8-Module Project Dashboard, Account Menu, Danger Zone & BIM Area Sync."""

from pathlib import Path
import re
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import BarBendingRow, BuildingModelVersion, EstimateItem, Project, create_app, db  # noqa: E402


def _csrf_token(html_txt: str) -> str:
    m = re.search(r'<meta name="csrf-token" content="([^"]+)"', html_txt)
    if m:
        return m.group(1)
    m2 = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html_txt)
    assert m2, "CSRF token missing"
    return m2.group(1)


def _setup_user_and_project(app_instance, username: str, email: str, built_up_area: str = "150.0"):
    c = app_instance.test_client()
    r = c.get("/setup-admin")
    if r.status_code == 200 and "setup-admin" in str(r.request.url):
        tok = _csrf_token(r.get_data(as_text=True))
        c.post(
            "/setup-admin",
            data={
                "csrf_token": tok,
                "username": username,
                "email": email,
                "password": "Strong@Password99",
                "confirm_password": "Strong@Password99",
            },
            follow_redirects=True,
        )
    else:
        r2 = c.get("/register")
        tok = _csrf_token(r2.get_data(as_text=True))
        c.post(
            "/register",
            data={
                "csrf_token": tok,
                "username": username,
                "email": email,
                "password": "Strong@Password99",
                "confirm_password": "Strong@Password99",
            },
            follow_redirects=True,
        )
    nf = c.get("/projects/new")
    tok = _csrf_token(nf.get_data(as_text=True))
    res = c.post(
        "/projects/new",
        data={
            "csrf_token": tok,
            "name": f"{username} Redesigned Villa",
            "building_type": "Residential",
            "floors": "3",
            "location": "Vijayawada, AP",
            "built_up_area": built_up_area,
        },
        follow_redirects=True,
    )
    m = re.search(r"/projects/(\d+)", str(res.request.url))
    assert m
    return c, int(m.group(1))


def test_eight_module_dashboard_account_menu_settings_delete_and_persistent_ai(tmp_path):
    db_path = tmp_path / "dash_ui.db"
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )
    try:
        client, pid = _setup_user_and_project(app, "dashadmin", "dash@test.local")

        r_dash = client.get(f"/projects/{pid}")
        assert r_dash.status_code == 200
        html = r_dash.get_data(as_text=True)

        # 8 structured workflow modules rendered
        for title in [
            "Site &amp; Project Planning",
            "Architectural Design",
            "3D BIM &amp; Structural Modelling",
            "Building Services (MEP)",
            "Quantity Estimation &amp; BBS",
            "Cost Estimation &amp; BOQ",
            "Project Validation",
            "Reports &amp; Export",
        ]:
            assert title in html

        # Progress bar, Continue Project CTA, persistent AI buttons, account dropdown
        assert "Project Workflow Progress" in html
        assert "Continue Project: Site &amp; Project Planning" in html
        assert 'id="account-menu-btn"' in html
        assert 'id="account-dropdown"' in html
        assert "Profile &amp; Identity" in html
        assert "Password &amp; Recovery" in html
        assert "floating-ai-pill" in html

        # Delete Project moved out of dashboard into /edit Project Settings
        assert f"/projects/{pid}/delete" not in html
        r_edit = client.get(f"/projects/{pid}/edit")
        assert r_edit.status_code == 200
        edit_html = r_edit.get_data(as_text=True)
        assert "Danger Zone · Delete Project" in edit_html
        assert f"/projects/{pid}/delete" in edit_html
        assert 'id="confirm-delete-chk"' in edit_html

        # Persistent AI button also present inside secondary modules
        r_srv = client.get(f"/projects/{pid}/services")
        assert r_srv.status_code == 200
        assert f"/projects/{pid}/assistant" in r_srv.get_data(as_text=True)
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


def test_bim_built_up_area_sync_and_revision_resync_prevents_duplicates(tmp_path):
    db_path = tmp_path / "dash_sync.db"
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}",
            "UPLOAD_DIR": str(tmp_path / "uploads"),
        }
    )
    try:
        client_a, pid = _setup_user_and_project(app, "synclead", "sync@test.local", built_up_area="150.0")
        client_b, _pid_b = _setup_user_and_project(app, "otheruser", "other@test.local")

        # Add manual BOQ line that must never be overwritten during BIM revision syncs
        tok_d = _csrf_token(client_a.get(f"/projects/{pid}").get_data(as_text=True))
        client_a.post(
            f"/projects/{pid}/items",
            data={
                "csrf_token": tok_d,
                "description": "Manual Borewell Drilling",
                "category": "Site Clearance",
                "item_type": "Lump-Sum",
                "unit": "LS",
                "quantity": "1",
                "rate": "55000",
            },
            follow_redirects=True,
        )

        # Complete Site & Floor Planner Rev v1 (60x40 ft G+2 -> 334.45 m2 BUA, NOT initial 450.0 m2)
        tok_sa = _csrf_token(client_a.get(f"/projects/{pid}/site-analysis").get_data(as_text=True))
        client_a.post(
            f"/projects/{pid}/site-analysis",
            data={
                "csrf_token": tok_sa,
                "display_unit": "ft",
                "category": "Residential",
                "plot_length": "60",
                "plot_width": "40",
                "plot_shape": "rectangular",
                "road_direction": "north",
                "road_width": "30",
                "north_direction": "North",
                "proposed_floors": "3",
                "front_setback": "5",
                "rear_setback": "5",
                "left_setback": "4",
                "right_setback": "4",
                "max_ground_coverage_pct": "60",
                "max_far": "2.0",
                "proposed_ground_footprint": "1200",
            },
            follow_redirects=True,
        )

        tok_fp = _csrf_token(client_a.get(f"/projects/{pid}/floor-planner").get_data(as_text=True))
        client_a.post(
            f"/projects/{pid}/floor-planner",
            data={"csrf_token": tok_fp, "action": "generate_layout", "unit": "ft"},
            follow_redirects=True,
        )

        # Dashboard detects Built-Up Area mismatch (450.0 m2 vs 334.45 m2) & advances Continue Project
        dash1 = client_a.get(f"/projects/{pid}").get_data(as_text=True)
        assert "Area Mismatch Detected" in dash1
        assert "Continue Project: Building Services (MEP)" in dash1

        # Unconfirmed sync-revision must be blocked cleanly; site-only v1 shell is hidden from selector
        tok_s1 = _csrf_token(dash1)
        with app.app_context():
            proj_now = db.session.get(Project, pid)
            site_v1_id = BuildingModelVersion.query.filter_by(project_id=pid, version_num=1).first().id
            v1_id = proj_now.active_design_version_id
            assert v1_id is not None and v1_id != site_v1_id
        assert f'<option value="{site_v1_id}"' not in dash1
        r_block = client_a.post(
            f"/projects/{pid}/sync-revision",
            data={"csrf_token": tok_s1, "version_id": str(v1_id)},
            follow_redirects=True,
        )
        assert "Tick the confirmation checkbox" in r_block.get_data(as_text=True)

        # Direct POST of an empty site-only shell must also be rejected cleanly
        tok_site = _csrf_token(r_block.get_data(as_text=True))
        r_empty = client_a.post(
            f"/projects/{pid}/sync-revision",
            data={"csrf_token": tok_site, "version_id": str(site_v1_id), "confirm_sync": "1"},
            follow_redirects=True,
        )
        assert "no rooms or slabs yet" in r_empty.get_data(as_text=True)

        # Confirm v1 layout revision + sync quantities -> Project built-up area updates to BIM BUA (~334.44 m2)
        tok_s2 = _csrf_token(r_empty.get_data(as_text=True))
        r_ok1 = client_a.post(
            f"/projects/{pid}/sync-revision",
            data={"csrf_token": tok_s2, "version_id": str(v1_id), "confirm_sync": "1", "sync_quantities": "1"},
            follow_redirects=True,
        )
        ok1_html = r_ok1.get_data(as_text=True)
        assert "Synchronized with Design Revision" in ok1_html

        with app.app_context():
            proj = db.session.get(Project, pid)
            assert proj.active_design_version_id == v1_id
            assert abs(proj.total_built_up_area - 334.44) < 0.5  # Built-Up Area (111.48 * 3), not Plinth (102.39 * 3)
            synced_cnt_1 = EstimateItem.query.filter_by(project_id=pid).count()
            bbs_cnt_1 = BarBendingRow.query.filter_by(project_id=pid).count()
            subtotal_1 = sum(it.amount for it in proj.items)
            assert synced_cnt_1 >= 15
            assert bbs_cnt_1 == 4

        # Edit Ground Floor room in Floor Planner -> creates Rev v2 with larger dimensions
        r_fp_edit = client_a.get(f"/projects/{pid}/floor-planner?version_id={v1_id}&floor=0&unit=m")
        fp_html = r_fp_edit.get_data(as_text=True)
        tok_ed = _csrf_token(fp_html)
        r_ids = re.findall(r'name="room_id\[\]" value="([^"]*)"', fp_html)
        r_names = re.findall(r'name="room_name\[\]" value="([^"]*)"', fp_html)
        r_usages = re.findall(r'name="room_usage\[\]" value="([^"]*)"', fp_html)
        r_xs = re.findall(r'name="room_x\[\]" value="([^"]*)"', fp_html)
        r_ys = re.findall(r'name="room_y\[\]" value="([^"]*)"', fp_html)
        r_ws = re.findall(r'name="room_width\[\]"[^>]*value="([^"]*)"', fp_html)
        r_ls = re.findall(r'name="room_length\[\]"[^>]*value="([^"]*)"', fp_html)
        r_zs = re.findall(r'name="room_zone\[\]" value="([^"]*)"', fp_html)
        r_encs = re.findall(r'name="room_enclosed\[\]" value="([^"]*)"', fp_html)
        assert len(r_ids) > 0
        r_ws[0] = str(round(float(r_ws[0]) + 1.5, 3))

        client_a.post(
            f"/projects/{pid}/floor-planner",
            data={
                "csrf_token": tok_ed,
                "action": "save_edited_rooms",
                "edit_unit": "m",
                "active_floor_level": "0",
                "ext_wall_m": "0.23",
                "int_wall_m": "0.115",
                "room_id[]": r_ids,
                "room_name[]": r_names,
                "room_usage[]": r_usages,
                "room_x[]": r_xs,
                "room_y[]": r_ys,
                "room_width[]": r_ws,
                "room_length[]": r_ls,
                "room_zone[]": r_zs,
                "room_enclosed[]": r_encs,
            },
            follow_redirects=True,
        )

        with app.app_context():
            v2_id = db.session.get(Project, pid).active_design_version_id
            assert v2_id is not None and v2_id != v1_id

        # Re-sync from v2 -> built-up area and BOQ recalculate WITHOUT duplicate EstimateItem or BBS rows
        tok_s3 = _csrf_token(client_a.get(f"/projects/{pid}").get_data(as_text=True))
        r_ok2 = client_a.post(
            f"/projects/{pid}/sync-revision",
            data={"csrf_token": tok_s3, "version_id": str(v2_id), "confirm_sync": "1", "sync_quantities": "1"},
            follow_redirects=True,
        )
        assert r_ok2.status_code == 200
        assert "without duplicates" in r_ok2.get_data(as_text=True)

        with app.app_context():
            proj = db.session.get(Project, pid)
            assert proj.active_design_version_id == v2_id
            assert proj.total_built_up_area > 334.5  # Reflects wider v2 room
            assert EstimateItem.query.filter_by(project_id=pid).count() == synced_cnt_1  # Zero duplicate items!
            assert BarBendingRow.query.filter_by(project_id=pid).count() == bbs_cnt_1  # Zero duplicate BBS rows!
            assert EstimateItem.query.filter_by(project_id=pid, description="Manual Borewell Drilling").count() == 1
            subtotal_2 = sum(it.amount for it in proj.items)
            assert subtotal_2 != subtotal_1

        # Cross-user IDOR blocked on sync-revision
        tok_b = _csrf_token(client_b.get("/").get_data(as_text=True))
        assert client_b.post(
            f"/projects/{pid}/sync-revision",
            data={"csrf_token": tok_b, "version_id": str(v2_id), "confirm_sync": "1"},
        ).status_code == 403
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()
