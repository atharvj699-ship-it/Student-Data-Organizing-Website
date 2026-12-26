"""GIT number generation, parsing, and controlled correction.

=====================================================================================
 OFFICIAL RULE -- MUST BE CONFIRMED BY THE COLLEGE BEFORE PRODUCTION USE
=====================================================================================
The only known examples are  EN26148429 -> GIT26259  and  EN26192228 -> GIT26225.
They show a prefix ("GIT"), a two-digit year ("26") and a serial ("259", "225"), but
the serials CANNOT be derived from the EN numbers, and the examples do not say where
a year's series starts or how wide the serial is. So the layout below is a
CONFIGURABLE ASSUMPTION, not a confirmed official rule:

        <GIT_PREFIX><YY of admission year><serial, zero-padded to GIT_SERIAL_WIDTH>
        e.g. admission year 2026, serial 259  ->  GIT26259

To change the layout edit ONLY ``format_git_number`` (and ``parse_git_number``, its
inverse) or the GIT_* environment variables. Nothing else in the app builds GIT numbers.

Counting rules (from the project brief, enforced here and in the database):
  * one serial series per ADMISSION YEAR (a new year starts a fresh series);
  * the series continues across all classes and branches (no per-class counters);
  * assigned numbers never change automatically;
  * the UNIQUE constraints on students(git_no) and students(admission_year, git_serial)
    plus BEGIN IMMEDIATE transactions prevent duplicates, even for simultaneous requests;
  * corrections are possible only via ``correct_git_serial`` / ``set_next_serial``
    (superadmin-only in the UI) and are always written to the audit log.
"""
import re
from dataclasses import dataclass

from db import transaction, utcnow_iso
from services.audit_service import log_action


class GitNumberError(ValueError):
    """Raised when a GIT number operation is invalid (message is safe to show to admins)."""


@dataclass(frozen=True)
class GitNumberFormat:
    prefix: str = "GIT"
    year_digits: int = 2        # 2 -> "26", 4 -> "2026"
    serial_width: int = 3       # zero padding; longer serials simply grow (1000 -> "1000")
    serial_start: int = 1       # first serial issued in a brand-new admission year

    @classmethod
    def from_config(cls, config):
        return cls(
            prefix=config.get("GIT_PREFIX", "GIT"),
            year_digits=int(config.get("GIT_YEAR_DIGITS", 2)),
            serial_width=int(config.get("GIT_SERIAL_WIDTH", 3)),
            serial_start=int(config.get("GIT_SERIAL_START", 1)),
        )


DEFAULT_FORMAT = GitNumberFormat()


def format_git_number(admission_year: int, serial: int, fmt: GitNumberFormat = DEFAULT_FORMAT) -> str:
    """THE single place where a GIT number string is built (see module docstring)."""
    if fmt.year_digits == 2:
        year_part = f"{admission_year % 100:02d}"
    elif fmt.year_digits == 4:
        year_part = f"{admission_year:04d}"
    else:
        raise GitNumberError("GIT_YEAR_DIGITS must be 2 or 4.")
    return f"{fmt.prefix}{year_part}{serial:0{fmt.serial_width}d}"


def parse_git_number(git_no: str, fmt: GitNumberFormat = DEFAULT_FORMAT):
    """Inverse of ``format_git_number``: return (admission_year, serial) or None."""
    pattern = rf"{re.escape(fmt.prefix)}(\d{{{fmt.year_digits}}})(\d+)"
    match = re.fullmatch(pattern, (git_no or "").strip().upper())
    if not match:
        return None
    year = int(match.group(1))
    if fmt.year_digits == 2:
        year += 2000
    serial = int(match.group(2))
    if serial < 1 or not 2000 <= year <= 2099:
        return None
    return year, serial


def allocate_next_serial(db, admission_year: int, fmt: GitNumberFormat = DEFAULT_FORMAT) -> int:
    """Reserve and return the next serial for ``admission_year``.

    MUST be called inside ``transaction(db)`` (BEGIN IMMEDIATE) so that the
    read-increment-read sequence is atomic with respect to other writers.
    """
    now = utcnow_iso()
    db.execute(
        "INSERT INTO git_sequences (admission_year, last_serial, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT (admission_year) DO NOTHING",
        (admission_year, fmt.serial_start - 1, now),
    )
    db.execute(
        "UPDATE git_sequences SET last_serial = last_serial + 1, updated_at = ? WHERE admission_year = ?",
        (now, admission_year),
    )
    row = db.execute(
        "SELECT last_serial FROM git_sequences WHERE admission_year = ?", (admission_year,)
    ).fetchone()
    return int(row["last_serial"])


