"""The heat balance against hand calculations and published temperature rises."""
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path

from agent3d import Body, Cooling, Enclosure, Instance, Scene, State, cad, heat, thermal
from agent3d.checks.incremental import versions
from agent3d.cli import main

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/warm-box"
CLOSED = Cooling()


def box(a, b, c, wall=0.003, k=0.17):
    """A box of a × b × c m that gives off heat from all six sides."""
    area = {"+Z": a * b, "-Z": a * b, "+X": b * c, "-X": b * c, "+Y": a * c, "-Y": a * c}
    return heat.Box(area, c, a * b / (2 * (a + b)), wall, k, 0.9)


def rises(shell, power, cooling=CLOSED, room=20.0):
    """(low, high) rise of the air."""
    return tuple(heat.air_rise(shell, power, room, end, cooling)[0]
                 for end in (heat.KIND, heat.HARSH))


class ByHand(unittest.TestCase):
    def test_a_closed_cube(self):
        # 0.2 m ABS cube, 10 W, 25 °C. Simplified air formula h = 1.42 (dT/L)^0.25
        # at dT = 5 K: 3.2; radiation 4 ε σ T³ at 300 K: 5.5; each side of the wall
        # about 8.7 W/m²K, the 3 mm wall adds 0.018 m²K/W:
        # R = 1/8.7 + 0.018 + 1/8.7 = 0.248, dT = 10 · 0.248 / 0.24 = 10.3 K.
        low, high = rises(box(.2, .2, .2), 10, room=25)
        self.assertLess(low, 10.3)
        self.assertGreater(high, 10.3)

    def test_a_fan_through_insulated_walls(self):
        # 10 W, a fan of 10 m³/h, half of it gets through: Q = 1.389e-3 m³/s,
        # ρ c Q = 1.204 · 1006 · 1.389e-3 = 1.68 W/K, mixed air: dT = 5.9 K.
        _, high = rises(box(.2, .2, .2, wall=1e3), 10, Cooling(fan_m3_h=10))
        self.assertAlmostEqual(high, 5.9, delta=0.1)

    def test_openings_in_insulated_walls(self):
        # 600 mm² low and high, 0.2 m apart, dT = 27 K mixed, 20 °C:
        # v = sqrt(2 g h dT / T) = sqrt(2·9.81·0.2·27/320) = 0.575 m/s,
        # Q = 0.6 · 6e-4 · v / sqrt(2) = 1.46e-4 m³/s, ρ c Q dT = 4.8 W.
        vents = Cooling(low_cm2=6, high_cm2=6, height_mm=200)
        _, high = rises(box(.1, .15, .25, wall=1e3), 4.8, vents)
        self.assertAlmostEqual(high, 27, delta=0.5)


class Published(unittest.TestCase):
    def test_sealed_enclosures_of_hoffman(self):
        # nVent Hoffman Spec-00488, "Sealed Enclosure Temperature Rise", painted
        # and non-metallic, read from the graph (±0.5 K): W/ft² -> rise, °F.
        curve = {2: 8.9, 4: 19.1, 6: 27.8, 8: 35.7, 10: 42.2, 12: 47.6, 14: 52.6, 16: 57.2}
        for shell in (box(.15, .1, .06), box(.3, .3, .2, .004), box(.6, .5, .25, .0015, 50),
                      box(1.2, .9, .4, .002, 50)):
            for per_ft2, fahrenheit in curve.items():
                low, high = rises(shell, per_ft2 / 0.092903 * sum(shell.area.values()),
                                  room=23)
                with self.subTest(area=sum(shell.area.values()), per_ft2=per_ft2):
                    self.assertLessEqual(low, fahrenheit / 1.8 + 0.5)
                    self.assertGreaterEqual(high, fahrenheit / 1.8)

    def test_a_vented_box_of_misale(self):
        # M. Misale, "A practical formula for air-cooled boards in ventilated
        # enclosures", Electronics Cooling, 1997, fig. 5: 100 × 152 × 254 mm,
        # openings low and high on one side, the other walls insulated, heated
        # boards. (mm² each, W) -> measured mean rise of the air inside, K.
        measured = {(600, 5): (19.7, 20.5), (600, 10): (31.6, 33.2), (600, 15): (41.5, 43.5),
                    (800, 5): (16.8, 17.7), (800, 10): (27.5, 28.7), (800, 15): (36.5, 37.5),
                    (1000, 5): (15.2, 15.2), (1000, 10): (25.4, 25.4),
                    (1000, 15): (31.7, 32.3)}
        for (area, power), (least, most) in measured.items():
            vents = Cooling(low_cm2=area / 100, high_cm2=area / 100, height_mm=200)
            low, high = rises(box(.1, .152, .254, wall=1e3), power, vents)
            with self.subTest(area=area, power=power):
                self.assertLess(low, least)
                self.assertGreater(high, most)


