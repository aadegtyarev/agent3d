"""The questions an agent asks (R-ASK-001 to 005, 009): init, load, overlaps, sweep, near,
section, holes, screws, thin, fit."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

import agent3d
from agent3d import ask, cli, fastening

MODEL = """
from agent3d import *
from agent3d import cad
from build123d import Pos, Rot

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
APART_LOOSE = """
PAIRS = ()
def load():
    parts = (cad.solid("a", cad.box(0, 10, 0, 10, 0, 100)), cad.solid("b", cad.box(20, 30, 0, 10, 0, 10), Body(made="bought")),
             cad.solid("c", cad.box(40, 50, 0, 10, 0, 10)))
    return Scene("t", parts, pairs=PAIRS), {"s": State("s", ("a", "b", "c"))}, {}
"""
ONE = """parts = (cad.solid("a", cad.box(0, 10, 0, 10, 0, 10)),)"""
SNAP = """parts = (cad.solid("a", cad.box(0, 10, 0, 10, 0, 10)),
             cad.solid("b", cad.box(9, 19, 0, 10, 0, 10)))"""


# A plate 1 mm thick going +Y: a rib 1 mm thick 29 mm ahead, a wall 79 mm ahead.
THIN = """parts = (cad.solid("plate", cad.box(0, 20, 0, 1, 0, 20)),
             cad.solid("rib", cad.box(0, 20, 30, 31, 0, 20)),
             cad.solid("wall", cad.box(0, 20, 80, 90, 0, 20)),
             cad.solid("frame", cad.box(40, 60, 30, 31, 0, 20) + cad.box(40, 60, 80, 90, 0, 20)),
             cad.solid("plate2", cad.box(40, 60, 0, 1, 0, 20)))"""
# A tray that lies on a bar from the start, and a frame of that bar and a rib 20 mm ahead.
RUBBED = """parts = (cad.solid("tray", cad.box(0, 20, 0, 40, 0, 5)),
             cad.solid("bar", cad.box(0, 20, 10, 14, 4, 8)),
             cad.solid("frame", cad.box(0, 20, 10, 14, 4, 8) + cad.box(0, 20, 60, 61, 0, 8)))"""
# A tray with an opening 10 mm wide in x, and a switch 9.6 wide in it, the middle of the opening at 10.
TRAY = "tray = cad.box(0, 20, 0, 20, 0, 10) - cad.box(5, 15, -1, 21, -1, 11)"
SWITCH = '    parts = (cad.solid("tray", tray), cad.solid("switch", cad.box({x0}, {x1}, 2, 18, 0, 10)))'
STATES = """
def load():
    parts = (cad.solid("a", cad.box(0, 10, 0, 10, 0, 10)), cad.solid("b", cad.box(5, 15, 0, 10, 0, 10)))
    return Scene("t", parts), {"both": State("both", ("a", "b")),
                               "alone": State("alone", ("a",), absent={"b": "not fitted"})}, {}
"""


def project(test, parts, pairs=""):
    folder = Path(tempfile.mkdtemp())
    test.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
    (folder / "model3d.py").write_text(MODEL.format(parts=parts, pairs=pairs))
    return folder


