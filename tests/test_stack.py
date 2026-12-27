"""Tolerance chains with loops and sums worked out by hand (R-STACK)."""
import json
import math
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import numpy as np

from agent3d import Body, Chain, Instance, cad
from agent3d.checks.probe import probe
from agent3d.cli import main
from agent3d.stack import answer

# compensated: no shrinkage, so that the hand numbers stay round
PRINT = Body(material="petg", made="printed", hole=False, compensated=True)
CELL = Body(material="pouch_cell", made="bought")   # ±0.5 in the reference
BOARD = Body(material="pcb_fr4", made="bought")     # ±0.3


def parts(*given):
    return {part.id: part for part in given}


def box(name, x, y, z, body=PRINT):
    return Instance(name, (*x, *y, *z), body=body)


def tray(height=30.0, body=PRINT):
    """40 x 30 outside, walls and floor 2 mm, open at the top: its floor is at 2."""
    shape = cad.box(0, 40, 0, 30, 0, height) - cad.box(2, 38, 2, 28, 2, height + 1)
    return cad.solid("box", shape, body)


def stack_of_blocks(top=29.0):
    """Three blocks on the floor of a box, a flat lid on its rim at 30."""
    return parts(tray(), box("a", (5, 35), (5, 25), (2, 12)),
                 box("b", (5, 35), (5, 25), (12, 22)),
                 box("c", (5, 35), (5, 25), (22, top)),
                 box("lid", (0, 40), (0, 30), (30, 32)))


def chain(a, b, axis="Z", **kwargs):
    kwargs.setdefault("at_least_mm", 0.0)
    return Chain("it", between=(a, b), axis=axis, **kwargs)


def run(bodies, one):
    return answer(bodies, one)[0]


def lengths(record):
    return {row["body"]: row["length_mm"] for row in record["links"]}


