"""The questions an agent asks (R-ASK-001 to 005, 009): init, load, overlaps, sweep, near,
section, holes, screws, thin, fit."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import agent3d
from agent3d import ask, cli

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
        self.assertTrue(text.startswith("a "), text)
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


# A plate 3 mm thick on a block with a blind hole of 6 mm, the screw through both.
SCREW = """plate = cad.box(0, 20, 0, 20, 0, 3) - Pos(10, 10, 0) * cad.cylinder(3.4, -1, 4)
    block = cad.box(0, 20, 0, 20, -12, 0) - Pos(10, 10, 0) * cad.cylinder(2.5, -6, 1)
    parts = (cad.solid("plate", plate), cad.solid("block", block))"""
SCREWS = """
SCREWS = (Screw("s", thread_mm=3, length_mm={length}, head_mm=(5.5, 2), at=(10, 10, 3), axis="-Z",
                through={{"plate": 3}}, into="block", tool_mm=(6, 60), state="s"),)
"""


class Hide(unittest.TestCase):
    def test_a_hidden_body_is_not_there_and_a_body_met_at_once_is_named(self):
        folder = project(self, SNAP)
        self.assertEqual(agent3d.overlaps(agent3d.without(agent3d.load(folder), ["b"])), [])
        self.assertEqual(say("overlaps", "--hide", "b", "--project", str(folder))[0], 0)
        code, text = say("sweep", "a", "--along", "+X", "--mm", "5", "--project", str(folder))
        self.assertIn("met at once: b; if they ride in the moving body, name them with it: "
                      "sweep a,b", text)


class Section(unittest.TestCase):
    def test_a_pin_in_its_hole_gives_a_hole_and_an_outer_loop_with_diameters(self):
        rows = agent3d.section(agent3d.load(project(self, PIN)), "Z=5", ["plate", "pin"])
        hole, = [row for row in rows if row["loop"] == "hole"]
        pin, = [row for row in rows if row["body"] == "pin"]
        plate, = [row for row in rows if row["body"] == "plate" and row["loop"] == "outer"]
        self.assertEqual((hole["d_mm"], pin["d_mm"], plate["d_mm"]), (6.0, 5.8, None))
        self.assertTrue(hole["range"].startswith("x 7.00..13.00"))

    def test_a_plane_that_cuts_nothing_says_so(self):
        code, text = say("section", "Z=50", "--project", str(project(self, PIN)))
        self.assertEqual((code, text.strip()), (0, "nothing is cut by this plane"))


class Holes(unittest.TestCase):
    def test_a_blind_hole_has_its_axis_diameter_and_depth_and_near_sorts(self):
        model = agent3d.load(project(self, SCREW))
        row, = agent3d.holes(model, "block", near=(10, 10, 0))
        self.assertEqual((row["d_mm"], row["depth_mm"], row["kind"], row["dist_mm"]),
                         (2.5, 6.0, "blind", 0.0))
        self.assertEqual(agent3d.holes(model, "plate")[0]["kind"], "through")
        self.assertEqual(agent3d.holes(model, "plate", under_mm=3), [])


class Screws(unittest.TestCase):
    def screws(self, length, *change):
        folder = project(self, SCREW.replace(*change) if change else SCREW)
        text = (folder / "model3d.py").read_text().replace(
            'Scene("t", parts,', 'Scene("t", parts, screws=SCREWS,')
        (folder / "model3d.py").write_text("from agent3d import Screw\n" + text
                                           + SCREWS.format(length=length))
        return ask.screws(agent3d.load(folder))

    def test_a_screw_that_fits_and_one_that_is_too_long(self):
        row, = self.screws(8)
        self.assertEqual((row["engaged_mm"], row["tip_mm"]), (5.0, 1.0))
        row, = self.screws(11)
        self.assertEqual((row["engaged_mm"], row["tip_mm"]), (6.0, -2.0))

    def test_a_fault_says_what_was_measured(self):
        row, = self.screws(11)
        self.assertEqual(row["faults"], ["hole 6 mm deep; the tip goes 2 mm past it"])
        row, = self.screws(8, "Pos(10, 10, 0) * cad.cylinder(2.5", "Pos(11.3, 10, 0) * cad.cylinder(2.5")
        self.assertEqual(row["faults"], ["nearest hole 1.3 mm off, at 11.3, 10, 0"])
        row, = self.screws(8, "cad.cylinder(2.5, -6, 1)", "cad.cylinder(4.0, -6, 1)")
        self.assertEqual(row["faults"], ["hole 4.0 mm for M3: clearance or insert"])

    def test_no_screw_says_how_to_declare_one(self):
        code, text = say("screws", "--project", str(project(self, SCREW)))
        self.assertIn("add Screw(...) to SCREWS", text)


class Thin(unittest.TestCase):
    def test_a_wall_under_the_limit_and_a_wall_round_a_hole(self):
        slab = 'parts = (cad.solid("slab", cad.box(0, 30, 0, 30, 0, 0.5)),)'
        row, = agent3d.thin(agent3d.load(project(self, slab)))
        self.assertEqual((row["body"], row["mm"]), ("slab", 0.5))
        neck = ('parts = (cad.solid("b", cad.box(0, 20, 0, 20, 0, 10) '
                '- Pos(1.9, 10, 0) * cad.cylinder(3, -1, 11)),)')
        rows = agent3d.thin(agent3d.load(project(self, neck)), "b")
        self.assertTrue(any(abs(row["mm"] - 0.4) < 0.02 for row in rows), rows)


    def test_a_sound_box_and_a_knife_edge_have_no_thin_wall(self):
        sound = ('import build123d as b\n'
                 '    shell = b.Box(40, 40, 20) - b.Pos(0, 0, 2) * b.Box(36, 36, 20)\n'
                 '    shell = b.fillet(shell.edges().filter_by(b.Axis.Z), 1.0)\n'
                 '    block = b.Box(20, 20, 10)\n'
                 '    block = b.chamfer(block.edges().filter_by(b.Plane.XY).group_by(b.Axis.Z)[-1], 1.0)\n'
                 '    parts = (cad.solid("shell", shell), cad.solid("block", b.Pos(50, 0, 0) * block))')
        self.assertEqual(agent3d.thin(agent3d.load(project(self, sound))), [])
        wedge = ('import build123d as b\n'
                 '    parts = (cad.solid("w", b.extrude(b.Polygon((0, 0), (10, 0), (10, 10), align=None), 30)),)')
        self.assertEqual(agent3d.thin(agent3d.load(project(self, wedge))), [])

    def test_a_small_nick_is_not_a_wall(self):
        nick = ('parts = (cad.solid("p", cad.box(0, 30, 0, 30, 0, 10) '
                '- Pos(15, 15, 0) * cad.cylinder(0.6, 0.3, 11)),)')
        self.assertEqual(agent3d.thin(agent3d.load(project(self, nick))), [])


class Fit(unittest.TestCase):
    def test_a_plug_meets_the_wall_where_the_opening_is_too_low(self):
        wall = ('parts = (cad.solid("wall", cad.box(0, 20, 0, 3, 0, 10) '
                '- cad.box(5, 15, -1, 4, 1.5, 7.5)),)')
        model = agent3d.load(project(self, wall))
        self.assertEqual(agent3d.fit(model, (10, 6.5, 5), (10, -20, 5), "+Y", 40)[0]["meets"], "wall")
        self.assertEqual(agent3d.fit(model, (10, 4.5, 5), (10, -20, 5), "+Y", 40), [])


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


CHECKS = {"width.py": '''"""A body is at least LIMIT wide in x."""
def check(model, limit="11"):
    return [{"what": f"{name} is {part.bounds[1] - part.bounds[0]:g} wide", "at": [1, 2, 3]}
            for name, part in model.bodies.items() if part.bounds[1] - part.bounds[0] < float(limit)]
''', "clean.py": "def check(model):\n    return []\n",
          "broken.py": "def check(model):\n    return model.nothing\n"}


def with_checks(test, parts, *names):
    folder = project(test, parts)
    (folder / "checks").mkdir()
    for name in names:
        (folder / "checks" / name).write_text(CHECKS[name])
    return folder


class Run(unittest.TestCase):
    def test_the_checks_are_listed_and_one_runs_with_its_arguments(self):
        folder = with_checks(self, APART, "width.py", "clean.py")
        code, text = say("run", "--project", str(folder))
        self.assertEqual(code, 0)
        self.assertIn("width", text)
        self.assertIn("A body is at least LIMIT wide in x.", text)
        self.assertEqual(say("run", "clean", "--project", str(folder))[0], 0)
        code, text = say("run", "width", "9", "--project", str(folder))
        self.assertEqual((code, text.strip()), (0, "width: nothing found"))
        code, text = say("run", "width", "10.5", "--project", str(folder))
        self.assertEqual(code, 3)
        self.assertIn("a is 10 wide at 1, 2, 3", text)

    def test_an_error_in_a_check_is_one_line_with_its_file(self):
        folder = with_checks(self, APART, "broken.py")
        code, text = say("run", "broken", "--project", str(folder))
        self.assertEqual((code, text.count("\n")), (3, 1))
        self.assertIn("broken.py line 2: AttributeError", text)

    def test_no_check_and_a_wrong_name(self):
        folder = project(self, APART)
        self.assertIn("no checks: write checks/NAME.py", say("run", "--project", str(folder))[1])
        self.assertEqual(say("run", "nope", "--project", str(folder), "--json")[0], 1)


class Ready(unittest.TestCase):
    def test_it_prints_findings_by_source_and_what_it_did_not_check(self):
        folder = with_checks(self, SNAP, "width.py", "clean.py")
        code, text = say("ready", "--project", str(folder))
        lines = text.strip().splitlines()
        self.assertEqual(code, 3)
        self.assertTrue(lines[0].startswith("overlaps: a / b: "), lines)
        self.assertEqual([line for line in lines if line.startswith("width: ")],
                         ["width: a is 10 wide at 1, 2, 3", "width: b is 10 wide at 1, 2, 3"])
        self.assertIn("ways (no ways declared)", lines[-1])
        self.assertIn("screws (none declared)", lines[-1])
        self.assertIn("printing (no body is made", lines[-1])

    def test_nothing_found_is_exit_0(self):
        code, text = say("ready", "--project", str(with_checks(self, APART, "clean.py")))
        self.assertEqual(code, 0)
        self.assertTrue(text.startswith("nothing found"), text)

    def test_a_check_of_the_project_is_run_and_its_error_is_a_finding(self):
        folder = with_checks(self, APART, "width.py", "broken.py")
        text = say("ready", "--project", str(folder))[1]
        self.assertIn("width: a is 10 wide at 1, 2, 3", text)
        self.assertIn("broken: broken.py line 2: AttributeError", text)