def say(*words):
    """(exit code, stdout) of a command."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main(list(words) if "--json" in words else [words[0], "--text", *words[1:]])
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


    def test_the_cache_is_rebuilt_when_bad_and_stale_files_go(self):
        folder = project(self, RIB)
        agent3d.load(folder)
        meshes = folder / ".cache" / "meshes"
        old = meshes / "stale.npz"
        old.write_bytes(b"old")
        os.utime(old, (time.time() - 10 * 86400,) * 2)
        for file in meshes.glob("[!s]*.npz"):
            file.write_bytes(b"not a zip")
        self.assertEqual(round(agent3d.load(folder).bodies["rib"].mesh.volume()), 80)
        self.assertEqual(sorted(file.suffix for file in meshes.iterdir()), [".npz"] * 3)

    def test_the_states_choose_the_bodies_and_a_state_that_is_not_there_is_refused(self):
        folder = project(self, "")
        (folder / "model3d.py").write_text("from agent3d import *\nfrom agent3d import cad\n" + STATES)
        self.assertEqual(list(agent3d.load(folder, state="alone").bodies), ["a"])
        code, text = say("overlaps", "--project", str(folder))  # two states: it names them
        self.assertEqual((code, json.loads(say("overlaps", "--project", str(folder), "--json")[1])["states"]),
                         (2, ["alone", "both"]))
        self.assertEqual(len(agent3d.overlaps(agent3d.load(folder, state="both"))), 1)
        self.assertEqual(say("overlaps", "--state", "nosuch", "--project", str(folder))[0], 1)

    def test_a_build_that_is_not_there_is_refused_not_ignored(self):
        folder = project(self, RIB)
        self.assertEqual(say("overlaps", "--variant", "nosuch", "--project", str(folder))[0], 1)
        self.assertEqual(say("sweep", "tray", "--along", "+Y", "--mm", "9", "--params", "{}", "--variant",
                             "nosuch", "--project", str(folder))[0], 1)

    def test_the_bodies_are_those_of_the_project_screws_included(self):
        folder = project(self, SCREW)
        text = (folder / "model3d.py").read_text().replace('Scene("t", parts,', 'Scene("t", parts, screws=SCREWS,')
        (folder / "model3d.py").write_text("from agent3d import Screw\n" + text + SCREWS.format(length=8))
        read = agent3d.project.read(agent3d.project.open_project(folder))[0]
        self.assertEqual(set(agent3d.load(folder).bodies), {one.id for one in read.instances})
        self.assertGreater(len(read.instances), 2)


class Overlaps(unittest.TestCase):
    def test_a_pin_off_centre_says_what_moves_it_free(self):
        row, = agent3d.overlaps(agent3d.load(project(self, PIN)))
        self.assertEqual((row["a"], row["b"]), ("plate", "pin"))
        self.assertGreater(row["mm3"], 1)
        self.assertEqual(row["clears"].split()[:3], ["move", "pin", "-X"])
        self.assertIsNone(row["declared"])

    def switch(self, x0, x1):
        row, = agent3d.overlaps(agent3d.load(project(self, TRAY + "\n" + SWITCH.format(x0=x0, x1=x1))))
        return row["clears"]

    def test_a_switch_off_centre_in_its_opening_says_what_centres_it(self):
        self.assertEqual(self.switch(6.1, 15.7), "move switch -X 0.7 mm (0.9 centres)")

    def test_a_body_that_overlaps_one_side_only_and_a_fit_on_both_sides(self):
        row, = agent3d.overlaps(agent3d.load(project(self, """parts = (cad.solid("wall", cad.box(0, 5, 0, 20, 0, 10)),
             cad.solid("switch", cad.box(4.2, 8, 2, 18, 0, 10)))""")))
        self.assertEqual(row["clears"], "move switch +X 0.8 mm")
        self.assertIsNone(self.switch(4.8, 15.2))

    def test_a_declared_pair_is_marked_and_stays_in_the_list(self):
        folder = project(self, SNAP, 'Pair("a", "b", "snaps", "a clip"),')
        row, = agent3d.overlaps(agent3d.load(folder))
        self.assertEqual((row["mm3"], row["declared"]), (100, "snaps: a clip"))

    def test_what_could_not_be_told_is_a_row_that_says_so(self):
        model = agent3d.load(project(self, SNAP))
        row = ask._overlap(model, dict(bodies=["a", "b"], reason="CAD error"))
        self.assertEqual((row["a"], row["mm3"], row["unknown"], row["declared"]),
                         ("a", None, "CAD error", None))

    def test_the_text_stays_in_20_lines_of_100_columns_whatever_the_names(self):
        names = [f"a_body_with_a_name_that_is_very_long_{n}" for n in range(8)]
        parts = ", ".join(f'cad.solid("{name}", cad.box(0, 10, 0, 10, 0, 10))' for name in names)
        code, text = say("overlaps", "--project", str(project(self, f"parts = ({parts},)")))
        self.assertEqual(code, 0)
        self.assertLessEqual(len(text.splitlines()), 20)
        self.assertLessEqual(max(map(len, text.splitlines())), 100)

    def test_without_a_flag_the_answer_is_text(self):
        folder = project(self, SNAP)
        done = subprocess.run([sys.executable, "-c", "import sys; from agent3d import cli; "
                               "sys.exit(cli.main(sys.argv[1:]))", "overlaps", "--project", str(folder)],
                              capture_output=True, text=True)
        self.assertTrue(done.stdout.startswith("a "), done.stdout)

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
        self.assertGreater(row["mm3_at_end"], row["mm3_1mm_on"])
        self.assertAlmostEqual(row["at"][1], 60, delta=0.5)

    def test_a_body_that_is_only_a_box_is_swept_too(self):
        boxes = 'parts = (Instance("a", (0, 10, 0, 10, 0, 10)), Instance("b", (20, 30, 0, 10, 0, 10)))'
        row, = agent3d.sweep(agent3d.load(project(self, boxes)), ["a"], "+X", 20)
        self.assertEqual((row["meets"], row["mm3_at_end"]), ("b", 1000))
        self.assertAlmostEqual(row["mm"], 10, delta=0.3)

    def test_a_thin_rib_before_a_far_wall_is_the_first_contact_and_a_vector_goes(self):
        model = agent3d.load(project(self, THIN))
        rows = {row["meets"]: row for row in agent3d.sweep(model, ["plate"], "+Y", 90)}
        self.assertAlmostEqual(rows["rib"]["mm"], 29, delta=0.25)
        self.assertAlmostEqual(rows["wall"]["mm"], 79, delta=0.25)
        row, = agent3d.sweep(model, ["plate2"], (0, 1, 0), 90)
        self.assertEqual(row["meets"], "frame")
        self.assertAlmostEqual(row["mm"], 29, delta=0.25)
        self.assertEqual(say("sweep", "plate2", "--along", "0,1,0", "--mm", "90", "--project",
                             str(project(self, THIN)))[0], 0)

    def test_a_body_overlapping_from_the_start_is_at_0_and_one_that_then_meets_a_rib_is_that(self):
        model = agent3d.load(project(self, RUBBED))
        rows = {row["meets"]: row for row in agent3d.sweep(model, ["tray"], "+Y", 50)}
        self.assertEqual((rows["bar"]["mm"], rows["bar"]["mm3_1mm_on"]), (0, 80))
        self.assertAlmostEqual(rows["frame"]["mm"], 20, delta=0.25)
        rows = {row["meets"]: row for row in agent3d.sweep(model, ["tray"], "+Y", 50, 10)}
        self.assertAlmostEqual(rows["frame"]["mm"], 30, delta=0.25)

    def test_the_met_at_once_line_leaves_out_what_overlapped_from_the_start(self):
        text = say("sweep", "tray", "--along", "+Y", "--mm", "50", "--project",
                   str(project(self, RUBBED)))[1]
        self.assertIn("overlap from the start, nothing new: bar", text)
        self.assertNotIn("met at once", text)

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

    def test_a_name_that_is_not_there_is_not_found(self):
        folder = str(project(self, APART))
        self.assertEqual(say("near", "a", "nosuch", "--project", folder)[0], 1)
        self.assertEqual(say("near", "nosuch", "--project", folder)[0], 1)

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


SCREWS2 = """
SCREWS = SCREWS + (Screw("s2", thread_mm=3, length_mm=8, head_mm=(5.5, 2), at=(60, 10, 3), axis="-Z",
                         through={"plate2": 3}, into="block2", tool_mm=(6, 60), state="s"),)
