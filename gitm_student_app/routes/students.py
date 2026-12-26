import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
"""Dashboard, student registration, details, Photo No., export and GIT-number administration."""
from io import BytesIO

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file, session, url_for

from config import BRANCH_CHOICES, CLASS_CHOICES
from db import get_db,transaction
from routes.auth import client_ip, login_required, superadmin_required
from services import git_number_service as gns
from services.audit_service import log_action, recent_logs
from services.excel_service import build_students_workbook, export_filename
from services.student_service import (
    DuplicateEnrollmentError,
    InvalidPhotoNoError,
    StudentNotFoundError,
    all_students_sorted,
    count_students,
    create_student,
    create_student_with_verification,
    get_student,
    list_admission_years,
    search_students,
    update_photo_no,
    update_student_details,
)
from services.validation import validate_student_form

bp = Blueprint("students", __name__)


def _fmt():
    return gns.GitNumberFormat.from_config(current_app.config)


@bp.route("/")
def index():
    return redirect(url_for("students.dashboard") if g.admin else url_for("auth.login"))


# ---------------------------------------------------------------- dashboard
def _current_filters():
    f = session.get("filters") or {}
    return {
        "q": f.get("q", ""),
        "class_name": f.get("class_name", ""),
        "branch": f.get("branch", ""),
        "year": f.get("year", ""),
    }


