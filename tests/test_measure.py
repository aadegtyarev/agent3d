"""Which unmeasured bodies are worth measuring first."""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest

from model_assembly_checker import Body, Instance, Operation, Scene, State, Step
from model_assembly_checker.assembly.measure import measure_first
from model_assembly_checker.assembly.runner import answer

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
        rows, not_needed = run(("mover", MOVER, MEASURED), ("near", beside(10.4), GUESSED),
                               ("far", beside(-5), GUESSED),
                               ("touching", (0, 10, 0, 10, 10, 12), GUESSED))
        self.assertEqual(rows, [dict(body="near", requests=["r"], spare_mm=0.4, towards="mover")])
        self.assertEqual(not_needed, ["far"])  # touching is named by a row, so it is not

    def test_two_guesses_on_one_gap_are_to_be_measured_together(self):
        rows, _ = run(("mover", MOVER, GUESSED), ("near", beside(10.5), GUESSED))
        self.assertEqual([(row["body"], row["also_measure"], row["towards"], row["spare_mm"],
                           row["spare_of_both"]) for row in rows],
                         [("mover", ["near"], "near", 0.5, True),
                          ("near", ["mover"], "mover", 0.5, True)])

    def test_a_body_of_an_undecided_pair_is_in_neither_list(self):
        unknown = Body(material="nonesuch", made="printed")
        rows, not_needed = run(("mover", MOVER, unknown), ("near", beside(10.2), GUESSED))
        self.assertEqual((rows, not_needed), ([], []))

    def test_an_overlap_is_named_as_one_of_the_modelled_size(self):
        rows, _ = run(("mover", MOVER, MEASURED), ("wall", beside(5), GUESSED))
        self.assertEqual(rows, [dict(body="wall", requests=[], overlap_as_modelled=["r"])])


if __name__ == "__main__":
    unittest.main()
