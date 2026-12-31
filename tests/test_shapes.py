"""State.shapes: the body as it is in a state."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import types
import unittest

from agent3d import Body, Operation, Scene, State, Step, cad, project
from agent3d.checks import runner, variants
from agent3d.checks.challenge import challenge
from agent3d.checks.apart import disassemble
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


def report(module):
    return runner.run("m", *project.read(module), workers=1)


class Shapes(unittest.TestCase):
    def test_every_request_of_the_state_looks_at_its_shape(self):
        found = verdicts(report(soft(bulge=1.5)))  # half a millimetre into each wall
        # Two states of the same bodies, shaped differently: each is asked.
        self.assertEqual(found, {"free": "clear", "squeezed": "blocked",
                                 "apart:free": "clear", "apart:squeezed": "unknown",
                                 "assembled:free": "clear", "assembled:squeezed": "blocked"})

    def test_the_body_stays_what_it_is_made_of_and_the_drawn_one_stays(self):
        scene, states, _ = project.read(soft(bulge=0.5))
        part, = (p for p in in_state(scene, states["squeezed"]).instances if p.id == "cushion")
        self.assertEqual((part.body, part.bounds), (SOFT, (0.5, 9.5, 0, 10, 0, 4)))
        self.assertIs(in_state(scene, states["free"]), scene)

    def test_a_disassembly_and_a_second_calculation_see_the_shape(self):
        scene, states, requests = project.read(soft(bulge=1.5))
        _, stuck, _ = disassemble(scene, states["squeezed"], [], workers=1)
        self.assertIn("cushion", stuck)
        self.assertEqual(disassemble(scene, states["free"], [], workers=1)[1], {})
        out = challenge(scene, states, {"assembled:squeezed": requests["assembled:squeezed"]},
                        workers=1)
        self.assertEqual(out["not_challenged"], {"assembled:squeezed": "the answer is blocked"})

    def test_the_fingerprints_follow_the_shape_of_a_state(self):
        first = report(soft(bulge=0.5))
        self.assertEqual(report(soft(bulge=0.5))["fingerprints"], first["fingerprints"])
        again = report(soft(bulge=1.5))
        self.assertEqual(
            {name for name in first["fingerprints"] if first["fingerprints"][name] != again["fingerprints"][name]},
            {name for name in first["fingerprints"] if "squeezed" in name})
        self.assertEqual(again["results"]["squeezed"]["result"], "blocked")
        self.assertEqual(again["geometry"], first["geometry"])

    def test_a_variant_moves_the_shape_too(self):
        _, states, _ = project.read(soft(bulge=0.5))
        edit = dict(instance="cushion", axis="+X", move_mm=1)
        shape = variants.apply_to_states(states, [edit])["squeezed"].shapes["cushion"]
        self.assertAlmostEqual(cad.bounds(shape)[0], 1.5)

    def test_a_wire_end_is_looked_at_in_every_state_that_moves_it(self):
        scene, states, _ = soft().load()
        lead = cad.wire("lead", [(9, 5, 3), (10, 5, 3)], ("cushion", "right"), diameter_mm=1)
        scene = Scene("m", (*scene.instances, lead))
        gone = State("gone", ("cushion", "left", "right"),
                     shapes={"cushion": cad.box(1, 4, 0, 10, 0, 6)})
        module = types.SimpleNamespace(load=lambda: (scene, {"a": states["free"], "b": gone}, {}))
        record = report(module)["results"]["wire:lead"]
        self.assertEqual(record["result"], "blocked")
        self.assertIn("in state b", record["witnesses"][0]["reason"])

    def test_an_own_scene_and_a_shape_cannot_both_draw_a_body(self):
        scene, states, requests = soft(bulge=0.5).load()
        moved = tuple(cad.moved(p, "+X", 1) if p.id == "cushion" else p for p in scene.instances)
        requests["squeezed"]["scene"] = Scene("m", moved)
        module = types.SimpleNamespace(load=lambda: (scene, states, requests))
        with self.assertRaisesRegex(ValueError, "differently from the main scene"):
            project.read(module)

    def test_a_list_of_shapes_is_refused_by_name(self):
        state = State("bad", ("a",), shapes=[cad.box(0, 1, 0, 1, 0, 1)])
        module = types.SimpleNamespace(load=lambda: (
            Scene("m", (cad.solid("a", cad.box(0, 1, 0, 1, 0, 1)),)), {"bad": state}, {}))
        with self.assertRaisesRegex(ValueError, "shapes is"):
            project.read(module)

    def test_a_heat_mark_stands_on_the_shape_of_the_state(self):
        from agent3d.visual import findings
        scene, states, requests = project.read(soft(cad.box(1, 9, 0, 10, 20, 26)))
        told = dict(model="m", state="squeezed", temperatures_c={}, problems=[
            dict(body="cushion", status="exceeded", typical_c=1, peak_c=2, max_c=0)])
        found, _, _ = findings._heat(told, scene, states, requests, {"cushion"})
        self.assertEqual(found[0]["at"], [5.0, 5.0, 23.0])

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
