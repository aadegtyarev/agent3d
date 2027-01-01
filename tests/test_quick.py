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
from agent3d.checks import runner
from agent3d.answer import Refusal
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
        self.assertEqual((code, "no finished ready of all states: all 3 bodies" in text), (0, True), text)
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


TWO = """
MATED = {("p", "q"): "1 mm press fit"}
def load():
    parts = (cad.solid("p", cad.box(0, 10, 0, 10, 0, 10)), cad.solid("q", cad.box(9, 19, 0, 10, 0, 10)),
             cad.solid("c", cad.box(50, 60, 0, 10, 0, 10)), cad.solid("d", cad.box(80, 90, 0, 10, 0, 10)))
    return Scene("t", parts), {"s1": State("s1", ("p", "q", "c"), mated=MATED), "s2": State("s2", ("c", "d"))}, {}
"""


class Unseen(unittest.TestCase):
    """What a change of a body's version does not show."""

    def quick(self, folder, *more):
        return json.loads(say("quick", "--project", str(folder), "--json", *more)[1])

    def edit(self, folder, old, new):
        (folder / "model3d.py").write_text((folder / "model3d.py").read_text().replace(old, new))

    def test_a_changed_state_is_seen_though_no_body_changed(self):
        folder = model_file(self, TWO)
        say("ready", "--project", str(folder), "--workers", "1")
        self.assertEqual(self.quick(folder)["findings"], [])
        self.edit(folder, 'mated=MATED', 'mated={}')  # the press fit is no longer said
        out = self.quick(folder)
        self.assertEqual((out["changed"], out["states_changed"]), ([], ["s1"]))
        self.assertEqual({row["source"] for row in out["findings"]}, {"overlaps"})

    def test_a_partial_ready_does_not_move_what_is_compared_with(self):
        folder = model_file(self, TWO)
        say("ready", "--project", str(folder), "--workers", "1")
        self.edit(folder, "cad.box(80, 90,", "cad.box(81, 91,")
        say("ready", "--project", str(folder), "--workers", "1", "--state", "s2")
        self.assertEqual(self.quick(folder)["changed"], ["d"])

    def test_printing_asks_about_the_printed_bodies_changed_in_any_state(self):
        folder = model_file(self, TWO.replace('cad.solid("d", cad.box(80, 90, 0, 10, 0, 10))',
                                              'cad.solid("d", cad.box(80, 90, 0, 10, 0, 10), Body(material="petg", made="printed"))'))
        say("ready", "--project", str(folder), "--workers", "1")
        self.edit(folder, "cad.box(0, 10,", "cad.box(0, 11,")  # p, in s1 only
        self.edit(folder, "cad.box(80, 90,", "cad.box(81, 91,")  # d, printed, in s2 only
        asked = []
        with mock.patch("agent3d.commands.printing.printing",
                        side_effect=lambda own: asked.append(own.body) or {"bodies": [], "problems": []}):
            out = self.quick(folder)
        self.assertEqual((asked, "printing" in out["ran"]), ([["d"]], True))

    def test_a_printing_edit_and_a_refused_check_are_not_nothing(self):
        folder = model_file(self, MODEL)
        say("ready", "--project", str(folder), "--workers", "1")
        self.edit(folder, 'Body(material="petg", made="printed")', 'Body(material="petg", made="printed", print_down="+X")')
        self.assertEqual(self.quick(folder)["changed"], ["a"])
        refused = Refusal(2, "no mesh")
        with mock.patch("agent3d.commands.ready.ask.thin", side_effect=refused):
            code, text = say("quick", "--project", str(folder))
        self.assertIn("not checked: thin (no mesh)", text)
        self.assertIn("nothing found in what ran", text)

    def test_a_way_that_was_changed_is_asked_though_no_body_changed(self):
        folder = model_file(self, WAY.replace("DIRECTION", "+Z"))
        say("ready", "--project", str(folder), "--workers", "1")
        self.assertEqual(self.quick(folder)["findings"], [])
        self.edit(folder, '"+Z"', '"+X"')
        out = self.quick(folder)
        self.assertEqual((out["changed"], [row["source"] for row in out["findings"]]), ([], ["ways"]))

    def test_the_next_quick_keeps_the_answers_of_the_last_one_and_says_when_agent3d_was_updated(self):
        folder = model_file(self, WAY.replace("DIRECTION", "+Z"))
        say("ready", "--project", str(folder), "--workers", "1")
        self.edit(folder, '"+Z"', '"+X"')
        first = self.quick(folder)
        with mock.patch("agent3d.checks.runner.run_requests", wraps=runner.run_requests) as asked:
            self.assertEqual(self.quick(folder)["findings"], first["findings"])
        self.assertEqual(asked.call_args.args[2], {})  # nothing asked again: the same model
        self.assertFalse(first["updated"])
        with mock.patch("agent3d.commands.quick.checks_hash", return_value="another"):
            self.assertIn("agent3d was updated since then", say("quick", "--project", str(folder))[1])


WAY = """
def load():
    parts = (cad.solid("a", cad.box(0, 10, 0, 10, 0, 10)), cad.solid("b", cad.box(12, 22, 0, 10, 0, 10)))
    go = Operation("out", (Step("DIRECTION", 30),))
    return Scene("t", parts), {"s": State("s", ("a", "b"))}, {"out": dict(
        state="s", group=("a",), limit_mm3=0, paths=[go])}
"""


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
            note.write_text(json.dumps(dict(pid=os.getpid(), started=forking._started(os.getpid()), command="agent3d ready --model robot --project p",
                                            cwd="/x", since=0, progress="paths judged: 3 of 9")))
            rows = json.loads(say("ps", "--json")[1])["rows"]
        self.assertEqual([(row["pid"], row["project"], row["model"], row["command"], row["progress"])
                          for row in rows], [(os.getpid(), "p", "robot", "ready --model robot --project p",
                                              "paths judged: 3 of 9")])
        self.assertGreater(rows[0]["memory_mb"], 0)


if __name__ == "__main__":
    unittest.main()
