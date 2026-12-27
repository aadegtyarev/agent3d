"""Wires with lengths, radii and contacts worked out by hand (R-WIRE)."""
import json
import math
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from agent3d import Body, Instance, Operation, Scene, State, Step, cad, project, wires
from agent3d.checks import challenge, runner, variants
from agent3d.cli import main

PETG = Body(material="petg", made="printed", hole=False)


def box(name, *bounds, body=PETG):
    return Instance(name, bounds, body=body)


def wire(points, ends=(None, None), name="w", **kwargs):
    kwargs.setdefault("diameter_mm", 2.0)
    kwargs.setdefault("bend_mm", 2.0)
    return cad.wire(name, points, ends, **kwargs)


def read(parts, requests=None, **state):
    """The project of these bodies, all in one state, as check reads it."""
    state.setdefault("installed", tuple(p.id for p in parts if not p.wire))
    scene = Scene("t", tuple(parts))

    class Module:
        @staticmethod
        def load():
            return scene, {"closed": State("closed", **state)}, requests or {}

    return project.read(Module)


def answers(parts, requests=None, **state):
    scene, states, asked = read(parts, requests, **state)
    return {name: runner.answer(scene, states, one) for name, one in asked.items()}


def assembled(*parts):
    return answers(parts)["assembled:closed"]


def pairs(record):
    return [tuple(row["bodies"]) for row in record["witnesses"]]


def lift(body, mm=50):
    return dict(state="closed", group=(body,), limit_mm3=0,
                paths=[Operation("up", (Step("+Z", mm),))])


class Path_(unittest.TestCase):
    def test_an_l_with_a_fillet(self):
        # legs 30 and 40, inside radius 5: centreline 6, both legs lose 6
        one = wire([(0, 0, 0), (30, 0, 0), (30, 0, 40)], bend_mm=5.0)
        length = 30 + 40 - 2 * 6 + 6 * math.pi / 2
        self.assertAlmostEqual(one.wire.length_mm, length)
        self.assertAlmostEqual(one.wire.radii_mm[0], 5.0)
        self.assertAlmostEqual(one.shape.volume, length * math.pi, places=3)

    def test_a_leg_too_short_is_named_and_not_bent_tighter_silently(self):
        # inside 10 needs 11 mm of each leg, the first has 5: centreline 5, inside 4
        parts = [wire([(0, 0, 0), (5, 0, 0), (5, 0, 40)], bend_mm=10.0)]
        record = answers(parts)["wire:w"]
        self.assertEqual(record["result"], "at_risk")
        self.assertEqual(record["wire"]["bend_mm"], 4.0)
        self.assertIn("4.00 mm at (5, 0, 0)", record["risks"][0]["reason"])
        self.assertIn("allowed 10 mm (the project's)", record["risks"][0]["reason"])

    def test_the_default_radius_is_by_kind_and_said_to_be_assumed(self):
        for kind, radius in (("wire", 6), ("cable", 15)):
            one = cad.wire("w", [(0, 0, 0), (50, 0, 0)], (None, None), diameter_mm=3,
                           kind=kind).wire
            self.assertEqual((one.bend_mm, one.bend_source.split(":")[0]), (radius, "assumed"))

    def test_numbers_that_make_no_sense_are_refused(self):
        for bad in (dict(bend_mm=0), dict(bend_mm=float("nan")), dict(end_mm=-5),
                    dict(end_mm=None), dict(slack_mm=-9), dict(bought_mm=0),
                    dict(g_per_m=-1), dict(diameter_mm=0)):
            with self.subTest(**bad), self.assertRaises(ValueError):
                wire([(0, 0, 0), (20, 0, 0)], **bad)

    def test_a_wire_is_not_moved_but_drawn_again(self):
        one = wire([(0, 0, 0), (20, 0, 0)])
        for change in (lambda: cad.moved(one, "+Z", 20), lambda: cad.reshaped(one, one.shape)):
            with self.assertRaisesRegex(ValueError, "call cad.wire again"):
                change()

    def test_what_cannot_be_drawn_is_refused(self):
        for points, kwargs in (([(0, 0, 0), (10, 0, 0), (5, 0, 0)], {}),
                               ([(0, 0, 0), (1, 0, 0), (1, 0, 1), (30, 0, 1)], {}),
                               ([(0, 0, 0), (10, 0, 0), (10, 9, 0)],
                                dict(diameter_mm=None, ribbon_mm=(5, 0.3), across="+Y"))):
            with self.subTest(points=points), self.assertRaises(ValueError):
                wire(points, **kwargs)

    def test_a_ribbon(self):
        one = wire([(0, 0, 0), (30, 0, 0), (30, 0, 30)], diameter_mm=None,
                   ribbon_mm=(10, 0.3), across="+Y", bend_mm=None)
        self.assertEqual((one.wire.kind, round(one.wire.bend_mm, 6)), ("ffc", 3.0))
        self.assertAlmostEqual(one.shape.volume, 3 * one.wire.length_mm, places=3)
        self.assertEqual((one.bounds[2], one.bounds[3]), (-5, 5))


