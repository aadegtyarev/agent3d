"""The text of the requests in ready: one line per fault, the most harmful first."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
import unittest

from agent3d.checks.apart import NOT_SEARCHED
from agent3d.commands.brief import lines as told_in_lines


def row(request, bodies, result="blocked", **what):
    return dict(request=request, result=result, bodies=bodies, at=None, what=what)


def lines(*problems):
    return dict(problems=told_in_lines(list(problems)))


class Brief(unittest.TestCase):
    def test_one_fault_of_several_requests_is_one_line(self):
        said = lines(row("off:a", ["tray", "switch"], overlap_mm3=10.0, at=[1, 2, 3]),
                     row("off:b", ["tray", "switch"], overlap_mm3=10.0, at=[1, 2, 3]),
                     row("on:switch", ["switch", "tray"], overlap_mm3=10.0),
                     row("apart:a", ["switch", "tray"], "unknown", overlap_mm3=10.0,
                         knot=f"tray and switch hold each other; {NOT_SEARCHED}"))["problems"]
        self.assertEqual(len(said), 3, said)
        self.assertIn("off:a: tray / switch 10 mm3 at 1 2 3 [off:a +2]", said[0])
        self.assertIn("switch: no straight way out, in the way: tray 10 mm3", said[1])
        self.assertIn(f"{NOT_SEARCHED} --state a", said[2])

    def test_the_worst_first_and_the_thin_gaps_counted(self):
        gaps = [row("pull", ["a", f"b{n}"], "at_risk", gap_mm=n / 10, required_mm=1) for n in range(9)]
        screw = row("screw:s1", ["tool:s1", "lid"], overlap_mm3=2.0)
        way = row("pull", ["a", "rib"], overlap_mm3=1.0)
        said = lines(*gaps, screw, way)["problems"]
        self.assertEqual([line.split()[1] for line in said], ["pull:", "screw", "1", "8"], said)
        self.assertIn("a / b0 [pull]", said[-2])
        self.assertIn("touch on the way", said[-2])
        self.assertIn("a / b1 0.1 of 1", said[-1])
        self.assertIn("4 more", said[-1])
        self.assertEqual([line.kind for line in said[-2:]], ["touches on the way", "gaps short"])
        self.assertTrue(said[-1].startswith("blocked"), said[-1])

    def test_a_touch_names_its_neighbours_and_a_short_gap_what_measuring_asks(self):
        touch = row("out", ["lid", "battery"], "at_risk", gap_mm=0, required_mm=1)
        touch["what"]["also"] = ["case"]
        short = row("in", ["a", "b"], "at_risk", gap_mm=0.99, required_mm=2, measured_need_mm=1)
        said = lines(touch, short)["problems"]
        self.assertIn("2 pairs touch on the way", said[0])
        self.assertIn("lid / battery, also case [out]", said[0])
        self.assertIn("a / b 0.99 of 2 (1 once measured) [in]", said[1])

    def test_a_gap_that_cannot_be_told_is_a_risk_with_its_reason(self):
        said = lines(row("apart:a", ["x", "y"], "unknown", gap_mm=2.0, reason="no material of y"),
                     row("apart:a", ["x", "z"], "unknown", gap_mm=0, reason="CAD error: bad shape"))["problems"]
        self.assertEqual([line.kind for line in said], [None], said)
        self.assertIn("x / y no material of y", said[0])
        self.assertIn("x / z CAD error", said[0])

    def test_screws_with_one_trouble_are_one_line(self):
        said = lines(*(row(f"screw:s{n}", [f"s{n}", "tray"], reason="no hole") for n in (1, 2)))
        self.assertEqual(said["problems"], ["blocked screw s1, s2 / tray: no hole [screw:s1 +1]"])

    def test_each_declared_way_keeps_its_own_number(self):
        said = lines(row("out", ["bat", "tray"], overlap_mm3=70.0),
                     row("on", ["tray", "bat"], overlap_mm3=365.0),
                     row("on", ["on", "lid"], overlap_mm3=9.0))["problems"]
        self.assertTrue(any("bat / tray 70 mm3" in line and "[out]" in line for line in said), said)
        self.assertTrue(any("tray / bat 365 mm3" in line and "[on]" in line for line in said), said)

    def test_each_knot_has_its_line_with_its_numbers_and_the_block_of_its_declared_path(self):
        said = lines(*(row("apart:a", [name, "tray"], "unknown", overlap_mm3=volume, knot=knot)
                       for name, volume, knot in (
                           ("s1", 3.0, "s1: no way"),
                           ("s2", 5.0, "s2: no way; its declared path service:s2: out is blocked "
                                       f"by mpu, face; {NOT_SEARCHED}"))))["problems"]
        self.assertEqual(len(said), 3, said)
        self.assertIn("s1: no straight way out, in the way: tray 3 mm3", said[0] + said[1])
        mine = next(line for line in said if "s2:" in line)
        self.assertIn("tray 5 mm3; its declared path service:s2: out is blocked by mpu, face [", mine)

class Depth(unittest.TestCase):
    def test_the_depth_is_what_must_give(self):
        from build123d import Cylinder, Pos, Rot

        from agent3d import Body, cad
        from agent3d.checks.probe import rest_depth
        solid = lambda name, shape: cad.solid(name, shape, Body(material="petg", made="printed"))
        turn = Rot(0, 0, 45)
        holed = cad.box(-10, 10, -10, 10, 0, 10) - Pos(0, 0, 5) * Cylinder(3, 10)
        socket = cad.box(-20, 20, -20, 20, -1.5, 10) - Cylinder(7.6, 3)
        for first, second, mm in (
                (holed, Pos(0, 0, 8) * Cylinder(3.1, 16), 0.1),  # a press fit, not the pin's 6.2
                (turn * cad.box(-20, 20, -20, 20, 0, 10), turn * cad.box(19.8, 25, -20, 20, 0, 10),
                 0.2),
                (cad.box(0, 10, 0, 10, 0, 10), cad.box(9.2, 20, 2, 8, 1, 7), 0.8),
                (socket, Cylinder(8, 3), 0.4),
                # an L of 0.3 mm walls: an end cap sends no ray down the other leg
                (cad.box(0, 40, 0, 30, 0, 10) - cad.box(2, 38, 2, 28, 2, 11),
                 cad.box(1.7, 37.7, 1.7, 27.7, 2, 10), 0.3)):
            self.assertEqual(rest_depth(solid("a", first), solid("b", second)), mm)

    def test_the_way_of_a_snap_is_measured_beyond_what_stands(self):
        from agent3d import Body, cad
        from agent3d.checks.disassemble import _depth
        solid = lambda name, shape: cad.solid(name, shape, Body(material="petg", made="printed"))
        tray = (cad.box(0, 60, 0, 40, 0, 3) + cad.box(0, 2, 0, 40, 3, 20)
                + cad.box(2, 3.5, 0, 40, 14, 16))
        lid = cad.box(1.95, 58, 0, 40, 8, 13)
        self.assertEqual(_depth(solid("lid", lid), solid("tray", tray), "+Z", 30), 1.55)
        self.assertEqual(_depth(solid("lid", lid), solid("tray", cad.box(0, 2, 0, 40, 0, 8.1)),
                                "+Z", 30), 0.0)

    def test_a_ring_stretched_on_a_hub_gives_its_radial_depth_not_its_box(self):
        """Issue 28: a tyre pulled off a hub along its axis, over a 1 mm ridge."""
        from build123d import Cylinder, Pos, Rot

        from agent3d import Body, cad
        from agent3d.checks.disassemble import _depth
        solid = lambda name, shape: cad.solid(name, shape, Body(material="tpu", made="printed"))
        axis = Rot(90, 0, 0)  # the rings stand along Y
        hub = axis * (Cylinder(50, 10) + Cylinder(51, 2))
        tyre = axis * (Cylinder(60, 10) - Cylinder(50, 10) - Cylinder(51, 2))
        self.assertEqual(_depth(solid("tyre", tyre), solid("hub", hub), "+Y", 30), 1.0)

    def test_the_depth_of_a_snap_does_not_follow_a_move_that_only_the_neighbours_force(self):
        from build123d import Cylinder, Rot

        from agent3d import Body, cad
        from agent3d.checks.disassemble import _snap_depth
        solid = lambda name, shape: cad.solid(name, shape, Body(material="tpu", made="printed"))
        axis = Rot(90, 0, 0)
        hub = axis * (Cylinder(50, 10) + Cylinder(51, 2))
        tyre = axis * (Cylinder(60, 10) - Cylinder(50, 10) - Cylinder(51, 2))
        tyre, hub = solid("tyre", tyre), solid("hub", hub)
        self.assertEqual(_snap_depth(tyre, hub, "+Y", 30), 1.0)
        self.assertEqual(_snap_depth(tyre, hub, "+X", 150), 1.0)  # sideways: not its box


class Clears(unittest.TestCase):
    def pin_in_hole(self, radius, off, plate_z=6):
        from build123d import Align, Cylinder, Pos

        from agent3d import Body, cad
        solid = lambda name, shape: cad.solid(name, shape, Body(material="petg", made="printed"))
        plate = cad.box(-10, 10, -10, 10, 0, plate_z) - Cylinder(
            2.5, plate_z, align=(Align.CENTER, Align.CENTER, Align.MIN))
        pin = Pos(off, 0, -7) * Cylinder(radius, 20, align=(Align.CENTER, Align.CENTER, Align.MIN))
        return solid("pin", pin), solid("plate", plate)

    def test_an_off_centre_pin_is_a_slip_a_press_fit_is_not(self):
        from agent3d.checks.probe import clears
        pin, plate = self.pin_in_hole(2.0, 0.9)  # its side is 0.4 mm into the wall
        way = clears(pin, plate, 0)
        self.assertEqual((way["body"], way["axis"]), ("pin", "-X"))
        self.assertAlmostEqual(way["mm"], 0.4, delta=0.1)
        self.assertIsNone(clears(*self.pin_in_hole(2.6, 0), 0))

    def test_a_shallow_fit_is_not_cleared_by_pulling_it_out_along_itself(self):
        from build123d import Align, Cylinder
        from agent3d import Body, cad
        from agent3d.checks.probe import clears
        solid = lambda name, shape: cad.solid(name, shape, Body(material="petg", made="printed"))
        # a plug 0.2 mm too wide for its socket, 1.5 mm deep in it: +Z pulls it out in 1.5 mm
        plate = cad.box(-10, 10, -10, 10, -5, 3) - Cylinder(2.5, 3, align=(Align.CENTER, Align.CENTER, Align.MIN))
        plug = Cylinder(2.7, 1.5, align=(Align.CENTER, Align.CENTER, Align.MIN))
        self.assertIsNone(clears(solid("plug", plug), solid("plate", plate), 0))

    def test_the_answer_is_kept_between_runs_by_the_bodies(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        from agent3d.checks import memo, probe
        pin, plate = self.pin_in_hole(2.0, 0.9)
        with tempfile.TemporaryDirectory() as folder, memo.store(Path(folder) / "m.sqlite"):
            first = probe.clears(pin, plate, 0)
            with mock.patch.object(probe, "rest_depth", side_effect=AssertionError("asked again")):
                self.assertEqual(probe.clears(pin, plate, 0), first)

    def test_every_row_of_a_way_is_traced(self):
        rows = [row("way", ["a", "b"], overlap_mm3=50.0), row("way", ["a", "c"], overlap_mm3=1.0)]
        self.assertEqual(untraced(rows, lines(*rows)["problems"]), [])


class Traced(unittest.TestCase):
    """Every row of --json is in the text: by its two bodies, or counted."""

    def test_every_row_is_traced(self):
        rows = [row("assembled:a", ["a", "b"], overlap_mm3=2.0),
                row("way", ["a", "b"], overlap_mm3=50.0), row("way", ["a", "c"], overlap_mm3=1.0),
                row("other", ["a", "b"], overlap_mm3=7.0),
                row("screw:s1", ["tool:s1", "lid"], overlap_mm3=2.0),
                row("screw:s2", ["s2", "lid"], reason="no hole"),
                *(row("way", ["g", f"h{n}"], "at_risk", gap_mm=n, required_mm=9) for n in range(9)),
                row("apart:a", ["k", "a"], "unknown", overlap_mm3=90.0, knot="k: held")]
        self.assertEqual(untraced(rows, lines(*rows)["problems"]), [])


def untraced(rows, said):
    """The rows of `problems` that no line of the text tells of."""
    def told(row):
        if row["request"] is None:
            return any(line.startswith("failed") and row["what"]["reason"] in line for line in said)
        what, names = row["what"], [body.removeprefix("tool:") for body in row["bodies"]]
        near = [line for line in said if all(re.search(rf"(?<![\w]){re.escape(name)}(?![\w])", line)
                                             for name in names)]
        if "knot" in what:
            return bool(near)
        if "gap_mm" in what and "overlap_mm3" not in what:
            return any("pairs short" in line for line in said)
        if row["request"].startswith("screw:"):
            return bool(near) or any(row["request"][6:] in line for line in said if "screw " in line)
        if "overlap_mm3" not in what:
            return bool(near) or any(row["request"] in line for line in said)
        numbers = [float(n) for line in near for n in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", line)]
        return any(abs(n - what["overlap_mm3"]) <= 0.02 * what["overlap_mm3"] + 0.001
                   for n in numbers)
    return [(row["request"], row["bodies"], row["what"]) for row in rows if not told(row)]


if __name__ == "__main__":
    unittest.main()
