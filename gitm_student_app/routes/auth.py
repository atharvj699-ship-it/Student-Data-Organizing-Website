"""Administrator login / logout and access-control decorators."""
from functools import wraps

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from db import get_db, utcnow_iso
from extensions import limiter
from services.audit_service import log_action

bp = Blueprint("auth", __name__)

_dummy_hash = None


def _burn_password_check(password: str) -> None:
    """Spend the same time as a real check so unknown usernames can't be detected by timing."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = generate_password_hash("not-a-real-password")
    check_password_hash(_dummy_hash, password)


def client_ip():
    return request.remote_addr


@bp.before_app_request
def load_admin():
    g.admin = None
    if request.endpoint == "static":
        return
    admin_id = session.get("admin_id")
    if admin_id is None:
        return
    row = get_db().execute(
        "SELECT id, username, role, is_active FROM administrators WHERE id = ?", (admin_id,)
    ).fetchone()
    if row is not None and row["is_active"]:
        g.admin = row
    else:
        session.clear()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.admin is None:
            flash("Please sign in to continue.", "info")
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)
    return wrapped


def superadmin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if g.admin["role"] != "superadmin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT_PER_MINUTE"], methods=["POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE_LIMIT_PER_HOUR"], methods=["POST"])
def login():
    if g.admin is not None:
        return redirect(url_for("students.dashboard"))
    if request.method == "POST":
        username = (request.form.get("username") or "").strip().lower()[:50]
        password = (request.form.get("password") or "")[:1024]
        db = get_db()
        admin = db.execute(
            "SELECT id, password_hash, is_active FROM administrators WHERE username = ?", (username,)
        ).fetchone()
        valid = False
        if admin is not None and admin["is_active"]:
            valid = check_password_hash(admin["password_hash"], password)
        else:
            _burn_password_check(password)
        if valid:
            session.clear()  # prevents session fixation
            session["admin_id"] = admin["id"]
            session.permanent = True
            db.execute("UPDATE administrators SET last_login_at = ? WHERE id = ?", (utcnow_iso(), admin["id"]))
            log_action(db, admin["id"], "login_success", "administrator", admin["id"], None, client_ip())
            return redirect(url_for("students.dashboard"))
        log_action(db, admin["id"] if admin is not None else None, "login_failed", None, None, None, client_ip())
        flash("Invalid username or password.", "error")
        return render_template("login.html"), 401
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    if g.admin is not None:
        log_action(get_db(), g.admin["id"], "logout", "administrator", g.admin["id"], None, client_ip())
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("auth.login"))
