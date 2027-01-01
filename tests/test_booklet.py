"""Tests for `agent3d picture --assembly`: the order of assembly as pictures."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from agent3d import Body, Instance, cad
from agent3d.cli import main
from agent3d.scene import Pair
from agent3d.visual import booklet, compose

# A pin in a holder between two posts of a base, with a badge glued on the base:
# holder and pin go in as one group. A core in a cup open sideways under plates. GAP too small in "tight".
MODEL = '''
from agent3d import Body, Operation, Scene, State, Step, cad
from agent3d.scene import Pair

def assemble(params):
    gap = params.get("gap", 1.0)  # between tight and nail
    petg = Body("petg", "printed", color="#3060c0")
    holder = cad.box(5, 25, 5, 25, 3, 13) - cad.box(10, 26, 10, 20, 6, 10)  # open to +X
    base = (cad.box(0, 40, 0, 40, 0, 2) + cad.box(1, 3, 8, 22, 2, 11)
            + cad.box(27, 30, 8, 22, 2, 11))
    shapes = dict(base=base, badge=cad.box(30, 38, 30, 38, 2, 3),
                  holder=holder, pin=cad.box(11, 24, 11, 19, 7, 9),
                  cup=cad.box(50, 90, 0, 40, 0, 20) - cad.box(55, 91, 5, 35, 5, 15),
                  core=cad.box(56, 85, 6, 34, 6, 14), tight=cad.box(100, 120, 0, 20, 0, 5),
                  nail=cad.box(120 + gap, 125, 0, 20, 0, 5))
    parts = tuple(cad.solid(n, s, petg) for n, s in shapes.items())
    scene = Scene("tower", parts, pairs=(
        Pair("badge", "base", "glued", "tape"),
        *(Pair(one, "cup", "held", "a jig") for one in ("base", "core", "tight", "nail", "holder"))))
    states = {"all": State("all", installed=tuple(shapes))}
    group = dict(state="all", group=("holder", "pin"), limit_mm3=0,
                 paths=[Operation("up", (Step("+Z", 40),))])
    return scene, states, {"group": group}


def load():
    return assemble({})
'''


class Order(unittest.TestCase):
    def test_reversed_groups_first_identical_parts_in_a_row_are_one(self):
        parts = [Instance(key, (x, x + size, 0, 2, 0, 2), body=Body("petg", "printed"))
                 for key, x, size in
                 (("a", 0, 2), ("b", 5, 2), ("c", 10, 2), ("long", 20, 9), ("d", 40, 2),
                  ("cup", 50, 5), ("pin", 60, 3))]
        taken = [(["a"], "-Z"), (["b"], "-Z"), (["c"], "+Z"), (["long"], "+Z"), (["d"], "+Z"),
                 (["cup", "pin"], "+Z")]
        steps = [dict(bodies=bodies, axis=axis, stroke_mm=50) for bodies, axis in taken]
        steps.append(dict(bodies=["pin"], axis="+X", stroke_mm=9, within=["cup", "pin"],
                          moves=[["+Z", 3], ["+X", 9]], snapped=[{}]))
        pairs = (Pair("d", "a", "held", "a magnet"), Pair("pin", "cup", "held", "a tie"))
        sequences = booklet.order(dict(steps=steps), parts, (), pairs)
        (group, start, inner), (product, _, outer) = sequences
        self.assertEqual((group, start, product), ("A", ["cup"], None))
        self.assertEqual((inner[0]["moves"], inner[0]["snapped"]), ([("+Z", 3), ("+X", 9)], True))
        self.assertEqual([step["bodies"] for step in outer],
                         [["cup", "pin"], ["d"], ["long"], ["c"], ["b", "a"]])
        self.assertEqual(outer[0]["puts"], "A")
        self.assertEqual([step["held"] for step in (*inner, *outer)],
                         [["a tie"], [], [], [], [], ["a magnet"]], "at the second of the two")

    def test_what_is_glued_is_said_with_why(self):
        pairs = (Pair("a", "c", "glued", "tape"), Pair("b", "c", "glued", "tape"),
                 Pair("d", "c", "slides", "rail"))
        self.assertEqual(booklet.glue(pairs, "abcd"), ["glued: a, b to c (tape)"])

    def test_wires_are_laid_by_hand_after_the_step_that_brings_their_last_end(self):
        solids = {key: cad.box(0, 10, 0, 10, z, z + 1) for z, key in enumerate(("in", "a", "lid"))}
        step = lambda key: dict(bodies=[key], moves=[("+Z", 9)])
        box = (1, 2, 1, 2, 1, 1.5)
        sequences = [("A", ["in"], [step("a")]), (None, ["base"], [dict(
            bodies=["in", "a"], moves=[("+Z", 9)]), step("lid")])]
        solids["base"] = cad.box(0, 10, 0, 10, -2, -1)
        wires = {"w": (("in", "a"), box), "v": ((None, None), box)}
        self.assertEqual(booklet._by_hand(wires, sequences, solids), [
            "lay by hand, not checked here: w (after step 1, before step 3), v"])

    def test_a_draft_names_what_never_came_off_apart_from_what_goes_in_as_one(self):
        sequences = [(None, ["body"], [dict(bodies=["hub", "tyre"], puts=None)])]
        self.assertEqual(booklet._held(["body", "hub", "tyre"], sequences),
                         ["NOT TAKEN APART, their order is not known: body",
                          "put in as one, not taken apart: hub + tyre"])


class Words(unittest.TestCase):
    def test_names_that_do_not_fit_are_listed_and_an_id_without_spaces_is_broken(self):
        listed, bodies = [], [f"b{n}" for n in range(10)]
        self.assertIn("and 2 more", booklet._names(bodies, "Step 1", listed))
        self.assertEqual(listed, ["Step 1: " + ", ".join(bodies)])
        lines = compose._wrapped("x" * 500, compose._font(25), 800).split("\n")
        self.assertGreater(len(lines), 1)
        self.assertEqual("".join(lines), "x" * 500)


class Pictures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        (cls.folder / "model3d.py").write_text(MODEL, encoding="utf-8")

    def run_command(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main([*args, "--project", str(self.folder), "--workers", "2"])
        return code, json.loads(out.getvalue())

    def show(self, name, *args):
        return self.run_command("picture", "--assembly", "--out", str(self.folder / name), *args)

    def test_only_a_product_that_the_last_ready_passed_is_drawn_the_group_first(self):
        code, out = self.show("all.pdf")
        self.assertEqual(code, 2, out)
        self.assertIn("is not checked", out["reason"])  # the order is not searched here
        self.assertEqual(self.run_command("disassemble")[0], 0)
        code, out = self.show("all.pdf")
        self.assertEqual(code, 2, out)
        self.assertIn("missing", out["ready"][0])
        self.assertTrue(out["next"][0].startswith("agent3d ready"), out)
        self.assertFalse((self.folder / "all.pdf").exists())
        self.assertEqual(self.run_command("ready")[0], 0)
        code, out = self.show("all.pdf")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["good_to_print"], out["steps"][0]["group"]), (True, "A"))
        self.assertIn(out["steps"][0]["bodies"], (["pin"], ["holder"]))
        self.assertIn("cup", next(step for step in out["steps"]
                                  if step["bodies"] == ["core"])["see_through"])
        data = (self.folder / "all.pdf").read_bytes()
        self.assertEqual(len(re.findall(rb"/Type /Page\b", data)), out["pages"])
        model = self.folder / "model3d.py"
        model.write_text(MODEL.replace("30, 38, 2, 3", "30, 37, 2, 3"), encoding="utf-8")
        self.addCleanup(model.write_text, MODEL, encoding="utf-8")
        self.run_command("disassemble")  # the new version's order, else it is not kept
        self.assertIn("outdated", self.show("all.pdf")[1]["ready"][0])

    def test_a_product_not_good_to_print_is_refused_or_drawn_as_a_draft(self):
        tight = ("--params", '{"gap": 0.05}')
        self.run_command("ready", *tight)  # kept for this build alone
        self.run_command("disassemble", *tight)
        code, out = self.show("no.pdf", *tight)
        self.assertEqual(code, 2, out)
        self.assertIn("findings", out["ready"][0])
        self.assertIn("tight", " ".join(out["short_gaps"]))
        self.assertRegex(out["next"][1], r"disassemble .*--state")
        self.assertFalse((self.folder / "no.pdf").exists())
        code, out = self.show("draft.pdf", "--draft", *tight)
        self.assertEqual((code, out["good_to_print"]), (0, False), out)
        self.assertTrue((self.folder / "draft.pdf").exists())