"""


class Hide(unittest.TestCase):
    def test_a_hidden_body_is_not_there_and_a_body_met_at_once_is_named(self):
        folder = project(self, SNAP)
        self.assertEqual(agent3d.overlaps(agent3d.without(agent3d.load(folder), ["b"])), [])
        self.assertEqual(say("overlaps", "--hide", "b", "--project", str(folder))[0], 0)
        near = project(self, """parts = (cad.solid("tray", cad.box(0, 20, 0, 20, 0, 10)),
             cad.solid("chip", cad.box(20.5, 20.9, 5, 10, 2, 5)),
             cad.solid("wall", cad.box(21.2, 25, -5, 40, -5, 20)))""")
        code, text = say("sweep", "tray", "--along", "+X", "--mm", "5", "--project", str(near))
        self.assertIn("ride in tray? met within 1 mm, inside its bounds: chip", text)
        self.assertIn("sweep tray,NAME", text)
        self.assertNotIn("wall,", text)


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
        self.assertEqual(row["faults"], ["hole 4.0 mm for M3: clearance or insert; an insert is drawn as the body the screw goes into "
                                       '(Body(made="bought", thread=True))'])

    def test_a_thin_wall_round_the_thread_is_a_fault_and_a_thick_boss_and_an_insert_are_not(self):
        row, = self.screws(8)
        self.assertIsNone(row["wall_mm"])
        row, = self.screws(8, "cad.box(0, 20, 0, 20, -12, 0)", "cad.box(8.15, 11.85, 8.15, 11.85, -12, 0)")
        self.assertEqual(row["wall_mm"], 0.6)
        self.assertRegex(row["faults"][0], r"^wall 0\.60 mm beside the thread at .*: the screw splits it$")
        boss = "cad.box(8.15, 11.85, 8.15, 11.85, -12, 0)"
        for made in ("Body(thread=True)", 'Body(made="bought")', 'Body(made="machined")'):
            folder = project(self, SCREW.replace("cad.box(0, 20, 0, 20, -12, 0)", boss)
                             .replace('cad.solid("block", block)', f'cad.solid("block", block, {made})'))
            text = (folder / "model3d.py").read_text().replace('Scene("t", parts,', 'Scene("t", parts, screws=SCREWS,')
            (folder / "model3d.py").write_text("from agent3d import Screw\n" + text + SCREWS.format(length=8))
            row, = ask.screws(agent3d.load(folder))
            self.assertIsNone(row["wall_mm"], made)

    def test_a_counterbore_the_thread_does_not_reach_is_not_a_wall_of_it(self):
        row, = self.screws(8, "cad.box(0, 20, 0, 20, -12, 0)",
                           "(cad.box(7.9, 12.1, 7.9, 12.1, -12, 0) - Pos(10, 10, 0) * cad.cylinder(3.5, -0.5, 1))")
        self.assertEqual((row["wall_mm"], row["faults"]), (0.85, []))

    def rows_computed(self, folder, block2):
        """The screws whose rows were computed, of two screws on two far pairs; block2 is the second holder."""
        text = SCREW.replace('cad.solid("block", block))', 'cad.solid("block", block),\n'
                             '             cad.solid("plate2", Pos(50, 0, 0) * plate), cad.solid("block2", ' + block2 + "))")
        text = MODEL.format(parts=text, pairs="").replace('Scene("t", parts,', 'Scene("t", parts, screws=SCREWS,')
        (folder / "model3d.py").write_text("from agent3d import Screw\n" + text + SCREWS.format(length=8) + SCREWS2)
        with patch.object(ask, "_screw_row", wraps=ask._screw_row) as row:
            ask.screws(agent3d.load(folder))
        return sorted(call.args[1].id for call in row.call_args_list)

    def test_a_repeat_computes_no_screw_again_and_an_edit_only_the_screws_that_name_the_body(self):
        folder = project(self, SCREW)
        block2 = "Pos(50, 0, 0) * block"
        self.assertEqual(self.rows_computed(folder, block2), ["s", "s2"])
        self.assertEqual(self.rows_computed(folder, block2), [])  # the same bodies, the same rows
        self.assertEqual(self.rows_computed(folder, "Pos(50, 0, 0) * (block - cad.box(0, 1, 0, 1, -12, -10))"), ["s2"])

    def test_a_holder_left_out_of_the_state_is_met_no_more_by_a_kept_row(self):
        folder = project(self, SCREW)
        text = "from agent3d import Screw\n" + (folder / "model3d.py").read_text().replace(
            'Scene("t", parts,', 'Scene("t", parts, screws=SCREWS,') + SCREWS.format(length=8)
        tip = lambda: ask.screws(agent3d.load(folder))[0]["tip_mm"]
        (folder / "model3d.py").write_text(text)
        self.assertEqual(tip(), 1.0)
        (folder / "model3d.py").write_text(text.replace('tuple(p.id for p in parts))',
                                                        'tuple(p.id for p in parts), excluded={"block": "soft"})'))
        self.assertIsNone(tip())  # the same folder: the row of the first run is not given again

    def test_no_screw_says_how_to_declare_one(self):
        code, text = say("screws", "--project", str(project(self, SCREW)))
        self.assertIn("add Screw(...) to SCREWS", text)


class Thin(unittest.TestCase):
    def test_a_repeat_feels_no_body_again_and_gives_the_same_rows(self):
        slab = 'parts = (cad.solid("slab", cad.box(0, 30, 0, 30, 0, 0.5)),)'
        folder = project(self, slab)
        from agent3d.checks import walls
        with patch.object(walls, "surface", wraps=walls.surface) as felt:
            first = agent3d.thin(agent3d.load(folder))
            again = agent3d.thin(agent3d.load(folder))
        self.assertEqual((again, felt.call_count), (first, 1))

    def test_a_wall_under_the_limit_and_a_wall_round_a_hole(self):
        slab = 'parts = (cad.solid("slab", cad.box(0, 30, 0, 30, 0, 0.5)),)'
        row, = agent3d.thin(agent3d.load(project(self, slab)))
        self.assertEqual((row["body"], row["mm"], row["across"]), ("slab", 0.5, "Z"))
        at_limit = 'parts = (cad.solid("slab", cad.box(0, 30, 0, 30, 0, 0.8)),)'
        self.assertEqual(agent3d.thin(agent3d.load(project(self, at_limit))), [])
        neck = ('parts = (cad.solid("b", cad.box(0, 20, 0, 20, 0, 10) '
                '- Pos(1.9, 10, 0) * cad.cylinder(3, -1, 11)),)')
        rows = agent3d.thin(agent3d.load(project(self, neck)), "b")
        self.assertTrue(any(abs(row["mm"] - 0.4) < 0.02 and row["across"] == "X" for row in rows), rows)
        slope = 'parts = (cad.solid("s", Rot(0, 45, 0) * cad.box(-15, 15, -15, 15, 0, 0.5)),)'
        row, = agent3d.thin(agent3d.load(project(self, slope)))
        self.assertEqual(row["across"], "XZ")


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
        self.assertIn("import Body, Scene, Screw, State", (folder / "model3d.py").read_text())



CHECKS = {"width.py": '''"""A body is at least LIMIT wide in x."""
def check(model, limit="11"):
    return [{"what": f"{name} is {part.bounds[1] - part.bounds[0]:g} wide", "at": [1, 2, 3]}
            for name, part in model.bodies.items() if part.bounds[1] - part.bounds[0] < float(limit)]
''', "clean.py": "def check(model):\n    return []\n",
          "broken.py": "def check(model):\n    return model.nothing\n",
          "echo.py": "def check(model, *args):\n    print(*args)\n    return []\n"}


def with_checks(test, parts, *names):
    folder = project(test, parts)
    (folder / "plugins").mkdir()
    for name in names:
        (folder / "plugins" / name).write_text(CHECKS[name])
    return folder


class Run(unittest.TestCase):
    def test_the_checks_are_listed_and_one_runs_with_its_arguments(self):
        folder = with_checks(self, APART, "width.py", "clean.py")
        code, text = say("run", "--project", str(folder))
        self.assertEqual(code, 0)
        self.assertIn("width", text)
        self.assertIn("A body is at least LIMIT wide in x.", text)
        self.assertEqual(say("run", "--project", str(folder), "clean")[0], 0)
        code, text = say("run", "--project", str(folder), "width", "9")
        self.assertEqual((code, text.strip()), (0, "width: nothing found"))
        code, text = say("run", "--project", str(folder), "width", "10.5")
        self.assertEqual(code, 3)
        self.assertIn("a is 10 wide at 1, 2, 3", text)

    def test_an_error_in_a_check_is_one_line_with_its_file(self):
        folder = with_checks(self, APART, "broken.py")
        code, text = say("run", "--project", str(folder), "broken")
        self.assertEqual((code, text.count("\n")), (4, 1))
        self.assertIn("broken.py line 2: AttributeError", text)

    def test_what_follows_the_name_is_the_plugins_even_a_json(self):
        folder = with_checks(self, APART, "echo.py")
        code, text = say("run", "--project", str(folder), "echo", "a", "--json")
        self.assertEqual((code, text.strip().splitlines()[0]), (0, "a --json"))

    def test_a_wrong_name_and_the_tools_plugins_without_a_project_one(self):
        folder = project(self, APART)
        self.assertIn("stress", say("run", "--project", str(folder))[1])
        self.assertEqual(say("run", "--project", str(folder), "nope", "--json")[0], 1)


class Accepted(unittest.TestCase):
    """What a declared overlap at rest may say for itself: only a mated pair, by a length."""

    def test_a_why_gives_a_length_with_either_decimal_mark(self):
        from agent3d.commands.ready import _meant
        self.assertTrue(_meant("presses 0,8 mm into the wall", 0.8))
        self.assertTrue(_meant("presses 0.8 mm, or 1.5 mm", 1.5))
        self.assertFalse(_meant("presses 0.8 mm", 2.0))
        self.assertFalse(_meant("sits in its bay", 0.1))
        self.assertFalse(_meant("presses 0.8 mm", None))

    def test_only_a_mated_pair_or_a_thread_may_overlap_at_rest(self):
        from agent3d.commands.ready import _accepted
        row = lambda kind, why, depth=0.5: dict(kind=kind, why=why, depth_mm=depth)
        self.assertTrue(_accepted(row("mated", "0.5 mm of play")))
        self.assertTrue(_accepted(row("mated", fastening.THREAD, 9)))
        self.assertFalse(_accepted(row("mated", "no length", 9)))
        self.assertFalse(_accepted(row("glued", "0.5 mm of glue")))
        self.assertFalse(_accepted(row("snaps", fastening.THREAD)))
        self.assertFalse(_accepted(row(None, None)))


class Ready(unittest.TestCase):
    def test_a_declared_pair_with_a_meant_press_fit_is_accepted_at_rest(self):
        text = """
