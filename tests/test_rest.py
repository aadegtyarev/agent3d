"""Rests on a flat floor with answers known by hand, and a sampled check."""
import json
import math
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from agent3d import Body, Instance, Scene, Screw, State, cad, screws
from agent3d.boxes import along
from agent3d.cli import main
from agent3d.rest import _rests, rest

GRAM = Body(mass_g=1.0)


def box(name, bounds, mass=1.0):
    return Instance(name, bounds, body=Body(mass_g=mass))


def solid(name, shape, mass=1.0):
    return cad.solid(name, shape, Body(mass_g=mass))


def lookup(answer, side):
    return answer["positions"][answer["from"][side]]


class Rests(unittest.TestCase):
    def test_a_box_has_three_pairs_of_rests(self):
        out = rest([box("brick", (0, 10, 0, 20, 0, 40))])
        self.assertEqual([p["com_height_mm"] for p in out["positions"]], [5, 5, 10, 10, 20, 20])
        # A box leaves a face over the edge to the next lower one.
        for side, height, edge in (("-X", 5, (5, 10)), ("-Y", 10, (10, 5)), ("-Z", 20, (20, 5))):
            position = lookup(out, side)
            self.assertEqual(position["com_height_mm"], height)
            self.assertAlmostEqual(position["barrier_mm"], math.hypot(*edge) - height, 2)
            self.assertAlmostEqual(position["tilt_deg"],
                                   math.degrees(math.atan2(edge[1], edge[0])), 1)
            self.assertNotIn("free_deg", position)

    def test_a_heavy_bottom_raises_the_barrier_of_standing(self):
        parts = [box("base", (0, 20, 0, 20, 0, 10), 9), box("mast", (0, 20, 0, 20, 10, 40), 1)]
        out = rest(parts)
        standing = lookup(out, "-Z")
        self.assertEqual(out["com_mm"], [10, 10, 7])
        self.assertEqual(standing["com_height_mm"], 7)
        self.assertAlmostEqual(standing["barrier_mm"], math.hypot(10, 7) - 7, 2)
        self.assertEqual(standing["touches"], ["base"])
        self.assertEqual(lookup(out, "-X")["touches"], ["base", "mast"])
        self.assertEqual(lookup(out, "+Z")["touches"], ["mast"])

    def test_a_cylinder_stands_on_two_ends_and_rolls_on_its_side(self):
        out = rest([solid("can", cad.cylinder(20, 0, 40))])
        heights = [p["com_height_mm"] for p in out["positions"]]
        self.assertEqual(len(heights), 3, out)
        self.assertAlmostEqual(heights[0], 10, delta=0.05)
        self.assertEqual(heights[1:], [20, 20])
        self.assertGreater(out["positions"][0]["free_deg"], 170)
        self.assertEqual(out["from"]["-X"], 0)

    def test_a_ball_with_a_low_weight_always_gets_up(self):
        shell = cad.cad.Sphere(30)
        parts = [solid("shell", shell, 10), box("weight", (-5, 5, -5, 5, -22, -12), 90)]
        out = rest(parts)
        self.assertEqual(len(out["positions"]), 1, out)
        self.assertEqual(set(out["from"].values()), {0})
        position = out["positions"][0]
        self.assertAlmostEqual(position["com_height_mm"], 30 - 15.3, delta=0.05)
        self.assertLess(position["down"][2], -0.99)
        self.assertIsNone(position["barrier_mm"])

    def test_a_ball_balanced_in_its_centre_is_indifferent(self):
        out = rest([solid("ball", cad.cad.Sphere(30))])
        self.assertEqual(len(out["positions"]), 1, out)
        self.assertGreater(out["positions"][0]["free_deg"], 170)

    def test_a_weight_at_one_side_leaves_a_single_rest(self):
        ball = [solid("ball", cad.cad.Sphere(20), 1), box("lead", (12, 16, -2, 2, -2, 2), 9)]
        out = rest(ball)
        self.assertEqual(len(out["positions"]), 1, out)
        self.assertGreater(out["positions"][0]["down"][0], 0.99)

    def test_an_l_shape_rests_on_a_face_of_its_hull_only(self):
        shape = cad.box(0, 40, 0, 10, 0, 10) + cad.box(0, 10, 0, 10, 10, 40)
        out = rest([solid("angle", shape)])
        slant = [p for p in out["positions"]
                 if np.allclose(p["down"], (math.sqrt(0.5), 0, math.sqrt(0.5)), atol=1e-3)]
        self.assertEqual(len(slant), 1, out)
        centre = out["com_mm"]
        self.assertAlmostEqual(slant[0]["com_height_mm"],
                               (50 - centre[0] - centre[2]) / math.sqrt(2), 2)

    def test_a_curved_body_inside_swallows_no_flat_rest(self):
        outline = [(-3, 0), (3, 0), (40, 6), (40, 120), (-40, 120), (-40, 40)]
        face = cad.cad.make_face(cad.cad.Polyline(*outline, close=True))
        body = solid("body", cad.cad.extrude(cad.cad.Plane.XZ * face, 30, both=True), 0)
        lead = box("lead", (-1, 1, -1, 1, 66, 68), 1e6)
        ball = solid("ball", cad.cad.Pos(0, 0, 60) * cad.cad.Sphere(29), 0.001)
        bare, filled = rest([body, lead]), rest([body, lead, ball])
        self.assertEqual(len(bare["positions"]), len(filled["positions"]), filled)
        self.assertEqual(filled["accuracy_mm"], 0.0001)
        self.assertGreater(rest([ball])["accuracy_mm"], 0.001)

    def test_next_is_where_it_rolls_from_the_pass(self):
        points = np.array([(1, -7, -10), (10, 6, -7), (9, -10, 1),
                           (4, 7, -8), (4, -1, -9), (3, 2, -7)], float)
        centre = np.array((1, 5, 4, 6, 6, 7)) @ points / 29
        positions = _rests({"p": points}, centre, 1e-4)["positions"]
        self.assertEqual(positions[0]["next"], 2)

    def test_a_shape_without_a_solid_is_refused(self):
        face = cad.solid("sheet", cad.cad.Rectangle(5, 5).face(), GRAM)
        with self.assertRaisesRegex(ValueError, "without a volume"):
            rest([face])

    def test_a_screw_without_its_own_body_counts_as_steel(self):
        parts = (box("lid", (-10, 10, -10, 10, 0, 2)), box("tray", (-10, 10, -10, 10, -10, 0)))
        screw = Screw("m3", thread_mm=3, length_mm=8, head_mm=(6, 3), at=(0, 0, 2), axis="-Z",
                      through={"lid": 2}, into="tray", tool_mm=(6, 20), state="shut")
        scene, _, _ = screws.expand(Scene("m", parts, screws=(screw,)),
                                    {"shut": State("shut", installed=("lid", "tray"))}, {})
        out = rest(scene.instances)
        self.assertEqual(out["assumed_steel"], ["m3"])
        steel = math.pi * (3 ** 2 * 3 + 1.5 ** 2 * 8) * 7.85 / 1000
        self.assertAlmostEqual(out["mass_g"], 2 + steel, 2)

    def test_mass_comes_from_density_fill_and_volume(self):
        cube = (0, 10, 0, 10, 0, 10)
        out = rest([Instance("a", cube, body=Body("petg", "printed", fill=0.5)),
                    Instance("b", cube, body=Body("abs", "machined")),
                    Instance("keep_out", (0, 90, 0, 90, 0, 90), body=Body(made="virtual"))])
        self.assertAlmostEqual(out["mass_g"], 1.27 / 2 + 1.04, 2)
        self.assertEqual(out["by_material_g"], {"abs": 1.04, "petg": 0.64})
        self.assertEqual(out["bodies"], [
            dict(body="b", mass_g=1.04, share_pct=62.1, com_mm=[5, 5, 5], mass_from="volume × fill"),
            dict(body="a", mass_g=0.64, share_pct=37.9, com_mm=[5, 5, 5], mass_from="volume × fill")])

    def test_an_unknown_mass_gives_no_positions(self):
        cube = (0, 10, 0, 10, 0, 10)
        out = rest([Instance("printed", cube, body=Body("petg", "printed")),
                    Instance("board", cube, body=Body("pcb_fr4", "bought")),
                    Instance("odd", cube, body=Body("steel", "printed", fill=1)),
                    Instance("bare", cube), box("known", cube)])
        self.assertEqual(out["result"], "unknown")
        self.assertEqual(sorted(out["without_mass"]), ["bare", "board", "odd", "printed"])
        self.assertNotIn("positions", out)
        self.assertNotIn("mass_g", out)
        self.assertEqual(out["bodies"], [dict(body="known", mass_g=1, com_mm=[5, 5, 5],
                                              mass_from="mass_g")])

    def test_the_command_takes_the_installed_bodies_of_a_state(self):
        checks = """
from agent3d import Body, Instance, Scene, State
def load():
    parts = tuple(Instance(n, (0, 10, 0, 10, z, z + 10), body=Body(mass_g=1))
                  for n, z in (("low", 0), ("lid", 10)))
    state = State("open", installed=("low",), absent={"lid": "taken off"})
    return Scene("m", parts), {"open": state}, {}
"""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text(checks)
            for state, code in (("open", 0), ("no", 1)):
                out = StringIO()
                with redirect_stdout(out):
                    self.assertEqual(main(["rest", "--state", state, "--project", folder]), code)
                if not code:
                    answer = json.loads(out.getvalue())
        self.assertEqual(answer["mass_g"], 1)
        self.assertIn("without a push", answer["limitation"])


