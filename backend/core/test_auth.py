import json
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.core.cache import cache


@override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"], CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "auth-tests"}})
class OwnerAuthenticationAPITests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username="spectra-owner", password="Strong-test-pass-92!"
        )
        self.client = Client(enforce_csrf_checks=True)

    def csrf_headers(self):
        response = self.client.get("/api/auth/session/")
        self.assertEqual(response.status_code, 200)
        token = response.json()["csrf_token"]
        return {"HTTP_X_CSRFTOKEN": token}

    def test_session_endpoint_sets_csrf_and_reports_anonymous_state(self):
        response = self.client.get("/api/auth/session/")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["authenticated"])
        self.assertIn("csrftoken", response.cookies)
        self.assertIn("no-store", response["Cache-Control"])

    def test_login_requires_csrf_and_authenticates_valid_owner(self):
        no_csrf = self.client.post(
            "/api/auth/login/",
            data=json.dumps({"username": "spectra-owner", "password": "Strong-test-pass-92!"}),
            content_type="application/json",
        )
        self.assertEqual(no_csrf.status_code, 403)
        self.assertEqual(no_csrf.json(), {"error": "csrf_failed"})
        headers = self.csrf_headers()
        old_cookie = self.client.cookies.get("csrftoken").value
        response = self.client.post(
            "/api/auth/login/",
            data=json.dumps({"username": "spectra-owner", "password": "Strong-test-pass-92!"}),
            content_type="application/json",
            **headers,
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()["authenticated"])
        self.assertEqual(response.json()["username"], "spectra-owner")
        self.assertTrue(response.json()["csrf_token"])
        self.assertNotEqual(self.client.cookies["csrftoken"].value, old_cookie)
        self.assertTrue(self.client.get("/api/auth/session/").json()["authenticated"])
        logout = self.client.post("/api/auth/logout/", HTTP_X_CSRFTOKEN=response.json()["csrf_token"])
        self.assertEqual(logout.status_code, 200, logout.content)
        self.assertTrue(logout.json()["csrf_token"])

    def test_invalid_credentials_return_generic_error(self):
        response = self.client.post(
            "/api/auth/login/",
            data=json.dumps({"username": "spectra-owner", "password": "wrong"}),
            content_type="application/json",
            **self.csrf_headers(),
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "invalid_credentials")

    def test_logout_requires_csrf_and_ends_session(self):
        self.client.force_login(self.user)
        no_csrf = self.client.post("/api/auth/logout/")
        self.assertEqual(no_csrf.status_code, 403)
        response = self.client.post("/api/auth/logout/", **self.csrf_headers())
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.client.get("/api/auth/session/").json()["authenticated"])

    def test_login_rejects_malformed_and_missing_credentials(self):
        malformed = self.client.post("/api/auth/login/", data="{", content_type="application/json", **self.csrf_headers())
        self.assertEqual(malformed.status_code, 400)
        missing = self.client.post("/api/auth/login/", data="{}", content_type="application/json", **self.csrf_headers())
        self.assertEqual(missing.status_code, 400)


    def test_login_is_rate_limited_after_five_failed_attempts(self):
        for attempt in range(5):
            response = self.client.post(
                "/api/auth/login/",
                data=json.dumps({"username": "spectra-owner", "password": "wrong"}),
                content_type="application/json",
                **self.csrf_headers(),
            )
            self.assertEqual(response.status_code, 401, attempt)
        blocked = self.client.post(
            "/api/auth/login/",
            data=json.dumps({"username": "spectra-owner", "password": "wrong"}),
            content_type="application/json",
            **self.csrf_headers(),
        )
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked["Retry-After"], "900")
        self.assertEqual(blocked.json()["error"], "too_many_attempts")

    def test_successful_login_clears_failed_attempt_counters(self):
        for _ in range(4):
            response = self.client.post(
                "/api/auth/login/",
                data=json.dumps({"username": "spectra-owner", "password": "wrong"}),
                content_type="application/json",
                **self.csrf_headers(),
            )
            self.assertEqual(response.status_code, 401)
        valid = self.client.post(
            "/api/auth/login/",
            data=json.dumps({"username": "spectra-owner", "password": "Strong-test-pass-92!"}),
            content_type="application/json",
            **self.csrf_headers(),
        )
        self.assertEqual(valid.status_code, 200)
        self.client.post("/api/auth/logout/", **self.csrf_headers())
        next_attempt = self.client.post(
            "/api/auth/login/",
            data=json.dumps({"username": "spectra-owner", "password": "wrong"}),
            content_type="application/json",
            **self.csrf_headers(),
        )
        self.assertEqual(next_attempt.status_code, 401)

    def test_ip_limit_applies_across_different_usernames(self):
        for index in range(5):
            response = self.client.post(
                "/api/auth/login/",
                data=json.dumps({"username": f"unknown-{index}", "password": "wrong"}),
                content_type="application/json",
                **self.csrf_headers(),
            )
            self.assertEqual(response.status_code, 401)
        blocked = self.client.post(
            "/api/auth/login/",
            data=json.dumps({"username": "another-username", "password": "wrong"}),
            content_type="application/json",
            **self.csrf_headers(),
        )
        self.assertEqual(blocked.status_code, 429)