class Room(unittest.TestCase):
    def test_a_lid_pinches_a_wire(self):
        run = wire([(0, 0, 9.5), (40, 0, 9.5)])
        self.assertEqual(pairs(assembled(run, box("lid", 10, 20, -5, 5, 10, 12))),
                         [("w", "lid")])
        self.assertEqual(assembled(run, box("lid", 10, 20, -5, 5, 10.5, 12))["result"],
                         "clear")

    def test_a_hole_with_and_without_room(self):
        def wall(hole):
            shape = cad.box(10, 12, -10, 10, -10, 10) - cad.placed(
                cad.cylinder(hole, -5, 5), (11, 0, 0), "+X")
            return cad.solid("wall", shape, PETG)

        run = wire([(0, 0, 0), (30, 0, 0)])
        self.assertEqual(assembled(run, wall(4))["result"], "clear")
        self.assertEqual(assembled(run, wall(1.5))["result"], "blocked")

    def test_the_ends_lie_in_their_connectors(self):
        plug, socket = box("plug", -4, 1, -3, 3, -3, 3), box("socket", 39, 44, -3, 3, -3, 3)
        run = wire([(0, 0, 0), (40, 0, 0)], ("plug", "socket"))
        self.assertEqual(assembled(run, plug, socket)["result"], "clear")
        self.assertEqual(answers([run, plug, socket])["wire:w"]["result"], "clear")

    def test_a_wire_through_its_own_connector_or_board_is_a_finding(self):
        plug = box("plug", -12, 1, -3, 3, -3, 3)
        # out of the plug, round, and back through it far from the end
        loop = wire([(0, 0, 0), (20, 0, 0), (20, 20, 0), (-10, 20, 0), (-10, -20, 0)],
                    ("plug", None))
        self.assertEqual(pairs(assembled(loop, plug)), [("w", "plug")])
        board = box("board", -5, 40, -5, 5, -2, 0)
        through = wire([(0, 0, 0), (0, 0, 10), (20, 0, 10), (20, 0, -10)], ("board", None))
        self.assertEqual(pairs(assembled(through, board)), [("w", "board")])

    def test_an_end_that_is_not_at_its_body(self):
        parts = [wire([(0, 0, 0), (40, 0, 0)], ("plug", None)),
                 box("plug", -9, -3, -3, 3, -3, 3)]
        record = answers(parts)["wire:w"]
        self.assertEqual(record["result"], "blocked")
        self.assertIn("3.0 mm from plug", record["witnesses"][0]["reason"])

    def test_the_end_zone_is_2_mm(self):
        board = box("board", -9, 9, -9, 9, -5, 0)
        for depth, result in ((1.5, "clear"), (4, "blocked")):
            run = wire([(0, 0, -depth), (0, 0, 20)], ("board", None))
            self.assertEqual(assembled(run, board)["result"], result)

    def test_a_wire_looked_at_in_no_state_is_unknown(self):
        parts = [wire([(0, 0, 0), (40, 0, 0)], ("plug", None)),
                 box("plug", -5, 0, -3, 3, -3, 3), box("other", 60, 61, 0, 1, 0, 1)]
        for state in (dict(installed=("plug", "other"), absent={"w": "off"}),
                      dict(installed=("w", "other"), absent={"plug": "off"}),
                      dict(installed=("plug", "other", "w"), excluded={"w": "flex"})):
            with self.subTest(**state):
                record = answers(parts, **state)["wire:w"]
                self.assertEqual(record["result"], "unknown")
                self.assertIn("in no state together with both its ends",
                              record["unresolved"][0]["reason"])

    def test_two_wires_in_a_channel(self):
        first = wire([(0, 0, 0), (40, 0, 0)], name="a")
        self.assertEqual(assembled(first, wire([(0, 2, 0), (40, 2, 0)], name="b"))["result"],
                         "clear")
        # a copy of the wire on top of it
        self.assertEqual(pairs(assembled(first, wire([(0, 0, 0), (40, 0, 0)], name="b"))),
                         [("a", "b")])

    def test_challenge_agrees_about_the_ends(self):
        scene, states, requests = read(
            [wire([(0, 0, 0), (40, 0, 0)], ("plug", None)), box("plug", -4, 1, -3, 3, -3, 3)])
        requests = {"assembled:closed": requests["assembled:closed"]}
        self.assertEqual(challenge.challenge(scene, states, requests)["disagreements"], [])