class Chains(unittest.TestCase):
    def test_a_stack_of_blocks_adds_up(self):
        out = run(stack_of_blocks(), chain("c", "lid", at_least_mm=0.5))
        # 28 of the box from floor to rim, less 10 + 10 + 7 of the blocks.
        self.assertEqual(lengths(out), {"c": -7, "b": -10, "a": -10, "box": 28})
        self.assertEqual(out["gap_mm"], 1)
        self.assertEqual(out["worst_case_mm"], [0.2, 1.8])       # 4 x 0.2
        self.assertEqual(out["rss_mm"], [0.6, 1.4])              # 0.2 x sqrt(4)
        self.assertEqual(out["result"], "at_risk")
        self.assertEqual({row["share"] for row in out["links"]}, {"25%"})

    def test_the_gap_is_the_one_check_measures(self):
        bodies = stack_of_blocks(28.3)
        out = run(bodies, chain("c", "lid"))
        measured = probe(bodies["lid"], bodies["c"], "+Z", 5, 0.0)["gap_mm"]
        self.assertAlmostEqual(out["gap_mm"], measured, 6)

    def test_the_order_of_the_ends_and_the_sign_of_the_axis_do_not_matter(self):
        out = [run(stack_of_blocks(), one) for one in
               (chain("c", "lid"), chain("lid", "c"), chain("c", "lid", "-Z"))]
        self.assertEqual(len({(one["gap_mm"], tuple(one["rss_mm"])) for one in out}), 1)

    def test_a_lid_with_a_lip_over_a_battery_on_a_board(self):
        lip = cad.box(0, 40, 0, 30, 30, 32) + cad.box(2, 38, 2, 28, 28, 30)
        bodies = parts(tray(), box("board", (3, 37), (3, 27), (2, 3.6), BOARD),
                       box("battery", (5, 35), (5, 25), (3.6, 27.6), CELL),
                       cad.solid("lid", lip, PRINT))
        out = run(bodies, chain("battery", "lid", at_least_mm=0.2, at_most_mm=1.0))
        self.assertEqual(lengths(out), {"battery": -24, "board": -1.6, "box": 28, "lid": -2})
        self.assertAlmostEqual(out["gap_mm"], 0.4, 4)
        rss = math.sqrt(0.5 ** 2 + 0.3 ** 2 + 2 * 0.2 ** 2)
        self.assertEqual(out["result"], "exceeded")
        self.assertAlmostEqual(out["rss_mm"][0], 0.4 - rss, 3)
        self.assertEqual(out["measure_first"], "battery")

    def test_a_measured_link_takes_its_place(self):
        bodies = stack_of_blocks()
        out = run(bodies, chain("c", "lid", measured_mm={"a": 10.3}))
        self.assertEqual((out["gap_mm"], out["centre_mm"]), (1, 0.7))
        self.assertEqual(out["worst_case_mm"], [0.05, 1.35])     # 3 x 0.2 + 0.05

    def test_the_end_that_touches_nothing_counts_its_whole_play(self):
        # A shaft of 29.5 between the walls of a base, 30 apart, drawn in the middle.
        base = cad.box(0, 40, 0, 10, 0, 20) - cad.box(5, 35, -1, 11, 5, 21)
        bodies = parts(cad.solid("base", base, PRINT),
                       box("shaft", (5.25, 34.75), (3, 7), (10, 14), CELL))
        out = run(bodies, chain("shaft", "base", "X"))
        self.assertEqual(lengths(out), {"shaft": -29.5, "base": 30})
        self.assertEqual(out["gap_mm"], 0.5)
        self.assertEqual(out["seated"], [{"body": "shaft", "moved_mm": 0.25}])

    def test_copies_of_one_part_are_links_of_their_own(self):
        bodies = parts(tray(), box("spacer1", (5, 35), (5, 25), (2, 12)),
                       box("spacer2", (5, 35), (5, 25), (12, 22)),
                       box("lid", (0, 40), (0, 30), (30, 32)))
        out = run(bodies, chain("spacer2", "lid"))
        self.assertAlmostEqual(out["rss_mm"][1] - out["gap_mm"], 0.2 * math.sqrt(3), 4)

    def test_two_loops_ask_the_project_to_name_one(self):
        # The lid stands on the rim of the box and on a post of its own height.
        bodies = parts(tray(), box("post", (3, 8), (3, 8), (2, 30)),
                       box("cell", (20, 30), (5, 25), (2, 20), CELL),
                       box("lid", (0, 40), (0, 30), (30, 32)))
        out = run(bodies, chain("cell", "lid"))
        self.assertEqual(out["result"], "unknown")
        self.assertIn("2 different loops", out["why"])
        named = run(bodies, chain("cell", "lid", through=("post", "box")))
        self.assertEqual(lengths(named), {"cell": -18, "post": 28})
        self.assertEqual(run(bodies, chain("cell", "lid", through=("box",)))["gap_mm"], 10)

    def test_what_cannot_be_said_is_unknown(self):
        apart = parts(box("a", (0, 1), (0, 1), (0, 1)), box("b", (0, 1), (0, 1), (2, 3)),
                      box("c", (5, 6), (0, 1), (0, 1)))
        self.assertIn("no loop", run(apart, chain("a", "b"))["why"])
        self.assertIn("look at each other", run(apart, chain("a", "c"))["why"])
        self.assertIn("not in place", run(apart, chain("a", "d"))["why"])
        nameless = stack_of_blocks()
        nameless["a"] = Instance("a", nameless["a"].bounds)
        self.assertIn("no Body", run(nameless, chain("c", "lid"))["why"])
        self.assertIn("no link", run(stack_of_blocks(), chain(
            "c", "lid", measured_mm={"lid": 2}))["why"])

    def test_a_wider_tolerance_never_helps(self):
        ranges = []
        for tol in (0.0, 0.1, 0.4):
            bodies = stack_of_blocks()
            bodies["b"] = Instance("b", bodies["b"].bounds, body=Body(
                material="petg", made="printed", compensated=True, size_tol_mm=tol))
            out = run(bodies, chain("c", "lid", at_least_mm=0.55))
            ranges.append((out["worst_case_mm"], out["rss_mm"]))
        for (worst, rss), (wider, wide) in zip(ranges, ranges[1:]):
            self.assertLess(wider[0], worst[0])
            self.assertLess(wide[0], rss[0])
        self.assertTrue(all(w[0] <= r[0] and r[1] <= w[1] for w, r in ranges))

    def test_shrinkage_moves_the_middle_of_the_range(self):
        shrinks = Body(material="petg", made="printed", hole=False)   # 0.4 %
        bodies = stack_of_blocks()
        bodies["box"] = tray(body=shrinks)
        out = run(bodies, chain("c", "lid"))
        self.assertAlmostEqual(out["centre_mm"], 1 - 28 * 0.004, 4)

    def test_rss_is_the_spread_of_many_builds(self):
        out = run(stack_of_blocks(), chain("c", "lid"))
        tol = np.array([row["tol_mm"] for row in out["links"]])
        gaps = out["centre_mm"] + np.random.default_rng(1).normal(0, tol / 3, (200000, len(tol))).sum(1)
        low, high = out["rss_mm"]
        self.assertAlmostEqual(3 * gaps.std(), (high - low) / 2, delta=0.01)
        self.assertGreater(np.mean((gaps >= low) & (gaps <= high)), 0.996)


MODEL = '''
from agent3d import Body, Chain, Instance, Scene, State
P = Body(material="petg", made="printed", hole=False)
def load():
    scene = Scene("t", (Instance("low", (0, 10, 0, 10, 0, 5), body=P),
                        Instance("frame", (0, 10, 10, 12, 0, 12), body=P)),
                  chains=(CHAIN,))
    return scene, {"closed": State("closed", installed=("low", "frame"))}, {}
'''


class Command(unittest.TestCase):
    def call(self, chain, *args):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text(MODEL.replace("CHAIN", chain))
            out = StringIO()
            with redirect_stdout(out):
                code = main(["stack", "--project", folder, "--json", *args])
        return code, json.loads(out.getvalue())

    def test_the_answer_counts_the_chains_and_lists_the_problems(self):
        code, out = self.call('Chain("top", between=("low", "frame"), axis="Z", at_least_mm=0)')
        self.assertEqual((code, out["summary"]), (0, {"unknown": 1}))
        self.assertEqual(out["problems"][0]["chain"], "top")

    def test_a_wrong_chain_is_refused(self):
        for chain_of in ('Chain("a", between=("low", "no"), axis="Z", at_least_mm=0)',
                         'Chain("a", between=("low", "frame"), axis="W", at_least_mm=0)',
                         'Chain("a", between=("low", "frame"), axis="Z")'):
            with self.subTest(chain_of):
                self.assertEqual(self.call(chain_of)[0], 2)


if __name__ == "__main__":
    unittest.main()
