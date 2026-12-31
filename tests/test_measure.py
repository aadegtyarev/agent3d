"""Which unmeasured bodies are worth measuring first."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest

from agent3d import Body, Instance, Operation, Scene, State, Step
from agent3d.checks.engine import _needs, _row
from agent3d.checks.measure import measure_first, waits_for_a_size
from agent3d.checks.runner import answer

# A declared envelope has no tolerance of its own: only the guess of 1 mm counts.
MEASURED = Body(material="petg", made="virtual")
GUESSED = Body(material="petg", made="virtual", measured=False)


def run(*bodies):
    """The answer of one box moving +X past the others."""
    scene = Scene("m", tuple(Instance(name, bounds, body=body) for name, bounds, body in bodies))
    states = {"s": State("s", installed=tuple(part.id for part in scene.instances))}
    request = dict(state="s", group=(bodies[0][0],), limit_mm3=0,
                   paths=[Operation("+X", (Step("+X", 20),))])
    return measure_first({"r": answer(scene, states, request)}, scene.instances)


def beside(y):
    return (15, 20, y, y + 2, 0, 10)


MOVER = (0, 10, 0, 10, 0, 10)


class MeasureFirst(unittest.TestCase):
    def test_a_guess_that_holds_a_gap_back_is_named_with_the_room_left(self):
        rows = run(("mover", MOVER, MEASURED), ("near", beside(10.4), GUESSED),
                               ("far", beside(-5), GUESSED),
                               ("touching", (0, 10, 0, 10, 10, 12), GUESSED))
        self.assertEqual(rows, [dict(body="near", helps_requests=["r"], gap_mm=0.4, may_grow_mm=0.4,
                                     towards_body="mover")])

    def test_a_gap_on_the_way_out_that_a_tolerance_must_settle_is_told(self):
        board = Body(material="pcb_fr4", made="bought", measured=False)
        one, two = (Instance(name, MOVER, body=board) for name in ("one", "two"))
        row = _row(one, two, _needs(one, two), 0.7)  # 0.6 mm asked of two measured, 2.6 as guessed
        self.assertTrue(waits_for_a_size(row))
        self.assertFalse(waits_for_a_size(dict(row, gap_mm=0.0)))
        self.assertFalse(waits_for_a_size(dict(row, gap_mm=0.4)))  # short even measured
        self.assertFalse(waits_for_a_size(dict(row, after_mm=1.0)))  # a seat is sampled by the guess
        rows = measure_first({"apart:s": dict(result="clear", unmeasured=[row])}, (one, two))
        self.assertEqual([(r["body"], r["gap_mm"], r["towards_body"], r["helps_requests"])
                          for r in rows],
                         [("one", 0.7, "two", ["apart:s"]), ("two", 0.7, "one", ["apart:s"])])

    def test_two_guesses_on_one_gap_are_to_be_measured_together(self):
        rows = run(("mover", MOVER, GUESSED), ("near", beside(10.5), GUESSED))
        self.assertEqual([(row["body"], row["also_measure"], row["towards_body"], row["may_grow_mm"],
                           row["shared_with_other"]) for row in rows],
                         [("mover", ["near"], "near", 0.5, True),
                          ("near", ["mover"], "mover", 0.5, True)])

    def test_a_body_of_an_undecided_pair_is_not_in_the_list(self):
        unknown = Body(material="nonesuch", made="printed")
        rows = run(("mover", MOVER, unknown), ("near", beside(10.2), GUESSED))
        self.assertEqual(rows, [])

    def test_an_overlap_is_named_as_one_of_the_modelled_size(self):
        rows = run(("mover", MOVER, MEASURED), ("wall", beside(5), GUESSED))
        self.assertEqual(rows, [dict(body="wall", helps_requests=[], already_overlaps_in=["r"])])


if __name__ == "__main__":
    unittest.main()
