"""Tolerance chains with loops and sums worked out by hand (R-STACK)."""
import json
import math
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import build123d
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


def chain(*loop, axis="+Z", **kwargs):
    kwargs.setdefault("at_least_mm", 0.0)
    return Chain("it", loop, axis, **kwargs)


def run(bodies, one):
    return answer(bodies, one)[0]


def lengths(record):
    return {row["body"]: row["length_mm"] for row in record["links"]}


BLOCKS = ("c", "b", "a", "box", "lid")
LID = box("lid", (0, 40), (0, 30), (30, 32))


def full(name, z0, z1, body=PRINT):
    return box(name, (5, 35), (5, 25), (z0, z1), body)


def lidded(*shapes):
    """A flat lid with something hanging from it."""
    lid = cad.box(0, 40, 0, 30, 30, 32)
    for shape in shapes:
        lid += shape
    return cad.solid("lid", lid, PRINT)


def housing():
    """A housing of one body: floor at 2, roof at 30."""
    return cad.solid("box", cad.box(0, 40, 0, 30, 0, 32) - cad.box(2, 38, 2, 28, 2, 30), PRINT)


def board(component_to=26.4):
    """A board 3 mm over the floor with a component on it."""
    shape = cad.box(3, 37, 3, 27, 5, 6.6) + cad.box(20, 30, 10, 20, 6.6, component_to)
    return cad.solid("board", shape, BOARD)


def standoffs():
    spots = [((3, 6), (3, 6)), ((33, 36), (3, 6)), ((3, 6), (23, 26)), ((33, 36), (23, 26))]
    return [box(f"s{i}", x, y, (2, 5)) for i, (x, y) in enumerate(spots)]


