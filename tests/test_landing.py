"""Landings with a tilt and a turn, simulated in time, against answers worked out by hand (R-DROP-006)."""
import math
import unittest
from unittest import mock

import numpy as np
from scipy.spatial.transform import Rotation

from agent3d import Body, Drop, Instance, Soft, rest, series
from agent3d import landing
from agent3d.drop import Stops, answer

GRAVITY = 9.81


def box(name, x, y, z, mass=1.0):
    return Instance(name, (*x, *y, *z), body=Body(mass_g=mass))


def plate():
    """1 kg: a block on a pad of 10 g that gives 4000 N over 40 mm."""
    return [box("mass", (-10, 10), (-10, 10), (0, 10), 990),
            box("pad", (-10, 10), (-10, 10), (-40, 0), 10)]


def landings(parts, *soft, shown=1000, **kwargs):
    """The answer and the rows of `landings`: all of them, not the worst few."""
    kwargs.setdefault("height_mm", 500)
    with mock.patch("agent3d.drop._LANDINGS", shown):
        found = answer(parts, Drop(travel_mm=5, soft=soft, **kwargs))
    return found, found.get("landings", [])


def flat(rows):
    return next(r for r in rows if r["tilt_deg"] == 0 and r["down"][2] < -0.999)


class Flat(unittest.TestCase):
    def test_a_landing_without_a_tilt_has_the_g_of_the_force_curves(self):
        found, rows = landings(plate(), Soft(("pad",), force=((0, 0), (40, 4000))), tilt_deg=0)
        static = next(w for w in found["worst"] if "position" in w and w["down"][2] < -0.999)
        self.assertEqual(static["g_from"], "force curves")
        self.assertAlmostEqual(flat(rows)["g"], static["g"], delta=0.02 * static["g"])
        self.assertAlmostEqual(static["g"], 1 + math.sqrt(1 + 2 * 100 * 500 / GRAVITY), delta=0.06)

    def test_the_field_of_a_flat_landing_is_the_weight_times_g_against_the_floor(self):
        _, rows = landings(plate(), Soft(("pad",), force=((0, 0), (40, 4000))), tilt_deg=0)
        load = flat(rows)["load"]
        self.assertAlmostEqual(load["accel_g"][2], -flat(rows)["g"], delta=0.1)  # the sign of gravity
        self.assertEqual(load["angular_rad_s2"], [0.0, 0.0, 0.0])
        self.assertAlmostEqual(load["about"][2], 4.75, places=2)  # the centre of mass, as drawn

    def test_a_radial_group_across_its_axis_gives_as_a_sprung_one_along_it(self):
        curve = ((0, 0), (40, 4000))
        along = landings(plate(), Soft(("pad",), axis="+Z", force=curve), tilt_deg=0)[1]
        across = landings(plate(), Soft(("pad",), radial="+Y", force=curve), tilt_deg=0)[1]
        self.assertAlmostEqual(flat(across)["g"], flat(along)["g"], delta=0.2)
        side = landings(plate(), Soft(("pad",), radial="+Z", force=curve), tilt_deg=0)[1]
        self.assertIn("pad", flat(side)["hard"])  # the push is along its axis: it is hard

    def test_the_travel_used_up_is_a_landing_that_bottoms_out(self):
        found, rows = landings(plate(), Soft(("pad",), force=((0, 0), (2, 4000))), tilt_deg=0)
        self.assertEqual(flat(rows)["bottoms_out"], ["pad"])
        self.assertEqual(flat(rows)["result"], "short")
        self.assertEqual(found["landings_short"], sum(r["result"] == "short" for r in rows))

    def test_the_limit_judges_a_landing(self):
        curve = ((0, 500), (40, 500))
        self.assertEqual(flat(landings(plate(), Soft(("pad",), force=curve), tilt_deg=0, limit_g=60)[1])["result"],
                         "enough")
        found, rows = landings(plate(), Soft(("pad",), force=curve), tilt_deg=0, limit_g=40)
        self.assertEqual(flat(rows)["result"], "short")

    def test_a_landing_cut_off_by_the_window_says_so(self):
        found, rows = landings(plate(), Soft(("pad",), force=((0, 0), (40, 40))), tilt_deg=0, height_mm=50)
        self.assertTrue(flat(rows).get("cut_off"))
        self.assertGreaterEqual(found["landings_cut_off"], 1)
        self.assertNotIn("cut_off", flat(landings(plate(), Soft(("pad",), force=((0, 0), (40, 4000))),
                                                  tilt_deg=0)[1]))

    def test_no_tilt_asked_no_landings(self):
        found, rows = landings(plate(), Soft(("pad",), force=((0, 0), (40, 4000))))
        self.assertEqual(rows, [])
        self.assertNotIn("landings_run", found)

    def test_what_cannot_be_simulated_is_said(self):
        found, rows = landings(plate(), Soft(("pad",), travel_mm=40), tilt_deg=10)
        self.assertEqual(rows, [])
        self.assertIn("no force curve of pad", found["landings_not_known"])