from agent3d import *
from agent3d import cad

def load():
    parts = (cad.solid("a", cad.box(0, 10, 0, 10, 0, 10)), cad.solid("b", cad.box(9.7, 19.7, 0, 10, 0, 10)))
    return Scene("t", parts, pairs=(Pair("a", "b", KIND, "a clip"),)), {"s": State(
        "s", ("a", "b"), mated={("a", "b"): WHY})}, {}
"""
        def found(kind, why):
            folder = project(self, "parts = ()")
            (folder / "model3d.py").write_text(text.replace("KIND", repr(kind)).replace("WHY", repr(why)))
            return [f for f in json.loads(say("ready", "--project", str(folder), "--json")[1])["findings"]
                    if f["source"] == "overlaps"]
        for kind in ("snaps", "slides", "glued"):
            with self.subTest(kind):
                self.assertFalse(found(kind, "0.3 mm press fit"))
                self.assertTrue(found(kind, "a press fit"))

    def test_it_says_when_the_project_declares_no_wire(self):
        folder = with_checks(self, SNAP, "clean.py")
        out = json.loads(say("ready", "--project", str(folder), "--json")[1])
        self.assertIn("wires (none declared)", out["not_checked"])

    def test_it_prints_findings_by_source_and_what_it_did_not_check(self):
        folder = with_checks(self, SNAP, "width.py", "clean.py")
        code, text = say("ready", "--project", str(folder))
        lines = text.strip().splitlines()
        self.assertEqual(code, 3)
        self.assertTrue(lines[2].startswith("overlaps: a / b: "), lines)  # after the summary and its title
        self.assertEqual([line for line in lines if line.startswith("width: ")],
                         ["width: a is 10 wide at 1, 2, 3 \u2192 " + f"agent3d run --project {folder} width",
                          "width: b is 10 wide at 1, 2, 3 \u2192 " + f"agent3d run --project {folder} width"])
        self.assertIn("ways: unknown a: no straight way out, in the way: b", text)
        self.assertIn("agent3d disassemble", text)
        self.assertIn("screws (none declared)", lines[-1])
        self.assertIn("printing (no body is made", lines[-1])

    def test_a_part_that_nothing_holds_is_a_line_and_a_declared_one_is_not(self):
        text = say("ready", "--project", str(model_file(self, APART_LOOSE)))[1]
        self.assertIn("held: b: leaves by", text)
        self.assertIn('Pair(part, to, "held", why)', text)
        self.assertIn("sizes of 1 bought body with no source (b)", text.splitlines()[-1])
        held = APART_LOOSE.replace("PAIRS = ()", 'PAIRS = (Pair("b", "a", "held", "a latch"), Pair("c", "a", "held", "a latch"))')
        self.assertNotIn("held:", say("ready", "--project", str(model_file(self, held)))[1])

    def test_nothing_found_is_exit_0(self):
        code, text = say("ready", "--project", str(with_checks(self, ONE, "clean.py")))
        self.assertEqual(code, 0)
        self.assertEqual(text.splitlines()[0], "ready: nothing found")

    def test_a_check_of_the_project_is_run_and_its_error_is_a_finding(self):
        folder = with_checks(self, APART, "width.py", "broken.py")
        text = say("ready", "--project", str(folder))[1]
        self.assertIn("width: a is 10 wide at 1, 2, 3", text)
        self.assertIn("broken: broken.py line 2: AttributeError", text)


def model_file(test, source):
    """A project folder of a whole model3d.py."""
    folder = Path(tempfile.mkdtemp())
    test.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
    (folder / "model3d.py").write_text("from agent3d import *\nfrom agent3d import cad\n"
                                       "from build123d import Pos, Rot\n" + source)
    return folder


# A tray that sits 0.1 mm into its rail (a snug slide) with a 3 mm stop on the rail 20 mm ahead;
# the same with the stop a body of its own.
RAIL = """
def load():
    rail = cad.box(0, 20, 10, 100, -3, 0.1) + cad.box(0, 20, 60, 62, 0, 3)
    rail2 = cad.box(40, 60, 10, 100, -3, 0.1)
    parts = (cad.solid("tray", cad.box(0, 20, 0, 40, 0, 5)), cad.solid("rail", rail),
             cad.solid("tray2", cad.box(40, 60, 0, 40, 0, 5)), cad.solid("rail2", rail2),
             cad.solid("stop2", cad.box(40, 60, 60, 62, 0.1, 3)))
    return Scene("t", parts), {"s": State("s", tuple(p.id for p in parts))}, {}
