"""Every row of an overlap says where it is: a point inside the common solid; a
row of a short gap, a point in the middle of its narrowest place."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest

from agent3d import Body, Operation, Scene, Screw, State, Step, cad, fastening
from agent3d.boxes import along
from agent3d.checks import apart, engine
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

    def test_a_short_gap_says_where_the_way_is_narrowest(self):
        body = Body(material="bought_generic", made="bought")
        slider = cad.solid("slider", cad.box(0, 4, 0, 4, 0, 4), body)
        # 0.3 mm beside the way, far from where it starts; a ball, 0.2 mm below it
        rib = cad.solid("rib", cad.box(20, 22, 4.3, 6, 1, 3), body)
        ball = cad.solid("ball", cad.cad.Pos(12, 2, -1.2) * cad.cad.Sphere(1), body)
        state = State("s", installed=("slider", "rib", "ball"))
        for axis in ("+X", (1.0, 0.0, 0.0)):
            answer = engine.evaluate(Scene("m", (slider, rib, ball)), state, ("slider",),
                                     Operation("out", (Step(axis, 30),)), limit=0)
            at = {row["obstacle"]: row["at"] for row in answer["risks"]}
            for found, wanted, near in ((at["rib"], (21, 4.15, 2), (1.1, 0.1, 1.1)),
                                        (at["ball"], (12, 2, -0.1), (0.5, 0.5, 0.1))):
                for value, centre, off in zip(found, wanted, near):
                    self.assertAlmostEqual(value, centre, delta=off)

    def test_a_seat_and_the_way_apart_say_it_too(self):
        body = Body(material="bought_generic", made="bought")
        parts = (cad.solid("plug", cad.box(0, 4, 0, 4, 0, 4), body),
                 cad.solid("cup", cad.box(-2, 6, -2, 6, -2, 4) - cad.box(-0.1, 4.1, -0.1, 4.1, 0, 4),
                           body))
        state = State("s", installed=("plug", "cup"))
        answer = apart.answer(Scene("m", parts), state, [], workers=1)
        for row in answer["risks"]:
            x, y, z = row["at"]
            self.assertTrue(min(abs(x + 0.05), abs(x - 4.05), abs(y + 0.05), abs(y - 4.05)) < 0.05
                            or abs(z) < 0.05, row)
        self.assertTrue(answer["risks"])

    def test_a_screw_turns_out_of_its_nut_though_its_end_stands_out_of_it(self):
        nut = cad.box(-4, 4, -4, 4, -3, 0) - cad.cylinder(3.3, -3, 0)
        plate = cad.box(-10, 10, -10, 10, 0, 4) - cad.cylinder(4.5, 0, 4)
        steel = Body(material="bought_generic", made="bought", thread=True, hole=True)
        screw = Screw("bolt", at=(0, 0, 4), axis="-Z", thread_mm=4, length_mm=10, head_mm=(7, 3),
                      tool_mm=(8, 20), through={"plate": 4}, into="nut", state="s")
        scene, states, _ = fastening.expand(
            Scene("m", (cad.solid("plate", plate), cad.solid("nut", nut, steel)), screws=(screw,)),
            {"s": State("s", installed=("plate", "nut"))}, {})
        answer = apart.answer(scene, states["s"], [], workers=1)
        self.assertEqual((answer["result"], answer["knots"]), ("clear", []))
        for axis, result in (("+Z", "clear"), ("+X", "blocked")):
            answer = engine.evaluate(scene, states["s"], ("bolt",),
                                     Operation("out", (Step(axis, 20),)), limit=0)
            self.assertEqual(bool(answer["witnesses"] or answer["risks"]), axis == "+X", axis)

    def test_a_head_that_hits_less_than_the_thread_shares_is_still_found(self):
        steel = Body(material="bought_generic", made="bought", thread=True, hole=True)
        screw = Screw("bolt", at=(0, 0, 0), axis="-Z", thread_mm=4, length_mm=10, head_mm=(7, 3),
                      tool_mm=(8, 5), through={}, into="nut", state="s")
        for hole in (5, 6.4):  # a roof over the whole head, over its rim
            frame = (cad.box(-8, 8, -8, 8, -14, 31) - cad.box(-5, 5, -5, 5, 0, 30)
                     - cad.cylinder(3.3, -12, 0) - cad.cylinder(hole, 29, 32))
            scene, states, _ = fastening.expand(
                Scene("m", (cad.solid("nut", frame, steel),), screws=(screw,)),
                {"s": State("s", installed=("nut",))}, {})
            self.assertNotEqual(apart.answer(scene, states["s"], [], workers=1)["result"], "clear")
            answer = engine.evaluate(scene, states["s"], ("bolt",),
                                     Operation("out", (Step("+Z", 60),)), limit=0)
            self.assertNotEqual(answer["result"], "clear")

    def test_a_knot_judged_the_other_way_round_says_its_own_point(self):
        core = cad.box(-3, 3, -3, 3, -3, 3)
        cage = cad.box(-11, 10, -10, 10, -10, 10) - cad.box(-6, 6, -6, 6, -6, 6)
        for names in (("a", "b"), ("b", "a")):  # the order of the pair follows the shapes
            parts = (cad.solid(names[0], core), cad.solid(names[1], cage))
            solids = {part.id: part.shape for part in parts}
            answer = apart.answer(Scene("m", parts), State("s", installed=("a", "b")), [], workers=1,
                                 search=True)
            self.assertTrue(answer["witnesses"])
            for row in answer["witnesses"]:
                travel = cad.cad.Location(along(row["axis"], row["offset_mm"]))
                self.inside(row["at"], solids[row["obstacle"]], solids[row["moving"]].moved(travel))


if __name__ == "__main__":
    unittest.main()
