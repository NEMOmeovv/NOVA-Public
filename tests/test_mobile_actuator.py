"""NOVA Android actuator queue regression tests."""
import secrets
import unittest

from nova.services import mobile_actuator_service as svc


class MobileActuatorTests(unittest.TestCase):
    def setUp(self):
        with svc._lock:
            svc._devices.clear()
            svc._jobs.clear()
            svc._queues.clear()
        self.device_id = secrets.token_hex(16)
        self.token = secrets.token_hex(32)

    def heartbeat(self, enabled=True, accessibility=True):
        return svc.heartbeat(self.device_id, self.token, enabled, accessibility)

    def test_initial_state_denies_commands(self):
        with self.assertRaises(svc.ActuatorError):
            svc.submit(self.device_id, "back")

    def test_enabled_device_needs_accessibility(self):
        self.heartbeat(enabled=True, accessibility=False)
        with self.assertRaises(svc.ActuatorError):
            svc.submit(self.device_id, "home")

    def test_end_to_end_approval_flow(self):
        self.heartbeat()
        job = svc.submit(self.device_id, "back")
        polled = svc.poll(self.device_id, self.token)
        self.assertEqual(polled["id"], job["id"])
        self.assertEqual(svc.result(job["id"])["status"], "awaiting_confirmation")
        self.assertEqual(
            svc.complete(self.device_id, self.token, job["id"], "completed")["status"],
            "completed",
        )
        self.assertIsNone(svc.poll(self.device_id, self.token))

    def test_disable_cancels_queued_and_delivered(self):
        self.heartbeat()
        a = svc.submit(self.device_id, "back")
        b = svc.submit(self.device_id, "home")
        svc.poll(self.device_id, self.token)
        self.heartbeat(enabled=False)
        self.assertEqual(svc.result(a["id"])["status"], "cancelled")
        self.assertEqual(svc.result(b["id"])["status"], "cancelled")
        with self.assertRaises(svc.ActuatorError):
            svc.submit(self.device_id, "back")

    def test_token_verification(self):
        self.heartbeat()
        with self.assertRaises(svc.ActuatorError):
            svc.poll(self.device_id, secrets.token_hex(32))
        with self.assertRaises(svc.ActuatorError):
            svc.heartbeat(self.device_id, secrets.token_hex(32), True, True)

    def test_unrecognized_action_denied(self):
        self.heartbeat()
        for action in ["tap", "type", "shell", "delete", "send_sms"]:
            with self.assertRaises(svc.ActuatorError):
                svc.submit(self.device_id, action)

    def test_device_can_reject(self):
        self.heartbeat()
        job = svc.submit(self.device_id, "home")
        svc.poll(self.device_id, self.token)
        self.assertEqual(
            svc.complete(self.device_id, self.token, job["id"], "rejected")["status"],
            "rejected",
        )
        with self.assertRaises(svc.ActuatorError):
            svc.complete(self.device_id, self.token, job["id"], "completed")

    def test_secret_not_in_listing(self):
        self.heartbeat()
        self.assertNotIn(self.token, str(svc.devices()))


if __name__ == "__main__":
    unittest.main()
