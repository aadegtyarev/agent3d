"""How a product comes apart by straight moves."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent3d import Body, Instance, Scene, State
from agent3d.checks.apart import answer, disassemble
from agent3d.checks.engine import _mates
from agent3d.checks.runner import _fingerprint
from agent3d.checks.tilted import Tilted as Frames
from agent3d.commands.requests import _problems
from agent3d.project import _apart, declared
from agent3d.checks.pairs import Kept, Pairs
from agent3d.boxes import AXES
from agent3d.operation import Operation, Step
from agent3d.scene import Group, Pair, Screw
from agent3d.fastening import expand

from agent3d import cad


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
    ways = Pairs(scene, state, order, kept=Kept(None), workers=1, timeout=None).computed([(name,)])
    return [axis for axis in AXES if not ways[(name,), axis]["blocked"]]


class Boxes(unittest.TestCase):
    def test_an_undecided_material_is_a_risk_and_not_a_lock(self):
        unknown = Body(material="nonesuch", made="printed")
        scene = Scene("m", (Instance("a", (0, 10, 0, 10, 0, 10), body=unknown),
                            Instance("b", (0, 10, 0, 10, 10, 20), body=unknown)))
        steps, _, _ = disassemble(scene, State("all", installed=("a", "b")), [], workers=1)
        self.assertEqual(steps[0]["result"], "at_risk")
        self.assertIn("unknown material", steps[0]["at_risk"]["b"])

    def test_an_excluded_wire_is_neither_moved_nor_in_the_way(self):
        scene, state = scene_of({"lid": (0, 10, 0, 10, 2, 4), "part": (0, 10, 0, 10, 0, 2),
                                 "wire": (4, 6, 4, 6, 4, 9)}, excluded={"wire": "a wire"})
        steps, stuck, _ = disassemble(scene, state, [], workers=1)
        self.assertEqual(moves(steps), [(["lid"], "+Z", [])])
        self.assertEqual(stuck, {})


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
        steps, stuck, _ = disassemble(scene, state, [], workers=1)
        self.assertEqual(moves(steps), [(["lid"], "+X", []), (["part"], "+Z", ["lid"])])
        self.assertEqual(stuck, {})

    def test_the_biggest_body_stays_while_another_can_be_taken(self):
        scene, state = scene_of({"base": (0, 40, 0, 40, 0, 4), "pin": (10, 14, 10, 14, 6, 9)})
        steps, _, _ = disassemble(scene, state, [], workers=1)
        self.assertEqual([step["bodies"] for step in steps], [["pin"]])

    def test_an_enclosed_body_is_stuck_and_a_declared_group_comes_out_together(self):
        def shell(x):
            return cad.box(x, x + 10, 0, 10, 0, 10) - cad.box(x + 2, x + 8, 2, 8, 2, 8)
        scene, state = scene_of({
            "shell": shell(0), "core": (3, 7, 3, 7, 3, 7),
            "other": shell(10), "heart": (13, 17, 3, 7, 3, 7)})
        steps, stuck, knots = disassemble(scene, state, [("shell", "core")], workers=1)
        self.assertEqual(moves(steps), [(["shell", "core"], "+Z", [])])
        # Out of the product the group is asked about its own bodies: the core
        # is as walled up as the heart, unless it is one piece with its shell.
        self.assertEqual(sorted(stuck), ["core", "heart", "other", "shell"])
        self.assertEqual([knot.get("together") for knot in knots][-1], True)
        glued = replace(scene, pairs=(Pair("core", "shell", "glued", "one piece"),))
        _, stuck, _ = disassemble(glued, state, [("shell", "core")], workers=1)
        self.assertEqual(sorted(stuck), ["heart", "other"])
        self.assertEqual({axis: list(why) for axis, why in stuck["heart"].items()},
                         {axis: ["other"] for axis in AXES})

    def test_the_groups_of_a_scene_come_out_whole_and_then_within_level_by_level(self):
        scene, state = scene_of({
            "rail": cad.box(-60, 80, -60, 80, -9, -5),
            "channel": cad.box(-5, 27, -5, 18, -5, 14) - cad.box(-2.5, 24.5, -2.5, 15.5, 0, 15),
            "a": cad.box(0, 6, 0, 13, 0, 10) + cad.box(0, 22, 0, 3, 10, 12),
            "b": cad.box(8, 14, 0, 13, 0, 10) + cad.box(0, 14, 5, 8, 10, 12),
            "c": cad.box(16, 22, 0, 13, 0, 10) + cad.box(8, 22, 10, 13, 10, 12)})
        scene = replace(scene, groups={
            "block": Group(("channel", "inner"), bodies=("channel", "a", "b", "c"),
                           nested=frozenset({"inner"})),
            "inner": Group(("a", "b", "c"), bodies=("a", "b", "c"))})
        steps, stuck, _ = disassemble(scene, state, [], workers=1)
        self.assertEqual(stuck, {})
        self.assertEqual([(step["bodies"], len(step.get("within", ()))) for step in steps],
                         [(["channel", "a", "b", "c"], 0), (["a", "b", "c"], 4), (["c"], 3), (["b"], 3)])

    def same_as_flat(self, parts, groups, requested=(), **more):
        """GROUPS only orders the steps: what is stuck, the knots and what nothing holds stay."""
        scene, state = scene_of(parts)
        grouped = replace(scene, groups={"unit": Group(groups, bodies=groups)})
        flat, with_groups = (answer(one, state, [], workers=1, requested=requested, **more)
                             for one in (scene, grouped))
        for key in ("stuck", "knots"):
            self.assertEqual((sorted(flat[key]), len(flat[key])), (sorted(with_groups[key]), len(with_groups[key])))
        # the group itself may be a line of its own: a subassembly that nothing holds
        self.assertEqual(flat.get("not_held"), [row for row in with_groups.get("not_held", [])
                                                if row["bodies"] != list(groups)] or None)
        return scene, grouped, state

    def test_a_group_that_covers_the_product_or_cannot_leave_whole_gives_the_flat_answer(self):
        self.same_as_flat({
            "post": cad.box(0, 20, 0, 20, 0, 4) + cad.box(8, 12, 8, 12, 4, 20) + cad.box(2, 18, 2, 18, 14, 16),
            "ring": cad.box(4, 16, 4, 16, 6, 10) - cad.box(7.5, 12.5, 7.5, 12.5, 5, 11),
            "cap": cad.box(5, 15, 5, 15, 20, 24), "shelf": cad.box(40, 60, 0, 20, 0, 4)},
            ("post", "ring", "cap"))

    def test_a_named_body_of_a_group_is_asked_without_a_crash(self):
        scene, grouped, state = self.same_as_flat({
            "bell": cad.box(0, 30, 0, 20, 2, 14) - cad.box(2, 28, 2, 18, 0, 12),
            "insert": cad.box(5, 25, 5, 15, 2, 8), "table": cad.box(-100, 130, -100, 120, 0, 2)},
            ("bell", "insert"))
        flat = disassemble(scene, state, [], workers=1, only=["insert"])
        steps, stuck, _ = disassemble(grouped, state, [], workers=1, only=["insert"])
        self.assertEqual((sorted(stuck), steps[-1]["bodies"]), (sorted(flat[1]), flat[0][-1]["bodies"]))

    def test_a_declared_path_is_judged_for_its_body_and_not_for_its_group(self):
        way = Operation("aside and down", (Step("+X", 1), Step("-Z", 3)))
        self.same_as_flat({
            "case": cad.box(0, 30, 0, 20, 0, 12) - cad.box(2, 28, 2, 18, -1, 10) + cad.box(2, 4, 2, 18, 0, 1),
            "cup": cad.box(4, 26, 4, 16, 1, 6) + cad.box(3, 27, 4, 16, 1, 2),
            "table": cad.box(100, 300, 0, 200, 0, 2)},
            ("case", "cup"), requested=[("service:cup", ("cup",), way)])

    def test_what_is_left_of_a_group_still_moves_together(self):
        def shell(x):
            return cad.box(x, x + 10, 0, 10, 0, 10) - cad.box(x + 2, x + 8, 2, 8, 2, 8)
        scene, state = scene_of({
            "plate": (0, 10, 0, 10, 10, 12), "shell": shell(0), "core": (3, 7, 3, 7, 3, 7),
            "other": shell(10), "heart": (13, 17, 3, 7, 3, 7)})
        steps, _, _ = disassemble(scene, state, [("plate", "shell", "core")], workers=1)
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


def shell(x=0):
    return cad.box(x, x + 10, 0, 10, 0, 10) - cad.box(x + 2, x + 8, 2, 8, 2, 8)


def named(knots):
    return [(knot["bodies"], knot["axis"], [row["obstacle"] for row in knot["pairs"]])
            for knot in knots]


TURNS = ((("X", 1.5),), (("Y", 10),), (("X", 37),), (("X", 1.5), ("Y", 10)), (("Z", 37), ("X", 10)))


def turn_of(turn):
    import build123d as bd
    place = bd.Location((0, 0, 0))
    for axis, angle in turn:
        place = bd.Rotation(*[angle if one == axis else 0 for one in "XYZ"]) * place
    return place


def fitted():
    """A case with two bays, a part seated in one with 0.4 mm, a cell in the
    other, a lid with a lip in both."""
    box = cad.box
    case = box(0, 60, 0, 40, 0, 20) - box(2, 58, 2, 38, 2, 30) + box(20, 22, 2, 38, 2, 12)
    lid = box(0, 60, 0, 40, 20, 22) + (box(2.4, 57.6, 2.4, 37.6, 16, 20)
                                       - box(4, 56, 4, 36, 15, 20))
    return dict(case=case, drive=box(2.4, 19.6, 2.4, 37.6, 2, 14),
                cell=box(22.4, 57.6, 2.4, 37.6, 2, 10), lid=lid)


def stepped():
    """A cup that one lip of the case holds: off by a short shift."""
    case = (cad.box(0, 30, 0, 20, 0, 12) - cad.box(2, 28, 2, 18, -1, 10)
            + cad.box(2, 4, 2, 18, 0, 1))
    return dict(case=case, cup=cad.box(4, 26, 4, 16, 1, 6) + cad.box(3, 27, 4, 16, 1, 2))


def taken_apart(parts, turn, station=None, pairs=()):
    """The answer about the parts turned together; the station is not turned."""
    body = Body(material="petg", made="printed", hole=False, measured=True)
    made = [cad.solid(name, shape.moved(turn_of(turn)), body) for name, shape in parts.items()]
    if station is not None:
        made.append(cad.solid("station", station, body))
    state = State("s", installed=tuple(part.id for part in made))
    return answer(Scene("m", tuple(made), pairs=pairs), state, [], workers=1, search=True)


def in_brief(record):
    """What must not depend on how the product stands."""
    return (record["result"],
            [(step["bodies"], step["result"], max(len(step.get("moves", ())), 1), step["after"])
             for step in record["steps"]],
            sorted(record["stuck"]),
            [(knot["bodies"], [row["obstacle"] for row in knot["pairs"]]) for knot in record["knots"]],
            [(row["moving"], row["obstacle"]) for row in record["risks"]])


class Named(unittest.TestCase):
    """`disassemble --body`: only what takes to get the named bodies out (R-APART-013)."""

    @staticmethod
    def pockets(held=False):
        """A block with two pockets, an item under a lid in each, and a knob on top; with `held`
        the second item (and its lid) is walled in by a lip."""
        box = cad.box
        block = box(0, 100, 0, 100, 0, 30) - box(10, 30, 10, 30, 10, 31) - box(50, 70, 10, 30, 10, 31)
        if held:
            block += box(50, 62, 10, 30, 20.5, 24) + box(58, 70, 10, 30, 13, 16.5)
        return scene_of({
            "block": block, "item_a": (11, 29, 11, 29, 10, 20), "lid_a": (11, 29, 11, 29, 21, 25),
            "item_b": (51, 69, 11, 29, 10, 20), "lid_b": (51, 69, 11, 29, 21, 25),
            "knob": (40, 45, 40, 45, 30, 35)})

    def test_the_bodies_it_waits_for_come_first_and_the_rest_stands(self):
        scene, state = self.pockets()
        whole, _, _ = disassemble(scene, state, [], workers=1)
        steps, stuck, knots = disassemble(scene, state, [], workers=1, only=("item_a",))
        self.assertEqual([step["bodies"] for step in steps], [["lid_a"], ["item_a"]])
        self.assertEqual((stuck, knots), ({}, []))
        # The same steps as of the whole order, for the bodies that both say.
        self.assertEqual(steps, [step for step in whole if step["bodies"][0] in ("lid_a", "item_a")])

    def test_a_body_that_is_held_is_stuck_as_in_the_whole_order(self):
        scene, state = self.pockets(held=True)
        _, whole, _ = disassemble(scene, state, [], workers=1)
        steps, stuck, _ = disassemble(scene, state, [], workers=1, only=("item_b", "knob"))
        self.assertIn("item_b", whole)
        # The verdict is the same; what is in the way in a direction that the block shuts anyway
        # may still stand here, as it stands in a run that asked for these bodies only.
        self.assertEqual(list(stuck), ["item_b"])
        self.assertEqual({way: set(why) >= set(whole["item_b"][way]) - {"item_a"}
                          for way, why in stuck["item_b"].items()}, dict.fromkeys(AXES, True))
        self.assertEqual([step["bodies"] for step in steps], [["knob"]])

    def test_a_body_that_only_the_full_order_frees_is_not_stuck(self):
        """A plate stands on the ledge of the biggest body and leans on a bar: the bar goes
        down, and then the plate clears the ledge by a short shift and goes down too. A run of
        the plate alone did not ask the biggest and said stuck (R-APART-013)."""
        box = cad.box
        cap = box(0, 100, 0, 100, 0, 60) - box(5, 95, 5, 95, -1, 57) + box(5, 40, 5, 95, 4, 8)
        scene, state = scene_of({"cap": cap, "bar": (40, 90, 40, 60, 30, 40),
                                 "plate": (35, 40, 45, 80, 36, 46)})
        whole, none, _ = disassemble(scene, state, [], workers=1)
        self.assertEqual(none, {})
        steps, stuck, knots = disassemble(scene, state, [], workers=1, only=("plate",))
        self.assertEqual((stuck, knots), ({}, []))
        self.assertEqual(steps, [step for step in whole if step["bodies"][0] in ("bar", "plate")])

    def test_a_shared_kept_file_and_the_second_pass_change_no_answer(self):
        scene, state = self.pockets(held=True)
        cold = disassemble(scene, state, [], workers=1, whole=True)
        with TemporaryDirectory() as folder:
            file = Path(folder, "apart.json")
            for _ in range(2):  # cold, then from the file
                self.assertEqual(disassemble(scene, state, [], workers=1, whole=True,
                                             kept=Kept(file)), cold)
            self.assertEqual(disassemble(scene, state, [], workers=1, whole=True, only=("knob",),
                                         kept=Kept(file))[3],
                             [row for row in cold[3] if row["bodies"] == ["knob"]])


class Tilted(unittest.TestCase):
    def same_however_it_stands(self, parts, turns=TURNS):
        straight = taken_apart(parts, ())
        for turn in turns:
            with self.subTest(turn=turn):
                self.assertEqual(in_brief(taken_apart(parts, turn)), in_brief(straight))
        return straight

    def test_seated_parts_come_out_as_of_the_straight_product(self):
        record = self.same_however_it_stands(fitted())
        self.assertEqual(record["stuck"], {})

    def test_a_move_is_said_along_the_axis_of_the_product(self):
        step = taken_apart(fitted(), (("X", 37),))["steps"][1]
        self.assertEqual(step["bodies"], ["drive"])
        self.assertEqual(step["moves"], [[step["axis"], step["stroke_mm"]]])
        for value, wanted in zip(step["axis"], (0, -0.601815, 0.798636)):
            self.assertAlmostEqual(value, wanted, places=5)

    def test_a_short_shift_along_its_own_axes(self):
        record = self.same_however_it_stands(stepped())
        self.assertEqual(len(record["steps"][0]["moves"]), 2)

    def test_a_snap_gives_way_by_its_own_depth(self):
        case = cad.box(0, 40, 0, 30, 0, 20) - cad.box(2, 38, 2, 28, 2, 30) + cad.box(2, 3, 2, 28, 15, 16)
        parts = dict(case=case, core=cad.box(2.4, 37.6, 2.4, 27.6, 2, 12))
        for turn in ((), (("X", 37), ("Y", 10))):
            record = taken_apart(parts, turn, pairs=(Pair("core", "case", "snaps", "clip"),))
            with self.subTest(turn=turn):
                self.assertEqual([snap["depth_mm"] for step in record["steps"]
                                  for snap in step.get("snapped", ())], [0.6])

    def test_what_holds_still_holds(self):
        record = self.same_however_it_stands(dict(shell=shell(), core=cad.box(3, 7, 3, 7, 3, 7)))
        self.assertEqual(record["result"], "blocked")

    def test_a_screw_comes_out_first_along_its_tilted_axis(self):
        box = cad.box
        base = box(0, 30, 0, 30, 0, 10) - cad.cylinder(2.5, 2, 11).moved(cad.cad.Location((15, 15, 0)))
        lid = box(0, 30, 0, 30, 10, 13) - cad.cylinder(3.4, 9, 14).moved(cad.cad.Location((15, 15, 0)))
        body = Body(material="petg", made="printed", hole=False, measured=True)
        found = []
        for turn in ((), (("X", 37), ("Y", 10))):
            place = turn_of(turn)
            screw = Screw("s", at=tuple((place * cad.cad.Pos(15, 15, 13)).position),
                          axis=tuple((place * cad.cad.Pos(0, 0, -1)).position), thread_mm=3,
                          length_mm=9, head_mm=(5.5, 3), through={"lid": 3}, into="base",
                          tool_mm=(6, 40), state="s")
            made = tuple(cad.solid(name, shape.moved(place), body)
                         for name, shape in (("base", base), ("lid", lid)))
            scene, states, _ = expand(Scene("m", made, screws=(screw,)),
                                      {"s": State("s", installed=("base", "lid"))}, {})
            found.append(in_brief(answer(scene, states["s"], [], workers=1)))
        self.assertEqual(found[0], found[1])
        self.assertEqual([step[0] for step in found[0][1]], [["s"], ["lid"]])

    def test_a_tilted_pair_among_straight_parts_is_no_frame(self):
        lean = cad.cad.Rot(0, 20, 0)
        for plain, frames in ((8, 0), (4, 1)):  # 2 tilted of 10, then of 6
            parts = [cad.solid(f"p{i}", cad.box(20 * i, 20 * i + 10, 0, 8, 0, 6)) for i in range(plain)]
            parts += [cad.solid(name, cad.box(0, 10, y, y + 8, 40, 46).moved(lean))
                      for name, y in (("a", 0), ("b", 20))]
            order = [part.id for part in parts]
            self.assertEqual(len(Frames(Scene("m", tuple(parts)), order, None).frames), frames)

    def test_on_a_station_that_is_not_turned(self):
        import build123d as bd
        for turn in ((("X", 1.5),), (("X", 37),)):
            with self.subTest(turn=turn):  # its top follows the product
                below = cad.box(-200, 200, -200, 200, -100, 0).moved(turn_of(turn))
                station = cad.box(-20, 90, -20, 60, -40, 40) & below
                self.assertEqual(in_brief(taken_apart(fitted(), turn, station)),
                                 in_brief(taken_apart(fitted(), (), cad.box(-20, 90, -20, 60, -10, 0))))


class Knots(unittest.TestCase):
    """A cup under a shell whose lip catches its flange; a body in the cup waits
    behind them."""

    def caught(self, lip, pairs=(), right=True, **more):
        case = (cad.box(0, 30, 0, 20, 0, 12) - cad.box(2, 28, 2, 18, -1, 10)
                + cad.box(2, 2 + lip, 2, 18, 0, 1))
        if right:
            case += cad.box(28 - lip, 28, 2, 18, 0, 1)
        flange = (2, 28) if right else (3, 27)  # room to step off the one lip
        cup = cad.box(4, 26, 4, 16, 1, 6) + cad.box(*flange, 4, 16, 1, 2)
        scene, state = scene_of({"case": case, "cup": cup})
        return disassemble(replace(scene, pairs=pairs), state, [], workers=1, **more)

    def test_the_knot_is_the_lip_and_not_what_waits_behind_it(self):
        parts = {"shell": shell(), "core": (3, 7, 3, 7, 3, 7), "plate": (0, 10, 0, 10, 10, 12)}
        steps, stuck, knots = disassemble(*scene_of(parts), [], workers=1)
        self.assertEqual(moves(steps), [(["plate"], "+Z", [])])
        self.assertEqual(sorted(stuck), ["core", "shell"])
        self.assertEqual(len(knots), 1)
        self.assertEqual({*knots[0]["bodies"], knots[0]["pairs"][0]["obstacle"]},
                         {"core", "shell"})

    def test_a_lip_that_catches_is_named_until_it_gives_way(self):
        steps, stuck, knots = self.caught(lip=2)
        self.assertEqual((steps, sorted(stuck), len(knots)), ([], ["case", "cup"], 1))
        steps, stuck, knots = self.caught(lip=2, pairs=(Pair("cup", "case", "snaps",
                                                             "the lip snaps"),))
        self.assertEqual((stuck, knots, len(steps)), ({}, [], 1))
        self.assertEqual(steps[0]["result"], "at_risk")
        self.assertIn("the lip snaps", str(steps[0]["at_risk"]))

    def test_one_lip_is_stepped_off_by_a_short_shift(self):
        steps, stuck, knots = self.caught(lip=2, right=False)
        self.assertEqual((stuck, knots, len(steps)), ({}, [], 1))
        self.assertEqual(steps[0]["moves"][0][1], 1.0)

    def test_a_declared_path_is_taken_and_named(self):
        way = Operation("aside and down", (Step("+X", 1), Step("-Z", 3)))
        steps, stuck, _ = self.caught(lip=2, right=False,
                                      requested=[("service:cup", ("cup",), way)])
        self.assertEqual((stuck, steps[0]["request"], steps[0]["moves"][0]),
                         ({}, "service:cup", ["+X", 1]))

    def test_a_path_of_one_move_is_declared_to_the_order_only_along_no_axis(self):
        request = dict(group=("a",), paths=[Operation("slanted", (Step((0.1, 0, -1), 3),)),
                                            Operation("straight", (Step("-Z", 3),)),
                                            Operation("two", (Step("-Z", 3), Step("+X", 3)))])
        self.assertEqual([path.name for _, _, path in declared({"service:a": request})],
                         ["slanted", "two"])

    def test_a_knot_names_what_blocks_the_declared_path_of_its_body(self):
        way = Operation("lift", (Step("+Z", 3), Step("+X", 40)))
        steps, stuck, knots = self.caught(lip=2, requested=[("service:case", ("case",), way)])
        self.assertEqual(knots[0]["paths"], {"service:case: lift": ["cup"]})

    def test_what_is_glued_leaves_only_with_its_base(self):
        parts = {"shell": shell(), "core": (3, 7, 3, 7, 3, 7), "plate": (0, 10, 0, 10, 10, 12)}
        scene, state = scene_of(parts)
        glued = replace(scene, pairs=(Pair("core", "shell", "glued", "glued in"),))
        steps, stuck, knots = disassemble(glued, state, [], workers=1)
        self.assertEqual((moves(steps), stuck, knots), ([(["plate"], "+Z", [])], {}, []))

    def test_two_that_hold_each_other_leave_together_and_are_still_named(self):
        def wheel(x, name):
            hub = cad.box(x + 3, x + 7, 3, 7, 1, 3)
            return {"rim_" + name: cad.box(x, x + 10, 0, 10, 0, 4) - hub, "hub_" + name: hub}
        steps, stuck, knots = disassemble(
            *scene_of({**wheel(0, "l"), **wheel(20, "r")}), [], workers=1)
        self.assertEqual([(step["bodies"], step.get("together")) for step in steps],
                         [(["rim_l", "hub_l"], True)])
        self.assertEqual(sorted(stuck), ["hub_l", "hub_r", "rim_l", "rim_r"])
        self.assertEqual(sorted(knot["bodies"][0] for knot in knots), ["rim_l", "rim_r"])

class ClosedGroup(unittest.TestCase):
    def test_a_group_judged_elsewhere_is_one_unit_and_its_bodies_are_no_candidates(self):
        from agent3d.checks import knots
        from agent3d.checks.disassemble import _candidates
        order = ["base", "a", "b", "c"]
        unit = knots.units(order, (Pair("c", "b", "glued", "x"),), [("a", "b")])
        self.assertEqual(unit["a"], ("a", "b", "c"))
        self.assertEqual(unit["c"], ("a", "b", "c"))
        self.assertEqual(_candidates(order, [("a", "b"), ("b", "c")], unit),
                         [("base",), ("a", "b", "c")])
        self.assertEqual(knots.units(order, (), ()), {key: (key,) for key in order})

    def test_no_pair_inside_the_group_is_asked_and_the_answer_is_the_same(self):
        scene, state = scene_of({"base": (0, 50, 0, 50, 0, 5), "a": (5, 15, 5, 15, 5, 15),
                                 "b": (20, 30, 5, 15, 5, 15), "c": (35, 45, 5, 15, 5, 15)})
        order, group = list(state.installed), ("a", "b", "c")
        run = lambda closed: Pairs(scene, state, order, kept=Kept(None), workers=1,
                                   timeout=None, closed=closed)
        asked = lambda pairs: {key[1:3] for key in pairs.matrix}
        self.assertTrue({("a", "b"), ("b", "c"), ("a", "c")} & asked(run(())))
        self.assertFalse({frozenset(key) for key in asked(run([group]))}
                         & {frozenset(pair) for pair in (("a", "b"), ("b", "c"), ("a", "c"))})
        steps, stuck, _ = disassemble(scene, state, [group], closed=[group], workers=1)
        self.assertEqual(([sorted(step["bodies"]) for step in steps], stuck, "within" in steps[0]),
                         ([["a", "b", "c"]], {}, False))

    def test_the_path_of_a_part_of_a_closed_group_is_not_declared_for_the_whole(self):
        from agent3d.project import _apart
        scene, state = scene_of({"base": (0, 50, 0, 50, 0, 5), "a": (5, 15, 5, 15, 5, 15),
                                 "b": (20, 30, 5, 15, 5, 15)})
        path = Operation("out", (Step("+Z", 10), Step("+X", 10)))
        ask = lambda group, **more: dict(state="all", group=group, limit_mm3=0, paths=[path], **more)
        requests = {"all": ask(("a", "b"), apart_in="x"), "part": ask(("a",), apart_in="x")}
        row, = _apart(None, scene, {"all": state}, requests, ["all"]).values()
        self.assertEqual({name for name, *_ in row["paths_of"]}, {"all"})
        self.assertEqual(row["elsewhere"], {"all": "x", "part": "x"})


class Review(unittest.TestCase):
    """What a review found: each a sound model beside the broken one."""

    def test_after_names_also_what_left_from_the_same_group(self):
        house = cad.box(0, 40, 0, 40, 0, 30) - cad.box(5, 35, 5, 35, 5, 31)
        scene, state = scene_of({"cover": (7, 33, 7, 33, 22, 27), "battery": (9, 31, 9, 31, 7, 18),
                                 "house": house,
                                 # holds the house, so that the battery has to be taken
                                 "frame": cad.box(-3, 43, -3, 43, -3, 33)
                                 - cad.box(0, 40, 0, 40, 0, 30) - cad.box(5, 35, 5, 35, 5, 34)})
        steps, _, _ = disassemble(scene, state, [("cover", "battery")], workers=1)
        self.assertIn((["battery"], "+Z", ["cover"]), moves(steps))
        # Every step's way is free with only its `after` taken off and all else in place.
        needs = {step["bodies"][0]: step["after"] for step in steps}
        for step in steps:
            off, todo = set(), list(step["after"])
            while todo:
                key = todo.pop()
                off.add(key)
                todo += needs.get(key, [])
            here = [key for key in state.installed if key not in off]
            ways = Pairs(scene, replace(state, installed=tuple(here)), here, kept=Kept(None),
                         workers=1, timeout=None).computed([tuple(step["bodies"])])
            self.assertEqual(ways[tuple(step["bodies"]), step["axis"]]["blocked"], {}, step)

    def test_all_that_is_glued_together_is_one_body(self):
        parts = {"bottom": (0, 40, 0, 40, 0, 5), "tape": (0, 40, 0, 40, 5, 6),
                 "top": (0, 40, 0, 40, 6, 10)}
        both = (Pair("tape", "bottom", "glued", "tape"), Pair("tape", "top", "glued", "tape"))
        scene, state = scene_of(parts)
        for pairs, parted in ((both[:1], True), (both, False)):
            steps, stuck, _ = disassemble(replace(scene, pairs=pairs), state, [], workers=1)
            self.assertEqual((bool(steps), stuck), (parted, {}))

    def test_a_mated_pin_is_not_shifted_sideways_out_of_its_hole(self):
        parts = {"base": (0, 60, 0, 40, 0, 10), "pin": (25, 35, 15, 25, 10, 20),
                 "bridge": (25, 35, -5, 45, 25, 30)}
        glued = (Pair("bridge", "base", "glued", "one part"),)
        way = [("service", ("pin",), Operation("u", (Step("+X", 16), Step("+Z", 40))))]
        for low, mates, held in ((10, {}, False), (4, {("pin", "base"): "pressed in"}, True)):
            scene, state = scene_of({**parts, "pin": (25, 35, 15, 25, low, 20)}, mated=mates)
            for requested in ((), way):
                _, stuck, _ = disassemble(replace(scene, pairs=glued), state, [],
                                          requested=requested, workers=1)
                self.assertEqual("pin" in stuck, held, (low, requested))

    def test_a_shift_passes_an_obstacle_wider_than_what_is_under_it(self):
        def tray(roof):
            return (cad.box(0, 60, 0, 30, 0, 20) - cad.box(2, 58, 2, 28, 2, 30)
                    + cad.box(5, roof, 0, 30, 16, 20))
        for roof, held in ((25, False), (56, True)):
            scene, state = scene_of({"tray": tray(roof), "in": (10, 20, 5, 25, 4, 12)})
            self.assertEqual("in" in disassemble(scene, state, [], workers=1)[1], held)

    def test_a_small_gap_is_said_again_when_the_request_named_a_larger_one(self):
        def record(gap):
            row = dict(moving="s", obstacle="rail", axis="+X", gap_mm=gap, required_mm=1.0, step=1,
                       stroke=12.0, group=["s"])
            return dict(result="at_risk", risks=[row], witnesses=[], unresolved=[])
        for found, rows in ((0.7, 1), (0.1, 2)):
            records = {"out": record(0.6), "apart:closed": record(found)}
            self.assertEqual(len(_problems(records)), rows, found)

    def test_states_that_differ_in_what_decides_the_answer_are_each_asked(self):
        ids = ("a", "b", "c")
        scene = Scene("m", tuple(Instance(key, (i * 20, i * 20 + 10, 0, 10, 0, 10))
                                 for i, key in enumerate(ids)))
        full = State("full", ids)
        for other, asked in ((State("less", ids[:2]), ["full"]),
                             (State("less", ids[:2], mated={("a", "b"): "x"}), ["full", "less"]),
                             (State("less", ids, excluded={"c": "x"}), ["full", "less"])):
            states = {"full": full, "less": other}
            found = _apart(None, scene, states, {}, list(states))
            self.assertEqual([one["state"] for one in found.values()], asked)
            self.assertEqual(found["apart:full"]["stands_for"], ["less"][len(asked) - 1:])

    def test_what_is_left_out_keeps_the_order_from_being_good_to_print(self):
        scene, state = scene_of({"a": (0, 10, 0, 10, 0, 5), "b": (0, 10, 0, 10, 20, 25)})
        scene = replace(scene, instances=tuple(replace(part, body=Body(material="petg", made="printed", hole=False))
                                               for part in scene.instances))
        scene = replace(scene, pairs=(Pair("b", "a", "held", "a magnet"),))
        for excluded, good in (({}, True), ({"b": "soft"}, False)):
            record = answer(scene, replace(state, excluded=excluded), [], workers=1)
            self.assertEqual((record["good_to_print"], list(record.get("left_out", {}))),
                             (good, list(excluded)))
        # A wire is named as left out but is laid by hand: the order stays good.
        wire = replace(scene.instances[0], id="w", wire=object())
        record = answer(replace(scene, instances=(*scene.instances, wire)),
                        replace(state, installed=(*state.installed, "w")), [], workers=1)
        self.assertEqual((record["good_to_print"], record["left_out"]), (True, {"w": "a wire"}))

    def test_a_changed_screw_asks_again(self):
        scene, state = scene_of({"a": (0, 10, 0, 10, 0, 5), "b": (0, 10, 0, 10, 5, 8)})
        request = dict(state="all", apart=[], paths_of=(), stands_for=[])
        screw = Screw("s1", 3, 10, (6, 3), (0, 0, 8), "-Z", {}, "a", (6, 40), "all")
        first, second = (_fingerprint(replace(scene, screws=(one,)), {"all": state}, request)
                         for one in (screw, replace(screw, through={"b": 3})))
        self.assertNotEqual(first, second)

    def test_kept_answers_say_the_same_and_a_folder_that_cannot_be_written_keeps_none(self):
        scene, state = scene_of({"shell": shell(), "core": (3, 7, 3, 7, 3, 7),
                                 "plate": (0, 10, 0, 10, 10, 12)})
        with TemporaryDirectory() as folder:
            blocked = Path(folder, "file")
            blocked.write_text("")  # where a folder would be: nobody can write there
            for file in (Path(folder, "apart.json"), blocked / "apart.json"):
                first, second = (answer(scene, state, [], kept=Kept(file), workers=1)
                                 for _ in range(2))
                self.assertEqual(first, second)
                self.assertEqual(file.exists(), file.parent == Path(folder))

    def test_a_knob_glued_to_a_screw_turns_it(self):
        screw = Screw("s1", 3, 10, (6, 3), (0, 0, 3), "-Z", {"lid": 3}, "base", (6, 40), "all")
        scene, _ = scene_of({key: (0, 10, 0, 10, 0, 5) for key in ("base", "lid", "knob", "s1")})
        state = State("all", mated={("s1", "base"): "thread"})
        for glued, turns in (("knob", True), ("lid", False)):
            one = replace(scene, screws=(screw,), pairs=(Pair(glued, "s1", "glued", "x"),))
            self.assertEqual(bool(_mates(one, state, (glued, "s1"))), turns)


if __name__ == "__main__":
    unittest.main()
