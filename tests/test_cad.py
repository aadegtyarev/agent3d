"""Solids that are not boxes: the CAD kernel behind the check."""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from model_assembly_checker import Operation, Scene, State, Step
from model_assembly_checker.assembly.engine import assembled, evaluate
from model_assembly_checker.assembly.runner import run_requests
from model_assembly_checker.assembly.variants import change
from model_assembly_checker.build import build
from model_assembly_checker.part_key import part_key
from model_assembly_checker.project import open_project, read
from model_assembly_checker.scene import Instance

try:
    import build123d as bd
    import numpy as np
    from model_assembly_checker import cad
    from model_assembly_checker.assembly.probe import probe
    from model_assembly_checker.assembly.triangles import mesh
except ImportError:
    bd = None


def setUpModule():
    if bd is None:
        raise unittest.SkipTest("the cad extra (build123d) is not installed")


BOUNDS = (0, 40, 0, 20, 0, 10)
EXAMPLE = Path(__file__).resolve().parents[1] / "examples/rounded"


class CrossSection(unittest.TestCase):
    """The section of a body is its solid: a box, or what the project draws."""

    def setUp(self):
        self.scene, self.states, self.requests = read(open_project(EXAMPLE))

    def test_a_battery_with_rounded_edges_passes_the_rib(self):
        out = run_requests(self.scene, self.states, self.requests)
        self.assertEqual(out["battery"]["result"], "clear")

    def test_the_same_battery_as_a_box_meets_the_rib(self):
        boxes = replace(self.scene, instances=tuple(
            replace(part, shape=None) if part.id == "battery" else part
            for part in self.scene.instances))
        out = run_requests(boxes, self.states, self.requests)
        self.assertEqual(out["battery"]["result"], "blocked")


class CachedSolids(unittest.TestCase):
    def test_a_solid_from_the_cache_is_the_same_body(self):
        # --since compares the versions: a warm build must not look changed.
        example = open_project(EXAMPLE)
        with tempfile.TemporaryDirectory() as cache:
            cold, warm = (build(example.PARTS, cache=cache) for _ in range(2))
            self.assertEqual(len(list(Path(cache).glob("*.pkl"))), len(cold))
        self.assertEqual({name: cad.version(shape) for name, shape in cold.items()},
                         {name: cad.version(shape) for name, shape in warm.items()})


class BetweenThePoses(unittest.TestCase):
    def test_a_contact_between_two_poses_of_the_grid_is_confirmed(self):
        # A fin on a plate meets a pin only for 2 mm of a 100 mm stroke.
        fin = cad.box(0, 40, 0, 10, 0, 1) + cad.box(20, 21, 0, 10, 0, 8)
        scene = Scene(model="fin", instances=(
            cad.solid("fin", fin), cad.solid("pin", cad.box(53.5, 54.5, 4, 6, 5, 9))))
        out = evaluate(scene, State("s", ("fin", "pin")), ("fin",),
                       Operation("right", (Step("+X", 100),)), limit=0)
        self.assertEqual(out["result"], "blocked")


class RoundBodiesOnTheMove(unittest.TestCase):
    """The sweep of the CAD kernel lost a part of the space of such bodies."""

    def moved(self, body, obstacle, axis, stroke):
        scene = Scene(model="m", instances=(cad.solid("a", body), cad.solid("b", obstacle)))
        return evaluate(scene, State("s", ("a", "b")), ("a",),
                        Operation("p", (Step(axis, stroke),)), limit=0)["result"]

    def test_a_ball_does_not_pass_through_a_wall(self):
        ball = bd.Rot(322.955, 7.245, 153.771) * bd.Sphere(4.49)
        wall = cad.box(24, 26, -20, 20, -20, 20)
        self.assertEqual(self.moved(ball, wall, "+X", 50), "blocked")

    def test_a_ring_passes_over_a_thinner_pin_only(self):
        for radius, expected in ((5.9, "clear"), (6.1, "blocked")):
            with self.subTest(radius):
                self.assertEqual(self.moved(bd.Torus(8, 2), bd.Cylinder(radius, 60), "+Z", 20),
                                 expected)

    def test_a_shaft_slides_in_a_hole_of_its_own_size(self):
        block = cad.box(-10, 10, -10, 10, 0, 10) - bd.Cylinder(4, 60)
        self.assertEqual(self.moved(bd.Cylinder(4, 30), block, "+Z", 20), "clear")


class AssembledSolids(unittest.TestCase):
    def test_solids_overlap_only_where_they_have_material(self):
        block = cad.box(-10, 10, -10, 10, 0, 10) - bd.Cylinder(4, 60)
        for radius, expected in ((3, "clear"), (4, "clear"), (4.2, "blocked")):
            scene = Scene("m", (cad.solid("a", block), cad.solid("b", bd.Cylinder(radius, 30))))
            with self.subTest(radius):
                self.assertEqual(assembled(scene, State("s", ("a", "b")))["result"], expected)


