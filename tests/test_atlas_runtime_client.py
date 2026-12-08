"""NOVA does not execute ATLAS actions; integration is status only."""
import unittest
from unittest.mock import patch

from nova.services import atlas_runtime_client


class AtlasRuntimeClientTests(unittest.TestCase):
    def test_accepts_only_read_only_paths(self):
        with self.assertRaises(ValueError):
            atlas_runtime_client.query("/v1/execute")

    def test_offline_fails_closed(self):
        with patch.object(atlas_runtime_client, "query", side_effect=OSError("offline")):
            state = atlas_runtime_client.status()
        self.assertFalse(state["connected"])
        self.assertFalse(state["execution_enabled"])

    def test_valid_service_only(self):
        with patch.object(atlas_runtime_client, "query", return_value={
            "service": "something_else", "execution_enabled": True,
        }):
            result = atlas_runtime_client.status()
        self.assertFalse(result["connected"])
        self.assertFalse(result["execution_enabled"])

    def test_status_does_not_invent_execution(self):
        response = {
            "service": "atlas", "version": "0.3.0",
            "execution_enabled": False,
        }
        with patch.object(atlas_runtime_client, "query", return_value=response):
            state = atlas_runtime_client.status()
        self.assertTrue(state["connected"])
        self.assertFalse(state["execution_enabled"])


if __name__ == "__main__":
    unittest.main()
