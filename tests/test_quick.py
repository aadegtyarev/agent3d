"""`agent3d quick` (R-RUN-010), the time of the last heavy run (R-RUN-011) and `agent3d ps`
(R-RUN-012)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import contextlib
import io
import json
import os
import unittest
from unittest import mock

from agent3d import cli, forking
from tests.test_ask import model_file, say

MODEL = """
X = 30
def load():
    parts = (cad.solid("a", cad.box(0, 10, 0, 10, 0, 10), Body(material="petg", made="printed")),
             cad.solid("b", cad.box(X, X + 10, 0, 10, 0, 10)), cad.solid("c", cad.box(50, 60, 0, 10, 0, 10)))
    return Scene("t", parts), {"s": State("s", tuple(p.id for p in parts))}, {}
"""


class Quick(unittest.TestCase):
    def test_nothing_is_run_when_nothing_changed_and_only_the_changed_body_is_asked_after_an_edit(self):
        folder = model_file(self, MODEL)
        code, text = say("quick", "--project", str(folder))  # no ready kept: all bodies
        self.assertEqual((code, "no ready kept: all 3 bodies" in text), (0, True), text)
        say("ready", "--project", str(folder), "--workers", "1")
        code, text = say("quick", "--project", str(folder))
        self.assertEqual((code, "0 of 3 bodies changed" in text, "nothing was run" in text), (0, True, True), text)
        self.assertIn("agent3d ready", text)  # what it leaves, with the command
        (folder / "model3d.py").write_text((folder / "model3d.py").read_text().replace("X = 30", "X = 9"))
        code, text = say("quick", "--project", str(folder))
        self.assertEqual(code, 3, text)
        self.assertIn("1 of 3 bodies changed", text)
        self.assertIn("(b)", text)
        self.assertIn("a / b", text)
        self.assertNotIn("c", json.loads(say("quick", "--project", str(folder), "--json")[1])["changed"])

    def test_a_body_added_or_removed_is_a_change(self):
        folder = model_file(self, MODEL)
        say("ready", "--project", str(folder), "--workers", "1")
        (folder / "model3d.py").write_text((folder / "model3d.py").read_text().replace(', cad.solid("c"', ', cad.solid("d"'))
        out = json.loads(say("quick", "--project", str(folder), "--json")[1])
        self.assertEqual((out["changed"], out["removed"]), (["d"], ["c"]))


class HeavyRuns(unittest.TestCase):
    def test_a_heavy_command_says_how_long_the_last_one_took_and_ps_lists_the_run_that_holds_the_lock(self):
        folder = model_file(self, MODEL)
        for number in range(2):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                cli.main(["ready", "--project", str(folder), "--workers", "1"])
            self.assertEqual("agent3d: last ready of" in err.getvalue(), bool(number), err.getvalue())
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(folder)}):
            self.assertEqual(forking.running(), [])
            note = folder / "agent3d" / "heavy.holder"
            note.parent.mkdir()
            note.write_text(json.dumps(dict(pid=os.getpid(), command="agent3d ready --model kroha5 --project p",
                                            cwd="/x", since=0, progress="paths judged: 3 of 9")))
            rows = json.loads(say("ps", "--json")[1])["rows"]
        self.assertEqual([(row["pid"], row["project"], row["model"], row["command"], row["progress"])
                          for row in rows], [(os.getpid(), "p", "kroha5", "ready --model kroha5 --project p",
                                              "paths judged: 3 of 9")])
        self.assertGreater(rows[0]["memory_mb"], 0)


if __name__ == "__main__":
    unittest.main()
