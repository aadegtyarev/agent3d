"""Tests for the clearance rule and the reference it reads."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest

from agent3d.checks import clearance
from agent3d import materials
from agent3d.scene import Body, Instance, Scene


class Reference(unittest.TestCase):
    def test_the_reference_is_data_with_a_version(self):
        self.assertIn("petg", materials.MATERIALS)
        self.assertIn("pouch_cell", materials.PURCHASED)

    def test_every_entry_names_its_source(self):
        for entry in list(materials.MATERIALS.values()) + list(materials.PURCHASED.values()):
            self.assertTrue(entry.get("source"), entry)

    def test_the_iso_286_grade_matches_the_standard(self):
        # For 18 to 30 mm the geometric mean is 23.24 mm; i = 1.307 um.
        self.assertAlmostEqual(materials.it_tolerance_mm(23.24, 7), 0.021, places=3)
        self.assertAlmostEqual(materials.it_tolerance_mm(23.24, 8), 0.033, places=3)
        self.assertAlmostEqual(materials.it_tolerance_mm(23.24, 9), 0.052, places=3)
        self.assertAlmostEqual(materials.it_tolerance_mm(23.24, 11), 0.130, delta=0.001)

    def test_the_iso_2768_classes_match_the_standard(self):
        self.assertAlmostEqual(materials.iso2768_tolerance_mm(20, "f"), 0.1)
        self.assertAlmostEqual(materials.iso2768_tolerance_mm(20, "m"), 0.2)
        self.assertAlmostEqual(materials.iso2768_tolerance_mm(20, "c"), 0.5)
        self.assertAlmostEqual(materials.iso2768_tolerance_mm(100, "c"), 0.8)

    def test_an_unknown_grade_is_refused(self):
        with self.assertRaises(ValueError):
            materials.it_tolerance_mm(20, 99)
        with self.assertRaises(ValueError):
            materials.iso2768_tolerance_mm(20, "x")


class Rule(unittest.TestCase):
    def test_a_printed_body_needs_its_surface_and_its_shrinkage(self):
        body = Body(material="petg", made="printed", hole=False)
        got = clearance.uncertainty(body, (0, 100, 0, 100, 0, 10))
        self.assertAlmostEqual(got["form_mm"], 0.15)
        # 0.4 % of shrinkage over the largest dimension of 100 mm.
        self.assertAlmostEqual(got["position_mm"], 0.4)
        self.assertAlmostEqual(got["total_mm"], 0.55)

    def test_a_hole_and_a_surface_are_both_about_a_tenth_of_a_millimetre(self):
        hole = clearance.uncertainty(Body(material="petg", made="printed", hole=True),
                                     (0, 100, 0, 100, 0, 10))
        surface = clearance.uncertainty(Body(material="petg", made="printed", hole=False),
                                        (0, 100, 0, 100, 0, 10))
        self.assertAlmostEqual(hole["form_mm"], 0.135)
        self.assertAlmostEqual(surface["form_mm"], 0.15)

    def test_an_unknown_feature_takes_the_worse_of_the_two(self):
        unknown = clearance.uncertainty(Body(material="petg", made="printed"),
                                        (0, 100, 0, 100, 0, 10))
        hole = clearance.uncertainty(Body(material="petg", made="printed", hole=True),
                                     (0, 100, 0, 100, 0, 10))
        surface = clearance.uncertainty(Body(material="petg", made="printed", hole=False),
                                        (0, 100, 0, 100, 0, 10))
        self.assertAlmostEqual(unknown["form_mm"], max(hole["form_mm"], surface["form_mm"]))

    def test_a_body_that_was_never_measured_carries_one_millimetre(self):
        body = Body(material="petg", made="printed", measured=False)
        got = clearance.uncertainty(body, (0, 10, 0, 10, 0, 10))
        self.assertAlmostEqual(got["model_mm"], 1.0)

    def test_a_body_without_a_material_is_undecided(self):
        got = clearance.uncertainty(Body(), (0, 10, 0, 10, 0, 10))
        self.assertIsNone(got["total_mm"])
        self.assertIn("no material", got["why"])

    def test_a_project_may_declare_its_own_value(self):
        body = Body(material="petg", made="printed", measured=False, unmeasured_mm=2.0)
        got = clearance.uncertainty(body, (0, 10, 0, 10, 0, 10))
        self.assertAlmostEqual(got["model_mm"], 2.0)

    def test_a_compensated_print_does_not_shrink(self):
        body = Body(material="petg", made="printed", compensated=True)
        got = clearance.uncertainty(body, (0, 100, 0, 100, 0, 10))
        self.assertAlmostEqual(got["position_mm"], 0.0)

    def test_a_service_temperature_makes_the_body_grow(self):
        body = Body(material="petg", made="printed", delta_t_k=20.0)
        got = clearance.uncertainty(body, (0, 100, 0, 100, 0, 10))
        # The shrinkage of the print and the service temperature together.
        self.assertAlmostEqual(got["position_mm"], (0.004 + 0.000080 * 20) * 100)

    def test_an_unknown_material_says_nothing(self):
        unknown = clearance.uncertainty(Body(material="unobtainium"),
                                        (0, 10, 0, 10, 0, 10))
        self.assertIsNone(unknown["total_mm"])
        self.assertIn("unknown material", unknown["why"])
        self.assertIsNotNone(clearance.undecided(unknown, unknown))

    def test_a_body_the_model_says_nothing_about_is_not_undecided(self):
        # No body at all: the geometry answers alone.
        self.assertIsNone(clearance.uncertainty(None, (0, 10, 0, 10, 0, 10)))
        self.assertIsNone(clearance.undecided(None, None))

    def test_the_pair_needs_the_sum_of_both_sides(self):
        left = (Body(material="petg", made="printed", hole=False), (0, 10, 0, 10, 0, 10))
        right = (Body(material="pouch_cell", made="bought"), (0, 10, 0, 10, 0, 10))
        need, one, two = clearance.required(left, right)
        self.assertAlmostEqual(need, one["total_mm"] + two["total_mm"])

    def test_a_drawn_margin_is_taken_off_the_uncertainty(self):
        drawn = Body(material="pouch_cell", made="bought", measured=False,
                     unmeasured_mm=2.0, drawn_margin_mm=2.0)
        plain = Body(material="pouch_cell", made="bought", measured=False,
                     unmeasured_mm=2.0)
        box = (0, 10, 0, 10, 0, 10)
        got = clearance.uncertainty(drawn, box)
        self.assertEqual(got["drawn_margin_mm"], 2.0)
        self.assertAlmostEqual(got["total_mm"],
                               clearance.uncertainty(plain, box)["total_mm"] - 2.0)

    def test_a_drawn_margin_never_makes_the_uncertainty_negative(self):
        body = Body(material="petg", made="printed", hole=False,
                    drawn_margin_mm=50.0)
        self.assertEqual(clearance.uncertainty(body, (0, 10, 0, 10, 0, 10))["total_mm"], 0.0)

    def test_a_negative_drawn_margin_is_refused(self):
        with self.assertRaises(ValueError):
            clearance.uncertainty(Body(material="petg", drawn_margin_mm=-1.0),
                                  (0, 10, 0, 10, 0, 10))


class Numbers(unittest.TestCase):
    BOX = (0, 10, 0, 10, 0, 10)

    def test_a_number_of_a_project_is_finite_and_not_negative(self):
        for name in ("tol_mm", "warpage_mm", "unmeasured_mm", "drawn_margin_mm"):
            for value in (float("nan"), float("inf"), -5.0):
                with self.subTest(name=name, value=value), \
                        self.assertRaisesRegex(ValueError, name):
                    clearance.uncertainty(Body(material="petg", made="printed",
                                               **{name: value}), self.BOX)

    def test_an_unknown_thermal_expansion_leaves_a_warm_body_undecided(self):
        own = {"shrink_xy": 0.002, "surface_mm": 0.1}
        for delta, known in ((0.0, True), (40.0, False)):
            body = Body(material="mine", made="printed", hole=False, material_data=own,
                        delta_t_k=delta)
            self.assertEqual(clearance.uncertainty(body, self.BOX)["total_mm"] is not None,
                             known)


class Classes(unittest.TestCase):
    def test_a_screw_in_a_hole_is_a_thread_and_not_a_pair_of_margins(self):
        screw = Body(material="screw", made="bought", thread=True)
        hole = Body(material="petg", made="printed", hole=True)
        self.assertTrue(clearance.is_threaded(screw, hole))
        # A screw next to a solid surface is not a thread.
        surface = Body(material="petg", made="printed", hole=False)
        self.assertFalse(clearance.is_threaded(screw, surface))

    def test_a_virtual_body_carries_only_the_uncertainty_of_the_model(self):
        body = Body(material="cable_envelope", made="virtual", measured=False,
                    unmeasured_mm=2.0)
        got = clearance.uncertainty(body, (0, 10, 0, 10, 0, 10))
        self.assertAlmostEqual(got["form_mm"], 0.0)
        self.assertAlmostEqual(got["position_mm"], 0.0)
        self.assertAlmostEqual(got["total_mm"], 2.0)

    def test_how_a_body_is_made_decides_where_its_margin_comes_from(self):
        box = (0, 20, 0, 10, 0, 10)
        for made, data, total in (
                ("machined", dict(it_grade=9), materials.it_tolerance_mm(20, 9)),
                ("machined", dict(iso2768="m"), 0.2),
                ("machined", {}, None),
                ("bought", {}, None)):
            with self.subTest(made=made, **data):
                got = clearance.uncertainty(Body(material="steel", made=made, **data), box)
                self.assertEqual(got["total_mm"], total)

    def test_both_checks_read_the_material_of_the_project_first(self):
        own = {"surface_mm": 0.05, "force": {"youngs_mpa": 3000, "poisson": 0.3}}
        body = Body(material="petg", made="printed", hole=False, material_data=own)
        self.assertEqual(materials.elasticity(body), (3000.0, 0.3))
        self.assertEqual(clearance.uncertainty(body, (0, 10, 0, 10, 0, 10))["form_mm"], 0.05)
        self.assertEqual(materials.elasticity(Body(material="petg")), (2000.0, 0.38))

    def test_a_project_may_give_a_body_its_own_numbers(self):
        # The project's own resin: its numbers win over the reference and
        # the answer says where they came from.
        own = dict(source="the project's own printer", shrink_xy=0.001,
                   hole_comp_mm={"4": 0.5}, surface_mm=0.05)
        body = Body(material="petg_cf", made="printed", hole=True,
                    material_data=own)
        got = clearance.uncertainty(body, (0, 10, 0, 10, 0, 10))
        self.assertAlmostEqual(got["form_mm"], 0.25)
        self.assertAlmostEqual(got["position_mm"], 0.01)
        self.assertIn("the project's own values", got["form_why"])


class PartialMaterialData(unittest.TestCase):
    """Numbers for the strength check alone must not take the margin away."""
    BOX = (0, 10, 0, 10, 0, 10)
    FORCE = {"force": {"youngs_mpa": 2000, "poisson": 0.38}}

    def test_what_the_project_does_not_say_comes_from_the_reference(self):
        body = Body(material="petg", made="printed", hole=False)
        own = Body(material="petg", made="printed", hole=False, material_data=self.FORCE)
        self.assertEqual(clearance.uncertainty(own, self.BOX)["total_mm"], clearance.uncertainty(body, self.BOX)["total_mm"])

    def test_what_nobody_says_is_unknown_and_not_zero(self):
        for made in ("machined", "printed", None):
            for hole in (True, False, None):
                with self.subTest(made=made, hole=hole):
                    out = clearance.uncertainty(Body(material="alu", made=made, hole=hole,
                                           material_data=self.FORCE), self.BOX)
                    self.assertIsNone(out["total_mm"])
                    self.assertIn("has no", out["why"])


class DeclaredBase(unittest.TestCase):
    LONG, SHORT = (0, 100, 0, 10, 0, 5), (0, 20, 0, 10, 0, 5)
    BODY = Body("petg", "printed", hole=False)

    def need(self, *bases):
        """A long body "a" and a short one "b"; bases as each of them declares."""
        a, b = (Body("petg", "printed", hole=False, base_mm={key: (mm, "why")} if mm else None)
                for key, mm in zip("ba", bases))
        base = clearance.declared_base("a", a, "b", b)
        return clearance.required((a, self.LONG), (b, self.SHORT), base)

    def test_the_base_shortens_shrinkage_and_nothing_else(self):
        need, left, right = self.need(10, None)
        self.assertAlmostEqual(need, 2 * (0.15 + 0.04))
        self.assertIn("10.0 mm, the declared base of the pair: why (the body: 100.0 mm)",
                      left["position_why"])
        self.assertAlmostEqual(self.need(None, None)[0], 0.3 + 0.4 + 0.08)

    def test_a_base_never_lengthens_and_the_longer_of_two_counts(self):
        self.assertAlmostEqual(self.need(500, None)[0], self.need(None, None)[0])
        self.assertAlmostEqual(self.need(10, 15)[0], 2 * (0.15 + 0.06))

    def test_a_base_without_a_number_or_a_reason_is_refused(self):
        for base in ((0, "why"), (10, " "), 10, (10,)):
            with self.subTest(base=base), self.assertRaises(ValueError):
                Body("petg", base_mm={"b": base})
        with self.assertRaisesRegex(ValueError, "base_mm is not"):
            Body("petg", base_mm=32)

    def test_every_base_of_a_scene_is_listed(self):
        body = Body("petg", base_mm={"b": (10, "why")})
        scene = Scene("m", (Instance("a", self.LONG, body=body),
                            Instance("b", self.SHORT, body=self.BODY)))
        self.assertEqual(clearance.declared_bases(scene, scene),
                         [dict(bodies=["a", "b"], base_mm=10, why="why")])


if __name__ == "__main__":
    unittest.main()
