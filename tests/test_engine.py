"""Tests for the engine: a group, a state and an operation."""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import sys
import unittest
from unittest import mock

from model_assembly_checker.assembly.engine import evaluate
from model_assembly_checker.operation import Operation, Step
from model_assembly_checker.scene import Body, Instance, Scene, State


BODY = Instance("body", (0, 1, 0, 4, 0, 4))
TAB = Instance("tab", (0, 1, 4, 6, 0, 4))
STOP = Instance("stop", (2, 3, 5, 6, 0, 4))
LIFT = Instance("lift", (2.0, 3.0, 4, 6, 4, 6))
SOLID = Instance("solid", (2, 3, 5, 6, 0, 4), object())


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

    def test_undecided_pair_is_not_a_clearance(self):
        def probe(*args):
            return dict(reason="unverified_CAD_bound", sweep_overlap_mm3=0.0,
                        sweep_distance_mm=0.0)

        out = evaluate(scene(SOLID), state("body", "tab", "solid"),
                       ("body", "tab"), Operation("right", (Step("+X", 12),)),
                       limit=0, probe=probe)
        self.assertEqual(out["result"], "unknown")
        self.assertEqual(out["unresolved"][0]["obstacle"], "solid")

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


class Rejected(unittest.TestCase):
    def test_group_must_be_installed(self):
        with self.assertRaises(ValueError):
            evaluate(scene(STOP), state("body", "stop"), ("body", "tab"),
                     Operation("right", (Step("+X", 12),)), limit=0)

    def test_unknown_group_is_rejected(self):
        with self.assertRaises(ValueError):
            evaluate(scene(STOP), state("body", "tab", "stop"), ("body", "ghost"),
                     Operation("right", (Step("+X", 12),)), limit=0)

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

    def test_every_body_of_the_scene_is_accounted_for_by_the_state(self):
        for reason, one in (
                (r"'assembled' neither installs nor names absent: \['stop'\]",
                 state("body", "tab")),
                (r"both installs and names absent: \['stop'\]",
                 state("body", "tab", "stop", absent=("stop",)))):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                evaluate(scene(STOP), one, ("body",),
                         Operation("right", (Step("+X", 12),)), limit=0)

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

    def test_a_solid_needs_the_cad_extra(self):
        with mock.patch.dict(sys.modules, {"model_assembly_checker.assembly.cad": None}), \
                self.assertRaisesRegex(ValueError, r"\[cad\]"):
            evaluate(scene(SOLID), state("body", "tab", "solid"), ("body",),
                     Operation("right", (Step("+X", 12),)), limit=0)

    def test_state_must_not_install_an_unknown_body(self):
        with self.assertRaises(ValueError):
            evaluate(scene(STOP), state("body", "tab", "ghost"), ("body",),
                     Operation("right", (Step("+X", 12),)), limit=0)

    def test_state_must_not_install_a_body_twice(self):
        with self.assertRaises(ValueError):
            evaluate(scene(STOP), state("body", "tab", "stop", "stop"), ("body",),
                     Operation("right", (Step("+X", 12),)), limit=0)

    def test_probe_must_answer_with_a_reason_or_a_witness(self):
        near = Instance("near", (2, 3, 4, 6, 0, 4), object())
        with self.assertRaises(ValueError):
            evaluate(scene(near), state("body", "tab", "near"), ("body", "tab"),
                     Operation("right", (Step("+X", 12),)), limit=0,
                     probe=lambda *args: dict(offset_mm=1.0))


if __name__ == "__main__":
    unittest.main()