def ensure_sequence_at_least(db, admission_year: int, serial: int, fmt: GitNumberFormat = DEFAULT_FORMAT) -> None:
    """Make sure the year's counter is >= ``serial`` (used when importing existing numbers).

    MUST be called inside ``transaction(db)``.
    """
    now = utcnow_iso()
    db.execute(
        "INSERT INTO git_sequences (admission_year, last_serial, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT (admission_year) DO NOTHING",
        (admission_year, fmt.serial_start - 1, now),
    )
    db.execute(
        "UPDATE git_sequences SET last_serial = ?, updated_at = ? "
        "WHERE admission_year = ? AND last_serial < ?",
        (serial, now, admission_year, serial),
    )


def list_sequences(db, fmt: GitNumberFormat = DEFAULT_FORMAT):
    rows = db.execute(
        "SELECT s.admission_year, s.last_serial, s.updated_at, "
        "       (SELECT COUNT(*) FROM students st WHERE st.admission_year = s.admission_year) AS student_count, "
        "       (SELECT MAX(git_serial) FROM students st WHERE st.admission_year = s.admission_year) AS max_serial "
        "FROM git_sequences s ORDER BY s.admission_year DESC"
    ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["next_git_no"] = format_git_number(row["admission_year"], row["last_serial"] + 1, fmt)
        result.append(item)
    return result


def set_next_serial(db, admission_year: int, next_serial: int, admin_id, reason: str,
                    fmt: GitNumberFormat = DEFAULT_FORMAT, ip=None) -> None:
    """Controlled, audited change of the next serial to be issued for a year.

    Typical use: before registering real students, set the counter so that it continues
    after the highest GIT number the college has ALREADY issued for that year.
    """
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise GitNumberError("A reason (at least 5 characters) is required for this change.")
    if next_serial < 1 or next_serial > 99999:
        raise GitNumberError("Next serial must be a number between 1 and 99999.")
    if not 2000 <= admission_year <= 2099:
        raise GitNumberError("Admission year must be between 2000 and 2099.")
    with transaction(db):
        max_used = db.execute(
            "SELECT COALESCE(MAX(git_serial), 0) AS m FROM students WHERE admission_year = ?",
            (admission_year,),
        ).fetchone()["m"]
        if next_serial <= max_used:
            raise GitNumberError(
                f"Next serial must be greater than the highest serial already used for {admission_year} ({max_used})."
            )
        old = db.execute(
            "SELECT last_serial FROM git_sequences WHERE admission_year = ?", (admission_year,)
        ).fetchone()
        now = utcnow_iso()
        db.execute(
            "INSERT INTO git_sequences (admission_year, last_serial, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT (admission_year) DO UPDATE SET last_serial = excluded.last_serial, updated_at = excluded.updated_at",
            (admission_year, next_serial - 1, now),
        )
        log_action(
            db, admin_id, "git_sequence_change", "git_sequence", admission_year,
            {"old_next_serial": (old["last_serial"] + 1) if old else None,
             "new_next_serial": next_serial, "reason": reason},
            ip,
        )


def correct_git_serial(db, student_id: int, new_serial: int, admin_id, reason: str,
                       fmt: GitNumberFormat = DEFAULT_FORMAT, ip=None) -> str:
    """Controlled, audited correction of ONE student's GIT serial (admission year unchanged).

    Returns the new GIT number. Never called automatically.
    """
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise GitNumberError("A reason (at least 5 characters) is required for this change.")
    if new_serial < 1 or new_serial > 99999:
        raise GitNumberError("Serial must be a number between 1 and 99999.")
    with transaction(db):
        student = db.execute(
            "SELECT id, admission_year, git_serial, git_no FROM students WHERE id = ?", (student_id,)
        ).fetchone()
        if student is None:
            raise GitNumberError("Student not found.")
        if new_serial == student["git_serial"]:
            raise GitNumberError("The new serial is the same as the current one.")
        new_git_no = format_git_number(student["admission_year"], new_serial, fmt)
        clash = db.execute(
            "SELECT 1 FROM students WHERE (admission_year = ? AND git_serial = ?) OR git_no = ?",
            (student["admission_year"], new_serial, new_git_no),
        ).fetchone()
        if clash:
            raise GitNumberError(f"{new_git_no} is already assigned to another student.")
        db.execute(
            "UPDATE students SET git_serial = ?, git_no = ?, updated_at = ? WHERE id = ?",
            (new_serial, new_git_no, utcnow_iso(), student_id),
        )
        ensure_sequence_at_least(db, student["admission_year"], new_serial, fmt)
        log_action(
            db, admin_id, "git_number_correction", "student", student_id,
            {"old_git_no": student["git_no"], "new_git_no": new_git_no, "reason": reason},
            ip,
        )
    return new_git_no
