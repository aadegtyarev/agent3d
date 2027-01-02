"""`agent3d origin`: the line of the project that made the face at a point."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent3d import build
from tests.test_interface import run

MODEL = '''
from pathlib import Path

from build123d import Axis, Cylinder, Plane, Pos, Solid, fillet

from agent3d import Body, Scene, State, cad
from agent3d.build import build


def _slab():
    slab = cad.box(0, 40, 0, 20, 0, 10)  # BASE
    slab = slab - cad.drill((10, 10, -1), (10, 10, 11), 4)  # CUT
    slab = slab + cad.box(40, 50, 0, 20, 0, 5)  # FUSE
    return fillet(slab.edges().filter_by(Axis.Z).sort_by(Axis.X)[0], radius=3)  # FILLET


def _tooled():
    base = Solid.make_box(40, 20, 10)  # SOLID
    return base - Pos(10, 10, 5) * Cylinder(3, 20)  # POS


def load():
    slab, tooled = build({"slab": _slab, "tooled": _tooled}).values()
    bodies = (cad.solid("slab", slab, Body(material="petg", made="printed")),
              cad.solid("copy", slab.moved(Pos(100, 0, 0)), Body(material="petg", made="printed")),
              cad.solid("tooled", tooled, Body(material="petg", made="printed")),
              cad.solid("turned", tooled.rotate(Axis.Z, 90), Body(material="petg", made="printed")),
              cad.solid("mirrored", tooled.mirror(Plane.YZ), Body(material="petg", made="printed")),
              cad.solid("stepped", cad.cad.import_step(Path(__file__).with_name("a.step")),
                        Body(material="petg", made="printed")))
    return Scene("origin", bodies), {"all": State("all", ("slab", "copy", "tooled", "turned", "mirrored", "stepped"))}, {}
'''


class Origin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.path = Path(cls.folder.name)
        (cls.path / "model3d.py").write_text(MODEL)
        from build123d import Box, export_step
        export_step(Box(5, 5, 5), str(cls.path / "a.step"))
        cls.line = {word: number for number, text in enumerate(MODEL.splitlines(), 1)
                    for word in ("BASE", "CUT", "FUSE", "FILLET", "SOLID", "POS") if f"# {word}" in text}

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def ask(self, body, x, y, z):
        done = run(self.path, ["origin", body, *map(str, (x, y, z))])
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def ops(self, answer):
        return [(step["op"], step["line"]) for step in answer["chain"]]

    def test_the_wall_of_a_hole_is_the_cut_and_then_its_tool(self):
        answer = self.ask("slab", 12, 10, 5)
        self.assertEqual(self.ops(answer), [("cut", self.line["CUT"]), ("make_cylinder", self.line["CUT"])])
        self.assertEqual(answer["chain"][0]["role"], "the tool")
        self.assertEqual(answer["chain"][0]["file"], "model3d.py")
        self.assertEqual(answer["chain"][0]["function"], "_slab")
        self.assertIsNone(answer["unknown"])

    def test_a_tool_moved_by_pos_is_followed_to_its_cylinder(self):
        for body, point in (("tooled", (13, 10, 5)), ("turned", (-10, 13, 5)), ("mirrored", (-13, 10, 5))):
            with self.subTest(body):
                self.assertEqual(self.ops(self.ask(body, *point)),
                                 [("cut", self.line["POS"]), ("Cylinder", self.line["POS"])])

    def test_a_point_inside_a_solid_is_measured_from_its_faces(self):
        answer = self.ask("tooled", 25, 10, 5)
        self.assertEqual((answer["off_mm"], answer["chain"]), (5.0, []))

    def test_the_end_of_an_added_body_is_the_fuse_and_its_box(self):
        self.assertEqual(self.ops(self.ask("slab", 50, 10, 2)),
                         [("fuse", self.line["FUSE"]), ("Box", self.line["FUSE"])])

    def test_a_face_nothing_cut_is_the_box_it_came_from(self):
        self.assertEqual(self.ops(self.ask("slab", 20, 0, 5)), [("Box", self.line["BASE"])])

    def test_a_fillet_face_is_made_by_the_fillet_itself(self):
        step, = self.ask("slab", 0.88, 0.88, 5)["chain"]
        self.assertEqual((step["op"], step["line"], step["role"]), ("fillet", self.line["FILLET"], None))
        self.assertLess(step["distance_mm"], 1)

    def test_a_moved_copy_is_followed_back_to_the_same_line(self):
        self.assertEqual(self.ops(self.ask("copy", 112, 10, 5)), self.ops(self.ask("slab", 12, 10, 5)))

    def test_a_point_off_the_body_says_how_far(self):
        answer = self.ask("slab", 20, 10, 5)
        self.assertEqual(answer["chain"], [])
        self.assertIn("5.00 mm from the surface of slab", answer["unknown"])

    def test_a_point_a_little_off_is_taken_to_the_surface(self):
        answer = self.ask("slab", 20, 0.1, 5)  # 0.1 mm in from the face y = 0
        self.assertEqual((answer["off_mm"], answer["taken"]), (0.1, [20.0, 0.0, 5.0]))
        self.assertEqual(self.ops(answer), [("Box", self.line["BASE"])])

    def test_a_shape_read_from_step_is_unknown(self):
        answer = self.ask("stepped", 2.5, 0, 2.5)
        self.assertEqual(answer["chain"], [])
        self.assertIn("STEP", answer["unknown"])

    def test_the_text_names_the_line(self):
        done = run(self.path, ["origin", "slab", "12", "10", "5", "--text"])
        self.assertIn(f"\u2190 model3d.py:{self.line['CUT']} _slab() (cut: the face of the tool)", done.stdout)

    def built(self, *words):
        """How many parts a run of the command built (not read from the cache)."""
        with patch("agent3d.build._run", wraps=build._run) as spy:
            run(self.path, list(words))
        return sum(len(call.args[0]) for call in spy.call_args_list)

    def test_the_cache_of_parts_is_read_before_and_after(self):
        shutil.rmtree(self.path / ".cache", ignore_errors=True)
        self.assertEqual(self.built("list"), 2)
        self.assertEqual(self.built("list"), 0)
        self.assertEqual(self.built("origin", "slab", "12", "10", "5"), 1)  # the part, built again, once
        self.assertEqual(self.built("list"), 0)  # and not kept: the cache is as it was


WIRED = '''
from agent3d import Body, Scene, State, cad


def load():
    petg = Body(material="petg", made="printed")
    base = cad.solid("base", cad.box(0, 20, 0, 20, 0, 10), petg)  # BASE
    top = cad.solid("top", cad.box(30, 50, 0, 20, 0, 10), petg)
    lead = cad.wire("lead", [(20, 10, 5), (30, 10, 5)], ("base", "top"), diameter_mm=2, bend_mm=2)
    return Scene("wired", (base, top, lead)), {"assembled": State("assembled", ("base", "top"))}, {}
'''


class Wired(unittest.TestCase):
    def test_a_state_that_leaves_the_wires_out_is_taken_as_the_other_commands_take_it(self):
        with tempfile.TemporaryDirectory() as folder:  # issue 69: the wires had no place in the state
            (Path(folder) / "model3d.py").write_text(WIRED)
            done = run(folder, ["origin", "--state", "assembled", "base", "20", "10", "5"])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        line = next(number for number, text in enumerate(WIRED.splitlines(), 1) if "# BASE" in text)
        self.assertIn(line, [step["line"] for step in json.loads(done.stdout)["chain"]])


class Hints(unittest.TestCase):
    def test_a_finding_with_a_point_ends_with_the_command_and_keeps_its_fingerprint(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        faults = Path(__file__).parent / "faults"
        shutil.copytree(faults, folder.name, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".cache", "__pycache__"))
        done = run(folder.name, ["ready", "--model", "wall_too_thin.bad", "--workers", "1"])
        row, = json.loads(done.stdout)["findings"]
        self.assertEqual(row["check"], "agent3d thin --model wall_too_thin.bad wall")  # one command
        self.assertEqual(row["origin"], "agent3d origin --model wall_too_thin.bad wall 9.67 21.58 0.5")
        self.assertEqual(row["keys"], ["thin|wall|"])  # a fingerprint of the words of the line only
