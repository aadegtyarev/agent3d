"""Tests for the space a body passes: whole patches of its surface drawn out
give the same as a prism over every triangle."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest
from unittest.mock import patch

import manifold3d
import numpy as np

from agent3d import Step
from agent3d.cad import box, cad, solid
from agent3d.checks import engine, triangles

UNION = manifold3d.OpType.Add


def prisms(body, way):
    mesh = body.to_mesh64()
    corners = np.asarray(mesh.vert_properties)[:, :3][np.asarray(mesh.tri_verts)]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    return manifold3d.Manifold.batch_boolean(
        [body, body.translate(way),
         *(manifold3d.Manifold.hull_points(np.vstack([one, one + way]))
           for one in corners[normals @ np.array(way) > 0])], UNION)


class PassedSpace(unittest.TestCase):
    def test_it_is_that_of_every_triangle(self):
        cup = box(0, 20, 0, 20, 0, 15) - box(2, 18, 2, 18, 2, 15)
        bodies = dict(cup=cup - cad.Location((10, 0, 8)) * cad.Cylinder(3, 60, rotation=(90, 0, 0)),
                      ring=cad.Torus(10, 3), ball=cad.Sphere(6) - cad.Cylinder(2, 20),
                      two=box(0, 5, 0, 5, 0, 5) + box(9, 14, 0, 5, 0, 5))
        for name, shape in bodies.items():
            body = triangles.mesh(shape)[0]
            for way in ((0, 0, 30), (0, -4, 0), (3, 40, -20), (0.01, 0, 0)):
                with self.subTest(name=name, way=way):
                    new, old = triangles.swept(body, way), prisms(body, way)
                    self.assertAlmostEqual((old - new).volume(), 0, delta=0.01)
                    self.assertAlmostEqual((new - old).volume(), 0, delta=0.01)


class Leaving(unittest.TestCase):
    def test_a_collision_seen_only_after_a_later_travel_counts(self):
        part, seat = solid("a", box(0, 5, 0, 5, 0, 5)), solid("b", box(0, 5, 0, 5, -5, 0))
        answers = [(engine.RISK, dict(gap_mm=0.0)), (engine.WITNESS, dict(overlap_mm3=1.0))]
        with patch.object(engine, "_after", side_effect=answers):
            kind, _ = engine._leaving(part, seat, Step("+X", 30), 0.0, None, dict(required_mm=1.0))
        self.assertIs(kind, engine.WITNESS)


if __name__ == "__main__":
    unittest.main()