"""
# An 18650 cell in a cradle that fits it exactly; the groove ends in a wall 10 mm ahead.
CRADLE = """
def load():
    cell = Pos(0, 0, 0) * Rot(-90, 0, 0) * cad.cylinder(18, 0, 65)
    groove = Pos(0, -5, 0) * Rot(-90, 0, 0) * cad.cylinder(18, 0, 80)
    cradle = cad.box(-12, 12, -5, 80, -12, 4) - groove + cad.box(-12, 12, 75, 80, -12, 4)
    parts = (cad.solid("cell", cell), cad.solid("cradle", cradle))
    return Scene("t", parts), {"s": State("s", ("cell", "cradle"))}, {}
"""
# c is in no state: the state says nothing of it.
FORGOT = """
def load():
    parts = (cad.solid("a", cad.box(0, 10, 0, 10, 0, 10)), cad.solid("b", cad.box(5, 15, 0, 10, 0, 10)),
             cad.solid("c", cad.box(50, 60, 0, 10, 0, 10)))
    return Scene("t", parts), {"s": State("s", ("a", "b"))}, {}
"""
# A screw with no room for a screwdriver: a shelf 10 mm above its head.
ACCESS = """
SCREWS = (Screw("s", thread_mm=3, length_mm=8, head_mm=(5.5, 2), at=(10, 10, 3), axis="-Z",
                through={"plate": 3}, into="block", tool_mm=(6, 60), state="s"),)