class Bar(unittest.TestCase):
    """A bar of 100 g, 200 mm long, 10 mm square, on a pad of no mass at its +X end,
    tilted so that the pad lands first: a thin bar struck at its end."""

    def setUp(self):
        self.parts = [box("bar", (-100, 100), (-5, 5), (0, 10), 100), box("pad", (90, 100), (-5, 5), (-3, 0), 0)]
        drop = Drop(height_mm=300, travel_mm=1, soft=(Soft(("pad",), force=((0, 0), (3, 6000))),), tilt_deg=30)
        clouds, errors = rest._clouds(self.parts)
        self.clouds = {key: rest._hull(cloud)[0] for key, cloud in clouds.items()}
        self.thing = landing.weigh(self.parts)
        self.stops = Stops(self.clouds, errors, drop)

    def land(self, degrees, **kwargs):
        down = np.array([math.sin(math.radians(degrees)), 0, -math.cos(math.radians(degrees))])
        R = Rotation.align_vectors([[0, 0, -1.0]], [down])[0].as_matrix()
        floor = landing.contacts(self.thing, self.clouds, self.stops)
        ran = landing.run(self.thing, floor, math.cos(math.radians(45)),
                          (R, np.zeros(3)), math.sqrt(2 * 9810 * 300), **kwargs)
        return down, landing.record(self.thing, floor, ran, np.array([100, 5, 5.0]) - self.thing.centre)

    def test_the_far_end_that_comes_down_after_the_pad_is_a_hit_of_its_own(self):
        """corner, then face: the first hit gives way, the bare end then lands hard"""
        for degrees in (10, 30):
            _, early = self.land(degrees, window=0.003)
            _, whole = self.land(degrees)
            self.assertEqual(early["hard"], [])
            self.assertEqual(whole["hard"], ["bar"])
            self.assertGreater(whole["g"], 3 * early["g"])

    def test_the_inertia_of_the_bar(self):
        self.assertAlmostEqual(self.thing.inertia[1, 1], 0.1 * (200 ** 2 + 10 ** 2) / 12, places=3)
        self.assertAlmostEqual(self.thing.inertia[0, 0], 0.1 * (10 ** 2 + 10 ** 2) / 12, places=3)

    def test_at_the_peak_the_ends_accelerate_as_the_rigid_body_says(self):
        m, length, width = 0.1, 0.2, 0.01
        inertia = m * (length ** 2 + width ** 2) / 12
        for degrees in (30, 60):
            theta = math.radians(degrees)
            down, found = self.land(degrees, window=0.003)  # the pad's hit, before the far end comes
            up = -down
            centre = found["g"] * GRAVITY  # m/s2, the centre of mass
            # the pad's lowest corner, from the centre, across: x cos + z sin
            arm = (100 * math.cos(theta) - 8 * math.sin(theta)) / 1000
            self.assertAlmostEqual(abs(found["load"]["angular_rad_s2"][1]), centre * m * arm / inertia,
                                   delta=0.02 * centre * m * arm / inertia)
            field = np.array(found["load"]["accel_g"]) * GRAVITY
            spin = np.array(found["load"]["angular_rad_s2"])
            about = np.array(found["load"]["about"])
            for end, sign in (("struck", 1), ("far", -1)):
                at = np.array([100.0 * sign, 0, 5]) - about  # mm
                felt = -(field + np.cross(spin, at) / 1000)  # what pulls the other way: the acceleration
                expected = centre * (1 + sign * m * arm * 0.1 * math.cos(theta) / inertia)
                self.assertAlmostEqual(felt @ up, expected, delta=0.03 * abs(expected), msg=end)
            self.assertEqual(found["hard"], [])


class Turned(unittest.TestCase):
    soft = Soft(("pad",), force=((0, 0), (40, 4000)))

    def test_a_tilt_makes_landings_of_its_own(self):
        found, rows = landings(plate(), self.soft, tilt_deg=20, shown=5)
        self.assertEqual(len(rows), 5)  # the worst few
        self.assertEqual(found["landings_run"], 6 * (1 + 3 * 8))  # six rests, three tilts, eight ways
        self.assertTrue(all(r["tilt_deg"] in (0, 6.7, 13.3, 20) for r in rows))
        self.assertEqual([r["g"] for r in rows], sorted((r["g"] for r in rows), reverse=True))

    def test_a_spin_at_arrival_turns_the_thing_on_the_pad(self):
        _, still = landings(plate(), self.soft, tilt_deg=0)
        _, spun = landings(plate(), self.soft, tilt_deg=0, spin_rad_s=15)
        self.assertEqual(max(abs(x) for x in flat(still)["load"]["angular_rad_s2"]), 0)
        self.assertGreater(max(abs(x) for r in spun for x in r["load"]["angular_rad_s2"]), 1000)

    def test_a_wall_sets_a_hard_body_back(self):
        parts = [box("core", (-10, 10), (-10, 10), (0, 20), 500), box("shell", (-12, 12), (-12, 12), (-12, 0), 10)]
        for wall, hard in ((0, []), (8, ["core"])):
            soft = Soft(("shell",), force=((0, 0), (12, 200)), wall_mm=wall)
            found, rows = landings(parts, soft, tilt_deg=0, height_mm=100)
            self.assertEqual(flat(rows)["hard"], hard, wall)


