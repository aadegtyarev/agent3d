"""The questions an agent asks (R-ASK-001 to 005): init, load, overlaps, sweep, near."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import agent3d
from agent3d import cli

MODEL = """
from agent3d import *
from agent3d import cad
from build123d import Pos

def load():
    {parts}
    return Scene("t", parts, pairs=({pairs})), {{"s": State("s", tuple(p.id for p in parts))}}, {{}}
"""

# A tray with a rib on its way, 20 mm off its front edge.
RIB = """parts = (cad.solid("tray", cad.box(0, 20, 0, 40, 0, 5)),
             cad.solid("rib", cad.box(5, 10, 60, 62, 0, 8)),
             cad.solid("far", cad.box(50, 60, 0, 10, 0, 5)))"""
# A pin 0.15 mm off the middle of its hole: it cuts the plate.
PIN = """hole = cad.cylinder(6, -1, 11)
    plate = cad.box(0, 20, 0, 20, 0, 10) - Pos(10, 10, 0) * hole
    parts = (cad.solid("plate", plate), cad.solid("pin", Pos(10.15, 10, 0) * cad.cylinder(5.8, 0, 10)))"""
APART = """parts = (cad.solid("a", cad.box(0, 10, 0, 10, 0, 10)),
             cad.solid("b", cad.box(13, 23, 0, 10, 0, 10)),
             cad.solid("c", cad.box(100, 110, 0, 10, 0, 10)))"""
SNAP = """parts = (cad.solid("a", cad.box(0, 10, 0, 10, 0, 10)),
             cad.solid("b", cad.box(9, 19, 0, 10, 0, 10)))"""


def project(test, parts, pairs=""):
    folder = Path(tempfile.mkdtemp())
    test.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
    (folder / "model3d.py").write_text(MODEL.format(parts=parts, pairs=pairs))
    return folder


def say(*words):
    """(exit code, stdout) of a command."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main([*words, "--text"] if "--json" not in words else list(words))
    return code, out.getvalue()


class Load(unittest.TestCase):
    def test_a_body_has_its_solid_its_triangles_and_its_bounds_and_they_are_kept(self):
        folder = project(self, RIB)
        model = agent3d.load(folder)
        tray = model.bodies["tray"]
        self.assertEqual((tray.bounds, round(tray.shape.volume), round(tray.mesh.volume())),
                         ((0, 20, 0, 40, 0, 5), 4000, 4000))
        self.assertEqual(len(list((folder / ".cache" / "meshes").glob("*.npz"))), 3)
        self.assertEqual(round(agent3d.load(folder).bodies["rib"].mesh.volume()), 80)


class Overlaps(unittest.TestCase):
    def test_a_pin_off_centre_says_what_moves_it_free(self):
        row, = agent3d.overlaps(agent3d.load(project(self, PIN)))
        self.assertEqual((row["a"], row["b"]), ("plate", "pin"))
        self.assertGreater(row["mm3"], 1)
        self.assertEqual(row["clears"].split()[:3], ["move", "pin", "-X"])
        self.assertIsNone(row["declared"])

    def test_a_declared_pair_is_marked_and_stays_in_the_list(self):
        folder = project(self, SNAP, 'Pair("a", "b", "snaps", "a clip"),')
        row, = agent3d.overlaps(agent3d.load(folder))
        self.assertEqual((row["mm3"], row["declared"]), (100, "snaps: a clip"))

    def test_the_text_is_short_and_the_json_has_the_rows(self):
        folder = project(self, SNAP)
        code, text = say("overlaps", "--project", str(folder))
        self.assertEqual(code, 0)
        self.assertTrue(text.startswith("rows:"), text)
        self.assertLessEqual(len(text.splitlines()), 20)
        self.assertEqual(json.loads(say("overlaps", "--project", str(folder), "--json")[1])
                         ["rows"][0]["mm3"], 100)


class Sweep(unittest.TestCase):
    def test_the_rib_is_met_at_its_mm_and_its_place(self):
        model = agent3d.load(project(self, RIB))
        row, = agent3d.sweep(model, ["tray"], "+Y", 50)
        self.assertEqual((row["body"], row["meets"]), ("tray", "rib"))
        self.assertAlmostEqual(row["mm"], 20, delta=0.3)
        self.assertGreater(row["mm3_at_end"], row["mm3"])
        self.assertAlmostEqual(row["at"][1], 60, delta=0.5)

    def test_a_body_that_is_only_a_box_is_swept_too(self):
        boxes = 'parts = (Instance("a", (0, 10, 0, 10, 0, 10)), Instance("b", (20, 30, 0, 10, 0, 10)))'
        row, = agent3d.sweep(agent3d.load(project(self, boxes)), ["a"], "+X", 20)
        self.assertEqual((row["meets"], row["mm3_at_end"]), ("b", 1000))
        self.assertAlmostEqual(row["mm"], 10, delta=0.3)

    def test_nothing_in_the_way_says_so(self):
        folder = project(self, RIB)
        code, text = say("sweep", "tray", "--along", "+Y", "--mm", "10", "--project", str(folder))
        self.assertEqual((code, text.strip()), (0, "free: no contact in 10.0 mm"))

    def test_a_start_back_is_counted_from_there_and_a_dash_goes_with_the_way(self):
        folder = project(self, RIB)
        code, text = say("sweep", "tray", "--along", "+Y", "--mm", "50", "--from-mm", "10",
                         "--project", str(folder), "--json")
        row, = json.loads(text)["rows"]
        self.assertEqual((code, row["meets"]), (0, "rib"))
        self.assertAlmostEqual(row["mm"], 30, delta=0.3)
        code, text = say("sweep", "tray", "--along", "-Y", "--mm", "50", "--project", str(folder))
        self.assertEqual((code, text.strip()), (0, "free: no contact in 50.0 mm"))


class Near(unittest.TestCase):
    def test_two_bodies_3_mm_apart(self):
        model = agent3d.load(project(self, APART))
        row, = agent3d.near(model)
        self.assertEqual((row["a"], row["b"], row["gap_mm"]), ("a", "b", 3.0))
        self.assertEqual((row["a_at"][0], row["b_at"][0]), (10, 13))
        self.assertEqual(agent3d.near(model, under=2), [])

    def test_a_named_pair_is_answered_at_any_distance(self):
        row, = agent3d.near(agent3d.load(project(self, APART)), "a", "c")
        self.assertEqual(row["gap_mm"], 90)


class Init(unittest.TestCase):
    def test_a_model_of_the_step_files_runs_and_is_not_overwritten(self):
        from build123d import Box, export_step
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        (folder / "bodies").mkdir()
        for name in ("lid", "tray"):
            export_step(Box(10, 10, 10), str(folder / "bodies" / f"{name}.step"))
        code, text = say("init", "--project", str(folder))
        self.assertEqual(code, 0, text)
        self.assertEqual(list(agent3d.load(folder).bodies), ["lid", "tray"])
        self.assertEqual(say("init", "--project", str(folder))[0], 2)
        self.assertEqual((folder / "model3d.py").read_text().count("# check"), 2)


if __name__ == "__main__":
    unittest.main()
