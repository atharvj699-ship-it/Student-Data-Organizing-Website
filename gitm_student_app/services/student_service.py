"""Student records: create, import, search, Photo No. updates."""
import sqlite3
import hmac
from datetime import datetime, timezone

from db import transaction, utcnow_iso
from services.audit_service import log_action
from services.git_number_service import (
    DEFAULT_FORMAT,
    GitNumberError,
    allocate_next_serial,
    ensure_sequence_at_least,
    format_git_number,
    parse_git_number,
)
from services.validation import validate_photo_no


class DuplicateEnrollmentError(Exception):
    """EN No. already exists."""


class StudentNotFoundError(Exception):
    pass


class InvalidPhotoNoError(ValueError):
    pass


_INSERT_SQL = (
    "INSERT INTO students (full_name, surname_key, mother_name, en_no, class_name, branch, student_mobile, "
    "parent_mobile, date_of_birth, blood_group, address, photo_no, admission_year, git_serial, git_no, "
    "created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


def surname_key(full_name: str) -> str:
    """The first word of the entered full name is the surname."""
    return full_name.split()[0].casefold()


def _insert(db, cleaned, admission_year, serial, git_no, admin_id):
    now = utcnow_iso()
    cur = db.execute(
        _INSERT_SQL,
        (
            cleaned["full_name"], surname_key(cleaned["full_name"]), cleaned["mother_name"], cleaned["en_no"],
            cleaned["class_name"], cleaned.get("branch")or None , cleaned["student_mobile"], cleaned["parent_mobile"],
            cleaned["date_of_birth"], cleaned["blood_group"], cleaned["address"], cleaned.get("photo_no"),
            admission_year, serial, git_no, admin_id, now, now,
        )
    )
    return cur.lastrowid


def create_student(db, cleaned, admin_id, fmt=DEFAULT_FORMAT, ip=None):
    """Save a student and assign the next GIT number automatically. Returns (student_id, git_no)."""
    try:
        with transaction(db):
            if db.execute("SELECT 1 FROM students WHERE en_no = ?", (cleaned["en_no"],)).fetchone():
                raise DuplicateEnrollmentError(cleaned["en_no"])
            serial = allocate_next_serial(db, cleaned["admission_year"], fmt)
            git_no = format_git_number(cleaned["admission_year"], serial, fmt)
            student_id = _insert(db, cleaned, cleaned["admission_year"], serial, git_no, admin_id)
            log_action(db, admin_id, "student_create", "student", student_id, {"git_no": git_no}, ip)
    except sqlite3.IntegrityError as exc:  # defensive: constraint hit despite the checks above
        if "en_no" in str(exc):
            raise DuplicateEnrollmentError(cleaned["en_no"]) from exc
        raise
    return student_id, git_no


def import_existing_student(db, cleaned, git_no, admin_id, fmt=DEFAULT_FORMAT, ip=None):
    """Insert a student that ALREADY has an official GIT number, preserving it exactly.

    The admission year is taken from the GIT number, and the year's counter is raised (never
    lowered) so that future registrations continue after the highest imported serial.
    """
    parsed = parse_git_number(git_no, fmt)
    if parsed is None:
        raise GitNumberError(f"'{git_no}' does not match the configured GIT number format.")
    year, serial = parsed
    canonical = format_git_number(year, serial, fmt)
    with transaction(db):
        if db.execute("SELECT 1 FROM students WHERE en_no = ?", (cleaned["en_no"],)).fetchone():
            raise DuplicateEnrollmentError(cleaned["en_no"])
        if db.execute(
            "SELECT 1 FROM students WHERE git_no = ? OR (admission_year = ? AND git_serial = ?)",
            (canonical, year, serial),
        ).fetchone():
            raise GitNumberError(f"{canonical} is already assigned to another student.")
        student_id = _insert(db, cleaned, year, serial, git_no.strip().upper(), admin_id)
        ensure_sequence_at_least(db, year, serial, fmt)
        log_action(db, admin_id, "student_import", "student", student_id, {"git_no": git_no.strip().upper()}, ip)
    return student_id


def get_student(db, student_id):
    return db.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()


def count_students(db) -> int:
    return db.execute("SELECT COUNT(*) AS c FROM students").fetchone()["c"]


def list_admission_years(db):
    return [r["admission_year"] for r in db.execute(
        "SELECT DISTINCT admission_year FROM students ORDER BY admission_year DESC")]


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_students(db, q="", class_name="", branch="", year=None, page=1, page_size=25):
    """Search by name / EN No. / GIT No. with optional class, branch and admission-year filters.

    Always uses bound parameters (never string-built SQL values). Sorted by surname A-Z.
    Returns (rows, total_matches).
    """
    where, params = [], []
    q = (q or "").strip()
    if q:
        pattern = f"%{_escape_like(q.lower())}%"
        where.append(
            "(LOWER(full_name) LIKE ? ESCAPE '\\' OR LOWER(en_no) LIKE ? ESCAPE '\\' "
            "OR LOWER(git_no) LIKE ? ESCAPE '\\')"
        )
        params += [pattern, pattern, pattern]
    if class_name:
        where.append("class_name = ?")
        params.append(class_name)
    if branch:
        where.append("branch = ?")
        params.append(branch)
    if year:
        where.append("admission_year = ?")
        params.append(int(year))
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = db.execute(f"SELECT COUNT(*) AS c FROM students{clause}", params).fetchone()["c"]
    offset = max(page - 1, 0) * page_size
    rows = db.execute(
        f"SELECT * FROM students{clause} "
        "ORDER BY surname_key, LOWER(full_name), en_no LIMIT ? OFFSET ?",
        params + [page_size, offset],
    ).fetchall()
    return rows, total


def all_students_sorted(db):
    """Every student, sorted alphabetically by surname (first word of full name), A-Z."""
    rows = db.execute("SELECT * FROM students").fetchall()
    return sorted(rows, key=lambda r: (r["surname_key"], r["full_name"].casefold(), r["en_no"]))


def update_photo_no(db, student_id, raw_photo_no, admin_id, ip=None):
    """Set or clear a student's Photo No. (assigned manually by an administrator)."""
    photo_no, error = validate_photo_no(raw_photo_no)
    if error:
        raise InvalidPhotoNoError(error)
    with transaction(db):
        row = db.execute("SELECT photo_no FROM students WHERE id = ?", (student_id,)).fetchone()
        if row is None:
            raise StudentNotFoundError()
        db.execute(
            "UPDATE students SET photo_no = ?, updated_at = ? WHERE id = ?",
            (photo_no, utcnow_iso(), student_id),
        )
        log_action(
            db, admin_id, "photo_no_update", "student", student_id,
            {"old_photo_no": row["photo_no"], "new_photo_no": photo_no}, ip,
        )
    return photo_no
def create_student_with_verification(db, cleaned, code_hash, fmt=DEFAULT_FORMAT, ip=None):
    """Verify and consume a student's code in the same transaction as registration."""

    with transaction(db):
        verification = db.execute(
            "SELECT * FROM student_verification_codes WHERE en_no = ?",
            (cleaned["en_no"],)
        ).fetchone()

        if verification is None or verification["used_at"] is not None:
            return "invalid", None, None

        if verification["failed_attempts"] >= 5:
            return "invalid", None, None

        try:
            expiry = datetime.fromisoformat(verification["expires_at"])
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return "invalid", None, None

        if expiry <= datetime.now(timezone.utc):
            return "invalid", None, None

        if not hmac.compare_digest(verification["code_hash"], code_hash):
            db.execute(
                """UPDATE student_verification_codes
                   SET failed_attempts = failed_attempts + 1
                   WHERE en_no = ?""",
                (cleaned["en_no"],)
            )
            return "invalid", None, None

        if db.execute(
            "SELECT 1 FROM students WHERE en_no = ?",
            (cleaned["en_no"],)
        ).fetchone():
            return "duplicate", None, None

        year = cleaned["admission_year"]
        serial = allocate_next_serial(db, year, fmt)
        git_no = format_git_number(year, serial, fmt)

        student_id = _insert(db, cleaned, year, serial, git_no, None)

        db.execute(
            """UPDATE student_verification_codes
               SET used_at = ?
               WHERE en_no = ? AND used_at IS NULL""",
            (utcnow_iso(), cleaned["en_no"])
        )

        log_action(
            db,
            None,
            "student_self_registration",
            "student",
            student_id,
            {"git_no": git_no},
            ip
        )

    return "success", student_id, git_no

"""Student records: create, import, search, Photo No. updates."""
import sqlite3
import hmac
from datetime import datetime, timezone

from db import transaction, utcnow_iso
from services.audit_service import log_action
from services.git_number_service import (
    DEFAULT_FORMAT,
    GitNumberError,
    allocate_next_serial,
    ensure_sequence_at_least,
    format_git_number,
    parse_git_number,
)
from services.validation import validate_photo_no


class DuplicateEnrollmentError(Exception):
    """EN No. already exists."""


class StudentNotFoundError(Exception):
    pass


class InvalidPhotoNoError(ValueError):
    pass


_INSERT_SQL = (
    "INSERT INTO students (full_name, surname_key, mother_name, en_no, class_name, branch, student_mobile, "
    "parent_mobile, date_of_birth, blood_group, address, photo_no, admission_year, git_serial, git_no, "
    "created_by, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


def surname_key(full_name: str) -> str:
    """The first word of the entered full name is the surname."""
    return full_name.split()[0].casefold()


def _insert(db, cleaned, admission_year, serial, git_no, admin_id):
    now = utcnow_iso()
    cur = db.execute(
        _INSERT_SQL,
        (
            cleaned["full_name"], surname_key(cleaned["full_name"]), cleaned["mother_name"], cleaned["en_no"],
            cleaned["class_name"], cleaned.get("branch")or None , cleaned["student_mobile"], cleaned["parent_mobile"],
            cleaned["date_of_birth"], cleaned["blood_group"], cleaned["address"], cleaned.get("photo_no"),
            admission_year, serial, git_no, admin_id, now, now,
        )
    )
    return cur.lastrowid


def create_student(db, cleaned, admin_id, fmt=DEFAULT_FORMAT, ip=None):
    """Save a student and assign the next GIT number automatically. Returns (student_id, git_no)."""
    try:
        with transaction(db):
            if db.execute("SELECT 1 FROM students WHERE en_no = ?", (cleaned["en_no"],)).fetchone():
                raise DuplicateEnrollmentError(cleaned["en_no"])
            serial = allocate_next_serial(db, cleaned["admission_year"], fmt)
            git_no = format_git_number(cleaned["admission_year"], serial, fmt)
            student_id = _insert(db, cleaned, cleaned["admission_year"], serial, git_no, admin_id)
            log_action(db, admin_id, "student_create", "student", student_id, {"git_no": git_no}, ip)
    except sqlite3.IntegrityError as exc:  # defensive: constraint hit despite the checks above
        if "en_no" in str(exc):
            raise DuplicateEnrollmentError(cleaned["en_no"]) from exc
        raise
    return student_id, git_no


def import_existing_student(db, cleaned, git_no, admin_id, fmt=DEFAULT_FORMAT, ip=None):
    """Insert a student that ALREADY has an official GIT number, preserving it exactly.

    The admission year is taken from the GIT number, and the year's counter is raised (never
    lowered) so that future registrations continue after the highest imported serial.
    """
    parsed = parse_git_number(git_no, fmt)
    if parsed is None:
        raise GitNumberError(f"'{git_no}' does not match the configured GIT number format.")
    year, serial = parsed
    canonical = format_git_number(year, serial, fmt)
    with transaction(db):
        if db.execute("SELECT 1 FROM students WHERE en_no = ?", (cleaned["en_no"],)).fetchone():
            raise DuplicateEnrollmentError(cleaned["en_no"])
        if db.execute(
            "SELECT 1 FROM students WHERE git_no = ? OR (admission_year = ? AND git_serial = ?)",
            (canonical, year, serial),
        ).fetchone():
            raise GitNumberError(f"{canonical} is already assigned to another student.")
        student_id = _insert(db, cleaned, year, serial, git_no.strip().upper(), admin_id)
        ensure_sequence_at_least(db, year, serial, fmt)
        log_action(db, admin_id, "student_import", "student", student_id, {"git_no": git_no.strip().upper()}, ip)
    return student_id


def get_student(db, student_id):
    return db.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()


def count_students(db) -> int:
    return db.execute("SELECT COUNT(*) AS c FROM students").fetchone()["c"]


def list_admission_years(db):
    return [r["admission_year"] for r in db.execute(
        "SELECT DISTINCT admission_year FROM students ORDER BY admission_year DESC")]


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_students(db, q="", class_name="", branch="", year=None, page=1, page_size=25):
    """Search by name / EN No. / GIT No. with optional class, branch and admission-year filters.

    Always uses bound parameters (never string-built SQL values). Sorted by surname A-Z.
    Returns (rows, total_matches).
    """
    where, params = [], []
    q = (q or "").strip()
    if q:
        pattern = f"%{_escape_like(q.lower())}%"
        where.append(
            "(LOWER(full_name) LIKE ? ESCAPE '\\' OR LOWER(en_no) LIKE ? ESCAPE '\\' "
            "OR LOWER(git_no) LIKE ? ESCAPE '\\')"
        )
        params += [pattern, pattern, pattern]
    if class_name:
        where.append("class_name = ?")
        params.append(class_name)
    if branch:
        where.append("branch = ?")
        params.append(branch)
    if year:
        where.append("admission_year = ?")
        params.append(int(year))
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = db.execute(f"SELECT COUNT(*) AS c FROM students{clause}", params).fetchone()["c"]
    offset = max(page - 1, 0) * page_size
    rows = db.execute(
        f"SELECT * FROM students{clause} "
        "ORDER BY surname_key, LOWER(full_name), en_no LIMIT ? OFFSET ?",
        params + [page_size, offset],
    ).fetchall()
    return rows, total


def all_students_sorted(db):
    """Every student, sorted alphabetically by surname (first word of full name), A-Z."""
    rows = db.execute("SELECT * FROM students").fetchall()
    return sorted(rows, key=lambda r: (r["surname_key"], r["full_name"].casefold(), r["en_no"]))


def update_photo_no(db, student_id, raw_photo_no, admin_id, ip=None):
    """Set or clear a student's Photo No. (assigned manually by an administrator)."""
    photo_no, error = validate_photo_no(raw_photo_no)
    if error:
        raise InvalidPhotoNoError(error)
    with transaction(db):
        row = db.execute("SELECT photo_no FROM students WHERE id = ?", (student_id,)).fetchone()
        if row is None:
            raise StudentNotFoundError()
        db.execute(
            "UPDATE students SET photo_no = ?, updated_at = ? WHERE id = ?",
            (photo_no, utcnow_iso(), student_id),
        )
        log_action(
            db, admin_id, "photo_no_update", "student", student_id,
            {"old_photo_no": row["photo_no"], "new_photo_no": photo_no}, ip,
        )
    return photo_no
def create_student_with_verification(db, cleaned, code_hash, fmt=DEFAULT_FORMAT, ip=None):
    """Verify and consume a student's code in the same transaction as registration."""

    with transaction(db):
        verification = db.execute(
            "SELECT * FROM student_verification_codes WHERE en_no = ?",
            (cleaned["en_no"],)
        ).fetchone()

        if verification is None or verification["used_at"] is not None:
            return "invalid", None, None

        if verification["failed_attempts"] >= 5:
            return "invalid", None, None

        try:
            expiry = datetime.fromisoformat(verification["expires_at"])
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return "invalid", None, None

        if expiry <= datetime.now(timezone.utc):
            return "invalid", None, None

        if not hmac.compare_digest(verification["code_hash"], code_hash):
            db.execute(
                """UPDATE student_verification_codes
                   SET failed_attempts = failed_attempts + 1
                   WHERE en_no = ?""",
                (cleaned["en_no"],)
            )
            return "invalid", None, None

        if db.execute(
            "SELECT 1 FROM students WHERE en_no = ?",
            (cleaned["en_no"],)
        ).fetchone():
            return "duplicate", None, None

        year = cleaned["admission_year"]
        serial = allocate_next_serial(db, year, fmt)
        git_no = format_git_number(year, serial, fmt)

        student_id = _insert(db, cleaned, year, serial, git_no, None)

        db.execute(
            """UPDATE student_verification_codes
               SET used_at = ?
               WHERE en_no = ? AND used_at IS NULL""",
            (utcnow_iso(), cleaned["en_no"])
        )

        log_action(
            db,
            None,
            "student_self_registration",
            "student",
            student_id,
            {"git_no": git_no},
            ip
        )

    return "success", student_id, git_no

def update_student_details(db, student_id, cleaned, admin_id, ip=None):
    """Update student details while protecting EN No. and GIT No."""

    with transaction(db):
        old = db.execute(
            "SELECT * FROM students WHERE id = ?",
            (student_id,)
        ).fetchone()

        if old is None:
            raise StudentNotFoundError()

        db.execute(
            """
            UPDATE students
            SET full_name = ?,
                surname_key = ?,
                mother_name = ?,
                class_name = ?,
                branch = ?,
                student_mobile = ?,
                parent_mobile = ?,
                date_of_birth = ?,
                blood_group = ?,
                address = ?,
                photo_no = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                cleaned["full_name"],
                surname_key(cleaned["full_name"]),
                cleaned["mother_name"],
                cleaned["class_name"],
                cleaned.get("branch") or None,
                cleaned["student_mobile"],
                cleaned["parent_mobile"],
                cleaned["date_of_birth"],
                cleaned["blood_group"],
                cleaned["address"],
                cleaned.get("photo_no") or None,
                utcnow_iso(),
                student_id,
            )
        )

        log_action(
            db,
            admin_id,
            "student_details_update",
            "student",
            student_id,
            {
                "changed_fields": [
                    key for key in (
                        "full_name", "mother_name", "class_name",
                        "branch", "student_mobile", "parent_mobile",
                        "date_of_birth", "blood_group", "address",
                        "photo_no"
                    )
                    if str(old[key] or "") != str(cleaned.get(key) or "")
                ]
            },
            ip,
        )