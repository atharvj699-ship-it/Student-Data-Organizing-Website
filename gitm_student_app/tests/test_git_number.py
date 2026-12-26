import threading

from db import transaction
from services import git_number_service as gns
from services.git_number_service import GitNumberError, GitNumberFormat
from services.student_service import DuplicateEnrollmentError, create_student, import_existing_student
from services.validation import validate_student_form
from tests.base import BaseTestCase, student_payload


def cleaned(**overrides):
    data, errors = validate_student_form(student_payload(**overrides))
    assert not errors, errors
    return data


class GitNumberFormatTests(BaseTestCase):
    def test_format_and_parse_round_trip(self):
        self.assertEqual(gns.format_git_number(2026, 259), "GIT26259")
        self.assertEqual(gns.format_git_number(2026, 225), "GIT26225")
        self.assertEqual(gns.format_git_number(2026, 7), "GIT26007")
        self.assertEqual(gns.format_git_number(2026, 1234), "GIT261234")
        self.assertEqual(gns.parse_git_number("GIT26259"), (2026, 259))
        self.assertEqual(gns.parse_git_number("git26007"), (2026, 7))
        self.assertIsNone(gns.parse_git_number("XYZ26259"))
        self.assertIsNone(gns.parse_git_number("GIT26"))

    def test_four_digit_year_format_is_configurable(self):
        fmt = GitNumberFormat(year_digits=4, serial_width=4)
        self.assertEqual(gns.format_git_number(2026, 5, fmt), "GIT20260005")
        self.assertEqual(gns.parse_git_number("GIT20260005", fmt), (2026, 5))


class GitNumberAllocationTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.db = self.connect()
        self.fmt = GitNumberFormat()

    def tearDown(self):
        self.db.close()
        super().tearDown()

    def create(self, **overrides):
        return create_student(self.db, cleaned(**overrides), self.admin_id, self.fmt)

    def test_sequence_is_continuous_across_classes_and_branches(self):
        combos = [("FE", "Civil"), ("SE", "Mechanical"), ("MCA", "Computer"), ("MMS", "CSE AIML"), ("FE", "Cyber")]
        numbers = []
        for i, (cls, branch) in enumerate(combos):
            _, git_no = self.create(en_no=f"EN26{i:06d}", class_name=cls, branch=branch,
                                    full_name=f"Surname{chr(65 + i)} First")
            numbers.append(git_no)
        self.assertEqual(numbers, ["GIT26001", "GIT26002", "GIT26003", "GIT26004", "GIT26005"])

    def test_new_admission_year_starts_fresh_series(self):
        self.create(en_no="EN26000001")
        self.create(en_no="EN26000002")
        _, other_year = self.create(en_no="EN25000001", admission_year="2025")
        self.assertEqual(other_year, "GIT25001")
        _, back = self.create(en_no="EN26000003")
        self.assertEqual(back, "GIT26003")  # later students in the same year continue that year's series

    def test_year_and_serial_stored_separately(self):
        self.create()
        row = self.db.execute("SELECT admission_year, git_serial, git_no FROM students").fetchone()
        self.assertEqual((row["admission_year"], row["git_serial"], row["git_no"]), (2026, 1, "GIT26001"))

    def test_git_numbers_are_unique(self):
        for i in range(30):
            self.create(en_no=f"EN26{i:06d}")
        numbers = [r["git_no"] for r in self.db.execute("SELECT git_no FROM students")]
        self.assertEqual(len(numbers), len(set(numbers)))

    def test_duplicate_en_no_does_not_consume_a_serial(self):
        self.create()
        with self.assertRaises(DuplicateEnrollmentError):
            self.create()
        _, git_no = self.create(en_no="EN26999999")
        self.assertEqual(git_no, "GIT26002")

    def test_concurrent_registrations_never_duplicate(self):
        results, errors = [], []

        def worker(n):
            conn = self.connect()
            try:
                for i in range(5):
                    data = cleaned(en_no=f"EN26{n:02d}{i:04d}", full_name=f"Thread{chr(65 + n)} Student{chr(65 + i)}")
                    results.append(create_student(conn, data, self.admin_id, self.fmt)[1])
            except Exception as exc:  # pragma: no cover - reported below
                errors.append(exc)
            finally:
                conn.close()

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 30)
        self.assertEqual(len(set(results)), 30)
        self.assertEqual(sorted(results), [f"GIT26{n:03d}" for n in range(1, 31)])

    def test_existing_git_numbers_never_change(self):
        self.create(en_no="EN26000001")
        before = self.db.execute("SELECT git_no FROM students").fetchone()["git_no"]
        for i in range(2, 6):
            self.create(en_no=f"EN26{i:06d}")
        self.assertEqual(self.db.execute("SELECT git_no FROM students WHERE en_no='EN26000001'").fetchone()["git_no"], before)

    def test_import_preserves_official_numbers_and_continues_after_them(self):
        import_existing_student(self.db, cleaned(en_no="EN26148429"), "GIT26259", self.admin_id, self.fmt)
        import_existing_student(self.db, cleaned(en_no="EN26192228", full_name="Patil Rohan Anil"), "GIT26225",
                                self.admin_id, self.fmt)
        self.assertEqual(self.db.execute("SELECT git_no FROM students WHERE en_no='EN26148429'").fetchone()["git_no"], "GIT26259")
        self.assertEqual(self.db.execute("SELECT git_no FROM students WHERE en_no='EN26192228'").fetchone()["git_no"], "GIT26225")
        _, new_no = self.create(en_no="EN26500001", full_name="Khan Sara Imran")
        self.assertEqual(new_no, "GIT26260")

    def test_import_rejects_clashing_or_malformed_numbers(self):
        import_existing_student(self.db, cleaned(), "GIT26259", self.admin_id, self.fmt)
        with self.assertRaises(GitNumberError):
            import_existing_student(self.db, cleaned(en_no="EN26000002"), "GIT26259", self.admin_id, self.fmt)
        with self.assertRaises(GitNumberError):
            import_existing_student(self.db, cleaned(en_no="EN26000003"), "BAD123", self.admin_id, self.fmt)

    def test_database_enforces_uniqueness_even_if_code_is_bypassed(self):
        import sqlite3
        self.create()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE students SET git_no = 'GIT26001'")  # same value is fine for one row...
            self.create(en_no="EN26000002")
            self.db.execute("UPDATE students SET git_no = 'GIT26001' WHERE en_no = 'EN26000002'")


class GitCorrectionTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.db = self.connect()
        self.fmt = GitNumberFormat()
        self.sid, _ = create_student(self.db, cleaned(), self.admin_id, self.fmt)

    def tearDown(self):
        self.db.close()
        super().tearDown()

    def test_correction_is_audited_and_requires_reason(self):
        with self.assertRaises(GitNumberError):
            gns.correct_git_serial(self.db, self.sid, 259, self.admin_id, "", self.fmt)
        new_no = gns.correct_git_serial(self.db, self.sid, 259, self.admin_id, "Matches college register", self.fmt)
        self.assertEqual(new_no, "GIT26259")
        log = self.db.execute("SELECT * FROM audit_logs WHERE action='git_number_correction'").fetchone()
        self.assertIn("GIT26001", log["details"])
        self.assertIn("GIT26259", log["details"])
        _, next_no = create_student(self.db, cleaned(en_no="EN26000002"), self.admin_id, self.fmt)
        self.assertEqual(next_no, "GIT26260")

    def test_cannot_correct_to_a_number_in_use(self):
        create_student(self.db, cleaned(en_no="EN26000002"), self.admin_id, self.fmt)
        with self.assertRaises(GitNumberError):
            gns.correct_git_serial(self.db, self.sid, 2, self.admin_id, "typo fix attempt", self.fmt)

    def test_set_next_serial_is_audited_and_safe(self):
        with self.assertRaises(GitNumberError):
            gns.set_next_serial(self.db, 2026, 1, self.admin_id, "must be above used serials", self.fmt)
        gns.set_next_serial(self.db, 2026, 260, self.admin_id, "Continue after issued numbers", self.fmt)
        _, git_no = create_student(self.db, cleaned(en_no="EN26000002"), self.admin_id, self.fmt)
        self.assertEqual(git_no, "GIT26260")
        self.assertEqual(self.db.execute("SELECT COUNT(*) AS c FROM audit_logs WHERE action='git_sequence_change'").fetchone()["c"], 1)

    def test_audit_log_is_append_only(self):
        import sqlite3
        gns.correct_git_serial(self.db, self.sid, 50, self.admin_id, "audit append-only test", self.fmt)
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("DELETE FROM audit_logs")
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("UPDATE audit_logs SET action = 'x'")

    def test_web_correction_requires_superadmin(self):
        self.make_admin("plain", "Plain-Admin-Pass-77")
        self.login("plain", "Plain-Admin-Pass-77")
        response = self.client.post(f"/students/{self.sid}/git-correction", data={"new_serial": "5", "reason": "trying it"})
        self.assertEqual(response.status_code, 403)
        self.client.post("/logout")
        self.login()
        response = self.client.post(f"/students/{self.sid}/git-correction", data={"new_serial": "5", "reason": "register fix"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.db.execute("SELECT git_no FROM students").fetchone()["git_no"], "GIT26005")
        self.assertEqual(self.client.get("/admin/git-numbers").status_code, 200)