class Moving(unittest.TestCase):
    """A lid with a lead from the board 10 mm below, taken 50 mm up."""

    def run_lid(self, **kwargs):
        parts = [box("board", -10, 10, -10, 10, -2, 0), box("lid", -10, 10, -10, 10, 10, 12),
                 wire([(0, 0, 0), (0, 0, 10)], ("board", "lid"), end_mm=1, **kwargs)]
        return answers(parts, {"open": lift("lid")})

    def test_a_short_wire_and_a_long_one(self):
        short = self.run_lid()
        self.assertEqual(short["wire:w"]["result"], "blocked")
        self.assertIn("on the way of 'up' of open its ends get 60.0 mm apart",
                      short["wire:w"]["witnesses"][0]["reason"])
        long = self.run_lid(slack_mm=55)["wire:w"]
        self.assertEqual((long["result"], long["wire"]["buy_mm"], long["moved"]),
                         ("clear", 95, [dict(request="open", path="up", apart_mm=60.0)]))
        # the wire follows the lid: it does not hold it
        self.assertEqual(short["open"]["result"], "clear")

    def test_a_bought_length_and_the_spare(self):
        for bought, result, spare in ((8, "blocked", -2), (100, "clear", 90)):
            record = self.run_lid(bought_mm=bought)["wire:w"]
            self.assertEqual((record["result"], record["wire"]["spare_mm"]), (result, spare))

    def test_the_path_that_pulls_most_is_named(self):
        parts = [box("board", -10, 10, -10, 10, -2, 0), box("lid", -10, 10, -10, 10, 10, 12),
                 wire([(0, 0, 0), (0, 0, 10)], ("board", "lid"), slack_mm=20)]
        two = dict(lift("lid", 5), paths=[Operation("up", (Step("+Z", 5),)),
                                          Operation("side", (Step("+X", 100),))])
        record = answers(parts, {"open": two})["wire:w"]
        self.assertEqual(record["moved"], [dict(request="open", path="side", apart_mm=100.5)])
        self.assertEqual(record["result"], "blocked")

    def test_the_farthest_moment_is_on_the_way_not_at_the_end(self):
        parts = [box("board", -10, 10, -10, 10, -2, 0), box("lid", -10, 10, -10, 10, 10, 12),
                 wire([(0, 0, 0), (0, 0, 10)], ("board", "lid"))]
        for steps, apart in (
                ((Step("+X", 100), Step("-X", 95)), 100.5),
                ((Step("+X", 60, mode="shift"), Step("-X", 60)), 60.8),
                # a full turn about an axis 20 mm aside: sqrt(500) + 20 half way round
                ((Step(angle_deg=360, about=(20, 0, 10), turn_axis="+Y"),), 42.4)):
            with self.subTest(steps=steps):
                way = dict(lift("lid"), paths=[Operation("way", steps)])
                record = answers(parts, {"open": way})["wire:w"]
                self.assertEqual(record["moved"][0]["apart_mm"], apart)

    def test_a_move_says_which_wire_it_did_not_see(self):
        self.assertEqual(self.run_lid()["open"]["wires_not_seen"], ["w"])

    def test_a_wire_on_the_group_moves_with_it(self):
        parts = [box("lid", -10, 30, -10, 10, 10, 12), box("shelf", -10, 30, -10, 10, 30, 32),
                 wire([(0, 0, 13.5), (20, 0, 13.5)], ("lid", "lid"))]
        record = answers(parts, {"open": lift("lid", 16)})["open"]
        self.assertEqual((record["result"], record["group"]), ("blocked", ["lid", "w"]))

    def test_another_body_that_moves_meets_the_wire(self):
        parts = [wire([(-20, 0, 5), (20, 0, 5)]), box("lid", -10, 10, -10, 10, 10, 12)]
        down = dict(lift("lid"), paths=[Operation("down", (Step("-Z", 8),))])
        self.assertEqual(answers(parts, {"close": down})["close"]["result"], "blocked")

    def test_a_variant_cannot_edit_a_wire(self):
        with self.assertRaises(ValueError):
            variants.apply(Scene("t", (wire([(0, 0, 0), (9, 0, 0)]),)),
                           [dict(instance="w", axis="+X", move_mm=1)])


