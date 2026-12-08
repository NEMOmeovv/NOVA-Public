"""OpenMausBot connector regression tests; no real endpoint is called."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from nova.main import app
from nova.services import mausbot_connection as connector


class MausBotConnectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        directory = Path(self.tmp.name)
        self.patches = [
            patch.object(connector, "SECRETS", directory),
            patch.object(connector, "_CONFIG", directory / "mausbot.json"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_disabled_by_default(self):
        status = connector.public_status()
        self.assertFalse(status["configured"])
        self.assertFalse(status["enabled"])
        self.assertEqual(connector.probe()["state"], "disabled")

    def test_accepts_only_fixed_local_ports(self):
        invalid = [
            "https://example.com",
            "http://localhost:8799",
            "http://127.0.0.1:1234",
            "http://127.0.0.1:8799/another",
            "http://127.0.0.1:8799@evil.test",
        ]
        for address in invalid:
            with self.subTest(address=address):
                with self.assertRaises(connector.MausBotConfigError):
                    connector.configure(endpoint=address, enabled=False)

    def test_cannot_enable_without_session(self):
        with self.assertRaises(connector.MausBotConfigError):
            connector.configure(endpoint="http://127.0.0.1:8799", enabled=True)

    def test_secret_is_not_exposed_or_committed(self):
        token = "private-pairing-session"
        info = connector.configure(endpoint="http://127.0.0.1:18799", token=token, enabled=True)
        self.assertEqual(info["endpoint"], "http://127.0.0.1:18799")
        self.assertNotIn(token, json.dumps(info))
        self.assertNotIn(token, json.dumps(connector.connection_blueprint()))
        self.assertEqual(connector._CONFIG.stat().st_mode & 0o777, 0o600)
        info = connector.configure(endpoint="http://127.0.0.1:18799", enabled=False, token="")
        self.assertFalse(info["configured"])
        self.assertFalse(info["enabled"])

    def test_health_detects_only_expected_app(self):
        connector.configure(endpoint="http://127.0.0.1:8799", enabled=True, token="test-token")

        class FakeResponse:
            status = 200
            def __init__(self, payload):
                self.data = json.dumps(payload).encode()
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, limit): return self.data[:limit]

        with patch("nova.services.mausbot_connection.urllib.request.build_opener") as build:
            build.return_value.open.return_value = FakeResponse({"app": "openmausbot"})
            self.assertEqual(connector.probe()["state"], "health_ok")
            build.return_value.open.return_value = FakeResponse({"app": "other"})
            self.assertEqual(connector.probe()["state"], "unexpected_service")

    def test_api_requires_login(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/api/atlas/mausbot").status_code, 401)
            self.assertEqual(client.post("/api/atlas/mausbot/probe").status_code, 401)

    def test_api_contract_and_staged_catalog(self):
        with patch("nova.controllers.atlas_controller.require_user", return_value=None):
            with TestClient(app) as client:
                first = client.get("/api/atlas/mausbot")
                self.assertEqual(first.status_code, 200)
                update = client.post("/api/atlas/mausbot", json={
                    "endpoint": "http://127.0.0.1:8799",
                    "enabled": True,
                    "token": "paired-client-token",
                })
                self.assertEqual(update.status_code, 200)
                self.assertTrue(update.json()["enabled"])
                catalog = client.get("/api/atlas/catalog")
                item = next(i for i in catalog.json()["tools"] if i["id"] == "mausbot")
                self.assertEqual(item["stage"], "integration")


if __name__ == "__main__":
    unittest.main()
