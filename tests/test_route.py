"""`route`: the way of a wire and the holes it proposes (R-ROUTE)."""
import unittest

from agent3d import Body, Instance, cad, routing
from agent3d.answer import Refusal
from agent3d.commands import route

PRINTED = Body(material="petg", made="printed", hole=False)
BOUGHT = Body(material="bought_generic", made="bought")


def box(name, *bounds, body=BOUGHT):
    return Instance(name, bounds, body=body)


def room(*inside):
    """A closed box of bought slabs, a connector at each end."""
    return [box("floor", -2, 42, -2, 22, -2, 0), box("roof", -2, 42, -2, 22, 20, 22),
            box("near", -2, 42, -2, 0, 0, 20), box("far", -2, 42, 20, 22, 0, 20),
            box("left", -2, 0, 0, 20, 0, 20), box("right", 40, 42, 0, 20, 0, 20),
            box("a", 0, 4, 7, 13, 7, 13), box("b", 36, 40, 7, 13, 7, 13), *inside]


def wall(*, low=0, high=20):
    return box("wall", 19, 21, low, high, 0, 20, body=PRINTED)


A, B = ("a", (4, 10, 10), "+X"), ("b", (36, 10, 10), "-X")


class Route(unittest.TestCase):
    def found(self, parts, ends=(A, B), **options):
        proposal, why = routing.find(parts, ends, 2.0, "lead", **options)
        self.assertIsNotNone(proposal, why)
        return proposal

    def test_a_printed_wall_is_drilled_across(self):
        proposal = self.found(room(wall()))
        hole, = proposal["holes"]
        self.assertEqual((hole["body"], hole["axis"], hole["diameter_mm"], hole["wall_mm"]),
                         ("wall", "X", 3.0, 2.0))
        rows = routing.described(proposal)
        self.assertEqual((rows[0]["outside"], routing.tight(proposal["wire"])), ("", []))

    def test_a_short_way_round_is_taken_instead(self):
        proposal = self.found(room(wall(high=14)))
        self.assertEqual(proposal["holes"], [])

    def test_no_holes_at_wall_cost_0(self):
        proposal, why = routing.find(room(wall()), (A, B), 2.0, "lead", wall_cost=0)
        self.assertIsNone(proposal)
        self.assertEqual(why, ["no way found at a grid of 0.5 mm: in it are wall"])

    def test_the_hole_keeps_off_a_screw_in_the_wall(self):
        screw = box("screw", 19, 21, 8, 12, 8, 12)
        proposal = self.found(room(wall(), screw))
        hole, = proposal["holes"]
        self.assertGreaterEqual(max(abs(hole["at"][1] - 10), abs(hole["at"][2] - 10)), 3.5)
        self.assertEqual(list(routing._bad_holes(proposal["grid"].parts, proposal["holes"])), [])

    def test_a_screw_hole_near_the_hole_is_an_edge(self):
        hole = cad.drill((19, 12.9, 10), (21, 12.9, 10), 1.0)
        parts = [cad.solid("wall", cad.box(19, 21, 0, 20, 0, 20) - hole, PRINTED)]
        holes = routing._holes(parts, [(17, 10, 10), (23, 10, 10)], 2.0)
        self.assertIn("0.90 mm from an edge", next(routing._bad_holes(parts, holes))[0])

    def test_a_wall_between_the_grid_points_is_seen(self):
        thin = box("wall", 19.6, 19.9, 0, 20, 0, 20, body=PRINTED)
        self.assertEqual(len(self.found(room(thin))["holes"]), 1)
        proposal, why = routing.find(room(thin), (A, B), 2.0, "lead", wall_cost=0)
        self.assertIsNone(proposal, why)

    def test_ends_off_the_grid_give_a_straight_wire_as_named(self):
        ends = (("a", (4, 10.3, 9.6), "+X"), ("b", (36, 10.3, 9.6), "-X"))
        points = self.found(room(wall()), ends)["wire"].wire.points
        self.assertEqual(points, ((4, 10.3, 9.6), (36, 10.3, 9.6)))

    def test_too_near_an_edge_is_named(self):
        parts = room(wall())
        holes = routing._holes(parts, [(17, 2, 10), (23, 2, 10)], 2.0)
        self.assertIn("0.50 mm from an edge", next(routing._bad_holes(parts, holes))[0])

    def test_through_the_outside_is_said(self):
        parts = [part for part in room() if part.id != "right"]
        parts.append(box("right", 40, 42, 0, 20, 0, 20, body=PRINTED))
        proposal = self.found(parts, (A, (None, (50, 10, 10), None)))
        self.assertEqual(routing.described(proposal)[0]["outside"], "through the outside")

    def test_a_tight_corner_is_named(self):
        ends = (A, ("b", (38, 13, 10), "+Y"))
        corner = routing.tight(self.found(room(), ends)["wire"])[0]
        self.assertLess(corner["radius_mm"], corner["min_mm"])

    def test_an_end_is_a_place_on_its_body(self):
        parts = {part.id: part for part in room()}
        self.assertEqual(route._end("a@4,10,10,+X", parts), ("a", (4.0, 10.0, 10.0), "+X"))
        for text, said in (("a", "not a place"), ("a@20,10,10", "16.0 mm from a")):
            with self.assertRaisesRegex(Refusal, said):
                route._end(text, parts)


if __name__ == "__main__":
    unittest.main()