class Conserved(unittest.TestCase):
    """What the springs give back is what the fall gave them: elastic means elastic."""

    def energy(self, parts, soft, degrees, **kwargs):
        drop = Drop(height_mm=300, travel_mm=1, soft=soft, tilt_deg=degrees)
        clouds, errors = rest._clouds(parts)
        clouds = {key: rest._hull(cloud)[0] for key, cloud in clouds.items()}
        stops = Stops(clouds, errors, drop)
        thing, floor = landing.weigh(parts), landing.contacts(landing.weigh(parts), clouds, stops)
        down = np.array([math.sin(math.radians(degrees)), 0, -math.cos(math.radians(degrees))])
        R = Rotation.align_vectors([[0, 0, -1.0]], [down])[0].as_matrix()
        ran = landing.run(thing, floor, math.cos(math.radians(45)), (R, np.zeros(3)),
                          math.sqrt(2 * 9810 * 300), **kwargs)
        return ran

    def test_a_hard_elastic_box_keeps_its_energy(self):
        parts = [box("box", (-30, 30), (-20, 20), (0, 20), 500)]
        for degrees in (10, 30):
            start, end = self.energy(parts, (), degrees).energy
            self.assertAlmostEqual(end / start, 1.0, delta=0.05, msg=degrees)

    def test_a_spring_that_the_turn_takes_past_45_degrees_gives_no_energy(self):
        parts = [box("block", (-30, 30), (-30, 30), (0, 30), 990), box("foot", (-5, 5), (-5, 5), (-20, 0), 10)]
        foot = (Soft(("foot",), axis="+Z", force=((0, 0), (20, 2000))),)
        for degrees in (40, 60):  # the foot gives, then the turn takes it out of its 45 degrees
            start, end = self.energy(parts, foot, degrees).energy
            self.assertLess(end / start, 1.05, degrees)

    def test_a_soft_elastic_landing_keeps_its_energy(self):
        parts = plate()
        start, end = self.energy(parts, (Soft(("pad",), force=((0, 0), (40, 4000))),), 10).energy
        self.assertAlmostEqual(end / start, 1.0, delta=0.05)


class Spun(unittest.TestCase):
    def test_a_positive_spin_tips_the_thing_further(self):
        down = np.array([0, 0, -1.0])
        for _, toward, axis, tilt in landing.arrivals(down, 30):
            tipped = math.cos(math.radians(tilt)) * down + math.sin(math.radians(tilt)) * toward
            R = Rotation.align_vectors([[0, 0, -1.0]], [tipped])[0].as_matrix()
            low_side = 100 * toward  # the point on the side it is tipped to: the low end of a bar
            velocity = np.cross(R @ axis, R @ low_side)
            self.assertLess(velocity[2], 0)  # it moves down: the tilt grows


class Series(unittest.TestCase):
    def test_two_linear_springs_are_one_softer(self):
        found = series(((0, 0), (2, 100)), ((0, 0), (3, 100)))
        self.assertEqual(found, ((0.0, 0.0), (5.0, 100.0)))

    def test_a_plateau_counts_for_all_its_length(self):
        found = series(((0, 0), (1, 50), (5, 50)), ((0, 0), (2, 100)))
        self.assertEqual(found, ((0.0, 0.0), (2.0, 50.0), (6.0, 50.0), (7.0, 100.0)))

    def test_a_spring_at_the_end_of_its_curve_gives_no_more(self):
        found = series(((0, 0), (9, 600)), ((0, 0), (1, 900), (5, 3000)))
        mm = dict((n, m) for m, n in found)
        self.assertAlmostEqual(mm[600.0], 9 + 600 / 900, places=5)
        self.assertAlmostEqual(found[-1][0], 9 + 5)  # then only the cap gives

    def test_a_preload_holds_back(self):
        found = series(((0, 8), (9, 600)), ((0, 0), (4, 100)))
        self.assertEqual(found[0], (0.0, 0.0))
        self.assertAlmostEqual(found[1][0], 0.32)  # the soft one gives first, at 8 N

    def test_a_step_in_the_force_is_refused_with_its_reason(self):
        with self.assertRaisesRegex(ValueError, "at the end of its curve"):
            series(((0, 0), (2, 100)), ((0, 200), (3, 300)))

    def test_a_force_that_falls_is_refused(self):
        with self.assertRaises(ValueError):
            series(((0, 0), (1, 5), (2, 3)), ((0, 0), (1, 1)))


if __name__ == "__main__":
    unittest.main()
