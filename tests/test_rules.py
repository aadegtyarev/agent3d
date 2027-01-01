"""`agent3d rules` (R-CLI-019): one text of rules for agents, kept in the project's AGENTS.md with
the version of the tool; `quick` and `ready` say when it is missing or older."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest

from agent3d.commands import rules
from tests.test_ask import model_file, say

ONE = """
def load():
    return Scene("t", (cad.solid("a", cad.box(0, 10, 0, 10, 0, 10)),)), {"s": State("s", ("a",))}, {}
"""


class Rules(unittest.TestCase):
    def test_written_once_in_place_of_an_older_block_and_the_rest_stays(self):
        folder = model_file(self, ONE)
        (folder / "AGENTS.md").write_text("# Ours\n\nkeep this\n")
        self.assertIn("missing", rules.stale(folder))
        say("rules", "--write", "--project", str(folder))
        self.assertIsNone(rules.stale(folder))
        text = (folder / "AGENTS.md").read_text()
        (folder / "AGENTS.md").write_text(text.replace(f"rules {rules._version()} -->", "rules 0.0.1 -->") + "\nafter\n")
        self.assertIn("of 0.0.1", rules.stale(folder))
        say("rules", "--write", "--project", str(folder))
        text = (folder / "AGENTS.md").read_text()
        self.assertEqual((text.count("<!-- agent3d rules "), text.startswith("# Ours\n\nkeep this\n"), "after" in text),
                         (1, True, True))

    def test_the_nearest_agents_file_up_to_the_repository_root(self):
        folder = model_file(self, ONE)
        (folder / "robot").mkdir()
        (folder / ".git").mkdir()
        self.assertEqual(rules.agent_file(folder / "robot"), folder / "AGENTS.md")
        (folder / "CLAUDE.md").write_text("x")
        self.assertEqual(rules.agent_file(folder / "robot"), folder / "CLAUDE.md")
        (folder / "robot" / "AGENTS.md").write_text("x")
        self.assertEqual(rules.agent_file(folder / "robot"), folder / "robot" / "AGENTS.md")

    def test_quick_and_ready_end_with_the_line_until_it_is_written(self):
        folder = model_file(self, ONE)
        for command in ("quick", "ready"):
            with self.subTest(command):
                self.assertIn("rules --write", say(command, "--project", str(folder), "--workers", "1")[1].splitlines()[-1])
        say("rules", "--write", "--project", str(folder))
        self.assertNotIn("rules --write", say("quick", "--project", str(folder))[1])


if __name__ == "__main__":
    unittest.main()
