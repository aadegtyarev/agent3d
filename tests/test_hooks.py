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


def hook(event, cwd, cache=None, transcript=None):
    env = dict(os.environ, XDG_CACHE_HOME=str(cache)) if cache else None
    found = subprocess.run(["sh", str(ROOT / "hooks" / "rules.sh"), event], input=json.dumps(
        {"hook_event_name": event, "cwd": str(cwd), "session_id": "s", "transcript_path": str(transcript)}),
        capture_output=True, text=True, check=True, env=env)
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

    def test_a_model_three_folders_down_does_not_count(self):
        """A folder of many projects (the person's dev folder) is not a model project."""
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a" / "b" / "c").mkdir(parents=True)
            (Path(folder) / "a" / "b" / "c" / "model3d.py").write_text("")
            self.assertEqual(hook("SessionStart", folder), "")
            self.assertIn("agent3d", hook("SessionStart", Path(folder) / "a"))

    def test_a_model_in_a_hidden_folder_does_not_count(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / ".venv" / "x").mkdir(parents=True)
            (Path(folder) / ".venv" / "x" / "model3d.py").write_text("")
            self.assertEqual(hook("SessionStart", folder), "")

    def test_a_session_is_told_when_the_project_runs_an_older_agent3d(self):
        """R-CLI-026: older → the line says it and how to update; the same or no lock → nothing; a sub-agent never."""
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
        lock = '[[package]]\nname = "agent3d"\nversion = "{}"\nsource = {{ git = "x" }}\n'
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "model").mkdir()
            (Path(folder) / "model" / "model3d.py").write_text("")
            said = lambda event: json.loads(hook(event, folder))["hookSpecificOutput"]["additionalContext"]
            self.assertNotIn("runs agent3d", said("SessionStart"))  # no uv.lock
            (Path(folder) / "uv.lock").write_text(lock.format("0.3.1"))
            self.assertIn(f"The project runs agent3d 0.3.1 and {plugin} is out", said("SessionStart"))
            self.assertIn("uv lock --upgrade-package agent3d && uv sync", said("SessionStart"))
            self.assertNotIn("runs agent3d", said("SubagentStart"))
            (Path(folder) / "uv.lock").write_text(lock.format(plugin))
            self.assertNotIn("runs agent3d", said("SessionStart"))
            (Path(folder) / "uv.lock").write_text(lock.format("99.0.0"))  # a newer tool than the plugin
            self.assertNotIn("runs agent3d", said("SessionStart"))

    def test_the_plugin_declares_its_events(self):
        events = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
        self.assertEqual(set(events), {"SessionStart", "SubagentStart", "UserPromptSubmit"})

    def test_when_the_person_writes_the_agent_is_told_how_the_heavy_run_goes(self):
        """R-CLI-023: a run that goes, one killed without a word, none; a session that has not used agent3d
        hears nothing (other work in the same folder)."""
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "model3d.py").write_text("")
            cache = Path(folder) / "cache"
            other, modelling = Path(folder) / "other.jsonl", Path(folder) / "model.jsonl"
            other.write_text('{"message":{"content":[{"type":"tool_use","input":{"command":"make sharik"}}]}}\n')
            modelling.write_text('{"message":{"content":[{"type":"tool_use","input":{"command":"uv run agent3d quick"}}]}}\n')
            self.assertEqual(hook("UserPromptSubmit", folder, cache, modelling), "")
            (cache / "agent3d").mkdir(parents=True)
            note = cache / "agent3d" / "heavy.holder"
            for pid, said in ((os.getpid(), "agent3d runs now"), (2 ** 22 + 7, "killed without a word")):
                note.write_text(json.dumps(dict(pid=pid, command="agent3d ready --model m", cwd=folder,
                                                since=time.time() - 35 * 60, progress="pairs judged: 664 of 665")))
                self.assertEqual(hook("UserPromptSubmit", folder, cache, other), "")
                out = json.loads(hook("UserPromptSubmit", folder, cache, modelling))["hookSpecificOutput"]
                self.assertIn(said, out["additionalContext"])
                self.assertIn("pairs judged: 664 of 665", out["additionalContext"])
                self.assertNotIn("permissionDecision", out)
            self.assertIn("35 min", out["additionalContext"])


if __name__ == "__main__":
    unittest.main()