@override_settings(
    DEBUG=False,
    ALLOWED_HOSTS=["vornex-spectra.ethiodeploy.app"],
    CORS_ALLOWED_ORIGINS=["https://vornex-spectra.pages.dev"],
    CORS_ALLOWED_ORIGIN_REGEXES=[r"^https://[a-z0-9-]+\.vornex-spectra\.pages\.dev$"],
    CSRF_TRUSTED_ORIGINS=["https://vornex-spectra.pages.dev", "https://*.vornex-spectra.pages.dev"],
    SESSION_COOKIE_SECURE=True,
    CSRF_COOKIE_SECURE=True,
    SESSION_COOKIE_SAMESITE="None",
    CSRF_COOKIE_SAMESITE="None",
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "auth-cors-tests"}},
)
class PagesAuthenticationCorsTests(TestCase):
    api_host = "vornex-spectra.ethiodeploy.app"
    origin = "https://vornex-spectra.pages.dev"

    def setUp(self):
        cache.clear()
        get_user_model().objects.create_user(username="spectra-owner", password="Strong-test-pass-92!")
        self.client = Client(enforce_csrf_checks=True)

    def test_preflight_allows_pages_origin_and_csrf_header(self):
        response = self.client.options(
            "/api/auth/login/", secure=True,
            HTTP_HOST=self.api_host, HTTP_ORIGIN=self.origin,
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type,x-csrftoken",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Access-Control-Allow-Origin"], self.origin)
        self.assertEqual(response["Access-Control-Allow-Credentials"], "true")
        self.assertIn("x-csrftoken", response["Access-Control-Allow-Headers"].lower())

    def test_cross_origin_session_and_login_preserve_secure_cookies(self):
        session = self.client.get(
            "/api/auth/session/", secure=True, HTTP_HOST=self.api_host, HTTP_ORIGIN=self.origin,
        )
        self.assertEqual(session.status_code, 200)
        self.assertEqual(session["Access-Control-Allow-Origin"], self.origin)
        self.assertTrue(session.cookies["csrftoken"]["secure"])
        self.assertEqual(session.cookies["csrftoken"]["samesite"], "None")
        login = self.client.post(
            "/api/auth/login/", secure=True, HTTP_HOST=self.api_host, HTTP_ORIGIN=self.origin,
            data=json.dumps({"username": "spectra-owner", "password": "Strong-test-pass-92!"}),
            content_type="application/json", HTTP_X_CSRFTOKEN=session.json()["csrf_token"],
        )
        self.assertEqual(login.status_code, 200, login.content)
        self.assertEqual(login["Access-Control-Allow-Origin"], self.origin)
        self.assertTrue(login.cookies["sessionid"]["secure"])
        self.assertEqual(login.cookies["sessionid"]["samesite"], "None")
        self.assertTrue(login.cookies["csrftoken"]["secure"])
        authenticated = self.client.get(
            "/api/auth/session/", secure=True, HTTP_HOST=self.api_host, HTTP_ORIGIN=self.origin,
        )
        self.assertTrue(authenticated.json()["authenticated"])

    def test_unrelated_origins_are_not_allowed_and_fail_csrf(self):
        foreign = "https://unrelated.example"
        preflight = self.client.options(
            "/api/auth/login/", secure=True, HTTP_HOST=self.api_host, HTTP_ORIGIN=foreign,
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST", HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type,x-csrftoken",
        )
        self.assertNotIn("Access-Control-Allow-Origin", preflight)
        session = self.client.get("/api/auth/session/", secure=True, HTTP_HOST=self.api_host)
        rejected = self.client.post(
            "/api/auth/login/", secure=True, HTTP_HOST=self.api_host, HTTP_ORIGIN=foreign,
            data="{}", content_type="application/json", HTTP_X_CSRFTOKEN=session.json()["csrf_token"],
        )
        self.assertEqual(rejected.status_code, 403)
        self.assertEqual(rejected.json(), {"error": "csrf_failed"})
        self.assertNotIn("Access-Control-Allow-Origin", rejected)

    @override_settings(STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    })
    def test_cors_headers_are_limited_to_api_routes(self):
        response = self.client.get(
            "/admin/login/", secure=True, HTTP_HOST=self.api_host, HTTP_ORIGIN=self.origin,
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Access-Control-Allow-Origin", response)

    def test_project_preview_origin_is_trusted_but_unrelated_pages_project_is_not(self):
        preview = "https://branch.vornex-spectra.pages.dev"
        foreign = "https://vornex-spectra.pages.dev.evil.example"
        for origin, allowed in ((preview, True), (foreign, False)):
            with self.subTest(origin=origin):
                response = self.client.options(
                    "/api/auth/login/", secure=True, HTTP_HOST=self.api_host, HTTP_ORIGIN=origin,
                    HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST", HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type,x-csrftoken",
                )
                self.assertEqual(response.get("Access-Control-Allow-Origin"), origin if allowed else None)
