"""Application configuration, read from environment variables (and an optional .env file)."""
import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# Dropdown values. They are ALSO enforced by CHECK constraints in database/schema.sql:
# if you change a list here, change the matching CHECK constraint there.
CLASS_CHOICES = ("FE", "SE", "MCA", "MMS")
BRANCH_CHOICES = ("Civil", "Mechanical", "Chemical", "ENTC", "Cyber", "Computer", "CSE AIML")
BLOOD_GROUP_CHOICES = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-", "Unknown")


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _db_path() -> str:
    raw = os.environ.get("DATABASE_PATH", "instance/gitm_students.db")
    path = Path(raw)
    if not path.is_absolute():
        path = BASE_DIR / path
    return str(path)


class Config:
    APP_ENV = os.environ.get("APP_ENV", "production").strip().lower()
    SECRET_KEY = os.environ.get("SECRET_KEY", "").strip()
    DATABASE_PATH = _db_path()
    COLLEGE_NAME = os.environ.get("COLLEGE_NAME", "GITM").strip() or "GITM"

    # Session / cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_NAME = "gitm_session"
    SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", APP_ENV != "development")
    PERMANENT_SESSION_LIFETIME = timedelta(minutes=_int("SESSION_MINUTES", 30))

    # CSRF (Flask-WTF). Tokens stay valid for the life of the session.
    WTF_CSRF_TIME_LIMIT = None

    # Rate limiting (Flask-Limiter)
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_ENABLED = True
    LOGIN_RATE_LIMIT_PER_MINUTE = os.environ.get("LOGIN_RATE_LIMIT_PER_MINUTE", "5 per minute")
    LOGIN_RATE_LIMIT_PER_HOUR = os.environ.get("LOGIN_RATE_LIMIT_PER_HOUR", "30 per hour")

    TRUSTED_PROXY_COUNT = _int("TRUSTED_PROXY_COUNT", 0)
    MAX_CONTENT_LENGTH = 1024 * 1024  # 1 MB: the app never accepts uploads
    PAGE_SIZE = 25

    # GIT number format -- see services/git_number_service.py and README.
    GIT_PREFIX = os.environ.get("GIT_PREFIX", "GIT").strip()
    GIT_YEAR_DIGITS = _int("GIT_YEAR_DIGITS", 2)
    GIT_SERIAL_WIDTH = _int("GIT_SERIAL_WIDTH", 3)
    GIT_SERIAL_START = _int("GIT_SERIAL_START", 1)