class Balance(unittest.TestCase):
    def test_what_goes_in_comes_out(self):
        shell, vents = box(.2, .15, .1), Cooling(low_cm2=5, high_cm2=5)
        for end in (heat.KIND, heat.HARSH):
            rise, walls = heat.air_rise(shell, 12, 20, end, vents)
            air = heat.air_w(shell, rise, 293.15, end, vents)
            self.assertAlmostEqual(walls + air, 12, delta=0.01)
            self.assertTrue(walls > 0 and air > 0)

    def test_more_power_is_hotter_and_more_area_cooler(self):
        small, large = box(.2, .15, .1), box(.3, .2, .15)
        for end in (0, 1):
            self.assertLess(rises(small, 5)[end], rises(small, 10)[end])
            self.assertLess(rises(large, 5)[end], rises(small, 5)[end])
            vents = [rises(small, 10, Cooling(low_cm2=a, high_cm2=a))[end] for a in (0, 5, 20)]
            self.assertEqual(vents, sorted(vents, reverse=True))
            self.assertLess(rises(small, 10, Cooling(fan_m3_h=10))[end], vents[0])


def model(**spec):
    wall = Body(material="petg", made="printed")
    chip = Body(material="pcb_fr4", made="bought", power_w=2, max_c=60)
    parts = (cad.solid("box", cad.box(0, 100, 0, 80, 0, 40)
                       - cad.box(2, 98, 2, 78, 2, 38), wall),
             Instance("chip", (10, 40, 10, 40, 10, 14), body=chip),
             Instance("motor", (120, 140, 0, 20, 0, 20),
                      body=Body(material="bought_generic", made="bought", power_w=3)),
             Instance("plug", (50, 60, 10, 20, 2, 8),
                      body=Body(material="bought_generic", made="bought")))
    ids = tuple(p.id for p in parts)
    return Scene("m", parts, heat=Enclosure(("box",), **spec)), State("s", installed=ids)


class Answers(unittest.TestCase):
    def test_parts_outside_and_without_power(self):
        answer = thermal.answer(*model(max_air_c=50))
        self.assertEqual(answer["no_power"], ["plug"])
        self.assertEqual(answer["power_w"], {"typical": 2, "peak": 2})  # not the motor's 3
        self.assertIn("motor", " ".join(answer["notes"]))
        self.assertEqual([row["option"] for row in answer["options"]][:1], ["as_built"])
        self.assertEqual(answer["enclosure"]["wall_mm"], 2.0)
        self.assertEqual(answer["enclosure"]["covered"], ["-Z"])
        chip = next(row for row in answer["temperatures_c"] if row["body"] == "chip")
        air = answer["temperatures_c"][0]
        self.assertGreater(chip["as_built"][0], air["as_built"][0])
        self.assertTrue(answer["needed"][0]["vents_cm2_each"])

    def test_verdict_of_a_range(self):
        row = [[40, 55], [50, 70]]
        for limit, verdict in ((None, "unknown"), (70, "within_limit"), (60, "at_risk"),
                               (39, "exceeded")):
            self.assertEqual(thermal.verdict(row, limit), verdict)

    def test_no_power_at_all_is_unknown(self):
        scene, state = model()
        cold = tuple(replace(p, body=replace(p.body, power_w=None)) for p in scene.instances)
        answer = thermal.answer(replace(scene, instances=cold), state)
        self.assertEqual((answer["result"], answer["no_power"]),
                         ("unknown", ["chip", "motor", "plug"]))

    def test_an_unknown_wall_is_unknown(self):
        scene, state = model()
        bare = replace(scene.instances[0], body=Body(material="bought_generic"))
        answer = thermal.answer(replace(scene, instances=(bare, *scene.instances[1:])), state)
        self.assertEqual(answer["result"], "unknown")
        self.assertIn("conductivity", answer["reason"])

    def test_heat_fields_change_no_fingerprint(self):
        scene, _ = model()
        other = tuple(replace(p, body=replace(p.body, power_w=9, max_c=1))
                      for p in scene.instances)
        self.assertEqual(versions(scene), versions(replace(scene, instances=other)))

    def test_the_command(self):
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(StringIO()):
            code = main(["heat", "--project", str(EXAMPLE), "--json"])
        answer = json.loads(out.getvalue())
        self.assertEqual((code, answer["result"]), (0, "at_risk"))
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main(["heat", "--project", str(EXAMPLE.parent / "beam")]), 2)


if __name__ == "__main__":
    unittest.main()
