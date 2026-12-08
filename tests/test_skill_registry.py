from __future__ import annotations

import json
import unittest

from nova.skills.registry import (
    SKILLS,
    SKILL_GUIDANCE,
    planner_manual,
    public_registry,
    skill_ids,
    validate_skill_call,
)


class SkillRegistryTests(unittest.TestCase):
    def test_every_skill_has_semantic_guidance(self):
        self.assertEqual(set(SKILLS), set(SKILL_GUIDANCE))
        for skill_id, guidance in SKILL_GUIDANCE.items():
            self.assertTrue(guidance.get("when_to_use"), skill_id)
            self.assertTrue(guidance.get("success_means"), skill_id)
            self.assertIsInstance(guidance.get("caveats"), list, skill_id)
            self.assertIsInstance(
                guidance.get("recommended_followup"),
                list,
                skill_id,
            )

    def test_public_registry_is_complete_machine_readable_manual(self):
        registry = public_registry()
        self.assertEqual(len(registry), len(SKILLS))
        required = {
            "id",
            "name",
            "description",
            "when_to_use",
            "args",
            "success_means",
            "caveats",
            "recommended_followup",
            "side_effect",
            "workflow",
            "internal",
        }
        for entry in registry:
            self.assertTrue(required.issubset(entry), entry["id"])

    def test_shutdown_semantics_do_not_claim_actual_power_off(self):
        by_id = {item["id"]: item for item in public_registry()}
        shutdown = by_id["pc_shutdown"]
        self.assertIn("종료 명령", shutdown["success_means"])
        self.assertTrue(
            any("실제로" in note and "꺼졌" in note for note in shutdown["caveats"])
        )
        self.assertTrue(
            any("wait_pc_offline" in note for note in shutdown["recommended_followup"])
        )

    def test_wake_semantics_require_state_check_for_dependent_followup(self):
        by_id = {item["id"]: item for item in public_registry()}
        wake = by_id["pc_wake"]
        self.assertIn("Wake-on-LAN", wake["success_means"])
        self.assertTrue(
            any("wait_pc_online" in note for note in wake["recommended_followup"])
        )

    def test_discord_does_not_prove_previous_step(self):
        by_id = {item["id"]: item for item in public_registry()}
        notify = by_id["discord_notify"]
        self.assertTrue(
            any("앞선 작업" in note for note in notify["caveats"])
        )

    def test_planner_manual_serializes_same_guidance(self):
        manual = json.loads(planner_manual(only_ids=["pc_shutdown", "discord_notify"]))
        self.assertEqual(
            [item["id"] for item in manual],
            ["pc_shutdown", "discord_notify"],
        )
        self.assertIn("success_means", manual[0])
        self.assertIn("recommended_followup", manual[0])

    def test_workflow_filter_only_returns_workflow_skills(self):
        ids = set(skill_ids(workflow_only=True))
        self.assertIn("pc_shutdown", ids)
        self.assertIn("discord_notify", ids)
        self.assertNotIn("pc_shutdown_schedule", ids)

    def test_argument_validator_still_enforces_schema(self):
        self.assertEqual(
            validate_skill_call("discord_notify", {"message": "테스트"}),
            {"message": "테스트"},
        )
        with self.assertRaises(ValueError):
            validate_skill_call("discord_notify", {"unexpected": True})


if __name__ == "__main__":
    unittest.main()
