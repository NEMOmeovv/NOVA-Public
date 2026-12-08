"""ATLAS view migration regressions; no real credentials are changed."""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from nova.main import app


class AtlasUiTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()

    def test_atlas_view_requires_login(self):
        response = self.client.get("/atlas", follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/")

    def test_atlas_api_requires_login(self):
        for endpoint in (
            "/api/atlas/overview",
            "/api/atlas/catalog",
            "/api/atlas/connections",
            "/api/atlas/connections/llm-provider",
        ):
            with self.subTest(endpoint=endpoint):
                response = self.client.get(endpoint)
                self.assertEqual(response.status_code, 401)

    def test_view_is_separate_and_existing_nova_dashboard_remains(self):
        with patch("nova.controllers.page_controller.current_user", return_value={"id": 1}):
            atlas = self.client.get("/atlas")
            nova = self.client.get("/")
        self.assertEqual(atlas.status_code, 200)
        self.assertIn('id="atlasOverviewTab"', atlas.text)
        self.assertIn('id="apiSettingsTab"', atlas.text)
        self.assertIn('id="codexKeyStatus"', atlas.text)
        self.assertIn('id="geminiModelSelect"', atlas.text)
        self.assertIn('id="geminiReasoningSelect"', atlas.text)
        self.assertIn('id="codexModelSelect"', atlas.text)
        self.assertIn('id="codexReasoningSelect"', atlas.text)
        self.assertIn('class="api-key-actions provider-action-row provider-action-row-4"', atlas.text)
        self.assertIn('class="api-key-actions provider-action-row provider-action-row-3"', atlas.text)
        self.assertIn('data-test-api-key="codex"', atlas.text)
        self.assertIn('id="androidControlTab"', atlas.text)
        self.assertIn('href="/lucid"', atlas.text)
        self.assertIn('href="/"', atlas.text)
        self.assertEqual(nova.status_code, 200)
        self.assertIn('href="/atlas"', nova.text)
        self.assertNotIn('id="apiSettingsTab"', nova.text)
        self.assertNotIn('id="androidControlTab"', nova.text)
        self.assertIn('id="devicesTab"', nova.text)

    def test_connection_catalog_has_no_secrets(self):
        with patch("nova.controllers.atlas_controller.require_user", return_value=None), \
             patch("nova.controllers.api_key_controller.require_user", return_value=None), \
             patch(
                 "nova.controllers.atlas_controller.provider_status",
                 return_value={
                     "gemini": {"configured": False},
                     "codex": {
                         "installed": True,
                         "authenticated": True,
                         "version": "codex-cli test",
                         "login_method": "ChatGPT",
                     },
                 },
             ):
            catalog = self.client.get("/api/atlas/catalog")
            overview = self.client.get("/api/atlas/overview")
            connections = self.client.get("/api/atlas/connections")
        self.assertEqual(catalog.status_code, 200)
        self.assertEqual(overview.status_code, 200)
        self.assertEqual(connections.status_code, 200)
        ids = {item["id"] for item in catalog.json()["tools"]}
        self.assertTrue({"weather", "air_quality", "exchange_rate", "naver", "gemini", "codex", "mcp", "artemis"} <= ids)
        self.assertEqual(overview.json()["repository"]["integration"], "compatibility_layer")
        self.assertTrue(all(
            item["stage"] in {"configured", "needs_key", "integration", "planned", "research"}
            for item in catalog.json()["tools"]
        ))
        self.assertTrue(all(
            isinstance(connections.json()[key], bool)
            for key in ("weather", "air_quality", "exchange_rate", "naver", "gemini")
        ))

    def test_existing_legacy_api_endpoints_still_exist(self):
        paths = app.openapi()["paths"]
        self.assertIn("/api/api-keys/config", paths)
        self.assertIn("/api/api-keys/status", paths)
        self.assertIn("/api/atlas/connections/config", paths)


if __name__ == "__main__":
    unittest.main()