def load():
    plate = cad.box(0, 20, 0, 20, 0, 3) - Pos(10, 10, 0) * cad.cylinder(3.4, -1, 4)
    block = cad.box(0, 20, 0, 20, -12, 0) - Pos(10, 10, 0) * cad.cylinder(2.5, -6, 1)
    parts = (cad.solid("plate", plate), cad.solid("block", block),
             cad.solid("shelf", cad.box(-5, 25, -5, 25, 15, 17)))
    return Scene("t", parts, screws=SCREWS), {"s": State("s", tuple(p.id for p in parts))}, {}
"""
# The same screw and a fin 0.5 mm thick; on the bench the block is absent and the screw, not
# named, stays.
SCREW_STATES = ACCESS.replace(
    'cad.box(-5, 25, -5, 25, 15, 17)))', 'cad.box(-5, 25, -5, 25, 15, 17)), '
    'cad.solid("fin", cad.box(40, 60, 0, 20, 0, 0.5)))').replace(
    '{"s": State("s", tuple(p.id for p in parts))}',
    '{"s": State("s", tuple(p.id for p in parts)), "bench": State("bench", ("plate", "fin"), '
    'absent={"block": "on the shelf", "shelf": "not used"})}')
# An M3 x 12 screw through a 3 mm lid into a 5 mm heat-set insert in a boss: the tip goes 4 mm
# into the boss under the insert.
INSERT = """
SCREWS = (Screw("s", thread_mm=3, length_mm=12, head_mm=(5.5, 2), at=(10, 10, 3), axis="-Z",
                through={"lid": 3}, into="insert", tool_mm=(6, 60), state="s"),)

def load():
    lid = cad.box(0, 20, 0, 20, 0, 3) - Pos(10, 10, 0) * cad.cylinder(3.4, -1, 4)
    boss = cad.box(0, 20, 0, 20, -15, 0) - Pos(10, 10, 0) * cad.cylinder(4, -5, 1)
    insert = Pos(10, 10, 0) * (cad.cylinder(4, -5, 0) - cad.cylinder(2.6, -6, 1))
    parts = (cad.solid("lid", lid), cad.solid("boss", boss),
             cad.solid("insert", insert, Body(material="brass", made="bought", thread=True)))
    return Scene("t", parts, screws=SCREWS), {"s": State("s", tuple(p.id for p in parts))}, {}
"""
# A hinge with one pin hole through two lugs, and a block with two blind holes of 6 mm on one
# axis from the top and from below, 8 mm of solid between them.
HOLES = """
def load():
    lugs = cad.box(0, 3, 0, 10, 3, 13) + cad.box(27, 30, 0, 10, 3, 13)
    hinge = cad.box(0, 30, 0, 10, 0, 3) + lugs - Pos(-1, 5, 9) * Rot(0, 90, 0) * cad.cylinder(3, 0, 32)
    block = cad.box(50, 70, 0, 20, 0, 20) - Pos(60, 10, 0) * cad.cylinder(3, 14, 21) \
        - Pos(60, 10, 0) * cad.cylinder(3, -1, 6)
    parts = (cad.solid("hinge", hinge), cad.solid("block", block))
    return Scene("t", parts), {"s": State("s", ("hinge", "block"))}, {}
"""
# One case, two lids for two versions: never together.
TWO_LIDS = """
def load():
    parts = (cad.solid("case", cad.box(0, 20, 0, 20, 0, 10)), cad.solid("lid_a", cad.box(0, 20, 0, 20, 10, 12)),
             cad.solid("lid_b", cad.box(0, 20, 0, 20, 10, 13)))
    pairs = (Pair("lid_a", "case", "held", "screws"), Pair("lid_b", "case", "held", "screws"))
    return Scene("t", parts, pairs=pairs), {
        "a": State("a", ("case", "lid_a"), absent={"lid_b": "other version"}),
        "b": State("b", ("case", "lid_b"), absent={"lid_a": "other version"})}, {}
