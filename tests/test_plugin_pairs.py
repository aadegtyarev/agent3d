"""A plugin that judges declared pairs (`KIND`, `check_pair`): `ready` asks it for each pair in workers and
keeps the answers, `quick` asks for the touched pairs, `run` judges one pair or all (R-PLUG-001..005, AC-PLUG-002)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import shlex
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.test_ask import say

# a/b and c/d are snaps; "near" is 3 mm from b (in reach of a/b, not of c/d), "far" 38 mm from it
MODEL = """from agent3d import *
from agent3d import cad

def load():
    parts = (cad.solid("a", cad.box(0, {aw}, 0, 10, 0, 10)), cad.solid("b", cad.box(12, 22, 0, 10, 0, 10)),
             cad.solid("c", cad.box(0, 10, 100, 110, 0, 10)), cad.solid("d", cad.box(12, 22, 100, 110, 0, 10)),
             cad.solid("near", cad.box({near}, {near} + 5, 0, 10, 0, 10)), cad.solid("far", cad.box({far}, {far} + 10, 0, 10, 0, 10)))
    pairs = (Pair("a", "b", "snaps", "a clip", params={{"least": {least}, **{extra}}}), Pair("c", "d", "snaps", "a clip"))
    return Scene("t", parts, pairs=pairs), {{"s": State("s", tuple(part.id for part in parts))}}, {{}}
