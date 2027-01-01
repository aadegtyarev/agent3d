"""The hooks of the plugin (R-CLI-019): in a project with a model3d.py, a session and a sub-agent
are told to load the agent3d skill; elsewhere they say nothing. They decide nothing."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
import subprocess
import time
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def hook(event, cwd, cache=None):
    env = dict(os.environ, XDG_CACHE_HOME=str(cache)) if cache else None
    found = subprocess.run(["sh", str(ROOT / "hooks" / "rules.sh"), event], input=json.dumps(
        {"hook_event_name": event, "cwd": str(cwd), "session_id": "s"}), capture_output=True, text=True, check=True,
        env=env)
    return found.stdout


class Hooks(unittest.TestCase):
    def test_a_project_with_a_model_gets_the_line_and_another_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(hook("SubagentStart", folder), "")
            (Path(folder) / "concepts").mkdir()
            (Path(folder) / "concepts" / "model3d.py").write_text("")
            for event in ("SessionStart", "SubagentStart"):
                out = json.loads(hook(event, folder))["hookSpecificOutput"]
                self.assertEqual(out["hookEventName"], event)
                self.assertIn("load the agent3d skill", out["additionalContext"])
                self.assertNotIn("permissionDecision", out)

    def test_a_project_inside_a_hidden_folder_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder) / ".cache" / "work"
            project.mkdir(parents=True)
            (project / "model3d.py").write_text("")
            self.assertIn("agent3d skill", hook("SubagentStart", project))

    def test_a_model_in_a_hidden_folder_does_not_count(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / ".venv" / "x").mkdir(parents=True)
            (Path(folder) / ".venv" / "x" / "model3d.py").write_text("")
            self.assertEqual(hook("SessionStart", folder), "")

    def test_the_plugin_declares_its_events(self):
        events = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
        self.assertEqual(set(events), {"SessionStart", "SubagentStart", "UserPromptSubmit"})

    def test_when_the_person_writes_the_agent_is_told_how_the_heavy_run_goes(self):
        """R-CLI-023: the plan always; a run that goes, one killed without a word, none."""
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "cache"
            self.assertEqual(hook("UserPromptSubmit", folder, cache), "")  # not a model project
            (Path(folder) / "model3d.py").write_text("")
            alone = json.loads(hook("UserPromptSubmit", folder, cache))["hookSpecificOutput"]["additionalContext"]
            self.assertIn("short plan", alone)
            self.assertNotIn("agent3d run", alone)
            (cache / "agent3d").mkdir(parents=True)
            note = cache / "agent3d" / "heavy.holder"
            for pid, said in ((os.getpid(), "agent3d runs now"), (2 ** 22 + 7, "killed without a word")):
                note.write_text(json.dumps(dict(pid=pid, command="agent3d ready --model m", cwd=folder,
                                                since=time.time() - 35 * 60, progress="pairs judged: 664 of 665")))
                out = json.loads(hook("UserPromptSubmit", folder, cache))["hookSpecificOutput"]
                self.assertIn(said, out["additionalContext"])
                self.assertIn("pairs judged: 664 of 665", out["additionalContext"])
                self.assertNotIn("permissionDecision", out)
            self.assertIn("35 min", out["additionalContext"])


if __name__ == "__main__":
    unittest.main()