"""


class Stops(unittest.TestCase):
    """What the first contact of a sweep is when the bodies rub from the start."""

    def sweep(self, source, body, mm):
        return agent3d.sweep(agent3d.load(model_file(self, source)), [body], "+Y", mm)

    def test_a_stop_on_the_rail_a_tray_rubs_along_is_met_where_it_stands(self):
        row, = self.sweep(RAIL, "tray", 60)[:1]
        self.assertEqual((row["meets"], row["mm"] > 0), ("rail", True))
        self.assertAlmostEqual(row["mm"], 20, delta=0.05)

    def test_the_same_stop_as_a_body_of_its_own_and_the_rail_is_a_rub_only(self):
        rows = {row["meets"]: row for row in self.sweep(RAIL, "tray2", 60)}
        self.assertAlmostEqual(rows["stop2"]["mm"], 20, delta=0.05)
        self.assertEqual(rows["rail2"]["mm"], 0)

    def test_a_cell_in_an_exact_groove_meets_the_wall_at_the_end_of_it(self):
        row, = self.sweep(CRADLE, "cell", 20)
        self.assertEqual(row["meets"], "cradle")
        self.assertAlmostEqual(row["mm"], 10, delta=0.05)
        self.assertEqual(self.sweep(CRADLE, "cell", 8), [])

    def test_the_text_says_so_for_the_rail(self):
        code, text = say("sweep", "tray", "--along", "+Y", "--mm", "60", "--project",
                         str(model_file(self, RAIL)))
        self.assertEqual(code, 0)
        self.assertNotIn("free", text)
        self.assertRegex(text, r"tray\s+20\.\d+\s+rail")


class Doubt(unittest.TestCase):
    def test_a_body_in_no_state_is_a_row_not_a_crash_in_overlaps_and_ready(self):
        folder = str(model_file(self, FORGOT))
        code, text = say("overlaps", "--project", folder, "--json")
        rows = json.loads(text)["rows"]
        self.assertEqual(code, 0)
        self.assertEqual(sorted(row["mm3"] or 0 for row in rows), [0, 500])
        self.assertIn("neither installs nor names absent", " ".join(row.get("unknown", "") for row in rows))
        code, text = say("ready", "--project", folder)
        self.assertEqual(code, 3)
        self.assertIn("overlaps: state: not known, state 's' neither installs", text)

    def test_a_pair_the_cad_could_not_tell_is_a_row_that_says_so(self):
        from unittest import mock
        from agent3d.checks import engine
        real = engine.overlap_at_rest

        def failing(first, second, limit):
            if {first.id, second.id} == {"tray", "rail"}:
                return dict(reason="CAD error: simulated")
            return real(first, second, limit)

        folder = str(model_file(self, RAIL))
        with mock.patch.object(engine, "overlap_at_rest", failing):
            code, text = say("overlaps", "--project", folder, "--json")
            rows = json.loads(text)["rows"]
            self.assertEqual(code, 0)
            row, = [row for row in rows if row["mm3"] is None]
            self.assertEqual((row["a"], row["b"], row["unknown"]), ("tray", "rail", "CAD error: simulated"))
            self.assertIn("overlaps: tray / rail: not known, CAD error: simulated",
                          say("ready", "--project", folder)[1])


class Several(unittest.TestCase):
    def test_a_project_with_two_lids_is_run_one_state_at_a_time(self):
        folder = str(model_file(self, TWO_LIDS))
        self.assertEqual(say("overlaps", "--project", folder)[0], 2)
        self.assertEqual(say("overlaps", "--state", "a", "--project", folder)[0], 0)
        code, text = say("ready", "--project", folder)  # each state, none overlaps
        self.assertEqual(code, 0, text)
        self.assertIn("nothing found", text)
        self.assertLessEqual(say("ready", "--project", folder)[1].count("printing"), 1)

    def test_a_screw_is_measured_where_its_bodies_stand_and_a_finding_of_two_states_is_one_line(self):
        two = SCREW_STATES.replace("length_mm=8", "length_mm=11")
        self.assertEqual(ask.screws(agent3d.load(model_file(self, two), state="bench")), [])
        code, text = say("ready", "--project", str(model_file(self, two)))
        self.assertEqual(code, 3, text)
        self.assertIn("screws [s]: s: hole 6 mm deep; the tip goes 2 mm past it", text)
        self.assertNotIn("screws [bench]", text)
        self.assertEqual(text.count("fin: wall"), 1, text)
        self.assertIn("thin [bench, s]: fin: wall 0.5 mm", text)
        self.assertIn("not checked: printing (no body", text)


class Access(unittest.TestCase):
    def test_ready_says_what_check_says_of_the_screwdriver(self):
        folder = str(model_file(self, ACCESS))
        code, text = say("ready", "--project", folder)
        self.assertEqual(code, 3, text)
        self.assertRegex(text, r"ways: .*screw s.*in the way of the screwdriver")


class Inserts(unittest.TestCase):
    def test_a_tip_that_goes_under_a_heat_set_insert_into_the_boss_is_a_fault(self):
        row, = ask.screws(agent3d.load(model_file(self, INSERT)))
        self.assertEqual((row["engaged_mm"], row["tip_mm"]), (5.0, -4.0))
        self.assertEqual(len(row["faults"]), 1)
        self.assertIn("the tip goes 4 mm into boss", row["faults"][0])

    def test_a_short_screw_is_fine(self):
        text = INSERT.replace("length_mm=12", "length_mm=7")
        row, = ask.screws(agent3d.load(model_file(self, text)))
        self.assertEqual((row["engaged_mm"], row["faults"]), (4.0, []))


class HoleRuns(unittest.TestCase):
    def test_two_blind_holes_on_one_axis_are_two_and_a_pin_hole_through_two_lugs_is_one(self):
        model = agent3d.load(model_file(self, HOLES))
        rows = agent3d.holes(model, "block")
        self.assertEqual([(row["depth_mm"], row["kind"]) for row in rows], [(6.0, "blind")] * 2)
        row, = agent3d.holes(model, "hinge")
        self.assertEqual((row["depth_mm"], row["kind"]), (30.0, "through"))


# A tray with 15 chips in the bounds of it, each met at once, and a rib 25 mm ahead; a battery in
# a cavity of a tray that it meets at 0.4 mm.
CROWD = """
def load():
    chips = [cad.solid(f"chip_with_a_long_name_{n}", cad.box(2 * n, 2 * n + 1.5, 20.3, 20.9, 2, 5))
             for n in range(15)]
    tray = cad.box(0, 30, 0, 20, 0, 10)
    cell = cad.box(100, 130, 0, 30, 0, 10) - cad.box(102, 128, 2, 28, 2, 11)
    parts = (cad.solid("tray", tray), *chips, cad.solid("rib", cad.box(0, 30, 45, 46, 0, 10)),
             cad.solid("shell", cell), cad.solid("battery", cad.box(104, 126, 4, 27.6, 2.4, 8)))
    return Scene("t", parts), {"s": State("s", tuple(p.id for p in parts))}, {}