"""
# the calls are counted by files it makes (it runs in workers; `open` would make its code unfollowable)
PLUGIN = '''"""Says a body is narrow."""
import os
from dataclasses import astuple

KIND = "snaps"
REACH_MM = 5


def check_pair(model, pair, known):
    first, second = astuple(pair)[:2]  # (a global `part` of another project's model would make the code unfollowable)
    os.mknod(os.path.join("{calls}", f"{{first}}-{{second}}-{{os.getpid()}}"))
    {body}
    width = model.bodies[first].bounds[1]
    return [f"{{first}} is {{width:g}} wide, under {{least}}"] if width < least else []
'''
SOUND = 'least = pair.params.get("least", 0)\n    _ = {version}'
BROKEN = 'raise ValueError("it does not work")'


class Pairs(unittest.TestCase):
    def setUp(self):
        self.folder, self.calls = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [shutil.rmtree(folder, ignore_errors=True) for folder in (self.folder, self.calls)])
        self.knobs = dict(aw=10, near=25, far=60, least=0, extra={})

    def write(self, body=SOUND, version=1, **knobs):
        self.knobs.update(knobs)
        (self.folder / "model3d.py").write_text(MODEL.format(**self.knobs))
        (self.folder / "plugins").mkdir(exist_ok=True)
        (self.folder / "plugins" / "tally.py").write_text(
            PLUGIN.format(calls=self.calls, body=body.format(version=version)))

    def asked(self):
        """The pairs the plugin was called for since the last time."""
        names = sorted(file.name.rsplit("-", 1)[0] for file in self.calls.iterdir())
        for file in self.calls.iterdir():
            file.unlink()
        return names

    def command(self, *words):
        code, text = say(words[0], "--project", str(self.folder), "--json", *words[1:])
        return code, json.loads(text)

    def test_a_repeat_calls_nothing_and_an_edit_calls_the_pairs_it_touches(self):
        self.write(least=11)
        code, out = self.command("ready")
        self.assertEqual((self.asked(), code), (["a-b", "c-d"], 3))
        line = next(row for row in out["findings"] if row["source"] == "tally")
        self.assertEqual(line["what"], "a / b: a is 10 wide, under 11")
        self.assertEqual(shlex.split(line["check"])[-5:], ["tally", "a", "b", "--state", "s"])
        self.assertEqual(self.command("ready")[0], 3)
        self.assertEqual(self.asked(), [], "a repeat of ready")
        for what, edit, calls in (("a body of the pair", dict(aw=10.5), ["a-b"]),
                                  ("a body in reach", dict(near=26), ["a-b"]),
                                  ("the params", dict(least=12), ["a-b"]),
                                  ("a body further away", dict(far=61), [])):
            with self.subTest(what):
                self.write(**edit)
                self.command("ready")
                self.assertEqual(self.asked(), calls)
        self.write(version=2)
        self.command("ready")
        self.assertEqual((self.asked()), ["a-b", "c-d"], "the code of the plugin")

    def test_a_plugin_of_the_whole_model_is_asked_again_when_the_declarations_change(self):
        self.write(least=11)
        (self.folder / "plugins" / "whole.py").write_text(
            'def check(model):\n    return [f"least is {model.scene.pairs[0].params[\'least\']}"]\n')
        lines = lambda: [row["what"] for row in self.command("ready")[1]["findings"] if row["source"] == "whole"]
        self.assertEqual(lines(), ["least is 11"])
        self.write(least=12)
        self.assertEqual(lines(), ["least is 12"])

    def test_the_params_of_a_pair_are_a_change_quick_sees(self):
        self.write(least=11)
        self.command("ready")
        self.write(least=12)
        self.assertEqual(self.command("quick")[1]["changed"], ["a", "b"])

    def test_a_worker_that_dies_is_an_unknown_line_of_its_pair(self):
        self.write("os._exit(3)\n    least = 0")
        code, out = self.command("run", "tally")
        self.assertEqual(out.get("findings"), ["a / b: unknown: its worker died (out of memory?)",
                                           "c / d: unknown: its worker died (out of memory?)"])

    def test_a_plugin_that_cannot_be_followed_is_named_under_not_checked(self):
        self.write('least = getattr(pair, "params").get("least", 0)')
        out = self.command("ready")[1]
        self.assertTrue(any(line.startswith("answers of plugin tally not kept (it uses getattr") for line in out["not_checked"]),
                        out["not_checked"])

    def test_what_the_tool_reads_of_a_plugin_without_running_it_is_a_literal(self):
        self.write()
        plugin = self.folder / "plugins" / "tally.py"
        plugin.write_text(plugin.read_text().replace("REACH_MM = 5", "REACH_MM = 2 * 3"))
        code, out = self.command("run", "tally")
        self.assertIn("REACH_MM", out["reason"])
        plugin.write_text(plugin.read_text().replace("REACH_MM = 2 * 3", "REACH_MM = 5").replace('KIND = "snaps"', 'KIND: str = "snaps"'))
        self.assertEqual(self.command("run", "tally")[0], 0)

    def test_run_says_when_no_pair_declares_params(self):
        self.write()
        model = self.folder / "model3d.py"
        model.write_text(model.read_text().replace('params={"least": 0, **{}}', "params={}"))
        code, out = self.command("run", "tally")
        self.assertIn("declares params for tally", out["reason"])

    def test_a_state_that_is_no_name_is_refused_when_the_model_is_read(self):
        self.write(extra={"state": 3})
        self.assertIn("state is a state's name", self.command("ready")[1]["reason"])

    def test_a_pair_past_the_timeout_is_one_unknown_line_and_is_not_kept(self):
        self.write("while True:\n        pass\n    least = 0  # {version}")
        code, text = say("run", "--project", str(self.folder), "--timeout", "1", "--json", "tally")
        self.assertEqual(json.loads(text)["findings"], ["a / b: unknown: no answer in 1 s (--timeout)",
                                                        "c / d: unknown: no answer in 1 s (--timeout)"])

    def test_params_state_limits_a_pair_to_its_states(self):
        self.write(least=11, extra={"state": ("elsewhere", "s")})
        self.command("ready")
        self.assertEqual(self.asked(), ["a-b", "c-d"])
        self.write(extra={"state": "elsewhere"})
        out = self.command("ready")[1]
        self.assertEqual([row for row in out["findings"] if row["source"] == "tally"], [])
        self.assertEqual(self.asked(), [], "c / d is kept and a / b is not asked in the state s")

    def test_a_failing_plugin_is_one_line_per_pair_and_is_called_again(self):
        self.write(BROKEN)
        code, out = self.command("ready")
        lines = [row["what"] for row in out["findings"] if row["source"] == "tally"]
        self.assertEqual(sorted(line[:6] for line in lines), ["a / b:", "c / d:"], lines)
        self.assertTrue(all("ValueError: it does not work" in line for line in lines), lines)
        self.assertEqual(self.asked(), ["a-b", "c-d"])
        self.command("ready")
        self.assertEqual(self.asked(), ["a-b", "c-d"])

    def test_quick_calls_the_pairs_of_the_bodies_that_changed(self):
        self.write(least=11)
        self.command("ready")
        self.asked()
        for what, edit, calls in (("a body further away", dict(far=61), []), ("a body of the pair", dict(aw=10.5), ["a-b"]),
                                  ("a body in reach", dict(near=26), ["a-b"]), ("the params", dict(least=12), ["a-b"]),
                                  ("a body moved out of reach", dict(near=40), ["a-b"])):
            with self.subTest(what):
                self.write(**edit)
                self.command("quick")
                self.assertEqual(self.asked(), calls)

    def test_run_judges_every_pair_or_one_and_a_param_given_replaces_that_of_the_pair(self):
        self.write(least=11)
        code, out = self.command("run", "tally")
        self.assertEqual((code, out["findings"]), (3, ["a / b: a is 10 wide, under 11"]))
        self.assertEqual(self.asked(), ["a-b", "c-d"])
        code, out = self.command("run", "tally", "a", "b", "--least=9")
        self.assertEqual((code, out["findings"]), (0, []))
        self.assertEqual(self.asked(), ["a-b"])
        code, out = self.command("run", "tally", "a", "b", "--state", "s", "--least=10.5")
        self.assertEqual((code, len(out["findings"])), (3, 1))
        code, out = self.command("run", "tally", "a", "c")  # no such pair: refused
        self.assertIn("no pair a / c", out["reason"])

    def test_params_of_a_wrong_kind_are_refused_when_the_model_is_read(self):
        self.write(least="[1]")
        code, out = self.command("ready")
        self.assertNotEqual(code, 0)
        self.assertIn("Pair params", out["reason"])