@bp.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    filters = _current_filters()
    page = max(request.args.get("page", 1, type=int) or 1, 1)
    page_size = current_app.config["PAGE_SIZE"]
    year = int(filters["year"]) if str(filters["year"]).isdigit() else None
    rows, total = search_students(db, filters["q"], filters["class_name"], filters["branch"], year, page, page_size)
    pages = max((total + page_size - 1) // page_size, 1)
    if page > pages:
        return redirect(url_for("students.dashboard", page=pages))
    return render_template(
        "dashboard.html",
        students=rows,
        total_students=count_students(db),
        matches=total,
        filters=filters,
        years=list_admission_years(db),
        page=page,
        pages=pages,
        has_filters=any(filters.values()),
    )


@bp.route("/dashboard/filter", methods=["POST"])
@login_required
def apply_filters():
    """Filters are kept in the session (not the URL) so student names never appear in URLs or logs."""
    class_name = request.form.get("class_name", "")
    branch = request.form.get("branch", "")
    year = request.form.get("year", "")
    session["filters"] = {
        "q": (request.form.get("q") or "").strip()[:100],
        "class_name": class_name if class_name in CLASS_CHOICES else "",
        "branch": branch if branch in BRANCH_CHOICES else "",
        "year": year if year.isdigit() and 2000 <= int(year) <= 2099 else "",
    }
    return redirect(url_for("students.dashboard"))


@bp.route("/dashboard/reset", methods=["POST"])
@login_required
def reset_filters():
    session.pop("filters", None)
    return redirect(url_for("students.dashboard"))


# ---------------------------------------------------------------- registration
@bp.route("/students/new", methods=["GET", "POST"])
@login_required
def new_student():
    if request.method == "GET":
        return render_template("student_form.html", values={"admission_year": str(_default_year())}, errors={})
    cleaned, errors = validate_student_form(request.form)
    if not errors:
        try:
            student_id, git_no = create_student(get_db(), cleaned, g.admin["id"], _fmt(), client_ip())
        except DuplicateEnrollmentError:
            errors["en_no"] = "A student with this EN No. is already registered."
        else:
            flash(f"Student saved successfully. GIT No. assigned: {git_no}", "success")
            return redirect(url_for("students.student_details", student_id=student_id))
    flash("Please correct the highlighted fields.", "error")
    return render_template("student_form.html", values=request.form, errors=errors), 422


def _default_year():
    from datetime import date
    return date.today().year


# ---------------------------------------------------------------- details & Photo No.
@bp.route("/students/<int:student_id>")
@login_required
def student_details(student_id):
    student = get_student(get_db(), student_id)
    if student is None:
        abort(404)
    return render_template("student_details.html", student=student)

@bp.route("/students/<int:student_id>/edit", methods=["GET", "POST"])
@login_required
def edit_student(student_id):
    db = get_db()
    student = get_student(db, student_id)

    if student is None:
        abort(404)

    if request.method == "GET":
        return render_template(
            "student_edit.html",
            student=student,
            values=dict(student),
            errors={}
        )

    data = request.form.to_dict()

    # Keep protected identification fields unchanged.
    data["en_no"] = student["en_no"]
    data["admission_year"] = str(student["admission_year"])
    data["photo_no"] = student["photo_no"] or ""

    cleaned, errors = validate_student_form(data)

    if errors:
        flash("Please correct the highlighted fields.", "error")
        return render_template(
            "student_edit.html",
            student=student,
            values=data,
            errors=errors
        ), 422

    try:
        update_student_details(
            db,
            student_id,
            cleaned,
            g.admin["id"],
            client_ip()
        )
    except StudentNotFoundError:
        abort(404)

    flash("Student details updated successfully.", "success")
    return redirect(
        url_for("students.student_details", student_id=student_id)
    )


@bp.route("/students/<int:student_id>/photo-no", methods=["POST"])
@login_required
def set_photo_no(student_id):
    return_to = request.form.get("return_to", "dashboard")
    page = request.form.get("page", 1, type=int) or 1
    try:
        value = update_photo_no(get_db(), student_id, request.form.get("photo_no", ""), g.admin["id"], client_ip())
    except InvalidPhotoNoError as exc:
        flash(str(exc), "error")
    except StudentNotFoundError:
        abort(404)
    else:
        flash("Photo No. updated." if value else "Photo No. cleared.", "success")
    if return_to == "details":
        return redirect(url_for("students.student_details", student_id=student_id))
    return redirect(url_for("students.dashboard", page=page))


# ---------------------------------------------------------------- Excel export
@bp.route("/export/students.xlsx", methods=["POST"])
@login_required
def export_students():
    db = get_db()

    class_name = request.form.get("class_name", "").strip().upper()

    allowed_classes = ("FE", "SE", "MCA", "MMS")

    if class_name and class_name not in allowed_classes:
        abort(400)

    students = all_students_sorted(db)

    workbook = build_students_workbook(
        students,
        class_name=class_name or None
    )
    log_action(db, g.admin["id"], "export_students", "students", None, {"row_count": len(students)}, client_ip())
    return send_file(
        BytesIO(workbook.getvalue()),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=export_filename(),
    )


# ---------------------------------------------------------------- GIT number administration
@bp.route("/admin/git-numbers")
@superadmin_required
def git_admin():
    db = get_db()
    fmt = _fmt()
    return render_template(
        "git_admin.html",
        sequences=gns.list_sequences(db, fmt),
        logs=recent_logs(db, 50),
        fmt=fmt,
        example_serial=259,
        example=gns.format_git_number(2026, 259, fmt),
    )


@bp.route("/admin/git-numbers/sequence", methods=["POST"])
@superadmin_required
def git_set_sequence():
    try:
        year = int(request.form.get("admission_year", ""))
        next_serial = int(request.form.get("next_serial", ""))
        gns.set_next_serial(get_db(), year, next_serial, g.admin["id"], request.form.get("reason", ""), _fmt(), client_ip())
    except ValueError as exc:  # also covers GitNumberError (a ValueError subclass)
        message = str(exc) if isinstance(exc, gns.GitNumberError) else "Enter a valid year and serial number."
        flash(message, "error")
    else:
        flash("Next serial updated and recorded in the audit log.", "success")
    return redirect(url_for("students.git_admin"))


@bp.route("/students/<int:student_id>/git-correction", methods=["POST"])
@superadmin_required
def git_correct(student_id):
    try:
        new_serial = int(request.form.get("new_serial", ""))
        new_git_no = gns.correct_git_serial(
            get_db(), student_id, new_serial, g.admin["id"], request.form.get("reason", ""), _fmt(), client_ip()
        )
    except ValueError as exc:
        message = str(exc) if isinstance(exc, gns.GitNumberError) else "Enter a valid serial number."
        flash(message, "error")
    else:
        flash(f"GIT No. corrected to {new_git_no} and recorded in the audit log.", "success")
    return redirect(url_for("students.student_details", student_id=student_id))
# ---------------------------------------------------------------- Student verification codes

def _verification_code_hash(en_no, code):
    secret = current_app.config["SECRET_KEY"]
    if isinstance(secret, str):
        secret = secret.encode("utf-8")

    message = f"{en_no}:{code}".encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


@bp.route("/admin/student-codes", methods=["GET", "POST"])
@login_required
def student_codes():
    db = get_db()
    generated_code = None
    generated_en_no = None

    if request.method == "POST":
        en_no = (request.form.get("en_no") or "").strip().upper()

        if not en_no or len(en_no) > 30:
            flash("Enter a valid EN Number.", "error")
            return render_template(
                "student_codes.html",
                generated_code=None,
                generated_en_no=None,
            ), 422

        if db.execute(
            "SELECT 1 FROM students WHERE en_no = ?", (en_no,)
        ).fetchone():
            flash("This student is already registered.", "error")
            return render_template(
                "student_codes.html",
                generated_code=None,
                generated_en_no=None,
            ), 409

        code = f"{secrets.randbelow(100000000):08d}"
        code_hash = _verification_code_hash(en_no, code)

        now = datetime.now(timezone.utc)
        created_at = now.isoformat()
        expires_at = (now + timedelta(days=7)).isoformat()

        with transaction(db):
            db.execute(
                """
                INSERT INTO student_verification_codes
                    (en_no, code_hash, expires_at, used_at,
                     failed_attempts, created_by, created_at)
                VALUES (?, ?, ?, NULL, 0, ?, ?)
                ON CONFLICT(en_no) DO UPDATE SET
                    code_hash = excluded.code_hash,
                    expires_at = excluded.expires_at,
                    used_at = NULL,
                    failed_attempts = 0,
                    created_by = excluded.created_by,
                    created_at = excluded.created_at
                """,
                (
                    en_no,
                    code_hash,
                    expires_at,
                    g.admin["id"],
                    created_at,
                ),
            )

            log_action(
                db,
                g.admin["id"],
                "student_verification_code_create",
                "student_verification_code",
                None,
                {"en_no": en_no},
                client_ip(),
            )

        generated_code = code
        generated_en_no = en_no

    return render_template(
        "student_codes.html",
        generated_code=generated_code,
        generated_en_no=generated_en_no,
    )
# ---------------------------------------------------------------- Public student registration

@bp.route("/student/register", methods=["GET", "POST"])
def public_student_register():
    if request.method == "GET":
        return render_template(
            "student_register.html",
            values={},
            errors={}
        )

    en_no = (request.form.get("en_no") or "").strip().upper()

    # EN26148429 -> admission year 2026
    if (
        len(en_no) < 6
        or len(en_no) > 20
        or not en_no.startswith("EN")
        or not en_no[2:4].isdigit()
        or not en_no.isalnum()
    ):
        flash("Enter a valid EN Number.", "error")
        return render_template(
            "student_register.html",
            values=request.form,
            errors={"en_no": "Enter a valid EN Number."}
        ), 422

    admission_year = 2000 + int(en_no[2:4])

    data = request.form.to_dict()
    data["en_no"] = en_no
    data["admission_year"] = str(admission_year)
    data["photo_no"] = ""

    cleaned, errors = validate_student_form(data)
    current_app.logger.warning("STUDENT FORM VALIDATION ERRORS: %s", errors)

    if errors:
        flash("Please correct the highlighted fields.", "error")
        return render_template(
            "student_register.html",
            values=request.form,
            errors=errors
        ), 422

    code = (request.form.get("verification_code") or "").strip()

    if not code.isdigit() or len(code) != 8:
        flash("Enter your 8-digit verification code.", "error")
        return render_template(
            "student_register.html",
            values=request.form,
            errors={"verification_code": "Enter a valid 8-digit code."}
        ), 422

    code_hash = _verification_code_hash(en_no, code)

    status, student_id, git_no = create_student_with_verification(
        get_db(),
        cleaned,
        code_hash,
        _fmt(),
        client_ip()
    )

    if status == "duplicate":
        flash("This EN Number is already registered. Contact the college office.", "error")
        return render_template(
            "student_register.html",
            values={},
            errors={}
        ), 409
    current_app.logger.warning("STUDENT REGISTRATION STATUS: %s", status)
    if status != "success":
        flash("The EN Number or verification code is invalid, expired, or already used. Contact the college office.", "error")
        return render_template(
            "student_register.html",
            values=request.form,
            errors={}
        ), 422

    return render_template(
        "student_register.html",
        values={},
        errors={},
        submitted=True,
        git_no=git_no
    )