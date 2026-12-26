"""Shared test helpers. Every test uses a brand-new temporary database that is deleted afterwards;
the real database (DATABASE_PATH) is never opened."""
import os
import re
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import create_app
from config import Config
from db import connect, utcnow_iso

ADMIN_USER = "testadmin"
ADMIN_PASS = "Correct-Horse-Battery-9"


def student_payload(**overrides):
    data = {
        "full_name": "Joshi Atharv Sunil",
        "mother_name": "Sunita Joshi",
        "en_no": "EN26148429",
        "class_name": "FE",
        "branch": "Computer",
        "student_mobile": "9876543210",
        "parent_mobile": "9123456780",
        "date_of_birth": "2008-05-14",
        "blood_group": "O+",
        "address": "Flat 4, Green Park Apartments, Nagpur 440001",
        "photo_no": "",
        "admission_year": "2026",
    }
    data.update(overrides)
    return data


class BaseTestCase(unittest.TestCase):
    csrf_enabled = False
    extra_config = {}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmp.name, "test.db")
        self.assertNotEqual(os.path.abspath(self.db_path), os.path.abspath(Config.DATABASE_PATH))
        config = {
            "TESTING": True,
            "SECRET_KEY": "test-secret-key-not-for-production-use-0123456789",
            "DATABASE_PATH": self.db_path,
            "WTF_CSRF_ENABLED": self.csrf_enabled,
            "RATELIMIT_ENABLED": False,
            "SESSION_COOKIE_SECURE": False,
            "APP_ENV": "development",
        }
        config.update(self.extra_config)
        self.app = create_app(config)
        self.client = self.app.test_client()
        self.admin_id = self.make_admin(ADMIN_USER, ADMIN_PASS, "superadmin")

    def tearDown(self):
        self._tmp.cleanup()

    # -- helpers -------------------------------------------------------------
    def connect(self):
        return connect(self.db_path)

    def make_admin(self, username, password, role="admin", active=1):
        conn = self.connect()
        try:
            cur = conn.execute(
                "INSERT INTO administrators (username, password_hash, role, is_active, created_at) VALUES (?,?,?,?,?)",
                (username, generate_password_hash(password), role, active, utcnow_iso()),
            )
            return cur.lastrowid
        finally:
            conn.close()

    def login(self, username=ADMIN_USER, password=ADMIN_PASS, client=None):
        client = client or self.client
        return client.post("/login", data={"username": username, "password": password})

    def add_student(self, **overrides):
        return self.client.post("/students/new", data=student_payload(**overrides))

    def query(self, sql, params=()):
        conn = self.connect()
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def git_no_of(self, en_no):
        return self.query("SELECT git_no FROM students WHERE en_no = ?", (en_no,))[0]["git_no"]

    @staticmethod
    def csrf_token_from(html: bytes) -> str:
        match = re.search(r'name="csrf_token" value="([^"]+)"', html.decode())
        assert match, "CSRF token not found in page"
        return match.group(1)
