import unittest

from nova.discord_bot import tree


class DiscordScheduleCommandTests(unittest.TestCase):
    def test_schedule_group_registered(self):
        commands = {command.name: command for command in tree.get_commands()}
        self.assertIn("schedule", commands)
        children = sorted(command.name for command in commands["schedule"].commands)
        self.assertEqual(children, ["add", "delete", "list", "toggle"])


if __name__ == "__main__":
    unittest.main()
