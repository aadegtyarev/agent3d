"""Tests for `agent3d drawings`: the drawings of small synthetic parts."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

import build123d as cad
from agent3d import cad as solids
from agent3d.drawings import sheet
from agent3d.drawings.dimensions import Plan

ROOT = Path(__file__).resolve().parents[1]
SVG = "{http://www.w3.org/2000/svg}"


def box(x0, x1, y0, y1, z0, z1):
    return cad.Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * cad.Box(x1 - x0, y1 - y0, z1 - z0)


def bore(diameter, x, y, z0, z1):
    return cad.Pos(x, y, (z0 + z1) / 2) * cad.Cylinder(diameter / 2, z1 - z0)


def drilled():
    """A plate 60×40×3 with four through holes 5 mm from its edges."""
    part = box(0, 60, 0, 40, 0, 3)
    for x in (5, 55):
        for y in (5, 35):
            part -= bore(3.4, x, y, -1, 4)
    return part


def bosses():
    """A blind hole in a boss and a through hole in the plate."""
    part = box(0, 40, 0, 30, 0, 2) + bore(8, 10, 10, 2, 8)
    return part - bore(2.5, 10, 10, 4, 9) - bore(4, 30, 20, -1, 3)


def two_sided():
    """An angle with a hole in each leg."""
    part = box(0, 40, 0, 30, 0, 3) + box(0, 40, 0, 3, 0, 25)
    return part - bore(4, 10, 20, -1, 4) - cad.Pos(30, 1.5, 15) * cad.Rot(90, 0, 0) * cad.Cylinder(3, 8)


def octagon():
    hole = cad.extrude(cad.make_face(cad.RegularPolygon(3, 8, major_radius=False)), 10, both=True)
    return box(-10, 10, -8, 8, 0, 3) - hole


def comb():
    """Many features close together: the hard case for the texts."""
    part = box(0, 30, 0, 24, 0, 2)
    for n in range(7):
        part -= bore(1.6, 3 + 3.7 * n, 3 + 1.3 * n, -1, 3)
        part -= box(2 + 3.9 * n, 3.5 + 3.9 * n, 20, 25, -1, 3)
    return part


def notes(part):
    return sorted(text for _, text, _ in Plan(part).callouts)


def prism(sides, radius, x, y, z0, z1):
    face = cad.make_face(cad.RegularPolygon(radius, sides, major_radius=False))
    return cad.Pos(x, y, z0) * cad.extrude(face, z1 - z0)


def parts():
    notch = box(0, 50, 0, 30, 0, 4) - box(20, 32, 22, 31, -1, 5)
    bushing = bore(20, 0, 0, 0, 12) - bore(8, 0, 0, -1, 13)
    wedge = cad.extrude(cad.make_face(cad.Polyline((0, 0), (30, 0), (30, 8), (0, 20), close=True)), 10)
    shell = box(0, 120, 0, 80, 0, 38) - box(2, 118, 2, 78, 2, 38)
    for x in (18, 77):
        for y in (23, 47):
            shell += box(x - 2, x + 2, y - 2, y + 2, 2, 8)
    slot = box(0, 60, 0, 10, 0, 4) - box(4.5, 10, -1, 11, 2, 5)     # texts of both sides meet at a corner
    return dict(shell=shell, slot=slot, drilled=drilled(), bosses=bosses(), two_sided=two_sided(), notch=notch,
                bushing=bushing, wedge=wedge, octagon=octagon(), comb=comb(),
                long=box(0, 400, 0, 90, 0, 5), tiny=box(0, 6, 0, 4, 0, 1))


def sizes(plan, axis):
    return sorted(round(abs(d.b - d.a), 2) for d in plan.dims if d.axis == axis)


def texts(svg):
    """(box, text) of every text of a page: boxes of an average DejaVu letter."""
    out = []
    for item in ElementTree.fromstring(svg).iter(SVG + "text"):
        x, y, size = (float(item.get(k)) for k in ("x", "y", "font-size"))
        long = len(item.text) * size * .62
        left = x - long * {"start": 0, "middle": .5}[item.get("text-anchor")]
        if item.get("transform"):       # turned 90° around (x, y): it reads upwards
            out.append(((x - .76 * size, y - long / 2, x + .2 * size, y + long / 2), item.text))
        else:
            out.append(((left, y - .76 * size, left + long, y + .2 * size), item.text))
    return out


class Dimensions(unittest.TestCase):
    def test_a_plate_is_dimensioned_from_one_base(self):
        plan = Plan(drilled())
        self.assertEqual((sizes(plan, 0), sizes(plan, 1), sizes(plan, 2)),
                         ([5, 55, 60], [5, 35, 40], [3]))
        self.assertEqual({(d.a, d.view) for d in plan.dims if d.axis < 2}, {(0, "front")})
        self.assertEqual([(view, text) for view, text, _ in plan.callouts], [("front", "4 отв. ⌀3,4")])
        self.assertEqual(plan.missing(), [])

    def test_a_blind_hole_has_its_depth_and_a_through_hole_has_none(self):
        notes = {text for _, text, _ in Plan(bosses()).callouts}
        self.assertEqual(notes, {"⌀2,5\nглубина 4", "⌀4", "бобышка ⌀8"})

    def test_a_hole_closed_around_its_axis_is_blind(self):
        plate = box(0, 60, 0, 40, 0, 10)
        counterbore = plate - bore(3, 20, 20, -1, 11) - bore(8, 20, 20, 6, 11)
        self.assertEqual(notes(counterbore), ["⌀3", "⌀8\nглубина 4"])
        for diameter in (4, 12):
            point = cad.Pos(20, 20, 4 - diameter * .15) * cad.Cone(0, diameter / 2, diameter * .3)
            self.assertEqual(notes(plate - bore(diameter, 20, 20, 4, 11) - point),
                             [f"⌀{diameter}\nглубина 6"])

    def test_blind_holes_from_both_sides_are_two(self):
        part = box(0, 60, 0, 40, 0, 20) - bore(4, 20, 20, -1, 5) - bore(4, 20, 20, 15, 21)
        self.assertEqual(notes(part), ["2 отв. ⌀4\nглубина 5"])

    def test_a_blind_polygon_hole_has_a_depth_and_a_polygon_boss_is_no_hole(self):
        plate = box(0, 60, 0, 40, 0, 10)
        self.assertEqual(notes(plate - prism(6, 4, 20, 20, 4, 11)), ["⌀8\nглубина 6, 6 граней"])
        self.assertEqual(notes(plate + prism(8, 4, 20, 20, 10, 14)), [])

    def test_of_equal_windows_the_first_and_the_last_are_placed(self):
        part = box(0, 50, 0, 20, 0, 2)
        for x in (5, 12, 19, 26):
            part -= box(x, x + 3, 6, 14, -1, 3)
        plan = Plan(part)
        self.assertEqual({d.prefix for d in plan.dims if d.prefix}, {"4× "})
        self.assertEqual(sorted(d.b for d in plan.dims if d.axis == 0), [5, 8, 26, 50])

    def test_nothing_short_and_no_crowded_side(self):
        for name, part in parts().items():
            plan = Plan(part)
            sides = Counter((d.view, d.axis) for d in plan.dims)
            self.assertLessEqual(max(sides.values(), default=0), 8, name)
            self.assertTrue(all(abs(d.b - d.a) >= 1 for d in plan.dims if d.b - d.a < plan.size[d.axis]), name)

    def test_a_notch_is_dimensioned_from_the_base(self):
        plan = Plan(box(0, 50, 0, 30, 0, 4) - box(20, 32, 22, 31, -1, 5))
        self.assertEqual((sizes(plan, 0), sizes(plan, 1)), ([20, 32, 50], [22, 30]))

    def test_holes_are_noted_where_they_are_circles(self):
        plan = Plan(two_sided())
        notes = {text: view for view, text, _ in plan.callouts}
        self.assertEqual(set(notes), {"⌀4", "⌀6"})
        self.assertNotEqual(notes["⌀4"], notes["⌀6"])

    def test_a_round_part_gets_diameters_not_sides(self):
        plan = Plan(bore(20, 0, 0, 0, 12) - bore(8, 0, 0, -1, 13))
        self.assertEqual({text for _, text, _ in plan.callouts}, {"⌀20", "⌀8"})
        self.assertEqual([(d.axis, d.b - d.a) for d in plan.dims], [(2, 12)])

    def test_a_polygon_hole_is_a_hole(self):
        plan = Plan(octagon())
        self.assertEqual([text for _, text, _ in plan.callouts], ["⌀6\n8 граней"])
        self.assertEqual(plan.slanted, 0)

    def test_no_dimension_repeats_or_closes_a_chain(self):
        for name, part in parts().items():
            plan = Plan(part)
            for axis in range(3):
                joined = []
                for d in (d for d in plan.dims if d.axis == axis):
                    ends = {round(d.a, 1), round(d.b, 1)}
                    touched = [group for group in joined if group & ends]
                    self.assertFalse(any(ends <= group for group in touched), (name, axis, ends))
                    joined = [g for g in joined if not g & ends] + [ends.union(*touched)]

    def test_what_has_no_dimension_is_counted(self):
        plan = Plan(parts()["wedge"])
        self.assertIn(("наклонные грани", "наклонных граней", 1, 1), plan.missing())


class Sheets(unittest.TestCase):
    def test_no_text_is_on_another_or_off_the_page(self):
        for name, part in parts().items():
            svg, _ = sheet.draw(part, name, [name])
            root = ElementTree.fromstring(svg)
            width, height = (float(root.get(k)[:-2]) for k in ("width", "height"))
            found = texts(svg)
            for n, ((x0, y0, x1, y1), text) in enumerate(found):
                self.assertTrue(0 <= x0 and x1 <= width and 0 <= y0 and y1 <= height, (name, text))
                for (a0, b0, a1, b1), other in found[n + 1:]:
                    self.assertFalse(min(x1, a1) - max(x0, a0) > .2 and min(y1, b1) - max(y0, b0) > .2,
                                     (name, text, other))

    def test_no_text_is_crossed_by_a_dimension_line(self):
        for name, part in parts().items():
            svg, _ = sheet.draw(part, name, [name])
            lines = [[tuple(map(float, p.split(","))) for p in item.get("points").split()]
                     for item in ElementTree.fromstring(svg).iter(SVG + "polyline")
                     if float(item.get("stroke-width")) == .13 or item.get("marker-end")]
            for (x0, y0, x1, y1), text in texts(svg):
                for (ax, ay), (bx, by) in lines:
                    if ax != bx and ay != by:       # a leader of a hole note
                        continue
                    crossed = (x0 < ax < x1 and min(ay, by) < y1 and max(ay, by) > y0 if ax == bx
                               else y0 < ay < y1 and min(ax, bx) < x1 and max(ax, bx) > x0)
                    self.assertFalse(crossed, (name, text, (ax, ay), (bx, by)))

    def test_the_scale_is_one_to_one_while_the_part_fits(self):
        scales = {name: sheet.draw(part, name, [name])[1]["scale"] for name, part in parts().items()}
        self.assertEqual((scales["drilled"], scales["tiny"], scales["long"]), ("1:1", "5:1", "1:2"))

    def test_copies_share_a_sheet_and_a_mirrored_body_does_not(self):
        hook = box(0, 30, 0, 5, 0, 3) + box(0, 5, 0, 12, 0, 3) + box(0, 5, 0, 5, 0, 9)
        placed = [hook, hook.moved(cad.Location((50, 0, 0))), hook.moved(cad.Location((0, 50, 0), (0, 0, 90))),
                  cad.mirror(hook, cad.Plane.YZ)]
        found = sheet.bodies([solids.solid(str(n), shape) for n, shape in enumerate(placed)])
        self.assertEqual([ids for _, ids in found], [["0", "1", "2"], ["3"]])

    def test_the_command_writes_one_sheet_per_printed_body(self):
        project = """from agent3d import Body, Scene, State, cad
