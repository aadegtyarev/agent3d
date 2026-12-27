"""Every row of an overlap says where it is: a point inside the common solid."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest

from agent3d import Operation, Scene, State, Step, cad
from agent3d.checks import engine
from agent3d.checks.disassemble import _mated


def ring():
    """A washer: the middle of its box is in the hole."""
    return cad.cylinder(10, 0, 2) - cad.cylinder(6, 0, 2)


class Where(unittest.TestCase):
    def inside(self, at, *solids):
        for solid in solids:
            self.assertTrue(any(one.is_inside(at) for one in solid.solids()), at)

    def test_at_rest_the_point_is_inside_both_solids(self):
        for one, other in ((ring(), cad.box(2, 9, -1, 1, 1, 5)), (ring(), ring())):
            row = engine.overlap_at_rest(cad.solid("a", one), cad.solid("b", other), 0)
            self.inside(row["at"], one, other)
        boxes = [cad.solid(name, cad.box(x, x + 4, 0, 2, 0, 2)) for name, x in (("a", 0), ("b", 3))]
        boxes = [engine.replace(part, shape=None) for part in boxes]
        self.assertEqual(engine.overlap_at_rest(*boxes, 0)["at"], [3.5, 1.0, 1.0])

    def test_on_a_way_straight_and_turning_the_point_is_where_it_happens(self):
        stop = cad.box(3, 5, -1, 1, 10, 12)
        scene = Scene("m", (cad.solid("ring", ring()), cad.solid("stop", stop)))
        state = State("s", installed=("ring", "stop"))
        for step in (Step("+Z", 30), Step("+Z", 30, angle_deg=1, about=(0, 0, 0),
                                          turn_axis="+Z")):
            answer = engine.evaluate(scene, state, ("ring",), Operation("up", (step,)), limit=0)
            row, = answer["witnesses"]
            moved = ring().moved(cad.cad.Location((0, 0, row["offset_mm"])))
            self.inside(row["at"], moved, stop)
            self.assertEqual(engine.what_is_wrong(row)["at"], row["at"])

    def test_more_overlap_than_at_rest_says_where(self):
        pin, plate = cad.cylinder(3, 0, 6), cad.box(-3, 3, -3, 3, 0, 2) - cad.cylinder(2.5, 0, 2)
        met = _mated(cad.solid("pin", pin), cad.solid("plate", plate), "+X", 8.0)
        self.assertEqual(met["why"], "more overlap than at rest")
        self.inside(met["at"], cad.box(-3, 3, -3, 3, 0, 2))

        # Only the block, moving back, drags through the long body: said in the block.
        long, block = cad.box(0, 10, 0, 2, 0, 2), cad.box(2, 4, 0, 2, 0, 2)
        met = _mated(cad.solid("long", long), cad.solid("block", block), "+X", 20.0)
        self.inside(met["at"], block)


if __name__ == "__main__":
    unittest.main()