class Chains(unittest.TestCase):
    def test_a_stack_of_blocks_adds_up(self):
        out = run(stack_of_blocks(), chain(*BLOCKS, at_least_mm=0.5))
        # 28 of the box from floor to rim, less 10 + 10 + 7 of the blocks.
        self.assertEqual(lengths(out), {"c": -7, "b": -10, "a": -10, "box": 28})
        self.assertEqual(out["gap_mm"], 1)
        self.assertEqual(out["worst_case_mm"], [0.2, 1.8])       # 4 x 0.2
        self.assertEqual(out["rss_mm"], [0.6, 1.4])              # 0.2 x sqrt(4)
        self.assertEqual((out["result"], out["why"].split(":")[0]),
                         ("at_risk", "worst case only"))
        self.assertEqual({row["share"] for row in out["links"]}, {"25%"})
        self.assertEqual(out["assumed"], ["c", "b", "a", "box"])
        self.assertEqual(out["gap"], {"side": "+Z of c", "from_face": "c at Z=29",
                                      "to_face": "lid at Z=30"})

    def test_the_verdict_follows_the_middle_then_the_ranges(self):
        for least, result, why in ((1.1, "exceeded", "the middle"), (0.7, "at_risk", "RSS"),
                                   (0.1, "within_limit", None)):
            out = run(stack_of_blocks(), chain(*BLOCKS, at_least_mm=least))
            self.assertEqual(out["result"], result)
            self.assertEqual(out["why"] and out["why"].split(":")[0], why)

    def test_the_gap_is_the_one_check_measures(self):
        bodies = stack_of_blocks(28.3)
        out = run(bodies, chain(*BLOCKS))
        measured = probe(bodies["lid"], bodies["c"], "+Z", 5, 0.0)["gap_mm"]
        self.assertAlmostEqual(out["gap_mm"], measured, 6)

    def test_a_lid_with_a_lip_over_a_battery_on_a_board(self):
        lip = cad.box(0, 40, 0, 30, 30, 32) + cad.box(2, 38, 2, 28, 28, 30)
        bodies = parts(tray(), box("board", (3, 37), (3, 27), (2, 3.6), BOARD),
                       full("battery", 3.6, 27.6, CELL), cad.solid("lid", lip, PRINT))
        out = run(bodies, chain("battery", "board", "box", "lid",
                                at_least_mm=0.2, at_most_mm=1.0))
        self.assertEqual(lengths(out), {"battery": -24, "board": -1.6, "box": 28, "lid": -2})
        self.assertAlmostEqual(out["gap_mm"], 0.4, 4)
        self.assertAlmostEqual(out["rss_mm"][0],
                               0.4 - math.sqrt(0.5 ** 2 + 0.3 ** 2 + 2 * 0.2 ** 2), 3)
        self.assertEqual((out["result"], out["measure_first"]), ("at_risk", "battery"))

    def test_a_body_that_meets_before_its_flat_faces_is_unknown(self):
        rib = lidded(cad.box(15, 20, 10, 20, 24, 30))
        bar = lidded(build123d.Pos(20, 15, 28) * build123d.Rot(90, 0, 0)
                     * build123d.Cylinder(3, 20))
        dome = (cad.box(3, 37, 3, 27, 5, 6.6) + cad.box(5, 10, 5, 10, 6.6, 10)
                + build123d.Pos(25, 15, 24.8) * build123d.Sphere(5)
                + build123d.Pos(25, 15, 15.7) * build123d.Cylinder(5, 18.2))
        cases = {
            "a rib digs into the battery": (
                parts(tray(), full("battery", 2, 25, CELL), rib), ("battery", "box", "lid")),
            "a round rib": (
                parts(tray(), full("battery", 2, 24.8, CELL), bar), ("battery", "box", "lid")),
            "a domed LED": (
                parts(tray(), box("post", (3, 6), (3, 6), (2, 5)),
                      cad.solid("board", dome, BOARD), LID), ("board", "post", "box", "lid")),
            "a bead between neighbours": (
                parts(tray(), full("battery", 2, 25, CELL), lidded(
                    build123d.Pos(1, 15, 30) * build123d.Rot(90, 0, 0)
                    * build123d.Cylinder(0.5, 20))), ("battery", "box", "lid")),
        }
        for name, (bodies, loop) in cases.items():
            with self.subTest(name):
                out = run(bodies, chain(*loop, at_least_mm=0.1))
                self.assertEqual(out["result"], "unknown")
                self.assertIn("meet sooner than their flat faces", out["why"])

    def test_the_asked_side_of_a_one_body_housing_is_measured(self):
        bodies = parts(housing(), box("post", (3, 6), (3, 6), (2, 5)), board())
        roof = run(bodies, chain("board", "post", "box"))
        self.assertEqual((roof["gap_mm"], roof["gap"]["to_face"]), (3.6, "box at Z=30"))
        self.assertEqual(lengths(roof), {"board": -21.4, "post": -3, "box": 28})
        floor = run(bodies, chain("board", "post", "box", axis="-Z"))
        self.assertEqual((floor["gap_mm"], floor["gap"]["to_face"]), (3, "box at Z=2"))
        self.assertEqual(lengths(floor), {"post": 3})
        on_floor = run(parts(housing(), full("battery", 2, 29, CELL)), chain("battery", "box"))
        self.assertEqual(on_floor["gap_mm"], 1)

    def test_a_tongue_and_groove_is_measured_under_the_tongue(self):
        base = cad.box(0, 20, 0, 20, 0, 10) - cad.box(8, 12, -1, 21, 6, 11)
        top = cad.box(0, 20, 0, 20, 10, 14) + cad.box(8.2, 11.8, 0, 20, 6.5, 10)
        out = run(parts(cad.solid("base", base, PRINT), cad.solid("top", top, PRINT)),
                  chain("base", "top"))
        self.assertEqual((out["gap_mm"], out["gap"]["from_face"]), (0.5, "base at Z=6"))
        # A round rib in the groove reaches nearer than the flat tongue.
        top += build123d.Pos(10, 10, 6.5) * build123d.Rot(90, 0, 0) * build123d.Cylinder(0.3, 10)
        out = run(parts(cad.solid("base", base, PRINT), cad.solid("top", top, PRINT)),
                  chain("base", "top"))
        self.assertIn("meet sooner", out["why"])

    def test_a_small_drawn_clearance_is_closed_and_a_wide_one_is_not(self):
        bodies = parts(housing(), full("board", 2, 3.6, BOARD), full("battery", 3.7, 29.7, CELL))
        out = run(bodies, chain("battery", "board", "box"))
        self.assertEqual(out["gap_mm"], 0.4)
        self.assertEqual(out["moved"], [{"bodies": ["battery", "board"], "moved_mm": 0.1}])
        apart = parts(housing(), full("battery", 4.1, 29, CELL))
        self.assertIn("battery and box are 2.1 mm apart", run(apart, chain("battery", "box"))["why"])

    def test_any_of_four_standoffs_can_be_named(self):
        bodies = parts(tray(), *standoffs(), board(29), LID)
        for name in ("s0", "s1", "s2", "s3"):
            out = run(bodies, chain("board", name, "box", "lid"))
            self.assertEqual(lengths(out), {"board": -24, name: -3, "box": 28}, name)

    def test_a_measured_link_takes_its_place(self):
        out = run(stack_of_blocks(), chain(*BLOCKS, measured_mm={"a": 10.3}))
        self.assertEqual((out["gap_mm"], out["centre_mm"]), (1, 0.7))
        self.assertEqual(out["worst_case_mm"], [0.05, 1.35])     # 3 x 0.2 + 0.05

    def test_a_measure_of_another_length_is_refused(self):
        out = run(stack_of_blocks(), chain(*BLOCKS, measured_mm={"box": 30.0}))
        self.assertEqual(out["result"], "unknown")
        self.assertIn("its link is 28 mm long, from Z=2 to Z=30", out["why"])

    def test_what_cannot_be_said_is_unknown(self):
        apart = parts(box("a", (0, 1), (0, 1), (0, 1)), box("c", (5, 6), (0, 1), (0, 1)))
        self.assertIn("no flat faces that meet", run(apart, chain("a", "c"))["why"])
        self.assertIn("d: not in place", run(apart, chain("a", "d"))["why"])
        nameless = stack_of_blocks()
        nameless["a"] = Instance("a", nameless["a"].bounds)
        self.assertIn("no Body", run(nameless, chain(*BLOCKS))["why"])
        self.assertIn("no length", run(stack_of_blocks(), chain(
            *BLOCKS, measured_mm={"lid": 2}))["why"])

    def test_a_wider_tolerance_never_helps(self):
        ranges = []
        for tol in (0.0, 0.1, 0.4):
            bodies = stack_of_blocks()
            bodies["b"] = Instance("b", bodies["b"].bounds, body=Body(
                material="petg", made="printed", compensated=True, size_tol_mm=tol))
            out = run(bodies, chain(*BLOCKS))
            ranges.append((out["worst_case_mm"], out["rss_mm"]))
        for (worst, rss), (wider, wide) in zip(ranges, ranges[1:]):
            self.assertLess(wider[0], worst[0])
            self.assertLess(wide[0], rss[0])
        self.assertTrue(all(w[0] <= r[0] and r[1] <= w[1] for w, r in ranges))

    def test_shrinkage_moves_the_middle_of_the_range(self):
        shrinks = Body(material="petg", made="printed", hole=False)   # 0.4 %
        bodies = stack_of_blocks()
        bodies["box"] = tray(body=shrinks)
        out = run(bodies, chain(*BLOCKS))
        self.assertAlmostEqual(out["centre_mm"], 1 - 28 * 0.004, 4)

    def test_rss_is_the_spread_of_many_builds(self):
        out = run(stack_of_blocks(), chain(*BLOCKS))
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
    def call(self, chain, *args, states=""):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "model3d.py").write_text(MODEL.replace("CHAIN", chain).replace(
                '"low", "frame"))}', f'"low", "frame")){states}}}'))
            out = StringIO()
            with redirect_stdout(out):
                code = main(["stack", "--project", folder, "--json", *args])
        return code, json.loads(out.getvalue())

    def test_the_answer_counts_the_chains_and_lists_the_problems(self):
        code, out = self.call('Chain("top", ("low", "frame"), "+Z", at_least_mm=0)')
        self.assertEqual((code, out["summary"]), (0, {"unknown": 1}))
        self.assertEqual(out["problems"][0]["chain"], "top")

    def test_a_wrong_chain_is_refused(self):
        for chain_of in ('Chain("a", ("low", "no"), "+Z", at_least_mm=0)',
                         'Chain("a", ("low", "frame", "low"), "+Z", at_least_mm=0)',
                         'Chain("a", ("low", "frame"), "Z", at_least_mm=0)',
                         'Chain("a", ("low", "frame"), "+Z")'):
            with self.subTest(chain_of):
                self.assertEqual(self.call(chain_of)[0], 2)

    def test_the_state_a_chain_names_is_checked_and_not_overridden(self):
        chain_of = 'Chain("a", ("low", "frame"), "+Z", at_least_mm=0, state="%s")'
        half = ', "half": State("half", installed=("low",))'
        code, out = self.call(chain_of % "half", states=half)
        self.assertEqual(code, 2)
        self.assertIn("neither installs", out["reason"])
        code, out = self.call(chain_of % "closed", "--state", "half", states=half)
        self.assertEqual(code, 2)
        self.assertIn("names the state", out["reason"])

if __name__ == "__main__":
    unittest.main()
