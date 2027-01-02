"""Tests for `agent3d printing`, `export 3mf` and `parts`: bodies whose thin
walls, gaps, overhangs and counts are known by hand."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import csv
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import build123d as cad
import numpy as np

from agent3d import Body, PrintSettings, Printer, State
from agent3d import cad as solids
from agent3d.answer import Refusal
from agent3d.checks import memo
from agent3d.commands.printing import analysed, analyses
from agent3d.printing import layers, orient, parts

ROOT = Path(__file__).resolve().parents[1]
box = solids.box
BASE = box(0, 30, 0, 20, 0, 2)
BLOCK = box(0, 30, 0, 20, 0, 10)
TEE = box(10, 16, 0, 10, 0, 20) + box(0, 26, 0, 10, 20, 24)
BRIDGE = box(0, 5, 0, 10, 0, 10) + box(35, 40, 0, 10, 0, 10) + box(0, 40, 0, 10, 10, 13)
MUSHROOM = cad.Pos(0, 0, 10) * cad.Cylinder(3, 20) + cad.Pos(0, 0, 22) * cad.Cylinder(15, 4)


def found(shape, down="-Z"):
    """(the body as placed, [(kind, value)]) with the walls and gaps of 0.4 nozzle."""
    part = solids.solid("part", shape, Body(made="printed", print_down=down))
    placed = orient.choose(part, orient.mesh(part)[0], Printer(), orient.sides([part])[0][1])[0]
    every = [*layers.narrow(placed.layers, 0.8, "thin_wall"),
             *layers.narrow(placed.layers, 0.3, "narrow_gap"), *placed.supports]
    return placed, [(one["kind"], one["value_mm"]) for one in every]


class Narrow(unittest.TestCase):
    def test_a_wall_thinner_than_two_lines_is_found_with_its_thickness(self):
        for width, expected in ((0.4, [("thin_wall", 0.4)]), (0.8, [])):
            with self.subTest(width):
                self.assertEqual(found(BASE + box(5, 25, 9, 9 + width, 2, 12))[1], expected)

    def test_a_thin_pin_and_a_thin_tube(self):
        pin = BASE + cad.Pos(10, 10, 5) * cad.Cylinder(0.2, 6)
        tube = cad.Pos(0, 0, 5) * (cad.Cylinder(5, 10) - cad.Cylinder(4.6, 10))
        for shape in (pin, tube):
            self.assertEqual(found(shape)[1], [("thin_wall", 0.4)])

    def test_a_slot_and_a_hole_too_narrow_to_come_out(self):
        self.assertEqual(found(BLOCK - box(5, 25, 10, 10.2, 2, 11))[1], [("narrow_gap", 0.2)])
        self.assertEqual(found(BLOCK - cad.Pos(10, 10, 5) * cad.Cylinder(0.1, 10))[1],
                         [("narrow_gap", 0.2)])
        self.assertEqual(found(BLOCK - box(5, 25, 10, 10.4, 2, 11))[1], [])

    def test_fillets_chamfers_and_sharp_edges_are_not_walls(self):
        wall = box(0, 30, 0, 1.2, 0, 10)
        top = wall.edges().filter_by(cad.Axis.X).group_by(cad.Axis.Z)[-1]
        wedge = cad.extrude(cad.make_face(cad.Polyline((0, 0), (20, 0), (20, 11.5), (0, 0))), 10)
        for shape in (cad.chamfer(BLOCK.edges(), 3), cad.chamfer(top, 0.5), cad.fillet(top, 0.59),
                      wedge, cad.fillet(BLOCK.edges(), 2)):
            self.assertEqual([kind for kind, _ in found(shape)[1] if kind != "overhang"], [])


    def test_the_narrowest_place_is_the_one_told(self):
        neck = (box(0, 40, 0, 20, 0, 10) - cad.Pos(12, 10, 5) * cad.Cylinder(5, 10)
                - cad.Pos(22.2, 10, 5) * cad.Cylinder(5, 10))
        blade = BASE + cad.extrude(cad.make_face(cad.Polyline(
            (0, 0), (30, 0), (30, 0.8), (0, 0.2), (0, 0))), 10)
        for shape in (neck, blade):
            ((kind, value),) = found(shape)[1]
            self.assertEqual(kind, "thin_wall")
            self.assertAlmostEqual(value, 0.2, delta=0.03)

    def test_two_walls_beside_each_other_are_two_findings(self):
        walls = (box(0, 40, 0, 40, 0, 3) + cad.Pos(20, 20, 13) * cad.Rot(0, 0, 45)
                 * (cad.Pos(0, 3, 0) * cad.Box(25, 0.7, 20) + cad.Pos(0, -3, 0) * cad.Box(15, 0.3, 20)))
        self.assertEqual(sorted(found(walls)[1]), [("thin_wall", 0.3), ("thin_wall", 0.7)])

    def test_a_short_leg_and_a_short_neck_are_walls(self):
        block = box(0, 10, 0, 10, 0, 10)
        for shape in (block + box(10, 11.5, 5, 5.4, 0, 10),
                      block + box(10.8, 20, 0, 10, 0, 10) + box(10, 10.8, 5, 5.4, 0, 10)):
            self.assertEqual(found(shape)[1], [("thin_wall", 0.4)])


class InTheAir(unittest.TestCase):
    def test_what_begins_in_the_air_is_found_whatever_its_size(self):
        roof = box(0, 3, 0, 10, 0, 30) + box(0, 15, 0, 10, 27, 30)
        walls = box(0, 3, 0, 30, 0, 30) + box(0, 20, 0, 30, 28, 30)
        cases = {
            "hook": roof + box(12, 15, 0, 10, 15, 30),
            "small pin under a roof": roof + box(12, 12.9, 5, 5.9, 15, 30),
            "tongue 1.2 from a wall": walls + box(4.2, 6.2, 0, 30, 10, 30),
            "tongue 2.5 from a wall": walls + box(5.5, 7.5, 0, 30, 10, 30),
            "post in a hole": box(0, 30, 0, 30, 0, 20) - cad.Pos(15, 15, 6) * cad.Cylinder(4.5, 20.01)
            + cad.Pos(15, 15, 13) * cad.Cylinder(1.5, 10) + box(0, 30, 0, 30, 16, 20),
            "a solid above another": cad.Compound(
                [box(0, 10, 0, 10, 0, 3).solid(), box(2, 4, 2, 4, 8, 12).solid()]),
        }
        for name, shape in cases.items():
            with self.subTest(name):
                self.assertIn("in_air", [kind for kind, _ in found(shape)[1]])


class Support(unittest.TestCase):
    def test_a_ceiling_closing_inwards_at_sixty_degrees_is_an_overhang(self):
        low = (cad.Align.CENTER, cad.Align.CENTER, cad.Align.MIN)
        hut = (cad.Cylinder(22, 30, align=low) - cad.Pos(0, 0, -1) * cad.Cylinder(20, 11, align=low)
               - cad.Pos(0, 0, 10) * cad.Cone(20, 3, 17 / math.tan(math.radians(60)), align=low))
        self.assertIn("overhang", [kind for kind, _ in found(hut)[1]])

    def test_a_slope_is_judged_by_the_angle_of_the_printer(self):
        for angle, expected in ((45, []), (50, ["overhang"])):
            reach = 10 + 20 * math.tan(math.radians(angle))
            slope = cad.extrude(cad.make_face(cad.Polyline(
                (0, 0), (10, 0), (reach, 20), (0, 20), (0, 0))), 10).rotate(cad.Axis.X, 90)
            with self.subTest(angle):
                self.assertEqual([kind for kind, _ in found(slope)[1]], expected)

    def test_a_short_overhang_is_listed_and_the_body_is_clear(self):
        part = solids.solid("part", box(0, 10, 0, 30, 0, 20) + box(10, 11.5, 0, 30, 10, 12),
                            Body(made="printed"))
        done = analysed(dict(copies=[part], down="-Z"), Printer())
        self.assertEqual([(row["kind"], row["value_mm"]) for row in done["rows"]],
                         [("small_overhangs", 1.5)])
        self.assertEqual(done["result"], "clear")

    def test_supports_clear_what_they_hold_and_leave_the_walls(self):
        shape = box(0, 10, 0, 30, 0, 20) + box(10, 20, 0, 30, 10, 12) + box(0, 10, 0, 30, 30, 30.5)
        for supports, result in ((None, "at_risk"), ("tree", "clear")):
            part = solids.solid("part", shape, Body(made="printed", print_down="-Z",
                                                    print_settings=PrintSettings(supports=supports)))
            done = analysed(dict(copies=[part], down="-Z"), Printer())
            with self.subTest(supports):
                self.assertEqual(done["result"], result)
                self.assertEqual({row["kind"]: row.get("supported", False) for row in done["rows"]
                                  if row["kind"] == "overhang"}, {"overhang": supports is not None})
        thin = solids.solid("part", box(0, 20, 0, 20, 0, 1) + box(0, 0.5, 0, 20, 1, 8),
                            Body(made="printed", print_down="-Z", print_settings=PrintSettings(supports="tree")))
        done = analysed(dict(copies=[thin], down="-Z"), Printer())
        self.assertEqual((done["result"], [row["kind"] for row in done["rows"]]), ("at_risk", ["thin_wall"]))

    def test_the_area_of_the_whole_body_is_read_once_however_many_faces_it_has(self):
        """A mesh of STL has a face per triangle: reading it per face took minutes."""
        part = solids.solid("part", BRIDGE, Body(made="printed"))
        real, whole = cad.Shape.area, []
        with patch.object(cad.Shape, "area", property(lambda shape: (
                whole.append(shape.is_same(part.shape)), real.fget(shape))[1])):
            orient.candidates(part)
        self.assertEqual(sum(whole), 1)

    def test_a_long_part_is_turned_a_quarter_to_lie_on_the_bed(self):
        part = solids.solid("part", box(0, 50, 0, 150, 0, 3), Body(made="printed"))
        placed = orient.choose(part, orient.mesh(part)[0], Printer(bed_mm=(200, 100, 50)))[0]
        self.assertEqual((placed.row["fits"], placed.row["size_mm"]), (True, [150, 50, 3]))

    def test_the_arms_of_a_tee_overhang_ten_millimetres_and_the_tool_turns_it_over(self):
        placed, findings = found(TEE)
        self.assertEqual(findings, [("overhang", 10.0)] * 2)
        self.assertEqual((placed.row["overhang_mm2"], placed.row["overhang_deg"]), (200, 90))
        placed, findings = found(TEE, None)
        self.assertEqual((placed.row["down"], placed.row["overhang_mm2"], findings), ("+Z", 0, []))

    def test_a_bridge_of_thirty_and_a_mushroom(self):
        placed, findings = found(BRIDGE)
        self.assertEqual((placed.row["overhang_mm2"], placed.row["long_bridges"]), (300, 1))
        self.assertEqual([kind for kind, _ in findings], ["bridge"])
        self.assertAlmostEqual(findings[0][1], 30, delta=0.5)
        placed, findings = found(MUSHROOM)
        self.assertEqual([kind for kind, _ in findings], ["overhang"])
        self.assertAlmostEqual(findings[0][1], 12, delta=0.2)
        self.assertAlmostEqual(placed.row["overhang_mm2"], math.pi * (15 ** 2 - 3 ** 2), delta=2)

    def test_a_ball_needs_support_under_a_cap_of_known_area(self):
        placed, findings = found(cad.Sphere(10))
        self.assertEqual([kind for kind, _ in findings], ["overhang"])
        cap = 2 * math.pi * 100 * (1 - math.cos(math.radians(45)))
        self.assertAlmostEqual(placed.row["overhang_mm2"], cap, delta=6)

    def test_a_tilted_flat_part_lies_on_its_own_face(self):
        placed, _ = found(cad.Rot(0, 1.3, 0) * box(0, 40, 0, 30, 0, 2), None)
        self.assertEqual((placed.row["bed_mm2"], placed.row["height_mm"]), (1200, 2.0))


class Parts(unittest.TestCase):
    def test_moved_and_turned_copies_are_one_part(self):
        clip = box(0, 10, 0, 6, 0, 2) - box(2, 4, 2, 4, 0, 2)
        body = Body(material="petg", made="printed", fill=0.5)
        copies = [solids.solid("a", clip, body),
                  solids.solid("b", clip.moved(cad.Location((40, 0, 0), (0, 0, 90))), body),
                  solids.solid("c", box(20, 30, 0, 6, 0, 2) - box(22, 24, 2, 4, 0, 2), body),
                  solids.solid("d", cad.mirror(clip, cad.Plane.YZ), body)]
        self.assertEqual([[p.id for p in group] for group in parts.same(copies)],
                         [["a", "b", "c"], ["d"]])

    def test_the_plastic_counts_not_the_colour_of_the_picture(self):
        def clip(name, x, **colours):
            return solids.solid(name, box(x, x + 5, 0, 5, 0, 2), Body("petg", "printed", **colours))
        copies = [clip("a", 0, color="#ffffff"),
                  clip("b", 10, color="#999999", print_color="#ffffff"),
                  clip("c", 20, color="#ffffff", print_color="#ff0000")]
        self.assertEqual([[p.id for p in group] for group in parts.same(copies)],
                         [["a", "b"], ["c"]])


    def test_a_side_declared_on_any_copy_holds_in_the_frame_of_the_part(self):
        angle = box(0, 30, 0, 10, 0, 3) + box(0, 3, 0, 10, 0, 20)
        turned = angle.moved(cad.Location((50, 0, 0), (90, 0, 0)))
        plain = solids.solid("a", angle, Body(made="printed"))
        lying = solids.solid("b", turned, Body(made="printed", print_down="-Z"))
        ((copies, down),) = orient.sides([plain, lying])
        # -Z of the turned copy is -Y of the first one as it is drawn.
        self.assertEqual(([p.id for p in copies], down), (["a", "b"], "-Y"))
        other = solids.solid("c", angle, Body(made="printed", print_down="+X"))
        groups = orient.sides([plain, lying, other])
        self.assertEqual([[p.id for p in one] for one, _ in groups], [["a", "b"], ["c"]])

    def test_the_side_follows_the_copy_that_is_judged(self):
        angle = box(0, 30, 0, 10, 0, 3) + box(0, 3, 0, 10, 0, 20)
        plain = solids.solid("a", angle, Body(made="printed", print_down="-Z"))
        turned = [solids.solid(n, angle.moved(cad.Location((x, 0, 0), (90, 0, 0))), Body(made="printed"))
                  for n, x in (("b", 50), ("c", 100))]
        from types import SimpleNamespace
        from agent3d.commands.printing import _jobs
        states = {"open": State("open", installed=("a",)), "closed": State("closed", installed=("b", "c"))}
        ((job),) = _jobs(SimpleNamespace(state=None), [plain, *turned], states)
        # -Z of a as drawn is +Y of the turned copies.
        self.assertEqual(([p.id for p in job["copies"]], job["down"]), (["b", "c"], "+Y"))

    def test_copies_of_states_that_never_meet_are_one_part(self):
        clip = box(0, 10, 0, 6, 0, 2)
        copies = [solids.solid(n, clip.moved(cad.Location((x, 0, 0))), Body(made="printed"))
                  for n, x in (("stow", 0), ("out", 20), ("spare", 40))]
        states = {"a": State("a", installed=("stow",)), "b": State("b", installed=("out",))}
        made, state = parts.counted(copies, states)
        self.assertEqual(([p.id for p in made], state), (["stow", "spare"], "a"))
        made, state = parts.counted(copies, {"all": State("all", installed=("stow", "out", "spare"))})
        self.assertEqual((len(made), state), (3, None))

    def test_a_glued_part_says_to_what_and_why_in_the_list_and_the_csv(self):
        import csv, tempfile
        from agent3d import Pair, Scene
        body = Body(material="tpu", made="printed", fill=1.0)
        scene = Scene("m", tuple(solids.solid(n, box(x, x + w, 0, 5, 0, 2), body)
                                 for n, x, w in (("a", 0, 5), ("b", 10, 5), ("base", 20, 9))),
                      pairs=(Pair("a", "base", "glued", "tape"), Pair("b", "base", "glued", "tape")))
        found = parts.lists(scene, {})
        self.assertEqual({row["name"]: row.get("glued") for row in found["print"]},
                         {"a": "glued to base: tape", "base": None})
        # identical parts on two bases for two reasons, and one not glued at all
        scene = Scene("m", tuple(solids.solid(n, box(x, x + 5, 0, 5, 0, 2), body)
                                 for n, x in (("l", 0), ("r", 10), ("free", 20)))
                      + (solids.solid("hub_l", box(30, 39, 0, 5, 0, 2), body),
                         solids.solid("hub_r", box(40, 49, 0, 5, 0, 2), body)),
                      pairs=(Pair("l", "hub_l", "glued", "tape"), Pair("r", "hub_r", "glued", "glue")))
        (row,) = [r for r in parts.lists(scene, {})["print"] if r["name"] == "l"]
        self.assertEqual(row["glued"], "l glued to hub_l (tape); r glued to hub_r (glue); free not glued")
        with tempfile.TemporaryDirectory() as temp:
            parts.write_csv(f"{temp}/p.csv", found)
            rows = list(csv.DictReader(open(f"{temp}/p.csv", encoding="utf-8-sig")))
        self.assertEqual([row["glued"] for row in rows], ["glued to base: tape", ""])

    def test_a_child_that_dies_is_a_refusal_with_the_part(self):
        part = solids.solid("big", box(0, 1, 0, 1, 0, 1))
        with (patch("agent3d.commands.printing.analysed", lambda *_: os._exit(11)),
              self.assertRaisesRegex(Refusal, "'big' died")):
            analyses([dict(copies=[part])], None)


class Kept(unittest.TestCase):
    """A part judged once is not judged again while nothing it depends on changes."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name, "meets.sqlite")
        self.marks = Path(folder.name, "marks")
        real = orient.choose

        def counted(*args):
            with open(self.marks, "a") as file:  # a child writes it as well
                file.write(".")
            return real(*args)
        patcher = patch.object(orient, "choose", counted)
        patcher.start()
        self.addCleanup(patcher.stop)

    def judged(self, *jobs, printer=Printer()):
        self.marks.write_text("")
        done = analyses(list(jobs), printer, memo.store(self.file))
        return done, len(self.marks.read_text())

    def job(self, id="a", body=None, copies=1, box_mm=10):
        part = solids.solid(id, box(0, box_mm, 0, 10, 0, 10), body or Body(made="printed"))
        return dict(copies=[part] * copies, down="-Z")

    def test_a_repeat_judges_no_part_and_gives_the_same_answer(self):
        first, made = self.judged(self.job("a"), self.job("b", box_mm=12))
        again, made_again = self.judged(self.job("a"), self.job("b", box_mm=12))
        self.assertEqual((made, made_again), (2, 0))
        for one, other in zip(first, again):
            self.assertEqual(json.dumps(one["rows"]), json.dumps(other["rows"]))
            self.assertTrue(np.array_equal(one["vertices"], other["vertices"]))
            self.assertTrue(np.array_equal(one["faces"], other["faces"]))
            self.assertEqual((one["volume"], one["result"], one["orientations"]),
                             (other["volume"], other["result"], other["orientations"]))

    def test_the_number_of_copies_does_not_judge_again(self):
        self.judged(self.job(copies=1))
        self.assertEqual(self.judged(self.job(copies=3))[1], 0)

    def test_an_edit_of_one_body_judges_only_it(self):
        self.judged(self.job("a"), self.job("b"))
        self.assertEqual(self.judged(self.job("a"), self.job("b", box_mm=11))[1], 1)

    def test_another_printer_or_settings_or_side_judge_again(self):
        self.judged(self.job())
        self.assertEqual(self.judged(self.job(), printer=Printer(nozzle_mm=0.6))[1], 1)
        self.assertEqual(self.judged(self.job(body=Body(made="printed", print_settings=PrintSettings(
            layer_mm=0.3))))[1], 1)
        self.assertEqual(self.judged(dict(self.job(), down="+X"))[1], 1)