def load():
    printed = Body(material="petg", made="printed")
    plate = cad.box(0, 30, 0, 20, 0, 3)
    parts = (cad.solid("clip/left", plate, printed),
             cad.solid("clip/right", plate.moved(cad.cad.Location((40, 0, 0))), printed),
             cad.solid("cell", cad.box(0, 10, 0, 10, 10, 20), Body(made="bought")))
    return Scene("m", parts), {"all": State("all", tuple(p.id for p in parts))}, {}
"""
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "model3d.py").write_text(project, encoding="utf-8")

            def run(*args, command="drawings"):
                done = subprocess.run(
                    [sys.executable, "-m", "agent3d.cli", command, "--project", folder, *args],
                    capture_output=True, text=True, cwd=ROOT)
                return done.returncode, json.loads(done.stdout)

            code, out = run("--out", f"{folder}/out")
            self.assertEqual(code, 0, out)
            self.assertEqual([(Path(s["file"]).name, s["bodies"]) for s in out["drawings"]],
                             [("clip_left.svg", ["clip/left", "clip/right"])])
            self.assertEqual(out["drawings"][0]["not_dimensioned"], [])
            self.assertTrue(re.match(r"<svg [^>]*width=\"\d+mm\"", Path(out["drawings"][0]["file"]).read_text()))
            self.assertEqual(run("--out", f"{folder}/one", "--body", "c?ll")[1]["drawings"][0]["bodies"],
                             ["cell"])
            self.assertEqual(run("--out", f"{folder}/one", "--body", "NOPE")[0], 1)
            self.assertEqual(run("--body", "cell", command="ready")[0], 2)
            self.assertEqual(run(f"{folder}/one")[0], 2)  # the folder is named by --out
            code, out = run("--out", f"{folder}/big", "--page", "A3")
            self.assertEqual((code, out["drawings"][0]["page"]), (0, "A3"))
