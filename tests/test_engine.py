"""Tests for the engine: a group, a state and an operation."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from agent3d import cad
from agent3d.checks import mated
from agent3d.checks.engine import assembled, evaluate
from agent3d.operation import Operation, Step
from agent3d.project import read
from agent3d.scene import Body, Instance, Scene, State


BODY = Instance("body", (0, 1, 0, 4, 0, 4))
TAB = Instance("tab", (0, 1, 4, 6, 0, 4))
STOP = Instance("stop", (2, 3, 5, 6, 0, 4))
LIFT = Instance("lift", (2.0, 3.0, 4, 6, 4, 6))


def scene(*extra):
    return Scene(model="test", instances=(BODY, TAB, *extra))


def state(*installed, excluded=(), absent=()):
    return State(name="assembled", installed=tuple(installed),
                 excluded={i: "moves with its module" for i in excluded},
                 absent={i: "taken off" for i in absent})


class Path(unittest.TestCase):
    def move(self, operation, extra=(), st=None, group=("body", "tab")):
        installed = ("body", "tab") + tuple(i.id for i in extra)
        return evaluate(scene(*extra), st or state(*installed), group, operation, limit=0)

    def test_one_step_reports_the_witness(self):
        out = self.move(Operation("right", (Step("+X", 12),)), (STOP,))
        self.assertEqual(out["result"], "blocked")
        witness = out["witnesses"][0]
        self.assertEqual((witness["moving"], witness["obstacle"], witness["method"],
                          witness["offset_mm"], witness["overlap_mm3"], witness["step"],
                          witness["axis"], witness["path_mm"]),
                         ("tab", "stop", "box_peak", 2.0, 4.0, 1, "+X", 2.0))
        # The witness also says how close the pair was and how much it needs.
        self.assertEqual(witness["gap_mm"], 0.0)
        self.assertIsNone(witness.get("required_mm"))

    def test_second_step_reports_its_own_step(self):
        # The lift is above the tab: only the second step meets it.
        out = self.move(Operation("right then up", (Step("+X", 2), Step("+Z", 4))), (LIFT,))
        self.assertEqual(out["result"], "blocked")
        witness = out["witnesses"][0]
        self.assertEqual((witness["obstacle"], witness["step"], witness["axis"]),
                         ("lift", 2, "+Z"))
        self.assertEqual(witness["path_mm"], 4.0)
        self.assertEqual([s["axis"] for s in out["steps"]], ["+X", "+Z"])

    def test_free_path_is_clear(self):
        out = self.move(Operation("up", (Step("+Z", 4),)))
        self.assertEqual((out["result"], out["witnesses"], out["unresolved"]),
                         ("clear", [], []))

    def test_touch_is_not_an_overlap_and_a_small_penetration_is(self):
        for low, result, volume in ((6.0, "clear", None), (5.8, "blocked", 0.8)):
            wall = Instance("wall", (2, 3, low, low + 1, 0, 4))
            out = self.move(Operation("right", (Step("+X", 12),)), (wall,))
            self.assertEqual(out["result"], result)
            if volume:
                self.assertAlmostEqual(out["witnesses"][0]["overlap_mm3"], volume)

    def test_the_gap_is_compared_with_the_margin(self):
        printed = dict(material="petg", made="printed", hole=False)
        for gap, result in ((0.0, "at_risk"), (0.5, "at_risk"), (1.5, "clear")):
            # The contact of each body is 50 mm from its mounting datum.
            # The largest dimension of each body is 50 mm.
            first = Instance("a", (0, 50, 0, 1, 0, 1), body=Body(**printed))
            second = Instance("b", (50 + gap, 100 + gap, 0, 1, 0, 1),
                              body=Body(**printed))
            out = evaluate(Scene(model="test", instances=(first, second)),
                           state("a", "b"), ("a",),
                           Operation("up", (Step("+Z", 5),)), limit=0)
            self.assertEqual(out["result"], result, gap)

    def test_excluded_instance_is_not_an_obstacle(self):
        out = self.move(Operation("right", (Step("+X", 12),)), (STOP,),
                        state("body", "tab", "stop", excluded=("stop",)))
        self.assertEqual(out["result"], "clear")

    def test_answer_repeats_the_conditions(self):
        out = self.move(Operation("right", (Step("+X", 12),)))
        self.assertEqual((out["model"], out["state"], out["group"], out["operation"],
                          out["limit_mm3"]), ("test", "assembled", ["body", "tab"],
                                              "right", 0))
        self.assertEqual(out["rule"], "clearance-2")

    def test_instance_outside_the_state_is_never_an_obstacle(self):
        # The stop exists in the scene but is not installed in this state.
        out = self.move(Operation("right", (Step("+X", 12),)), (STOP,),
                        state("body", "tab", absent=("stop",)))
        self.assertEqual((out["result"], out["witnesses"], out["unresolved"]),
                         ("clear", [], []))

    def test_witness_counts_the_distance_travelled(self):
        # A path that comes back to its start still travels.
        out = self.move(Operation("out and back", (Step("+X", 2), Step("-X", 2))), (STOP,))
        self.assertEqual(out["result"], "blocked")
        self.assertEqual(out["witnesses"][0]["path_mm"], 2.0)


class TiltedPath(unittest.TestCase):
    """A path of an axis step and then a step along a vector, of a product turned
    30 degrees (issue 32); the case of tests/faults/fault_check.py."""

    def test_a_step_along_a_vector_is_judged_in_a_turned_frame_and_placed_in_the_model(self):
        from tests.faults import runner  # noqa: F401, puts the folder of the cases on the path
        import fault_check
        out = {}
        for rib in (0, 4):
            built, states, requests = fault_check.tilted_slot(rib)
            operation = requests["block out"]["paths"][0]
            out[rib] = evaluate(built, states["closed"], ("block",), operation, limit=0)
        self.assertEqual((out[0]["result"], out[0]["unresolved"]), ("clear", []))
        witness = out[4]["witnesses"][0]
        self.assertEqual((out[4]["result"], witness["step"]), ("blocked", 2))
        self.assertEqual(witness["axis"], operation.steps[1].axis)
        rib = fault_check.cad.box(16, 20, -7, 7, 0, 4).moved(fault_check.Rotation(0, 30, 0))
        low, high = cad.bounds(rib)[::2], cad.bounds(rib)[1::2]
        self.assertTrue(all(a - 0.5 <= v <= b + 0.5 for a, v, b in zip(low, witness["at"], high)),
                        witness["at"])


class Refused(unittest.TestCase):
    """What project.read() does not let through to the engine."""

    def refused(self, reason, one=None, st=None, group=("body",)):
        request = dict(state="s", group=group, limit_mm3=0,
                       paths=[Operation("right", (Step("+X", 12),))])
        module = SimpleNamespace(load=lambda: (
            one or scene(STOP), {"s": st or state("body", "tab", "stop")}, {"r": request}))
        with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
            read(module)

    def test_a_wrong_state_or_group(self):
        self.refused("not installed", st=state("body", "stop", absent=("tab",)),
                     group=("body", "tab"))
        self.refused("not installed", group=("ghost",))
        self.refused("empty or ambiguous", group=("body", "body"))
        self.refused(r"does not have: \['ghost'\]", st=state("body", "tab", "stop", "ghost"))
        self.refused("installs an instance twice", st=state("body", "tab", "stop", "stop"))
        self.refused(r"neither installs nor names absent: \['stop'\]", st=state("body", "tab"))
        self.refused(r"both installs and names absent: \['stop'\]",
                     st=state("body", "tab", "stop", absent=("stop",)))

    def test_a_wrong_body(self):
        self.refused("duplicate instance ID", one=scene(STOP, STOP))
        self.refused("minimum must be below",
                     one=scene(Instance("stop", (3, 2, 5, 6, 0, 4))))


class Assembled(unittest.TestCase):
    """The bodies of a state where they stand, without any movement."""
    A = Instance("a", (0, 10, 0, 10, 0, 10))
    INSIDE = Instance("b", (9, 20, 0, 10, 0, 10))
    BESIDE = Instance("b", (10, 20, 0, 10, 0, 10))

    def check(self, second, first=A, **edits):
        return assembled(Scene(model="m", instances=(first, second)),
                         State("s", ("a", "b"), **edits))

    def test_an_overlap_is_found_and_a_touch_is_not_one(self):
        out = self.check(self.INSIDE)
        self.assertEqual((out["result"], out["witnesses"]),
                         ("blocked", [dict(bodies=["a", "b"], method="box", overlap_mm3=100,
                                           at=[9.5, 5.0, 5.0])]))
        self.assertEqual(self.check(self.BESIDE)["result"], "clear")

    def test_what_the_project_names_is_not_judged_and_is_shown(self):
        mated = self.check(self.INSIDE, mated={("b", "a"): "a plug in its socket"})
        self.assertEqual((mated["result"], mated["mated"]),
                         ("clear", [dict(bodies=["a", "b"], method="box", overlap_mm3=100,
                                         at=[9.5, 5.0, 5.0], why="a plug in its socket",
                                     declared="mated", depth_mm=1.0)]))
        self.assertEqual(self.check(self.INSIDE, excluded={"b": "a wire"})["result"], "clear")

    def test_a_screw_that_overlaps_its_hole_must_be_named(self):
        screw = replace(self.INSIDE, body=Body(material="screw", thread=True))
        out = self.check(screw, replace(self.A, body=Body(material="petg", hole=True)))
        self.assertEqual(out["result"], "blocked")

    def test_a_state_that_does_not_fit_the_scene_is_unknown(self):
        out = assembled(Scene(model="m", instances=(self.A, self.BESIDE)), State("s", ("a",)))
        self.assertEqual(out["result"], "unknown")


class Rejected(unittest.TestCase):
    def test_a_state_may_name_absent_what_a_partial_scene_lacks(self):
        out = evaluate(scene(), state("body", "tab", absent=("lid",)), ("body",),
                       Operation("left", (Step("-X", 1),)), limit=0)
        self.assertEqual(out["result"], "clear")

    def test_operation_needs_a_step(self):
        with self.assertRaises(ValueError):
            evaluate(scene(STOP), state("body", "tab", "stop"), ("body",),
                     Operation("nothing", ()), limit=0)

    def test_a_body_that_is_not_a_box_may_move(self):
        # A body of any shape may move: the kernel sweeps it along the way.
        solid = Instance("solid", (0, 1, 0, 4, 0, 4), object())
        seen = []

        def probe(moving, fixed, axis, stroke, limit, offset=(0.0, 0.0, 0.0)):
            seen.append((moving.id, fixed.id, offset))
            return dict(reason="no_contact", gap_mm=1.0)

        out = evaluate(scene(solid), state("body", "tab", "solid"), ("solid",),
                       Operation("right", (Step("+X", 12),)), limit=0, probe=probe)
        self.assertEqual(seen, [("solid", "body", (0.0, 0.0, 0.0)),
                                ("solid", "tab", (0.0, 0.0, 0.0))])
        self.assertEqual(out["result"], "clear")

    def test_the_probe_is_told_where_the_group_stands(self):
        solid = Instance("solid", (0, 1, 0, 4, 0, 4), object())
        seen = []

        def probe(moving, fixed, axis, stroke, limit, offset=(0.0, 0.0, 0.0)):
            seen.append(offset)
            return dict(reason="no_contact", gap_mm=1.0)

        evaluate(scene(solid), state("body", "tab", "solid"), ("solid",),
                 Operation("aside then up", (Step("+Y", 3, mode="shift"),
                                             Step("+Z", 12))), limit=0, probe=probe)
        self.assertEqual(seen, [(0.0, 3.0, 0.0), (0.0, 3.0, 0.0)])

    def test_a_pair_that_overlaps_is_never_free(self):
        # Even when the pair needs no clearance at all, an overlap in the
        # model is a blocker.
        exact = Body(material="petg", made="printed", tol_mm=0.0, measured=True,
                     compensated=True, hole=False)
        first = Instance("first", (0, 2, 0, 2, 0, 2), body=exact)
        second = Instance("second", (1, 3, 0, 2, 0, 2), body=exact)
        out = evaluate(Scene(model="test", instances=(first, second)),
                       state("first", "second"), ("first",),
                       Operation("right", (Step("+X", 1),)), limit=0)
        self.assertEqual(out["result"], "blocked")
        self.assertTrue(out["witnesses"])

    def test_an_unknown_material_apart_from_a_solid_is_unresolved(self):
        # The boxes are apart, but nobody knows what margin the pair needs.
        unknown = Instance("odd", (20, 21, 0, 4, 0, 4), object(),
                           body=Body(material="unobtainium"))
        out = evaluate(scene(unknown), state("body", "tab", "odd"), ("body",),
                       Operation("right", (Step("+X", 12),)), limit=0,
                       probe=lambda *args: self.fail("the kernel is not asked"))
        self.assertEqual(out["result"], "unknown")
        self.assertEqual(out["unresolved"][0]["obstacle"], "odd")

    def test_a_bound_without_a_pose_and_without_a_need_is_unresolved(self):
        # No material is declared, so only the geometry could answer - and it
        # found the passed space in the obstacle, but no pose that confirms it.
        near = Instance("near", (2, 3, 2, 6, 0, 4), object())
        out = evaluate(scene(near), state("body", "tab", "near"), ("tab",),
                       Operation("right", (Step("+X", 12),)), limit=0,
                       probe=lambda *args: dict(reason="no_pose_witness", gap_mm=0.0))
        self.assertEqual(out["result"], "unknown")

    def test_a_passed_space_no_pose_explains_is_never_free(self):
        # Also not for a pair with a known need, and not for a thread.
        for moving, fixed in (
                (dict(material="petg", made="printed"), dict(material="petg", made="printed")),
                (dict(material="bought_generic", made="bought", thread=True),
                 dict(material="petg", made="printed", hole=True))):
            parts = (Instance("a", (0, 1, 0, 1, 0, 1), object(), body=Body(**moving)),
                     Instance("b", (5, 6, 0, 1, 0, 1), body=Body(**fixed)))
            out = evaluate(Scene(model="test", instances=parts), state("a", "b"), ("a",),
                           Operation("right", (Step("+X", 12),)), limit=0,
                           probe=lambda *args: dict(reason="no_pose_witness", gap_mm=0.0))
            self.assertEqual((out["result"], out["threaded"], out["risks"]),
                             ("unknown", [], []))

    def test_an_operation_cannot_end_with_a_shift(self):
        with self.assertRaisesRegex(ValueError, "ends with a shift"):
            evaluate(scene(), state("body", "tab"), ("body",),
                     Operation("up, aside", (Step("+Z", 9), Step("+X", 5, mode="shift"))),
                     limit=0)

    def test_a_threaded_pair_is_never_free(self):
        # A screw in a hole is interference by design: the pair is named as
        # a thread and is not called free.
        screw = Instance("screw", (2, 3, 5, 6, 0, 4),
                         body=Body(material="bought_generic", made="bought",
                                   thread=True))
        part = Instance("part", (0, 1, 0, 4, 0, 4),
                        body=Body(material="petg", made="printed", hole=True))
        out = evaluate(Scene(model="test", instances=(screw, part)),
                       state("screw", "part"), ("screw",),
                       Operation("right", (Step("+X", 12),)), limit=0)
        self.assertEqual(out["result"], "clear")
        threaded = [(row["moving"], row["obstacle"]) for row in out["threaded"]]
        self.assertEqual(threaded, [("screw", "part")])
        self.assertIn("thread", out["threaded"][0]["reason"])


PRINTED = Body(material="petg", made="printed", hole=False)


def solids(*shapes, **state_of):
    """A scene of printed solids, the first one moving: a, b, c…"""
    parts = tuple(cad.solid(name, shape, PRINTED) for name, shape in zip("abc", shapes))
    return Scene("m", parts), State("s", tuple(p.id for p in parts), **state_of)


def move(pair, *steps):
    scene, state = pair
    steps = tuple(Step(axis, stroke) for axis, stroke in steps)
    return evaluate(scene, state, ("a",), Operation("move", steps), limit=0)


def boxes(*bounds, **state_of):
    """The same with bodies that are exactly their box."""
    parts = tuple(Instance(name, one, body=PRINTED) for name, one in zip("abc", bounds))
    return Scene("m", parts), State("s", tuple(p.id for p in parts), **state_of)


class Seats(unittest.TestCase):
    """A pair that only touches where the path starts and separates on it."""
    BASE = (0, 10, 0, 10, 0, 2)
    ON = (0, 10, 0, 10, 2, 4)

    def test_lifting_off_a_seat_is_clear_and_listed(self):
        for pair in (boxes(self.ON, self.BASE),
                     solids(cad.box(*self.ON), cad.box(*self.BASE))):
            out = move(pair, ("+Z", 10))
            self.assertEqual((out["result"], out["risks"]), ("clear", []))
            seat, = out["seats"]
            self.assertAlmostEqual(seat["after_mm"], 2 * seat["required_mm"])
            self.assertAlmostEqual(seat["gap_mm"], seat["after_mm"])

    def test_a_curved_body_leaves_its_seat(self):
        ball = cad.ball((5, 5, 5), 3)
        out = move(solids(ball, cad.box(*self.BASE)), ("+Z", 10))
        self.assertEqual((out["result"], len(out["seats"])), ("clear", 1))

    def test_a_wall_beside_the_seat_is_still_a_shortage_and_says_its_gap(self):
        base = cad.box(*self.BASE) + cad.box(10.2, 11, 0, 10, 0, 20)
        out = move(solids(cad.box(*self.ON), base), ("+Z", 10))
        self.assertEqual(out["result"], "at_risk")
        risk, = out["risks"]
        self.assertAlmostEqual(risk["gap_mm"], 0.2, places=3)
        self.assertGreater(risk["after_mm"], 0)

    def test_sliding_along_a_seat_stays_at_risk(self):
        for pair in (boxes(self.ON, self.BASE),
                     solids(cad.box(*self.ON), cad.box(*self.BASE))):
            out = move(pair, ("+X", 5))
            self.assertEqual((out["result"], out["risks"][0]["gap_mm"]), ("at_risk", 0.0))
            self.assertNotIn("seats", out)

    def test_a_seat_too_steep_for_the_move_stays_at_risk(self):
        # The seat is inclined 80 deg: lifting 2 x required gives a gap of 0.35 x required.
        import build123d as bd

        def half(z):
            return bd.Rot(0, 80, 0) * bd.Pos(0, 0, z) * bd.Box(6, 6, 2)
        out = move(solids(half(1), half(-1)), ("+Z", 10))
        self.assertEqual(out["result"], "at_risk")
        risk, = out["risks"]
        self.assertAlmostEqual(risk["gap_mm"], risk["after_mm"] * 0.17365, places=3)

    def test_a_lip_or_a_rib_beside_the_seat_is_not_left_aside(self):
        # 0.5 mm deep, no side gap: gone after 2 x required, still there at once.
        lip = cad.box(0, 60, 0, 40, 20, 22) + cad.box(2, 58, 2, 38, 19.5, 20)
        case = cad.box(0, 60, 0, 40, 0, 20) - cad.box(2, 58, 2, 38, 2, 21)
        out = move(solids(lip, case), ("+Z", 30))
        self.assertEqual(out["result"], "at_risk")
        self.assertLess(out["risks"][0]["gap_mm"], out["risks"][0]["required_mm"] / 4)

    def test_an_overlap_within_the_limit_is_no_seat(self):
        scene, state = boxes((0, 10, 0, 10, 1.991, 4), self.BASE)
        out = evaluate(scene, state, ("a",), Operation("up", (Step("+Z", 10),)), limit=1)
        self.assertEqual(out["result"], "at_risk")

    def test_a_step_no_longer_than_the_travel_decides_nothing(self):
        out = move(boxes(self.ON, self.BASE), ("+Z", 0.5))
        self.assertEqual((out["result"], out["risks"][0]["gap_mm"]), ("at_risk", 0.0))

    def test_a_later_step_has_no_seat(self):
        out = move(boxes(self.ON, self.BASE), ("+Z", 5), ("-Z", 5), ("+Z", 5))
        self.assertEqual(out["result"], "at_risk")

    def test_an_overlap_on_the_way_stays_blocked(self):
        hook = cad.box(*self.BASE) + cad.box(10, 12, 0, 10, 0, 12) + cad.box(8, 12, 0, 10, 10, 12)
        self.assertEqual(move(solids(cad.box(*self.ON), hook), ("+Z", 10))["result"], "blocked")


class MatedMoves(unittest.TestCase):
    """A mated pair on a straight path: apart, dragged through, or grown into."""
    MATED = {("a", "b"): "a soft lip"}
    PLUG = cad.box(4, 6, 4, 6, 0, 5)
    BLOCK = cad.box(0, 10, 0, 10, 0, 10)

    def test_a_plug_leaves_its_socket(self):
        socket = cad.box(0, 10, 0, 10, 0, 5) - cad.box(4.1, 5.9, 4.1, 5.9, 0, 5)
        out = move(solids(self.PLUG, socket, mated=self.MATED), ("+Z", 10))
        self.assertEqual((out["result"], out["risks"]), ("clear", []))
        row, = out["mated"]
        self.assertEqual(row["why"], "a soft lip")
        self.assertGreater(row["rest_mm3"], 0)

    def test_a_plug_inside_a_solid_block_is_never_clear(self):
        for axis in ("+Z", "+X", "-Y"):
            out = move(solids(self.PLUG, self.BLOCK, mated=self.MATED), (axis, 20))
            self.assertEqual(out["result"], "at_risk", axis)
            self.assertIn("drags through", out["risks"][0]["reason"])

    def test_a_small_new_overlap_beside_a_large_one_at_rest_is_told(self):
        # 16 000 mm3 at rest; a hook takes 24 mm3 elsewhere on the way.
        frame = cad.box(0, 40, 0, 40, -10, 10) + cad.box(-5, -1, 0, 40, -10, 40) \
            + cad.box(-2, 0, 0, 40, -10, -1) + cad.box(-2, 3, 0, 4, 30, 35)
        out = move(solids(cad.box(0, 40, 0, 40, 0, 20), frame, mated=self.MATED), ("+Z", 60))
        self.assertEqual(out["result"], "at_risk")
        risk, = out["risks"]
        self.assertGreater(risk["new_mm3"], 0)
        self.assertGreater(risk["path_mm"], 0)

    def test_a_mated_pair_that_shares_nothing_is_an_ordinary_one(self):
        base = cad.box(0, 10, 0, 10, 0, 2) + cad.box(10.02, 12, 0, 10, 0, 30)
        pair = solids(cad.box(0, 10, 0, 10, 2, 4), base, mated=self.MATED)
        self.assertEqual(move(pair, ("+Z", 20))["result"], "at_risk")

    def test_a_mated_pair_is_counted_as_without_clearance(self):
        out = move(boxes((4, 6, 4, 6, 1, 5), (0, 10, 0, 10, 0, 10), mated=self.MATED), ("+Z", 20))
        self.assertEqual(out["clearance_not_evaluated"], 1)

    def test_boxes_are_judged_by_the_same_rule(self):
        pair = boxes((4, 6, 4, 6, 1, 5), (0, 10, 0, 10, 0, 10), mated=self.MATED)
        self.assertEqual(move(pair, ("+Z", 20))["result"], "at_risk")

    def test_an_overlap_that_grows_is_blocked_with_its_largest_volume(self):
        # A lip 1 mm into the body; midway a bump takes 2 mm, then it ends.
        lip = cad.box(0, 2, 0, 2, 0, 2)
        body = cad.box(1, 4, 0, 2, 0, 2) + cad.box(0, 4, 0, 2, 5, 7)
        out = move(solids(lip, body, mated=self.MATED), ("+Z", 10))
        self.assertEqual(out["result"], "blocked")
        row, = out["witnesses"]
        self.assertAlmostEqual(row["rest_mm3"], 4)
        self.assertAlmostEqual(row["overlap_mm3"], 8)  # the whole bump: 2 x 2 x 2
        self.assertGreater(row["offset_mm"], 0)

    def test_a_later_step_does_not_spend_the_overlap_at_rest_elsewhere(self):
        # Pulled out of a socket that holds 8 mm3 of it, then pushed 1 mm3 into
        # another place of the same body: less than at rest, and yet new.
        plug = cad.box(0, 2, 0, 2, 0, 2)
        body = cad.box(0, 2, 0, 2, 0, 2) + cad.box(2.5, 3, 0, 2, 3, 6)
        out = move(solids(plug, body, mated=self.MATED), ("+Z", 3), ("+X", 1.5))
        self.assertNotEqual(out["result"], "clear")


class PosesTest(unittest.TestCase):
    """What mated._poses asks of each pose."""

    STEP = SimpleNamespace(axis="+Z", stroke=3.0)

    def run_poses(self, shared, rest=1.0):
        box = SimpleNamespace(bounds=(0, 1, 0, 1, 0, 1), shape=None)
        with patch.object(mated, "_shared_at", lambda *_: iter(shared)), \
                patch.object(mated, "contact_window", lambda *_: (0.0, 3.0)):
            return mated._poses(box, box, self.STEP, (0, 0, 0), rest, 0.0)

    def test_a_growth_does_not_pay_for_the_volume_outside_the_rest(self):
        asked = []
        def ask(pose):
            asked.append(pose)
            return 0.0
        shared = [(1.0, 0.0, lambda pose=pose: ask(pose)) for pose in range(13)]
        shared[3] = (9.0, 0.0, lambda: ask(3))
        grown, volume, distance, elsewhere, _ = self.run_poses(shared)
        self.assertEqual((grown, volume, distance, elsewhere), (True, 9.0, 0.75, (0.0, 0.0)))
        self.assertEqual(asked, [0, 1, 2])

    def test_the_earlier_pose_keeps_a_tie_and_nothing_new_is_nowhere(self):
        calls = [(1.0, 0.0, lambda value=value: value) for value in (0.0, 2.0, 5.0, 5.0, 1.0)]
        *_, elsewhere, _ = self.run_poses(calls * 3)
        self.assertEqual(elsewhere, (5.0, 0.5))
        *_, elsewhere, _ = self.run_poses([(1.0, 0.0, lambda: 0.0)] * 13)
        self.assertEqual(elsewhere, (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