"""


class Riders(unittest.TestCase):
    def test_the_contents_are_one_line_and_the_rib_after_them_is_in_the_table(self):
        code, text = say("sweep", "tray", "--along", "+Y", "--mm", "60", "--project",
                         str(model_file(self, CROWD)))
        self.assertEqual(code, 0)
        self.assertLessEqual(len(text.splitlines()), 20)
        self.assertLessEqual(max(map(len, text.splitlines())), 100)
        self.assertRegex(text, r"tray\s+2[45]\.\d+\s+rib")
        self.assertEqual(text.count("ride in tray?"), 1)
        self.assertNotIn("... ", text)

    def test_a_long_list_of_riders_wraps_over_three_lines_and_names_those_that_fit(self):
        # 15 names of 26 characters do not fit in 3 lines of 100: the text ends with an ellipsis, --json has all
        text = say("sweep", "tray", "--along", "+Y", "--mm", "60", "--project",
                   str(model_file(self, CROWD)))[1]
        for n in range(7):
            self.assertIn(f"chip_with_a_long_name_{n}", text)
        self.assertIn("…", text)

    def test_a_container_that_is_met_at_once_is_not_called_a_rider(self):
        code, text = say("sweep", "battery", "--along", "+Y", "--mm", "10", "--project",
                         str(model_file(self, CROWD)))
        self.assertRegex(text, r"battery\s+0\.\d+\s+shell")
        self.assertNotIn("ride in", text)


# One body of a floor the tray sits 0.1 mm into and a ceiling 5 mm above it.
CHAN = """
def load():
    chan = cad.box(0, 20, 0, 100, -3, 0.1) + cad.box(0, 20, 0, 100, 10, 13) + cad.box(-3, 0, 0, 100, -3, 13)
    parts = (cad.solid("tray", cad.box(0, 20, 0, 40, 0, 5)), cad.solid("chan", chan))
    return Scene("t", parts), {"s": State("s", tuple(p.id for p in parts))}, {}
"""
# A U channel of one body: the block sits 0.1 mm into the right wall, the left wall is 8 mm away.
WALL = """
def load():
    u = cad.box(-10, 30.1, 0, 100, -3, 0) + cad.box(-10, -8, 0, 100, 0, 10) + cad.box(20, 22, 0, 100, 0, 10)
    parts = (cad.solid("block", cad.box(0, 20.1, 0, 40, 0, 5)), cad.solid("u", u))
    return Scene("t", parts), {"s": State("s", tuple(p.id for p in parts))}, {}
"""
# A tray 3 deg tilted, 0.3 mm into a rail and 0.1 mm into a guide, with a stop on each ahead.
TWO = """
def load():
    tray = Pos(0, 0, 0.1) * Rot(0, -3, 0) * cad.box(0, 20, 0, 40, 0, 5)
    rail = cad.box(0, 20, 0, 100, -3, 0.2) + cad.box(0, 20, 60, 62, 0, 3)
    guide = cad.box(19.9, 23, 0, 100, 0, 6) + cad.box(14, 23, 70, 72, 0, 6)
    parts = (cad.solid("tray", tray), cad.solid("rail", rail), cad.solid("guide", guide))
    return Scene("t", parts), {"s": State("s", tuple(p.id for p in parts))}, {}
"""
# A tray 1 mm into a round pin that stands across its way: the overlap grows at once.
GROWS = """
def load():
    parts = (cad.solid("tray", cad.box(0, 20, 0, 40, 0, 5)),
             cad.solid("pin", Pos(10, 42, 0) * cad.cylinder(6, 0, 5)))
    return Scene("t", parts), {"s": State("s", tuple(p.id for p in parts))}, {}
"""


class Away(unittest.TestCase):
    def first(self, source, body, way, mm):
        rows = agent3d.sweep(agent3d.load(model_file(self, source)), [body], way, mm)
        return min((row for row in rows if row["mm"] > 0), key=lambda row: row["mm"], default=None)

    def test_moving_away_from_a_rub_towards_another_part_of_the_same_body_meets_it(self):
        row = self.first(CHAN, "tray", "+Z", 20)
        self.assertEqual(row["meets"], "chan")
        self.assertAlmostEqual(row["mm"], 5, delta=0.05)
        row = self.first(WALL, "block", "-X", 40)
        self.assertEqual(row["meets"], "u")
        self.assertAlmostEqual(row["mm"], 8, delta=0.05)

    def test_a_tilted_tray_meets_the_stop_of_the_rail_and_that_of_the_guide(self):
        model = agent3d.load(model_file(self, TWO))
        rows = {row["meets"]: row["mm"] for row in agent3d.sweep(model, ["tray"], "+Y", 100)}
        self.assertAlmostEqual(rows["rail"], 20, delta=0.05)
        self.assertAlmostEqual(rows["guide"], 30, delta=0.05)

    def test_an_overlap_that_grows_in_the_first_step_is_a_contact_at_once(self):
        row = self.first(GROWS, "tray", "+Y", 20)
        self.assertEqual(row["meets"], "pin")
        self.assertLessEqual(row["mm"], 0.3)


if __name__ == "__main__":
    unittest.main()
