"""Raspberry Pi system status metrics."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from nova.skills import system_status


class SystemStatusTests(unittest.TestCase):
    def tearDown(self):
        system_status._CPU_SAMPLE = None

    def test_cpu_percent_uses_proc_stat_delta(self):
        system_status._CPU_SAMPLE = None
        with (
            patch(
                "nova.skills.system_status._cpu_times",
                side_effect=[(1000, 400), (1100, 420)],
            ),
            patch("nova.skills.system_status.time.sleep"),
        ):
            value = system_status._cpu_used_percent()

        self.assertEqual(value, 80.0)

    def test_system_status_exposes_cpu_and_load(self):
        with (
            patch(
                "nova.skills.system_status._cpu_used_percent",
                return_value=23.4,
            ),
            patch(
                "nova.skills.system_status._memory",
                return_value=(8.0, 4.0),
            ),
            patch("nova.skills.system_status.shutil.disk_usage") as disk_usage,
            patch(
                "nova.skills.system_status.os.getloadavg",
                return_value=(0.5, 0.4, 0.3),
            ),
            patch("nova.skills.system_status.Path.exists", return_value=False),
            patch(
                "nova.skills.system_status.Path.read_text",
                return_value="3600.0 0.0",
            ),
        ):
            disk_usage.return_value = type(
                "Usage",
                (),
                {"used": 25, "total": 100},
            )()
            data = system_status.get_system_status()

        self.assertEqual(data["cpu_used_percent"], 23.4)
        self.assertEqual(data["load_average"], [0.5, 0.4, 0.3])
        self.assertEqual(data["disk_used_percent"], 25.0)
        self.assertEqual(data["uptime_hours"], 1.0)


if __name__ == "__main__":
    unittest.main()
