from __future__ import annotations

import unittest
from unittest.mock import patch

from nova.command_registry import (
    COMMANDS,
    command_description,
    parse_slash_command,
    public_command_catalog,
)
from nova.services.shared_slash_command_service import (
    execute_shared_slash_command,
)


def _discord_command_paths() -> set[str]:
    from nova import discord_bot

    paths: set[str] = set()
    for command in discord_bot.tree.get_commands():
        children = getattr(command, "commands", None)
        if children:
            for child in children:
                paths.add(f"/{command.name} {child.name}")
        else:
            paths.add(f"/{command.name}")
    return paths


class CommandRegistryTests(unittest.TestCase):
    def test_registry_and_discord_tree_have_same_command_paths(self):
        registry_paths = {str(item["path"]) for item in COMMANDS}
        self.assertEqual(registry_paths, _discord_command_paths())

    def test_public_catalog_contains_web_palette_metadata(self):
        catalog = public_command_catalog()
        by_command = {item["command"]: item for item in catalog}

        self.assertIn("/skill", by_command)
        self.assertIn("/news", by_command)
        self.assertIn("/schedule add", by_command)
        self.assertEqual(by_command["/skill"]["badge"], "AGENT")
        self.assertTrue(by_command["/pc_shutdown"]["usage"].endswith("confirm"))

    def test_discord_descriptions_come_from_registry(self):
        from nova import discord_bot

        descriptions = {}
        for command in discord_bot.tree.get_commands():
            children = getattr(command, "commands", None)
            if children:
                for child in children:
                    descriptions[f"/{command.name} {child.name}"] = child.description
            else:
                descriptions[f"/{command.name}"] = command.description

        for path, description in descriptions.items():
            self.assertEqual(description, command_description(path))

    def test_parser_prefers_longest_schedule_subcommand(self):
        self.assertEqual(
            parse_slash_command("/schedule add 내일 7시에 컴퓨터 켜줘"),
            ("/schedule add", "내일 7시에 컴퓨터 켜줘"),
        )
        self.assertEqual(
            parse_slash_command("/pc_shutdown confirm"),
            ("/pc_shutdown", "confirm"),
        )

    def test_shared_status_command_uses_runtime_status_skill(self):
        with patch(
            "nova.services.shared_slash_command_service.execute_agent_tool",
            return_value={
                "skill": "runtime_status",
                "reply": "정상",
                "data": {"ok": True},
            },
        ) as execute:
            result = execute_shared_slash_command("/status", request_id="req-1")

        execute.assert_called_once_with("runtime_status", {})
        self.assertEqual(result["reply"], "정상")

    def test_web_shutdown_requires_explicit_confirmation(self):
        with patch(
            "nova.services.shared_slash_command_service.execute_agent_tool"
        ) as execute:
            result = execute_shared_slash_command("/pc_shutdown")

        execute.assert_not_called()
        self.assertFalse(result["data"]["confirmed"])


if __name__ == "__main__":
    unittest.main()
