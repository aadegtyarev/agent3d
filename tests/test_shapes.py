"""State.shapes: the body as it is in a state."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import types
import unittest

from agent3d import Body, Operation, Scene, State, Step, cad, project
from agent3d.checks import runner, variants
from agent3d.checks.challenge import challenge
from agent3d.checks.disassemble import disassemble
from agent3d.scene import in_state

SOFT = Body(material="tpu", made="printed")


def soft(squeezed=None, bulge=None):
    """A cushion between two walls; drawn 1 mm clear of them, `bulge` in the
    state "squeezed" wide. It also moves up in both states."""
    squeezed = cad.box(1 - bulge, 9 + bulge, 0, 10, 0, 4) if bulge is not None else squeezed
    parts = (cad.solid("cushion", cad.box(1, 9, 0, 10, 0, 6), SOFT),
             cad.solid("left", cad.box(-2, 0, 0, 10, 0, 10)),
             cad.solid("right", cad.box(10, 12, 0, 10, 0, 10)))
    names = tuple(part.id for part in parts)
    states = {"free": State("free", names),
              "squeezed": State("squeezed", names,
                                shapes={"cushion": squeezed} if squeezed is not None else {})}
    requests = {name: dict(state=name, group=("cushion",), limit_mm3=0,
                           paths=[Operation("up", (Step("+Z", 20),))])
                for name in states}
    return types.SimpleNamespace(load=lambda: (Scene("m", parts), states, requests))


def verdicts(run):
    return {name: record["result"] for name, record in run["results"].items()}


def report(module, base=None):
    return runner.run("m", *project.read(module), base=base, workers=1)


class Shapes(unittest.TestCase):
    def test_every_request_of_the_state_looks_at_its_shape(self):
        found = verdicts(report(soft(bulge=1.5)))  # half a millimetre into each wall
        self.assertEqual(found, {"free": "clear", "squeezed": "blocked",
                                 "assembled:free": "clear", "assembled:squeezed": "blocked"})

    def test_the_body_stays_what_it_is_made_of_and_the_drawn_one_stays(self):
        scene, states, _ = project.read(soft(bulge=0.5))
        part, = (p for p in in_state(scene, states["squeezed"]).instances if p.id == "cushion")
        self.assertEqual((part.body, part.bounds), (SOFT, (0.5, 9.5, 0, 10, 0, 4)))
        self.assertIs(in_state(scene, states["free"]), scene)

    def test_a_disassembly_and_a_second_calculation_see_the_shape(self):
        scene, states, requests = project.read(soft(bulge=1.5))
        _, stuck = disassemble(scene, states["squeezed"], [], workers=1)
        self.assertIn("cushion", stuck)
        self.assertEqual(disassemble(scene, states["free"], [], workers=1)[1], {})
        out = challenge(scene, states, {"assembled:squeezed": requests["assembled:squeezed"]},
                        workers=1)
        self.assertEqual(out["not_challenged"], {"assembled:squeezed": "the answer is blocked"})

    def test_since_runs_again_the_states_whose_shape_changed(self):
        first = report(soft(bulge=0.5))
        same = report(soft(bulge=0.5), base=first)
        self.assertEqual(len(same["carried_over"]), 4)
        self.assertEqual(same["fingerprints"], first["fingerprints"])
        again = report(soft(bulge=1.5), base=first)
        self.assertEqual(again["carried_over"], ["assembled:free", "free"])
        self.assertEqual(again["results"]["squeezed"]["result"], "blocked")
        self.assertEqual(again["geometry"], first["geometry"])

    def test_a_variant_moves_the_shape_too(self):
        _, states, _ = project.read(soft(bulge=0.5))
        edit = dict(instance="cushion", axis="+X", move_mm=1)
        shape = variants.apply_to_states(states, [edit])["squeezed"].shapes["cushion"]
        self.assertAlmostEqual(cad.bounds(shape)[0], 1.5)

    def test_a_shape_no_body_would_take_is_refused(self):
        module = soft()
        scene, states, requests = module.load()
        wire = cad.wire("lead", [(0, 5, 5), (10, 5, 5)], (None, None), diameter_mm=1)
        scene = Scene("m", (*scene.instances, wire))
        one = cad.box(0, 1, 0, 1, 0, 1)
        for shapes, installed, why in (
                ({"nope": one}, (), "does not have it"),
                ({"left": one}, ("cushion", "right"), "does not install it"),
                ({"lead": one}, None, "from their records"),
                ({"left": (0, 1, 0, 1, 0, 1)}, None, "expected a solid")):
            names = installed or ("cushion", "left", "right")
            absent = {key: "off" for key in ("cushion", "left", "right") if key not in names}
            bad = State("bad", names, absent=absent, shapes=shapes)
            wrong = types.SimpleNamespace(load=lambda: (scene, {"bad": bad}, {}))
            with self.subTest(why), self.assertRaisesRegex(ValueError, why):
                project.read(wrong)


if __name__ == "__main__":
    unittest.main()
