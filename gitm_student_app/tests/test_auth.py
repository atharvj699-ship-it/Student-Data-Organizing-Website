import time

from tests.base import ADMIN_PASS, ADMIN_USER, BaseTestCase


class AuthTests(BaseTestCase):
    def test_login_page_is_public(self):
        self.assertEqual(self.client.get("/login").status_code, 200)

    def test_login_success_and_logout(self):
        response = self.login()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/dashboard"))
        self.assertEqual(self.client.get("/dashboard").status_code, 200)
        out = self.client.post("/logout")
        self.assertEqual(out.status_code, 302)
        self.assertEqual(self.client.get("/dashboard").status_code, 302)

    def test_wrong_password_rejected_with_generic_message(self):
        response = self.login(password="wrong-password-123")
        self.assertEqual(response.status_code, 401)
        self.assertIn(b"Invalid username or password.", response.data)
        self.assertEqual(self.client.get("/dashboard").status_code, 302)

    def test_unknown_user_gets_same_message(self):
        response = self.login(username="nobody", password="whatever-123456")
        self.assertEqual(response.status_code, 401)
        self.assertIn(b"Invalid username or password.", response.data)

    def test_inactive_admin_cannot_login(self):
        self.make_admin("disabled", "Another-Strong-Pass-1", active=0)
        self.assertEqual(self.login("disabled", "Another-Strong-Pass-1").status_code, 401)

    def test_unauthorized_access_redirects_to_login(self):
        for path in ("/dashboard", "/students/new", "/students/1", "/admin/git-numbers"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertIn("/login", response.headers["Location"], path)
        for path in ("/export/students.xlsx", "/dashboard/filter", "/students/1/photo-no"):
            response = self.client.post(path)
            self.assertEqual(response.status_code, 302, path)

    def test_passwords_are_hashed(self):
        row = self.query("SELECT password_hash FROM administrators WHERE username = ?", (ADMIN_USER,))[0]
        self.assertNotIn(ADMIN_PASS, row["password_hash"])
        self.assertNotEqual(row["password_hash"], ADMIN_PASS)

    def test_normal_admin_cannot_open_git_administration(self):
        self.make_admin("plain", "Plain-Admin-Pass-77")
        self.login("plain", "Plain-Admin-Pass-77")
        self.assertEqual(self.client.get("/admin/git-numbers").status_code, 403)

    def test_error_pages_do_not_leak_details(self):
        self.login()
        response = self.client.get("/students/999999")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"Traceback", response.data)

    def test_security_headers_present(self):
        response = self.client.get("/login")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])
        self.assertEqual(response.headers["Cache-Control"], "no-store")


class CsrfTests(BaseTestCase):
    csrf_enabled = True

    def test_login_without_token_is_rejected(self):
        response = self.client.post("/login", data={"username": ADMIN_USER, "password": ADMIN_PASS})
        self.assertEqual(response.status_code, 400)

    def test_login_with_token_works_and_post_without_token_fails(self):
        page = self.client.get("/login")
        token = self.csrf_token_from(page.data)
        ok = self.client.post("/login", data={"username": ADMIN_USER, "password": ADMIN_PASS, "csrf_token": token})
        self.assertEqual(ok.status_code, 302)
        from tests.base import student_payload
        blocked = self.client.post("/students/new", data=student_payload())
        self.assertEqual(blocked.status_code, 400)
        self.assertEqual(self.query("SELECT COUNT(*) AS c FROM students")[0]["c"], 0)
        form = self.client.get("/students/new")
        good = self.client.post("/students/new", data=dict(student_payload(), csrf_token=self.csrf_token_from(form.data)))
        self.assertEqual(good.status_code, 302)
        self.assertEqual(self.query("SELECT COUNT(*) AS c FROM students")[0]["c"], 1)

    def test_logout_requires_token(self):
        token = self.csrf_token_from(self.client.get("/login").data)
        self.client.post("/login", data={"username": ADMIN_USER, "password": ADMIN_PASS, "csrf_token": token})
        self.assertEqual(self.client.post("/logout").status_code, 400)


class RateLimitTests(BaseTestCase):
    extra_config = {"RATELIMIT_ENABLED": True, "LOGIN_RATE_LIMIT_PER_MINUTE": "3 per minute",
                    "LOGIN_RATE_LIMIT_PER_HOUR": "50 per hour"}

    def test_login_is_rate_limited(self):
        codes = [self.login(password="wrong-password-123").status_code for _ in range(6)]
        self.assertIn(429, codes)
        self.assertEqual(codes[0], 401)