MODEL = '''
import build123d as cad
from agent3d import Body, Printer, Scene, Screw, State
from agent3d import cad as solids

PRINTER = Printer(bed_mm=(60, 60, 60))
CLIP = Body(material="petg", made="printed", hole=False, fill=1.0, color="#ff0000")
BOUGHT = Body(material="pcb_fr4", made="bought", mass_g=3)


def load():
    clip = solids.box(0, 40, 0, 40, 0, 3) - solids.cylinder(3.4, -1, 4).moved(
        cad.Location((5, 5, 0)))
    scene = Scene("kit", (solids.solid("left", clip, CLIP),
                          solids.solid("right", clip.moved(cad.Location((100, 0, 0))), CLIP),
                          solids.solid("base", solids.box(0, 40, 0, 40, -5, 0), CLIP),
                          solids.solid("board", solids.box(0, 10, 0, 10, 10, 12), BOUGHT)),
                  screws=(Screw("s1", 3, 6, (5.5, 3), (5, 5, 3), "-Z", {"left": 3}, "base",
                                (5, 20), "closed"),))
    return scene, {"closed": State("closed", installed=("left", "right", "base", "board"))}, {}
'''


class Commands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        Path(cls.folder.name, "model3d.py").write_text(MODEL, encoding="utf-8")

    def run_command(self, *words):
        run = subprocess.run([sys.executable, "-m", "agent3d.cli", *words, "--project",
                              self.folder.name], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return json.loads(run.stdout)

    def test_a_supported_overhang_is_in_on_supports_not_in_problems(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text('''
from agent3d import Body, PrintSettings, Printer, Scene, State, cad
def load():
    body = Body("petg", "printed", print_down="-Z", print_settings=PrintSettings(supports="tree"))
    part = cad.solid("part", cad.box(0, 4, 0, 20, 0, 30) + cad.box(4, 24, 0, 20, 20, 24), body)
    return Scene("sup", (part,)), {"all": State("all", installed=("part",))}, {}
''', encoding="utf-8")
            run = subprocess.run([sys.executable, "-m", "agent3d.cli", "printing", "--project", folder],
                                 capture_output=True, text=True, cwd=ROOT)
        answer = json.loads(run.stdout)
        self.assertEqual([row["kind"] for row in answer["problems"]], [])
        self.assertEqual({row["kind"] for row in answer["on_supports"]}, {"overhang"})
        self.assertEqual(answer["summary"], {"clear": 1})

    def test_printing_uses_the_printer_of_the_project(self):
        answer = self.run_command("printing")
        self.assertEqual((answer["printer"]["bed_mm"], answer["printer"]["declared"]),
                         ([60, 60, 60], True))
        self.assertEqual(answer["summary"], {"clear": 2})
        self.assertEqual(answer["bodies"][0]["bodies"], ["left", "right"])

    def test_a_repeated_printing_is_the_same_bytes(self):
        run = lambda: subprocess.run([sys.executable, "-m", "agent3d.cli", "printing", "--project",
                                      self.folder.name, "--json"], capture_output=True, text=True,
                                     cwd=ROOT).stdout
        self.assertEqual(run(), run())
        self.assertTrue(Path(self.folder.name, ".cache", "meets.sqlite").exists())

    def test_parts_counts_copies_screws_and_bought_bodies(self):
        table = str(Path(self.folder.name, "list.csv"))
        answer = self.run_command("parts", "--out", table)
        self.assertEqual([(row["name"], row["count"]) for row in answer["print"]],
                         [("left", 2), ("base", 1)])
        self.assertEqual([(row["name"], row["count"]) for row in answer["buy"]],
                         [("screw 3x6, head 5.5x3", 1), ("board", 1)])
        volume = 40 * 40 * 3 - math.pi * 1.7 ** 2 * 3
        self.assertAlmostEqual(answer["print"][0]["mass_g"], volume / 1000 * 1.27, delta=0.05)
        self.assertTrue(Path(table).read_bytes().startswith("\ufeff".encode()))
        with open(table, encoding="utf-8-sig") as file:
            self.assertEqual([row["list"] for row in csv.DictReader(file)],
                             ["print", "print", "buy", "buy"])

    def test_the_3mf_reads_back_with_the_names_volumes_and_places(self):
        out = str(Path(self.folder.name, "plate.3mf"))
        answer = self.run_command("export", "3mf", "--out", out)
        with zipfile.ZipFile(out) as archive:
            root = ElementTree.fromstring(archive.read("3D/3dmodel.model"))
        space = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
        self.assertEqual(root.get("unit"), "millimeter")
        meshes = {}
        for one in root.iterfind(".//m:object", space):
            corners = np.array([[float(v.get(a)) for a in "xyz"]
                                for v in one.iterfind(".//m:vertex", space)])
            faces = np.array([[int(t.get(a)) for a in ("v1", "v2", "v3")]
                              for t in one.iterfind(".//m:triangle", space)])
            meshes[one.get("id")] = one.get("name"), corners, faces
        self.assertEqual([name for name, _, _ in meshes.values()], ["left", "base"])
        for row, (name, corners, faces) in zip(answer["bodies"], meshes.values()):
            a, b, c = (corners[faces[:, i]] for i in range(3))
            volume = np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6
            self.assertAlmostEqual(volume, row["volume_mm3"], delta=0.5)
            # Watertight: every edge is walked once in each direction.
            edges = {(int(f[i]), int(f[(i + 1) % 3])) for f in faces for i in range(3)}
            self.assertEqual(len(edges), 3 * len(faces))
            self.assertTrue(all((y, x) in edges for x, y in edges))
            np.testing.assert_allclose(corners.min(axis=0), 0, atol=1e-4)
        places = [[float(v) for v in item.get("transform").split()][9:]
                  for item in root.iterfind(".//m:item", space)]
        # One row: what runs past the bed is arranged in the slicer.
        self.assertEqual(places, [[5, 5, 0], [50, 5, 0], [95, 5, 0]])
        self.assertEqual(answer["at_risk"], [])
        colours = [one.get("displaycolor") for one in root.iterfind(".//m:base", space)]
        self.assertEqual(colours[0].upper()[:7], "#FF0000")


if __name__ == "__main__":
    unittest.main()
