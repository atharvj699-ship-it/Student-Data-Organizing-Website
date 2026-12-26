from tests.base import BaseTestCase, student_payload
from services.validation import normalize_mobile, validate_student_form


class StudentValidationTests(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.login()

    def test_required_fields_are_validated(self):
        response = self.client.post("/students/new", data={"full_name": "", "en_no": ""})
        self.assertEqual(response.status_code, 422)
        for message in (b"Full name is required.", b"EN No. is required.", b"Select a class.",
                        b"Select a branch.", b"Date of birth is required.", b"Full address is required.",
                        b"Mother&#39;s name is required."):
            self.assertIn(message, response.data)
        self.assertEqual(self.query("SELECT COUNT(*) AS c FROM students")[0]["c"], 0)

    def test_field_level_rules(self):
        _, errors = validate_student_form(student_payload(
            full_name="Atharv", student_mobile="12345", parent_mobile="abcdefghij",
            date_of_birth="2999-01-01", blood_group="Z+", branch="Law", class_name="TE", en_no="x y"))
        for field in ("full_name", "student_mobile", "parent_mobile", "date_of_birth",
                      "blood_group", "branch", "class_name", "en_no"):
            self.assertIn(field, errors)

    def test_mobile_normalisation(self):
        self.assertEqual(normalize_mobile("+91 98765-43210"), "9876543210")
        self.assertEqual(normalize_mobile("09876543210"), "9876543210")
        self.assertIsNone(normalize_mobile("5876543210"))

    def test_dob_age_limits(self):
        _, errors = validate_student_form(student_payload(date_of_birth="2020-01-01"))
        self.assertIn("date_of_birth", errors)
        cleaned, errors = validate_student_form(student_payload())
        self.assertEqual(errors, {})
        self.assertEqual(cleaned["date_of_birth"], "2008-05-14")

    def test_unicode_minus_blood_group_accepted(self):
        cleaned, errors = validate_student_form(student_payload(blood_group="A\u2212"))
        self.assertEqual(errors, {})
        self.assertEqual(cleaned["blood_group"], "A-")

    def test_register_student_success(self):
        response = self.add_student()
        self.assertEqual(response.status_code, 302)
        page = self.client.get(response.headers["Location"])
        self.assertIn(b"Student saved successfully", page.data)
        self.assertIn(b"GIT26001", page.data)
        row = self.query("SELECT * FROM students")[0]
        self.assertEqual(row["full_name"], "Joshi Atharv Sunil")
        self.assertEqual(row["surname_key"], "joshi")
        self.assertEqual(row["admission_year"], 2026)
        self.assertEqual(row["student_mobile"], "9876543210")

    def test_duplicate_en_no_prevented(self):
        self.add_student()
        response = self.add_student(full_name="Patil Rohan Anil", en_no="en26148429")
        self.assertEqual(response.status_code, 422)
        self.assertIn(b"already registered", response.data)
        self.assertEqual(self.query("SELECT COUNT(*) AS c FROM students")[0]["c"], 1)

    def test_form_has_no_photo_upload(self):
        page = self.client.get("/students/new")
        self.assertNotIn(b'type="file"', page.data)
        self.assertNotIn(b"multipart", page.data)

    def test_search_and_filters(self):
        self.add_student()
        self.add_student(full_name="Patil Rohan Anil", en_no="EN26200001", class_name="SE", branch="Civil")
        self.add_student(full_name="Khan Sara Imran", en_no="EN25100002", class_name="MCA", branch="Computer",
                         admission_year="2025")

        def search(**form):
            self.client.post("/dashboard/reset")
            self.client.post("/dashboard/filter", data=form)
            return self.client.get("/dashboard").data

        data = search(q="patil")
        self.assertIn(b"Patil Rohan Anil", data)
        self.assertNotIn(b"Joshi Atharv Sunil", data)
        self.assertIn(b"Joshi Atharv Sunil", search(q="EN26148429"))
        self.assertNotIn(b"Joshi Atharv Sunil", search(q="EN26200001"))
        git_no = self.git_no_of("EN25100002")
        self.assertIn(b"Khan Sara Imran", search(q=git_no.lower()))
        data = search(class_name="SE")
        self.assertIn(b"Patil", data)
        self.assertNotIn(b"Khan", data)
        data = search(branch="Computer")
        self.assertIn(b"Joshi", data)
        self.assertIn(b"Khan", data)
        self.assertNotIn(b"Patil", data)
        data = search(year="2025")
        self.assertIn(b"Khan", data)
        self.assertNotIn(b"Joshi", data)
        self.assertIn(b"No students match", search(q="zzzz"))

    def test_search_treats_wildcards_literally(self):
        self.add_student()
        self.client.post("/dashboard/filter", data={"q": "%"})
        self.assertIn(b"No students match", self.client.get("/dashboard").data)

    def test_search_is_not_in_url(self):
        response = self.client.post("/dashboard/filter", data={"q": "joshi"})
        self.assertNotIn("joshi", response.headers["Location"])

    def test_dashboard_total_and_empty_state(self):
        self.assertIn(b"No students registered yet", self.client.get("/dashboard").data)
        self.add_student()
        self.assertIn(b'<span class="stat-number">1</span>', self.client.get("/dashboard").data)

    def test_photo_no_update_and_clear(self):
        self.add_student()
        sid = self.query("SELECT id FROM students")[0]["id"]
        response = self.client.post(f"/students/{sid}/photo-no", data={"photo_no": "P-1024", "return_to": "details"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.query("SELECT photo_no FROM students")[0]["photo_no"], "P-1024")
        self.client.post(f"/students/{sid}/photo-no", data={"photo_no": ""})
        self.assertIsNone(self.query("SELECT photo_no FROM students")[0]["photo_no"])
        self.assertEqual(self.query("SELECT COUNT(*) AS c FROM audit_logs WHERE action='photo_no_update'")[0]["c"], 2)

    def test_invalid_photo_no_rejected(self):
        self.add_student()
        sid = self.query("SELECT id FROM students")[0]["id"]
        self.client.post(f"/students/{sid}/photo-no", data={"photo_no": "<script>"})
        self.assertIsNone(self.query("SELECT photo_no FROM students")[0]["photo_no"])

    def test_photo_no_on_unknown_student_is_404(self):
        self.assertEqual(self.client.post("/students/9999/photo-no", data={"photo_no": "1"}).status_code, 404)

    def test_sql_injection_attempt_is_harmless(self):
        self.add_student()
        self.client.post("/dashboard/filter", data={"q": "'; DROP TABLE students; --"})
        self.assertEqual(self.client.get("/dashboard").status_code, 200)
        self.assertEqual(self.query("SELECT COUNT(*) AS c FROM students")[0]["c"], 1)

    def test_html_in_names_is_escaped(self):
        self.add_student(address="<script>alert(1)</script> Nagpur long address")
        sid = self.query("SELECT id FROM students")[0]["id"]
        page = self.client.get(f"/students/{sid}")
        self.assertNotIn(b"<script>alert(1)", page.data)

    def test_records_persist_across_app_restart(self):
        self.add_student()
        from app import create_app
        app2 = create_app(dict(self.app.config))
        client2 = app2.test_client()
        self.login(client=client2)
        self.assertIn(b'<span class="stat-number">1</span>', client2.get("/dashboard").data)