MODEL = '''
from agent3d import Body, Instance, Scene, State, cad

def load():
    body = Body(material="petg", made="printed", hole=False, mass_g=5)
    parts = [Instance("base", (-10, 0, -5, 5, -5, 5), body=body),
             Instance("top", (30, 40, -5, 5, -5, 5), body=body)]
    wires = [cad.wire(name, [(0, y, 0), (30, y, 0)], ("base", "top"), diameter_mm=2, end_mm=1,
                      g_per_m=%s) for name, y in (("red", -2), ("black", 2))]
    scene = Scene("t", (*parts, *wires))
    return scene, {"closed": State("closed", installed=("base", "top"))}, {}
'''


class Commands(unittest.TestCase):
    def ask(self, *words, mass="10", model=MODEL):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text(model % mass, encoding="utf-8")
            out = StringIO()
            if words[0] in ("parts", "export", "picture"):
                words = (*words, "--out", str(Path(folder, "out")))
            with redirect_stdout(out):
                main([*words, "--project", folder, "--json"])
            return json.loads(out.getvalue())

    def test_check(self):
        answer = self.ask("check")
        self.assertEqual(answer["summary"], {"clear": 4})
        self.assertEqual([one["buy_mm"] for one in answer["wires"]], [60, 60])
        self.assertIn("A wire is a stiff tube", answer["limitation"])

    def test_disassemble_ignores_wires(self):
        answer = self.ask("disassemble")
        self.assertEqual((answer["wires_ignored"], answer["stuck"]), (["black", "red"], {}))

    def test_parts_buys_them_with_a_length(self):
        answer = self.ask("parts")
        row, = [one for one in answer["buy"] if "wire" in one["name"]]
        self.assertEqual((row["count"], row["length_mm"], row["material"]), (2, 60, "wire"))

    def test_rest_counts_their_mass(self):
        self.assertEqual(self.ask("rest")["mass_g"], 10.6)
        self.assertEqual(self.ask("rest", mass="None")["without_mass"],
                         dict.fromkeys(("red", "black"), "a wire: give g_per_m"))

    def test_a_picture_of_a_finding_marks_the_place(self):
        short = MODEL.replace("end_mm=1,", "end_mm=1, bought_mm=5,")
        answer = self.ask("picture", "--problem", "wire:red", model=short)
        self.assertEqual(answer["problem"]["marked"], [[0, -2, 0], [30, -2, 0]])

    def test_heat_names_what_it_left_out(self):
        warm = MODEL.replace('Scene("t", (*parts, *wires))',
                             'Scene("t", (*parts, *wires), heat=Enclosure(bodies=("base",)))'
                             ).replace("Scene, State", "Scene, State, Enclosure")
        self.assertEqual(self.ask("heat", model=warm)["wires_left_out"], ["black", "red"])

    def test_the_simulator_gets_none(self):
        answer = self.ask("export", "mujoco")
        self.assertEqual((answer["wires_left_out"], answer["wires_left_out_g"],
                          answer["mass_g"]), (["black", "red"], 0.6, 10))


class Routes(unittest.TestCase):
    def test_points_on_a_line_are_no_corners(self):
        kept, radii, length = wires.route([(0, 0, 0), (5, 0, 0), (9, 0, 0)], 3)
        self.assertEqual((len(kept), radii, length), (2, [], 9.0))


if __name__ == "__main__":
    unittest.main()
