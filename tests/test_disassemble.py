"""How a product comes apart by straight moves."""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest

from model_assembly_checker import Body, Instance, Scene, State
from model_assembly_checker.assembly.disassemble import _way, disassemble
from model_assembly_checker.boxes import AXES

try:
    from model_assembly_checker import cad
except ImportError:
    cad = None


def scene_of(parts, **state):
    """A scene and its state "all": every part, a box or a solid, installed."""
    instances = tuple(cad.solid(name, part) if not isinstance(part, tuple)
                      else Instance(name, part) for name, part in parts.items())
    return Scene("m", instances), State("all", installed=tuple(parts), **state)


def pin(radius, low, high):
    """A round pin along Z in the middle of a 20 x 20 plate."""
    import build123d as bd
    return bd.Pos(10, 10, (low + high) / 2) * bd.Cylinder(radius, high - low)


def moves(steps):
    return [(step["bodies"], step["axis"], step["after"]) for step in steps]


def free(scene, state, name):
    """The directions in which one body is not blocked."""
    order = list(state.installed)
    return [axis for axis in AXES if not _way(scene, state, order, (name,), axis)["blocked"]]


class Boxes(unittest.TestCase):
    def test_an_undecided_material_is_a_risk_and_not_a_lock(self):
        unknown = Body(material="nonesuch", made="printed")
        scene = Scene("m", (Instance("a", (0, 10, 0, 10, 0, 10), body=unknown),
                            Instance("b", (0, 10, 0, 10, 10, 20), body=unknown)))
        steps, _ = disassemble(scene, State("all", installed=("a", "b")), [], workers=1)
        self.assertEqual(steps[0]["result"], "at_risk")
        self.assertIn("unknown material", steps[0]["at_risk"]["b"])

    def test_an_excluded_wire_is_neither_moved_nor_in_the_way(self):
        scene, state = scene_of({"lid": (0, 10, 0, 10, 2, 4), "part": (0, 10, 0, 10, 0, 2),
                                 "wire": (4, 6, 4, 6, 4, 9)}, excluded={"wire": "a wire"})
        steps, stuck = disassemble(scene, state, [], workers=1)
        self.assertEqual(moves(steps), [(["lid"], "+Z", [])])
        self.assertEqual(stuck, {})


@unittest.skipIf(cad is None, "the cad extra (build123d) is not installed")
class Solids(unittest.TestCase):
    def test_a_part_comes_out_only_after_the_lid_over_it(self):
        box = cad.box
        # A case with a rim, and a lid whose lips reach under it: the lid slides off.
        case = (box(0, 20, 0, 10, 0, 8) - box(2, 18, 2, 8, 2, 9)
                + box(0, 20, -1, 0, 6, 8) + box(0, 20, 10, 11, 6, 8))
        lid = (box(0, 20, -2, 12, 8, 10)
               + box(0, 20, -2, -1, 5, 8) + box(0, 20, 11, 12, 5, 8)
               + box(0, 20, -1, -0.2, 5, 6) + box(0, 20, 10.2, 11, 5, 6))
        scene, state = scene_of({"lid": lid, "part": (4, 8, 4, 6, 2, 8), "case": case})
        steps, stuck = disassemble(scene, state, [], workers=1)
        self.assertEqual(moves(steps), [(["lid"], "+X", []), (["part"], "+Z", ["lid"])])
        self.assertEqual(stuck, {})

    def test_an_enclosed_body_is_stuck_and_a_declared_group_comes_out_together(self):
        def shell(x):
            return cad.box(x, x + 10, 0, 10, 0, 10) - cad.box(x + 2, x + 8, 2, 8, 2, 8)
        scene, state = scene_of({
            "shell": shell(0), "core": (3, 7, 3, 7, 3, 7),
            "other": shell(10), "heart": (13, 17, 3, 7, 3, 7)})
        steps, stuck = disassemble(scene, state, [("shell", "core")], workers=1)
        self.assertEqual(moves(steps), [(["shell", "core"], "+Z", [])])
        self.assertEqual(sorted(stuck), ["heart", "other"])
        self.assertEqual({axis: list(why) for axis, why in stuck["heart"].items()},
                         {axis: ["other"] for axis in AXES})

    def test_what_is_left_of_a_group_still_moves_together(self):
        def shell(x):
            return cad.box(x, x + 10, 0, 10, 0, 10) - cad.box(x + 2, x + 8, 2, 8, 2, 8)
        scene, state = scene_of({
            "plate": (0, 10, 0, 10, 10, 12), "shell": shell(0), "core": (3, 7, 3, 7, 3, 7),
            "other": shell(10), "heart": (13, 17, 3, 7, 3, 7)})
        steps, _ = disassemble(scene, state, [("plate", "shell", "core")], workers=1)
        self.assertEqual([step["bodies"] for step in steps], [["plate"], ["shell", "core"]])

    def test_a_mated_screw_comes_out_along_its_axis_and_not_sideways(self):
        scene, state = scene_of(
            {"screw": pin(2.6, 2, 10) + pin(4.5, 10, 13),
             "plate": cad.box(0, 20, 0, 20, 0, 10) - pin(2.5, 2, 11)},
            mated={("screw", "plate"): "the thread"})
        self.assertEqual(free(scene, state, "screw"), ["+Z"])

    def test_a_screw_drawn_in_solid_material_comes_out_only_once_the_cover_is_gone(self):
        parts = {"screw": pin(1.5, 2, 10), "plate": cad.box(0, 20, 0, 20, 0, 10),
                 "cover": (0, 20, 0, 20, 10, 12)}
        mated = {("screw", "plate"): "the thread"}
        self.assertEqual(free(*scene_of(parts, mated=mated), "screw"), [])
        del parts["cover"]
        self.assertEqual(free(*scene_of(parts, mated=mated), "screw"), ["+Z"])

    def test_a_latch_behind_the_overlap_at_rest_holds(self):
        box = cad.box
        plug = box(8, 12, 8, 12, 1, 20) + box(7, 13, 8, 12, 1, 1.3)
        lip = box(6.9, 13.1, 7.9, 12.1, 6.35, 6.65) - box(7.9, 12.1, 7.9, 12.1, 4, 16)
        socket = (box(0, 20, 0, 20, 0, 20) - box(6.9, 13.1, 7.9, 12.1, .9, 20)
                  + lip + box(8, 12, 11.95, 12.2, 15, 20))  # it rubs on one side
        scene, state = scene_of({"plug": plug, "socket": socket},
                                mated={("plug", "socket"): "plugged in"})
        self.assertEqual(free(scene, state, "plug"), [])


if __name__ == "__main__":
    unittest.main()
