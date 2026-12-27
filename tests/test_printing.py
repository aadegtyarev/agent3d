"""Tests for `agent3d printing`, `export 3mf` and `parts`: bodies whose thin
walls, gaps, overhangs and counts are known by hand."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import csv
import json
import math
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import build123d as cad
import numpy as np

from agent3d import Body, Printer
from agent3d import cad as solids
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
    placed = orient.choose(part, orient.mesh(part)[0], Printer())[0]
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


class Support(unittest.TestCase):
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
        self.assertEqual(findings, [("overhang", 12.0)])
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

    def test_printing_uses_the_printer_of_the_project(self):
        answer = self.run_command("printing")
        self.assertEqual((answer["printer"]["bed_mm"], answer["printer"]["declared"]),
                         ([60, 60, 60], True))
        self.assertEqual(answer["summary"], {"clear": 2})
        self.assertEqual(answer["bodies"][0]["bodies"], ["left", "right"])

    def test_parts_counts_copies_screws_and_bought_bodies(self):
        table = str(Path(self.folder.name, "list.csv"))
        answer = self.run_command("parts", "--out", table)
        self.assertEqual([(row["name"], row["count"]) for row in answer["print"]],
                         [("left", 2), ("base", 1)])
        self.assertEqual([(row["name"], row["count"]) for row in answer["buy"]],
                         [("screw 3x6, head 5.5x3", 1), ("board", 1)])
        volume = 40 * 40 * 3 - math.pi * 1.7 ** 2 * 3
        self.assertAlmostEqual(answer["print"][0]["mass_g"], volume / 1000 * 1.27, delta=0.05)
        with open(table, encoding="utf-8") as file:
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
        # Two copies of 40 mm do not fit a row of 60: the second goes behind.
        self.assertEqual(places, [[5, 5, 0], [5, 50, 0], [5, 95, 0]])
        self.assertEqual(answer["more_than_one_plate"], [out])
        colours = [one.get("displaycolor") for one in root.iterfind(".//m:base", space)]
        self.assertEqual(colours[0].upper()[:7], "#FF0000")


if __name__ == "__main__":
    unittest.main()