class CloseToTheSurface(unittest.TestCase):
    """Found by a review: triangles alone said clear."""

    def pair(self, a, b):
        return Scene("m", (cad.solid("a", a), cad.solid("b", b))), State("s", ("a", "b"))

    def test_triangles_lie_as_near_as_they_promise(self):
        for radius in (0.25, 5, 100):
            ball = bd.Rot(13, 27, 41) * bd.Sphere(radius)
            ball.mesh(1, 0.5)  # a coarse export was made before
            triangles, slack = mesh(ball)
            data = triangles.to_mesh64()
            corners = np.asarray(data.vert_properties)[:, :3][np.asarray(data.tri_verts)]
            near = np.linalg.norm(corners.mean(axis=1), axis=1).min()
            with self.subTest(radius):
                self.assertLess(radius - near, slack)

    def test_a_thin_overlap_is_found(self):
        block = cad.box(-10, 10, -10, 10, 0, 20)
        pin = bd.Pos(0, 0, 10) * bd.Cylinder(5.035, 20)
        plate = cad.box(-150, 150, -20, 20, -20, -4.97)
        for name, a, b in (("press fit", block - bd.Pos(0, 0, 10) * bd.Cylinder(5, 20), pin),
                           ("shaft in a plate", bd.Rot(0, 90, 0) * bd.Cylinder(5, 200), plate)):
            with self.subTest(name):
                self.assertEqual(assembled(*self.pair(a, b))["result"], "blocked")

    def test_a_turned_assembly_still_only_touches(self):
        """Issue 2: the rounding of the corners was taken for an overlap."""
        for angle in (-1.292, 17, 45, 101, -73.1):
            for depth, expected in ((0, "clear"), (1e-5, "blocked")):
                turn = bd.Pos(-66.5, 0, -55) * bd.Rot(0, angle, 0) * bd.Pos(66.5, 0, 55)
                camera = turn * cad.box(27.3 - depth, 32.3, 7, 16, -28.5, -19.5)
                bracket = turn * cad.box(25.8, 27.3, -20, 20, -30, -18)
                with self.subTest(angle=angle, depth=depth):
                    self.assertEqual(assembled(*self.pair(camera, bracket))["result"], expected)

    def test_a_low_fin_on_a_long_sliding_face_is_met(self):
        """Found by a review: a skin over the whole face hid the fin."""
        for angle in (0, 3, 31, -41, 73):
            turn = bd.Rot(angle, 0, 0)
            mover = turn * cad.box(0, 1, -100, 100, 0, 3)
            plate = turn * (cad.box(-2, 30, -105, 105, -3, 0) + cad.box(1.4, 1.9, -2, 2, -.5, .02))
            with self.subTest(angle):
                found = probe(cad.solid("a", mover), cad.solid("b", plate), "+X", 20.0, 0.0)
                self.assertNotEqual(found.get("reason"), "no_overlap")

    def test_a_large_ball_does_not_hide_a_pin(self):
        scene, state = self.pair(bd.Rot(13, 27, 41) * bd.Sphere(100),
                                 cad.box(99.5, 110, -1, 1, -1, 1))
        self.assertEqual(assembled(scene, state)["result"], "blocked")

    def test_a_surface_without_a_solid_is_never_clear(self):
        block = cad.box(0, 10, 0, 10, 0, 10)
        sheet = bd.Pos(0, 0, 20) * bd.Sphere(5).faces()[0]
        scene, state = self.pair(bd.Compound([block.solids()[0], sheet]),
                                 cad.box(-9, 9, -9, 9, 12, 30))
        self.assertEqual(assembled(scene, state)["result"], "unknown")

    def test_an_inside_out_solid_is_never_clear(self):
        scene, state = self.pair(bd.Solid(cad.box(0, 10, 0, 10, 0, 10).wrapped.Reversed()),
                                 cad.box(3, 20, 3, 20, 3, 20))
        self.assertEqual(assembled(scene, state)["result"], "unknown")


class DeclaredBounds(unittest.TestCase):
    def test_bounds_that_do_not_hold_the_solid_are_refused(self):
        part = replace(cad.solid("a", cad.box(*BOUNDS)), bounds=(0, 1, 0, 1, 0, 1))
        module = SimpleNamespace(load=lambda: (Scene("m", (part,)), {}, {}))
        with self.assertRaisesRegex(ValueError, "bounds of 'a' do not contain"):
            read(module)


class Solids(unittest.TestCase):
    def setUp(self):
        self.box = Instance("a", BOUNDS, cad.box(*BOUNDS))

    def test_a_box_grows_and_moves(self):
        grown = change(self.box, dict(axis="+Z", grow_mm=2.0))
        self.assertEqual([round(v, 6) for v in grown.bounds], [0, 40, 0, 20, 0, 12])
        moved = change(self.box, dict(axis="-Y", move_mm=2.0))
        self.assertEqual([round(v, 6) for v in moved.bounds], [0, 40, -2, 18, 0, 10])
        self.assertNotEqual(grown.geometry, moved.geometry)

    def test_another_shape_can_only_be_moved(self):
        hole = cad.box(*BOUNDS) - cad.box(10, 20, 5, 15, -1, 11)
        part = Instance("b", cad.bounds(hole), hole)
        with self.assertRaises(ValueError):
            change(part, dict(axis="+Z", grow_mm=1.0))
        self.assertEqual(round(change(part, dict(axis="+Z", move_mm=1.0)).bounds[5], 6), 11)


class Key(unittest.TestCase):
    def test_a_part_of_common_cad_operations_has_a_key(self):
        def part():
            block = bd.Box(10, 10, 10) - bd.Pos(0, 0, 5) * bd.Sphere(3) - bd.Cylinder(1, 20)
            return bd.fillet(block.edges().filter_by(bd.Axis.Z), 1)
        self.assertEqual(part_key(part), part_key(part))


if __name__ == "__main__":
    unittest.main()
