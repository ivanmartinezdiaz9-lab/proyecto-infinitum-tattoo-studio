"""Offline regression tests; never connect to the real spreadsheet."""
import copy
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from datetime import timedelta

import app as project


class MemorySheet:
    def __init__(self, rows=None):
        self.rows = copy.deepcopy(rows or [])

    def get_all_values(self):
        return [[str(cell) for cell in row] for row in copy.deepcopy(self.rows)]

    def append_row(self, row, *, value_input_option):
        assert value_input_option == "RAW"
        self.rows.append(list(row))

    def update(self, *, range_name, values, raw):
        assert raw and range_name.startswith("A1:")
        self.rows[0] = list(values[0])


class WaitlistTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.sheet = MemorySheet()
        state = patch.object(project, "STATE_DIR", Path(self.temp.name))
        state.start()
        self.addCleanup(state.stop)
        sheet = patch.object(project, "get_sheet", side_effect=lambda: self.sheet)
        sheet.start()
        self.addCleanup(sheet.stop)
        project.app.config.update(TESTING=True, WAITLIST_RATE_LIMIT=0, ACCESS_RATE_LIMIT=0)
        self.client = project.app.test_client()

    def register(self, email="qa@example.invalid", **extra):
        return self.client.post("/waitlist", json={"email": email, **extra})

    def test_home_health_and_google_verification(self):
        for url in ["/", "/health", "/google16ff9b68b9f156ba.html"]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                response.close()

    def test_production_identity_and_seo(self):
        html = self.client.get("/").data.decode()
        self.assertIn('<link rel="canonical" href="https://infinitumtattoostudio.com/">', html)
        self.assertIn('content="https://infinitumtattoostudio.com/static/img/logo_estudio_grande.png"', html)
        self.assertIn("Built by", html)
        self.assertIn("Iván Martínez", html)
        self.assertIn("media=\"print\" onload=\"this.media='all'\"", html)
        self.assertIn(f"infinitum-components.css?v={project.ASSET_VERSION}", html)
        self.assertIn(f"infinitum-interactions.js?v={project.ASSET_VERSION}", html)

    def test_canonical_redirect_preserves_path_query_and_api_method(self):
        response = self.client.get("/?ref=instagram", base_url="https://www.infinitumtattoostudio.com")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response.headers["Location"], "https://infinitumtattoostudio.com/?ref=instagram")
        response = self.client.post("/waitlist", base_url="https://www.infinitumtattoostudio.com", json={})
        self.assertEqual(response.status_code, 308)
        self.assertEqual(response.headers["Location"], "https://infinitumtattoostudio.com/waitlist")
        self.assertEqual(self.client.get("/", base_url="https://www.example.invalid").status_code, 200)

    def test_versioned_assets_correct_cache_policy(self):
        path = "/static/css/infinitum-components.css"
        response = self.client.get(path + "?v=" + project.ASSET_VERSION)
        self.assertEqual(response.status_code, 200)
        self.assertIn("immutable", response.headers["Cache-Control"])
        response.close()
        response = self.client.get(path + "?v=old")
        self.assertNotIn("immutable", response.headers["Cache-Control"])
        response.close()

    def test_health_reports_public_release(self):
        with patch.object(project, "RELEASE", "a" * 40):
            self.assertEqual(self.client.get("/health").json, {"status": "ok", "commit": "a" * 40})
        with patch.object(project, "RELEASE", "not-a-commit"):
            self.assertEqual(self.client.get("/health").json, {"status": "ok"})

    def test_compression(self):
        response = self.client.get("/", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(response.headers["Content-Encoding"], "gzip")

    def test_static_assets(self):
        root = Path(project.app.static_folder)
        for path in root.rglob("*"):
            if path.is_file():
                with self.subTest(path=path.name):
                    response = self.client.get("/static/" + str(path.relative_to(root)))
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("max-age=86400", response.headers["Cache-Control"])
                    response.close()

    def test_register_normalized_email_and_safe_values(self):
        response = self.register(" QA@EXAMPLE.INVALID ", instagram="@qa", alias="=literal", ref="instagram")
        self.assertEqual(response.status_code, 200)
        payload = response.json
        self.assertEqual(payload["position"], 1)
        self.assertEqual(payload["wave"], "WAVE_01")
        self.assertEqual(payload["priority"], 155)
        self.assertRegex(payload["token"], r"^[0-9A-F]{32}$")
        self.assertEqual(self.sheet.rows[1][1:5], ["qa@example.invalid", "@qa", "=literal", "instagram"])
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_duplicate_does_not_disclose_or_regenerate_token(self):
        first = self.register().json
        second = self.register("QA@EXAMPLE.INVALID").json
        self.assertTrue(second["already_registered"])
        for key in ("token", "position", "state", "wave", "priority", "expires_at"):
            self.assertNotIn(key, second)
        self.assertEqual(len(self.sheet.rows), 2)
        self.assertEqual(self.sheet.rows[1][5], first["token"])

    def test_valid_token_and_unknown_token(self):
        token = self.register().json["token"]
        response = self.client.get("/access/" + token.lower())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["state"], "APPROVED")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(self.client.get("/access/" + "F" * 32).status_code, 404)
        self.assertEqual(self.client.get("/access/INVALID").status_code, 404)

    def test_expired_missing_and_corrupt_expiration_fail_closed(self):
        token = self.register().json["token"]
        for expiration in ("2020-01-01T00:00:00Z", "", "invalid", "2099-01-01"):
            with self.subTest(expiration=expiration):
                self.sheet.rows[1][9] = expiration
                response = self.client.get("/access/" + token)
                self.assertEqual(response.status_code, 410)
                self.assertEqual(response.json["state"], "EXPIRED")

    def test_legacy_token_still_works_before_expiration(self):
        self.sheet.rows = [list(project.HEADERS), [
            "date", "legacy@example.invalid", "", "", "direct", "ABCDEF123456",
            "APPROVED", "WAVE_01", 100, project.iso_z(project.utc_now() + timedelta(days=1)), project.DROP_ID
        ]]
        self.assertEqual(self.client.get("/access/abcdef123456").status_code, 200)

    def test_invalid_json_types_and_fields(self):
        for body in ({}, [1], "text", {"email": 42}, {"email": "bad"},
                     {"email": "qa@example.invalid", "alias": None},
                     {"email": "qa@example.invalid", "instagram": "x" * 101},
                     {"email": "qa@example.invalid", "alias": "line\nbreak"}):
            with self.subTest(body=type(body).__name__):
                response = self.client.post("/waitlist", json=body)
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.is_json)
                self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(self.client.post("/waitlist", data="invalid", content_type="application/json").status_code, 400)
        self.assertEqual(self.register(alias="x" * 9000).status_code, 413)

    def test_unavailable_sheet_returns_json(self):
        with patch.object(project, "get_sheet", side_effect=RuntimeError("not configured")):
            for response in (self.register(), self.client.get("/access/" + "A" * 32)):
                self.assertEqual(response.status_code, 503)
                self.assertTrue(response.is_json)
                self.assertIn("no-store", response.headers["Cache-Control"])

    def test_reordered_and_extra_columns(self):
        self.sheet.rows = [["Fecha", "Instagram", "Email", "Extra"] + [f"Extra {i}" for i in range(30)]]
        response = self.register(instagram="@qa")
        self.assertEqual(response.status_code, 200)
        record = project.row_to_dict(self.sheet.rows[0], self.sheet.rows[1])
        self.assertEqual(record["Email"], "qa@example.invalid")
        self.assertEqual(record["Instagram"], "@qa")
        self.assertEqual(record["Extra"], "")
        self.assertEqual(record["Token"], response.json["token"])

    def test_old_rows_preserved_without_token_regeneration(self):
        old = ["date", "qa@example.invalid", "old", "alias", "direct"]
        self.sheet.rows = [project.HEADERS[:5], old.copy()]
        self.assertTrue(self.register().json["already_registered"])
        self.assertEqual(self.sheet.rows[1], old)
        self.assertEqual(self.sheet.rows[0], project.HEADERS)

    def test_drops_are_independent(self):
        first = self.register().json
        with patch.object(project, "DROP_ID", "infinitum_merch_drop_002"):
            second = self.register().json
            self.assertFalse(second["already_registered"])
            self.assertEqual(second["position"], 1)
            self.assertNotEqual(second["token"], first["token"])
            self.assertEqual(self.client.get("/access/" + first["token"]).status_code, 404)
            self.assertIn(b"DROP_002", self.client.get("/").data)

    def test_wave_boundaries_and_capacity(self):
        for pos, wave in [(50, "WAVE_01"), (51, "WAVE_02"), (250, "WAVE_02"),
                          (251, "WAVE_03"), (500, "WAVE_03"), (501, "PENDING")]:
            self.assertEqual(project.calculate_wave(pos, 100), wave)
        full = [{"Wave": "WAVE_01"} for _ in range(50)]
        self.assertEqual(project.allocate_wave(51, 155, full), "WAVE_02")
        full += [{"Wave": "WAVE_02"} for _ in range(200)]
        self.assertEqual(project.allocate_wave(251, 155, full), "WAVE_03")
        full += [{"Wave": "WAVE_03"} for _ in range(250)]
        self.assertEqual(project.allocate_wave(501, 155, full), "PENDING")

    def test_concurrent_identical_and_distinct_emails(self):
        class SlowSheet(MemorySheet):
            def get_all_values(self):
                result = super().get_all_values()
                time.sleep(.04)
                return result
        self.sheet = SlowSheet()
        def post(email):
            with project.app.test_client() as client:
                return client.post("/waitlist", json={"email": email}).json
        with ThreadPoolExecutor(4) as pool:
            result = list(pool.map(post, ["same@example.invalid"] * 2 + ["a@example.invalid", "b@example.invalid"]))
        self.assertEqual(len(self.sheet.rows), 4)
        self.assertEqual(sum(bool(x["already_registered"]) for x in result), 1)
        self.assertEqual(sorted(x["position"] for x in result if not x["already_registered"]), [1, 2, 3])

    def test_rate_limits(self):
        project.app.config.update(WAITLIST_RATE_LIMIT=2, ACCESS_RATE_LIMIT=1)
        self.addCleanup(lambda: project.app.config.update(WAITLIST_RATE_LIMIT=0, ACCESS_RATE_LIMIT=0))
        self.assertEqual(self.register().status_code, 200)
        self.assertEqual(self.register().status_code, 200)
        response = self.register()
        self.assertEqual(response.status_code, 429)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(self.client.get("/access/UNKNOWN").status_code, 404)
        self.assertEqual(self.client.get("/access/UNKNOWN").status_code, 429)

    def test_referrer_url_stores_host_not_path(self):
        self.register(ref="https://example.org/private?secret=123")
        self.assertEqual(self.sheet.rows[1][4], "example.org")


if __name__ == "__main__":
    unittest.main()
