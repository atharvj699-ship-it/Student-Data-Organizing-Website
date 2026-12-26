"""Server-side validation and normalisation of student form data."""
from email import errors
import re
from datetime import date, datetime

from config import BLOOD_GROUP_CHOICES, BRANCH_CHOICES, CLASS_CHOICES

MIN_AGE, MAX_AGE = 14, 60
PHOTO_NO_RE = re.compile(r"[A-Za-z0-9/\-]{1,20}")
EN_NO_RE = re.compile(r"[A-Z0-9]{6,20}")
NAME_EXTRA_CHARS = " .'-"


def _collapse(value) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def _valid_name_chars(value: str) -> bool:
    return bool(value) and value[0].isalpha() and all(ch.isalpha() or ch in NAME_EXTRA_CHARS for ch in value)


def normalize_mobile(raw: str):
    """Return a 10-digit Indian mobile number or None. Accepts +91 / 91 / 0 prefixes."""
    digits = re.sub(r"[\s\-()]", "", raw or "")
    if digits.startswith("+91"):
        digits = digits[3:]
    elif digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    return digits if re.fullmatch(r"[6-9]\d{9}", digits) else None


def validate_photo_no(raw: str):
    """Return (value_or_None, error_or_None). Blank clears the Photo No."""
    value = (raw or "").strip()
    if not value:
        return None, None
    if not PHOTO_NO_RE.fullmatch(value):
        return None, "Photo No. may contain only letters, digits, '-' and '/' (max 20 characters)."
    return value, None


def validate_student_form(data, today: date = None):
    """Validate a mapping of raw form values. Returns (cleaned, errors).

    ``errors`` maps field name -> message. ``cleaned`` is only trustworthy if ``errors`` is empty.
    """
    today = today or date.today()
    errors, cleaned = {}, {}

    # Full name: "Surname First [Middle]"
    full_name = _collapse(data.get("full_name"))
    if not full_name:
        errors["full_name"] = "Full name is required."
    elif len(full_name) > 100 or not _valid_name_chars(full_name):
        errors["full_name"] = "Use letters only (spaces, '.', '-' and apostrophes allowed), max 100 characters."
    elif len(full_name.split(" ")) < 2:
        errors["full_name"] = "Enter the name as Surname First Middle, e.g. Joshi Atharv Sunil."
    cleaned["full_name"] = full_name

    mother = _collapse(data.get("mother_name"))
    if not mother:
        errors["mother_name"] = "Mother's name is required."
    elif len(mother) < 2 or len(mother) > 100 or not _valid_name_chars(mother):
        errors["mother_name"] = "Use letters only (spaces, '.', '-' and apostrophes allowed), max 100 characters."
    cleaned["mother_name"] = mother

    en_no = (data.get("en_no") or "").strip().upper()
    if not en_no:
        errors["en_no"] = "EN No. is required."
    elif not EN_NO_RE.fullmatch(en_no):
        errors["en_no"] = "EN No. must be 6-20 letters/digits with no spaces, e.g. EN26148429."
    cleaned["en_no"] = en_no

    class_name = (data.get("class_name") or "").strip()
    if class_name not in CLASS_CHOICES:
        errors["class_name"] = "Select a class."
    cleaned["class_name"] = class_name

    branch = (data.get("branch") or "").strip()

    if class_name in ("FE", "SE"):
        if branch not in BRANCH_CHOICES:
            errors["branch"] = "Select a branch."
    elif class_name in ("MCA", "MMS"):
        if branch and branch not in BRANCH_CHOICES:
            errors["branch"] = "Select a valid branch."

    cleaned["branch"] = branch
    for field, label in (("student_mobile", "Student mobile"), ("parent_mobile", "Parent mobile")):
        raw = data.get(field) or ""
        if not raw.strip():
            errors[field] = f"{label} number is required."
            cleaned[field] = ""
            continue
        mobile = normalize_mobile(raw)
        if mobile is None:
            errors[field] = f"{label} must be a valid 10-digit mobile number starting with 6-9."
        cleaned[field] = mobile or raw.strip()

    dob_raw = (data.get("date_of_birth") or "").strip()
    cleaned["date_of_birth"] = dob_raw
    if not dob_raw:
        errors["date_of_birth"] = "Date of birth is required."
    else:
        try:
            dob = datetime.strptime(dob_raw, "%Y-%m-%d").date()
        except ValueError:
            errors["date_of_birth"] = "Enter a valid date."
        else:
            age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
            if dob > today:
                errors["date_of_birth"] = "Date of birth cannot be in the future."
            elif age < MIN_AGE or age > MAX_AGE:
                errors["date_of_birth"] = f"Age must be between {MIN_AGE} and {MAX_AGE} years."
            else:
                cleaned["date_of_birth"] = dob.isoformat()

    blood = (data.get("blood_group") or "").strip().replace("\u2212", "-")
    if blood not in BLOOD_GROUP_CHOICES:
        errors["blood_group"] = "Select a blood group (choose Unknown if not known)."
    cleaned["blood_group"] = blood

    address = re.sub(r"[ \t]+", " ", (data.get("address") or "").strip())
    if not address:
        errors["address"] = "Full address is required."
    elif len(address) < 10 or len(address) > 500:
        errors["address"] = "Address must be between 10 and 500 characters."
    cleaned["address"] = address

    photo_no, photo_error = validate_photo_no(data.get("photo_no"))
    if photo_error:
        errors["photo_no"] = photo_error
    cleaned["photo_no"] = photo_no

    year_raw = (data.get("admission_year") or "").strip()
    cleaned["admission_year"] = None
    if not year_raw:
        errors["admission_year"] = "Admission year is required."
    else:
        try:
            year = int(year_raw)
        except ValueError:
            errors["admission_year"] = "Enter a valid admission year."
        else:
            if year < 2000 or year > today.year + 1:
                errors["admission_year"] = f"Admission year must be between 2000 and {today.year + 1}."
            else:
                cleaned["admission_year"] = year

    return cleaned, errors