class Sampled(unittest.TestCase):
    """The minima of the height over sampled directions are the rests."""

    def test_random_polyhedra(self):
        n = 40000
        i = np.arange(n) + 0.5
        phi, theta = np.arccos(1 - 2 * i / n), np.pi * (1 + 5 ** 0.5) * i
        directions = np.c_[np.sin(phi) * np.cos(theta), np.sin(phi) * np.sin(theta), np.cos(phi)]
        near = cKDTree(directions).query(directions, k=17)[1]  # every direction and its 16
        random = np.random.default_rng(1)
        for case in range(20):
            points = random.uniform(-20, 20, (12, 3))
            centre = points.mean(axis=0) + random.uniform(-4, 4, 3)
            heights = (directions @ points.T).max(axis=1) - directions @ centre
            here = np.arange(n)
            while True:  # descend from every direction
                lower = near[here, np.argmin(heights[near[here]], axis=1)]
                if (heights[lower] >= heights[here]).all():
                    break
                here = np.where(heights[lower] < heights[here], lower, here)
            found = _rests({"p": points}, centre, 1e-9)["positions"]
            downs = np.array([p["down"] for p in found])
            angles = np.degrees(np.arccos(np.clip(directions[np.unique(here)] @ downs.T, -1, 1)))
            with self.subTest(case=case):
                # Every deep rest has a sampled minimum at it ...
                # ... except where the barrier is below what the grid resolves.
                deep = [k for k, p in enumerate(found) if p["barrier_mm"] > 0.05]
                self.assertLess(angles[:, deep].min(axis=0).max(), 2.5)
                # ... and there is none elsewhere, apart from slips of the grid.
                for k in np.flatnonzero(angles.min(axis=1) > 2.5):
                    d = directions[np.unique(here)[k]]
                    self.assertGreater(_slope(points, centre, d), 0, d)


    def test_let_go_it_takes_the_steepest_way_down(self):
        random = np.random.default_rng(1)
        a = np.linspace(0, 2 * math.pi, 720)[:, None]
        for case in range(5):
            points = random.uniform(-20, 20, (12, 3))
            centre = points.mean(axis=0) + random.uniform(-4, 4, 3)
            out = _rests({"p": points}, centre, 1e-9)
            downs = np.array([p["down"] for p in out["positions"]])
            for side, index in out["from"].items():
                d = np.array(along(side, 1.0))
                for step in (0.003, 0.0003, 0.00003):
                    while True:
                        s = np.cross(d, (0.3, 0.5, 0.8))
                        s /= np.linalg.norm(s)
                        ring = d + step * (np.cos(a) * s + np.sin(a) * np.cross(d, s))
                        ring /= np.linalg.norm(ring, axis=1, keepdims=True)
                        heights = (np.vstack([d, ring]) @ (points - centre).T).max(axis=1)
                        if heights[1:].min() >= heights[0] - 1e-12:
                            break
                        d = ring[heights[1:].argmin()]
                with self.subTest(case=case, side=side):
                    self.assertEqual(index, int(np.argmax(downs @ d)))


def _slope(points, centre, d):
    """The height at d minus the lowest one 2 degrees around it. The ring is
    dense: the valleys of the height are sharp."""
    side = np.cross(d, (0.3, 0.5, 0.8))
    side /= np.linalg.norm(side)
    a = np.linspace(0, 2 * math.pi, 7200)[:, None]
    ring = d + 0.035 * (np.cos(a) * side + np.sin(a) * np.cross(d, side))
    ring /= np.linalg.norm(ring, axis=1, keepdims=True)
    heights = (np.vstack([d, ring]) @ (points - centre).T).max(axis=1)
    return heights[0] - heights[1:].min()


if __name__ == "__main__":
    unittest.main()
