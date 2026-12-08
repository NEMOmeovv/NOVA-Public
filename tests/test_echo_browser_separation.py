"""ECHO browser runtime ownership boundary regression tests."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from nova.main import app


class EchoBrowserSeparationTests(unittest.TestCase):
    def test_nova_no_longer_exposes_browser_api(self):
        paths = app.openapi()["paths"]
        self.assertFalse(
            any(path.startswith("/api/browser") for path in paths),
            paths,
        )

    def test_nova_page_no_longer_embeds_browser_workspace(self):
        client = TestClient(app)
        try:
            with patch(
                "nova.controllers.page_controller.current_user",
                return_value={"id": 1},
            ):
                response = client.get("/")
            self.assertEqual(response.status_code, 200)
            self.assertNotIn('id="browserTabButton"', response.text)
            self.assertNotIn('id="browserTab"', response.text)
            self.assertNotIn("/static/js/browser_workspace.js", response.text)
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
