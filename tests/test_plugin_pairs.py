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
from types import SimpleNamespace
from unittest.mock import patch

from agent3d.commands import plugins
from tests.test_ask import say

# a/b and c/d are snaps; "near" is 3 mm from b (in reach of a/b, not of c/d), "far" 38 mm from it
MODEL = """from agent3d import *
from agent3d import cad

def load():
    parts = (cad.solid("a", cad.box(0, {aw}, 0, 10, 0, 10)), cad.solid("b", cad.box(12, 22, 0, 10, 0, 10)),
             cad.solid("c", cad.box(0, 10, 100, 110, 0, 10)), cad.solid("d", cad.box(12, 22, 100, 110, 0, 10)),
             cad.solid("near", cad.box({near}, {near} + 5, 0, 10, 0, 10)), cad.solid("far", cad.box({far}, {far} + 10, 0, 10, 0, 10)))
    pairs = (Pair("a", "b", "snaps", "a clip", params={{"least": {least}, **{extra}}}), Pair("c", "d", "snaps", "a clip"))
    return Scene("t", parts, pairs=pairs), {{"s": State("s", tuple(part.id for part in parts)),
                                           "elsewhere": State("elsewhere", ("near", "far"))}}, {{}}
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

    def test_a_plugin_of_the_whole_model_is_asked_every_time_and_reads_what_it_likes(self):
        self.write(least=11)
        (self.folder / "plugins" / "whole.py").write_text(
            'import os\n\ndef check(model):\n    os.mknod(os.path.join("%s", f"whole-{os.urandom(4).hex()}"))\n'
            '    far = next(one for one in model.scene.instances if one.id == "far")\n'
            '    return [f"far ends at {far.bounds[1]:g}"]\n' % self.calls)
        lines = lambda: [row["what"] for row in self.command("ready")[1]["findings"] if row["source"] == "whole"]
        self.assertEqual(lines(), ["far ends at 70"])
        self.asked()
        lines()
        self.assertTrue(any(file.name.startswith("whole-") for file in self.calls.iterdir()), "a repeat of ready")
        self.write(far=65, near=5)  # "far" is in no state of a pair: what the plugin reads of it is no key
        self.assertEqual(lines(), ["far ends at 75"])
        self.assertIn("whole", {name.split("-")[0] for name in [f.name for f in self.calls.iterdir()]})

    def test_the_wire_and_the_body_of_a_body_in_reach_are_in_the_key(self):
        part = lambda **more: SimpleNamespace(body=None, wire=more.get("wire"), bounds=(0, 1, 0, 1, 0, 1), shape=None, geometry=None)
        model = lambda wire: SimpleNamespace(bodies={"a": part(wire=wire)}, state=SimpleNamespace(
            power_w={}, max_c={}, name="s"), scene=None)
        with patch("agent3d.commands.plugins.runner.said", return_value="s"):
            self.assertNotEqual(plugins._setting(model("one"), ["a"]), plugins._setting(model("two"), ["a"]))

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

    def test_run_refuses_only_when_no_pair_of_the_kind_stands_in_any_state(self):
        self.write()
        model = self.folder / "model3d.py"
        model.write_text(model.read_text().replace('params={"least": 0, **{}}', "params={}"))
        self.assertEqual(self.command("run", "tally")[0], 0, "no params: the plugin's to say")
        plugin = self.folder / "plugins" / "tally.py"
        plugin.write_text(plugin.read_text().replace('KIND = "snaps"', 'KIND = "held"'))
        code, out = self.command("run", "tally")
        self.assertIn("no pair of the kind held stands in any state", out["reason"])

    def test_a_kind_that_is_no_pair_kind_is_refused_and_one_no_pair_has_is_said(self):
        self.write()
        plugin = self.folder / "plugins" / "tally.py"
        plugin.write_text(plugin.read_text().replace('KIND = "snaps"', 'KIND = "snapz"'))
        out = self.command("ready")[1]
        self.assertIn("KIND 'snapz'", out["reason"])
        self.assertIn("snaps", out["reason"])
        plugin.write_text(plugin.read_text().replace('KIND = "snapz"', 'KIND = "held"'))
        self.assertIn("plugin tally: no Pair of the kind held in the project", self.command("ready")[1]["not_checked"])

    def test_a_state_of_params_that_names_no_state_is_refused_naming_the_states(self):
        self.write(extra={"state": "ss"})
        out = self.command("ready")[1]
        self.assertIn("'ss'", out["reason"])
        self.assertIn("'s'", out["reason"])

    def test_quick_shows_a_kept_finding_it_is_not_asked_to_compute_again(self):
        self.write(least=9)
        self.command("ready")
        self.asked()
        for least, found, calls in ((11, True, ["a-b"]), (9.5, False, ["a-b"]), (11, True, [])):
            with self.subTest(least=least):
                self.write(least=least)
                out = self.command("quick")[1]
                self.assertEqual(any(row["source"] == "tally" for row in out["findings"]), found, out)
                self.assertEqual(self.asked(), calls)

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
