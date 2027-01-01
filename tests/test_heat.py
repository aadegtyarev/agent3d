"""The heat balance against hand calculations and published temperature rises."""
import json
import math
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from unittest import mock

import numpy as np
from scipy.linalg import expm
from scipy.optimize import fsolve

from agent3d import (FOR_GOOD, Body, Cooling, Enclosure, Instance, Scene, State, cad, conduction,
                     heat, thermal)
from agent3d.answer import Refusal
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


    def test_sealed_boxes_of_beckhoff(self):
        # Beckhoff PS2001-2405 and -2410, "Use in a tightly sealed enclosure":
        # plastic Rittal boxes PK 9516 (110 x 180 x 165 mm) and PK 9519
        # (180 x 180 x 165 mm), the power supply alone in the middle, sensor
        # 1 cm beside it. (W lost at the load, room °C, rise K). The back on a wall.
        boxes = {.11: ((5.9, 26.1, 12.2), (7.3, 25.5, 14.1), (9.6, 26.3, 22.3),
                       (12.1, 26.6, 27.3)),
                 .18: ((9.6, 25.8, 16.2), (12.1, 26.2, 21.9))}
        for width, measured in boxes.items():
            shell = box(width, .165, .18, .003, .2)
            shell.area["+Y"] = 0.0
            for power, room, published in measured:
                low, high = rises(shell, power, room=room)
                with self.subTest(width=width, power=power):
                    self.assertLess(low, published)
                    self.assertGreater(high, published)

    def test_a_sealed_box_of_ni(self):
        # "Cooling NI Single-Board RIO Systems" (2012), sbRIO-9626 in a plastic
        # box of 241 x 160 x 63.5 mm, two air sensors away from the board. The
        # tool is up to 3 K above them at the low end: W -> the two rises, K.
        shell = box(.16, .0635, .241, .003, .2)
        for power, first, second in ((8.3, 10.9, 9.5), (9.4, 14.4, 11.2),
                                     (13.9, 22.1, 17.7), (20.2, 31.4, 25.1)):
            low, high = rises(shell, power, room=25)
            with self.subTest(power=power):
                self.assertLess(low, (first + second) / 2 + 3)
                self.assertGreater(high, first)

    def test_a_board_of_ti(self):
        # TI AN-2020, rule 1: 15.29 cm² of board, copper on both sides, holds
        # 1 W at 40 K over the air.
        area = 2 * 15.29e-4 + 4 * .0391 * .0016
        low, high = (heat.part_rise(1, area, .0391, 25, end, False)
                     for end in (heat.KIND, heat.HARSH))
        self.assertLess(low, 40)
        self.assertGreater(high, 40)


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


def rows_of(answer, key):
    return next(row for row in answer["temperatures_c"] if row["body"] == key)


def chip_with(state_w=None, **fields):
    """The model with more fields on the chip; state_w: State.power_w."""
    scene, state = model()
    chip = scene.instances[1]
    parts = (scene.instances[0], replace(chip, body=replace(chip.body, **fields)),
             *scene.instances[2:])
    return thermal.answer(replace(scene, instances=parts),
                          replace(state, power_w=state_w or {}))


def metal(power_w=4, more=(), **fields):
    """A 120 x 80 x 40 aluminium box and lid with a board `b` on its floor."""
    wall = Body(material="bought_generic", made="bought", mass_g=200,
                material_data={"thermal": {"conductivity_w_mk": 150, "emissivity": 0.9}})
    parts = [cad.solid("box", cad.box(0, 120, 0, 80, 0, 38) - cad.box(2, 118, 2, 78, 2, 38), wall),
             cad.solid("lid", cad.box(0, 120, 0, 80, 38, 40), wall)]
    for name, bounds, said in [("b", (15, 65, 20, 60, 2, 6), dict(power_w=power_w, **fields)),
                               *more]:
        parts.append(Instance(name, bounds, body=Body(material="pcb_fr4", made="bought", **said)))
    ids = tuple(p.id for p in parts)
    scene = Scene("t", tuple(parts), heat=Enclosure(("box", "lid"), ambient_c=(25, 25)))
    return thermal.answer(scene, State("s", installed=ids))


class Layers(unittest.TestCase):
    def test_layers_in_series_by_hand(self):
        # 1 mm of 0.5 W/(m·K) over 4 cm²: 0.001 / (0.5 * 0.0004) = 5 K/W
        self.assertAlmostEqual(conduction((0.5, 1, 4)), 5)
        self.assertAlmostEqual(conduction((0.5, 1, 4), (200, 40, 0.15)), 5 + 40 / 3)
        low, high = conduction(((0.25, 0.5), 1, 4), (200, 40, 0.15))
        self.assertAlmostEqual(low, 5 + 40 / 3)
        self.assertAlmostEqual(high, 10 + 40 / 3)

    def test_what_is_no_layer_is_refused(self):
        for layers in ((), ((0, 1, 1),), ((1, -1, 1),), ((1, 1, 0),), ((1, 1, float("nan")),), (("1", 1, 1),)):
            with self.subTest(layers), self.assertRaises(ValueError):
                conduction(*layers)


class Paths(unittest.TestCase):
    def test_a_spot_of_a_plastic_wall(self):
        # 2 mm of 0.2 W/mK, h = 12 both faces, spot of r = 17 mm: m = sqrt(12/4e-4)
        # = 173 1/m, m r = 2.94, K1/K0 = 1.16. Its faces 12·π·r² = 0.0109 W/K,
        # the fin around it 2π·4e-4·2.94·1.16 = 0.0086 W/K: together 51 K/W.
        self.assertAlmostEqual(1 / heat.spot_w_k(.017, 4e-4, 12), 51, delta=1)

    def test_a_slot_of_2_mm_rubs(self):
        # 200 x 2 mm, 50 mm long, two openings of 6 cm², 1.2 kg/m³, 1.85e-5 Pa s:
        # Δp = 3.34e6·Q² (the orifices) + 12·µ·L·Q/(w·g³) = 6.9e3·Q. The rise
        # 10 K over 298 K and 32 mm give 0.0126 Pa: Q = 1.8e-6 m³/s, not the
        # 3.6e-5 of the openings without the slot.
        shell = box(.2, .15, .04)
        vents = Cooling(low_cm2=6, high_cm2=6, height_mm=32)
        flows = [heat.air_w(shell, 10, 298.15, heat.HARSH, one) for one in
                 (vents, replace(vents, slot_mm=(200, 2, 50)))]
        watts = 1.184 * 1006 * 10  # per m³/s, mixed air
        self.assertAlmostEqual(flows[1] / watts, 1.8e-6, delta=1e-7)
        self.assertGreater(flows[0], 10 * flows[1])

    def test_slits_in_series_add_their_pressure_drops(self):
        # the same slit twice: both the orifice term and the friction double
        one, two = ((200, 2, 50),), ((200, 2, 50), (200, 2, 50))
        a, b = (heat._resistance(293.15, heat.HARSH, Cooling(slot_mm=slot)) for slot in (one, two))
        self.assertAlmostEqual(b[1], 2 * a[1], delta=1e-9 * a[1])
        self.assertGreater(b[0], a[0])
        triple = heat._resistance(293.15, heat.HARSH, Cooling(slot_mm=(200, 2, 50)))
        self.assertEqual(a, triple)  # one triple stays valid
        # the narrow slit of two decides the friction: 4 mm opens up 8 times
        wide = heat._resistance(293.15, heat.HARSH, Cooling(slot_mm=((120, 2, 3), (40, 4, 15))))
        self.assertAlmostEqual(wide[1], 12 * heat.AIR.viscosity(293.15)
                               * (3e-3 / (0.12 * 2e-3 ** 3) + 15e-3 / (0.04 * 4e-3 ** 3)),
                               delta=1e-6 * wide[1])

    def test_vents_side_by_side_share_the_flow_exactly(self):
        # two gills behind a slit and a grille with none, against a count done by hand
        cooling = Cooling(low_cm2={"gill_l": 20, "gill_r": 20, "grille": 2}, high_cm2=40,
                          slot_mm=(120, 1, 30, ("gill_l", "gill_r")))
        way = heat._resistance(293.15, heat.HARSH, cooling)
        rho, mu = heat._air(293.15)[3], heat.AIR.viscosity(293.15)
        k = rho / 2 / heat.HARSH.cd ** 2
        slit = (k / (0.12 * 1e-3) ** 2, 12 * mu * 0.03 / (0.12 * 1e-9))
        gill = (k / 20e-4 ** 2 + slit[0], slit[1])
        grille = (k / 2e-4 ** 2, 0.0)

        def drop(q):  # the row's pressure by bisection, then the series high row
            low, high = 0.0, 1e3
            for _ in range(200):
                p = (low + high) / 2
                low, high = (p, high) if 2 * heat._flow(p, *gill) + heat._flow(p, *grille) < q \
                    else (low, p)
            return p + k / 40e-4 ** 2 * q * q

        target, low, high = 0.2, 0.0, 1.0
        for _ in range(200):
            q = (low + high) / 2
            low, high = (q, high) if drop(q) < target else (low, q)
        self.assertAlmostEqual(way.flow(target) * 3600, q * 3600, delta=1e-6)
        self.assertAlmostEqual(way.drop(q), target, delta=1e-6)

    def test_bad_vents_and_names_are_refused(self):
        for vents in (Cooling(low_cm2={"g": 0, "h": 1}, high_cm2=1), Cooling(low_cm2={"g": 1}, high_cm2={"g": 1}),
                      Cooling(low_cm2={"g": 1}, high_cm2=1, slot_mm=(1, 1, 1, 5)),
                      Cooling(low_cm2={"g": 1}, high_cm2=1, slot_mm=(1, 1, 1, ("x",)))):
            scene, state = model(vents=vents)
            with self.subTest(vents), self.assertRaises(ValueError):
                thermal.answer(scene, state)

    def test_a_bad_slot_is_refused(self):
        for slot in ((1, 2), ((1, 2, 3), (4, 5)), ((1, 2, 3), 5), (1, 2, -3)):
            scene, state = model(vents=Cooling(low_cm2=1, high_cm2=1, slot_mm=slot))
            with self.subTest(slot), self.assertRaisesRegex(ValueError, "slot_mm"):
                thermal.answer(scene, state)

    def test_default_options_keep_all_slits(self):
        slot = ((120, 2, 3), (40, 4, 15))
        scene, state = model(vents=Cooling(low_cm2=1, high_cm2=1, slot_mm=slot))
        with mock.patch.object(thermal, "Cooling", wraps=Cooling) as made:
            thermal.answer(scene, state)
        self.assertTrue(any(call.kwargs.get("slot_mm") == slot for call in made.call_args_list))

    def test_air_at_2_m_s_along_50_mm(self):
        # laminar plate, Nu = 0.664 Re^1/2 Pr^1/3, Re = 6250: Nu = 47, h = 24 W/m²K;
        # the empirical 10.45 - v + 10 sqrt(v) gives 22.6 (the 15-20 of a rule of
        # thumb is for a rough or shaded plate). End factors 1 for this check.
        end = heat.KIND._replace(inner=1.0)
        h = heat._convection(10, 300.0, 0.05, end, False, jet=(2.0, 0.05))
        self.assertAlmostEqual(h, 24, delta=2)
        self.assertGreater(heat._convection(10, 300.0, 0.05, heat.KIND, False, jet=(2.0, 0.05)), h)

    def test_the_jet_flows_over_the_largest_size_of_the_box(self):
        part = Instance("bar", (0, 120, 0, 15, 0, 15), body=Body(material="pcb_fr4", made="bought"))
        size = thermal._size_of(part)
        self.assertAlmostEqual(size["size"], 0.12)
        self.assertLess(size["length"], 0.12)  # the natural one is shorter
        scene, state = model(vents=Cooling(low_cm2=4, high_cm2=4, fan_m3_h=20, in_jet={"chip": 4}))
        lengths = []
        real = heat._convection
        with mock.patch.object(heat, "_convection",
                               lambda *a, **k: lengths.append(a[5] if len(a) > 5 else k.get("jet")) or real(*a, **k)):
            thermal.answer(scene, state)
        plates = {round(jet[1], 3) for jet in lengths if jet}
        self.assertEqual(plates, {0.03})  # the chip 30 x 30 x 4 mm

    def test_a_turbulent_jet_is_refused(self):
        scene, state = model(vents=Cooling(low_cm2=4, high_cm2=4, fan_m3_h=20, in_jet={"chip": 0.1}))
        with self.assertRaisesRegex(ValueError, "not laminar"):
            thermal.answer(scene, state)

    def test_a_jet_of_a_body_the_state_does_not_install_is_ignored(self):
        scene, state = model(vents=Cooling(low_cm2=4, high_cm2=4, fan_m3_h=20, in_jet={"chip": 4}))
        state = replace(state, installed=tuple(i for i in state.installed if i != "chip"))
        self.assertNotIn("chip", [r["body"] for r in thermal.answer(scene, state)["temperatures_c"]])

    def test_slits_of_numpy_numbers_are_several_slits_or_one(self):
        three = tuple(np.int64(v) for v in (120, 2, 3))
        self.assertEqual(heat.slits(three), (three,))
        self.assertEqual(len(heat.slits((three, three))), 2)

    def test_a_body_in_the_jet_is_cooler(self):
        def chip_c(in_jet):
            vents = Cooling(low_cm2=4, high_cm2=4, fan_m3_h=20, in_jet=in_jet)
            scene, state = model(vents=vents)
            return rows_of(thermal.answer(scene, state), "chip")["as_built"]
        outside, inside = chip_c(None), chip_c({"chip": 4})
        self.assertLess(inside[0], outside[0])
        self.assertLess(inside[1], outside[1])
        self.assertEqual(chip_c({"chip": 1e6}), outside)  # no stream, no jet

    def test_a_jet_is_refused_where_nothing_blows(self):
        for vents in (Cooling(low_cm2=4, high_cm2=4, in_jet={"chip": 4}),
                      Cooling(stir=True, in_jet={"chip": 4}),
                      Cooling(low_cm2=4, high_cm2=4, fan_m3_h=5, in_jet={"nobody": 4}),
                      Cooling(low_cm2=4, high_cm2=4, fan_m3_h=5, in_jet={"chip": 0})):
            scene, state = model(vents=vents)
            with self.subTest(vents), self.assertRaisesRegex(ValueError, "in_jet"):
                thermal.answer(scene, state)

    def test_a_fan_against_two_small_openings(self):
        # 10 m³/h and 20 Pa, 1 cm² in and out, Cd 0.6: one orifice of 0.707 cm²,
        # Δp = 1.2/2 · (Q / 4.24e-5)² = 3.34e8 Q²; with 20 (1 - Q/2.78e-3):
        # Q = 2.34e-4 m³/s, half of it (the harsh end's share): 0.42 m³/h.
        cooling = Cooling(low_cm2=1, high_cm2=1, fan_m3_h=10, fan_pa=20)
        harsh = heat.HARSH._replace(cd=0.6)
        flow, pressure = heat.fan_m3_s(293.15, harsh, cooling)
        self.assertAlmostEqual(flow * 3600, 0.42, delta=0.01)
        self.assertAlmostEqual(pressure, 3.34e8 * flow ** 2, delta=0.02)
        free = heat.fan_m3_s(293.15, harsh, replace(cooling, fan_pa=None))[0]
        self.assertAlmostEqual(free * 3600, 5)

    def test_a_fan_outside_loses_air_beside_the_openings(self):
        # Two orifices on one fan curve, Q = Q0 (1 - Δp/P), Cd 0.6, Δp = ρ/2·(Q/(Cd·A))².
        # With s = √Δp, Q_o + Q_l = s (c_o + c_l), c = Cd·A·√(2/ρ): Q0/P·s² + (c_o + c_l)·s - Q0 = 0.
        # The openings 1 cm² twice in series are one of 1/√2 cm²; the leak is 0.5 cm².
        harsh = heat.HARSH._replace(cd=0.6, leak_cd=0.6, fan=1.0)
        cooling = Cooling(low_cm2=1, high_cm2=1, fan_m3_h=10, fan_pa=20, fan_leak_cm2=0.5)
        scale = 0.6 * math.sqrt(2 / heat._air(293.15)[3])
        c_o, c_l, q0 = scale * 0.5 ** .5 * 1e-4, scale * 0.5e-4, 10 / 3600
        s = (-(c_o + c_l) + math.sqrt((c_o + c_l) ** 2 + 4 * q0 * q0 / 20)) / (2 * q0 / 20)
        total, into = heat.fan_split(293.15, harsh, cooling)
        self.assertAlmostEqual(total, q0 * (1 - s * s / 20), delta=1e-9)
        self.assertAlmostEqual(into, c_o * s, delta=1e-9)
        sealed = replace(cooling, fan_leak_cm2=None)
        self.assertLess(into, heat.fan_split(293.15, harsh, sealed)[1])

    def test_the_leak_needs_the_curve(self):
        scene, state = model(vents=Cooling(low_cm2=1, high_cm2=1, fan_m3_h=10, fan_leak_cm2=1))
        with self.assertRaisesRegex(ValueError, "fan_leak_cm2"):
            thermal.answer(scene, state)

    def test_a_fan_outside_is_shown_by_what_enters(self):
        # the leak alone parts the two flows, whatever the fan factor does to both
        def row(leak):
            vents = Cooling(low_cm2=2, high_cm2=2, fan_m3_h=10, fan_pa=20, fan_leak_cm2=leak)
            scene, state = model(vents=vents)
            return next(r for r in thermal.answer(scene, state)["options"]
                        if r["option"] == "as_built")
        tight, loose = row(1e-4), row(5)
        for end in (0, 1):
            self.assertAlmostEqual(tight["fan_flow_m3_h"][end], tight["fan_total_m3_h"][end],
                                   delta=0.06)
            self.assertLess(loose["fan_flow_m3_h"][end], 0.5 * loose["fan_total_m3_h"][end])
        self.assertNotIn("fan_total_m3_h", row(None))

    def test_a_fan_outside_does_not_stir_and_has_no_motor_inside(self):
        outside = Cooling(low_cm2=2, high_cm2=2, fan_m3_h=10, fan_pa=20, fan_leak_cm2=5)
        self.assertFalse(heat.stirs(outside))
        self.assertTrue(heat.stirs(replace(outside, stir=True)))
        self.assertTrue(heat.stirs(replace(outside, fan_leak_cm2=None)))
        scene, state = model(vents=replace(outside, fan_w=0.4))
        with self.assertRaisesRegex(ValueError, "fan_w"):
            thermal.answer(scene, state)

    def test_sink_air_in_the_peak_and_in_needed(self):
        # a jet value in the vents of a fan: the same as the body saying it, in the
        # peak after _after_peak and in the options; `needed` uses the body's own
        def made(own, jet):
            scene, state = model(peak_min=5, vents=Cooling(
                low_cm2=2, high_cm2=2, fan_m3_h=10, fan_pa=20,
                sink_air=None if jet is None else {"chip": jet}))
            parts = [replace(p, body=replace(p.body, mass_g=50)) for p in scene.instances]
            parts[1] = replace(parts[1], body=replace(parts[1].body, power_w=(1, 8),
                                                      sink={"air": own}))
            return thermal.answer(replace(scene, instances=tuple(parts)), state)
        said, jet, still = made(20, 3), made(3, None), made(20, None)
        self.assertEqual(rows_of(said, "chip")["as_built"], rows_of(jet, "chip")["as_built"])
        self.assertEqual(rows_of(said, "chip")["as_built_peak"],
                         rows_of(jet, "chip")["as_built_peak"])
        self.assertNotEqual(rows_of(said, "chip")["as_built"], rows_of(still, "chip")["as_built"])
        self.assertEqual(said["needed"], still["needed"])
        self.assertNotEqual(said["needed"], jet["needed"])
        for option in said["options"][1:]:  # no jet in an option that has none
            self.assertEqual(rows_of(said, "chip")[option["option"]],
                             rows_of(still, "chip")[option["option"]])

    def test_sink_air_is_a_range_too(self):
        scene, state = model(vents=Cooling(low_cm2=40, high_cm2=40, sink_air={"chip": (10, 40)}))
        chip = replace(scene.instances[1], body=replace(scene.instances[1].body, sink={"air": 5}))
        scene = replace(scene, instances=(scene.instances[0], chip, *scene.instances[2:]))
        found = thermal.answer(scene, state)
        air, hot = rows_of(found, "air")["as_built"], rows_of(found, "chip")["as_built"]
        self.assertAlmostEqual(hot[0] - air[0], 20, delta=2)
        self.assertAlmostEqual(hot[1] - air[1], 80, delta=2)
        scene_bad = replace(scene, heat=replace(scene.heat, vents=Cooling(sink_air=25)))
        with self.assertRaisesRegex(ValueError, "sink_air"):
            thermal.answer(scene_bad, state)

    def test_a_heatsink_of_this_cooling(self):
        # 2 W through 5 K/W of the body and through 40 K/W where the cooling says so
        scene, state = model(vents=Cooling(low_cm2=40, high_cm2=40, sink_air={"chip": 40}),
                             options={"same": Cooling(low_cm2=40, high_cm2=40),
                                      "weak": Cooling(low_cm2=40, high_cm2=40,
                                                      sink_air={"chip": 20})})
        chip = replace(scene.instances[1], body=replace(scene.instances[1].body, sink={"air": 5}))
        scene = replace(scene, instances=(scene.instances[0], chip, *scene.instances[2:]))
        found = thermal.answer(scene, state)
        air, hot = rows_of(found, "air"), rows_of(found, "chip")
        for name, k_w in (("as_built", 40), ("same", 5), ("weak", 20)):
            for end in (0, 1):
                self.assertAlmostEqual(hot[name][end] - air[name][end], 2 * k_w, delta=2)
        for bad in ({"lid": 5}, {"chip": -1}):
            scene_bad = replace(scene, heat=replace(scene.heat, vents=Cooling(sink_air=bad)))
            with self.assertRaises(ValueError):
                thermal.answer(scene_bad, state)

    def test_a_heatsink_to_the_air_by_its_k_per_w(self):
        # 2 W through 20 K/W and no other way: 40 K over the air, in every option.
        answer = chip_with(sink={"air": 20})
        air, chip = rows_of(answer, "air"), rows_of(answer, "chip")
        for name in (row["option"] for row in answer["options"]):
            for end in (0, 1):
                self.assertAlmostEqual(chip[name][end] - air[name][end], 40, delta=1)

    def test_heat_led_into_a_wall_does_not_warm_the_air_first(self):
        bare, led = chip_with(), chip_with(sink={"box": (1, 3)})
        for end in (0, 1):
            self.assertLessEqual(led["options"][0]["air_c"][end], bare["options"][0]["air_c"][end])
            self.assertLess(rows_of(led, "chip")["as_built"][end],
                            rows_of(bare, "chip")["as_built"][end])
        # through the walls and the air still leaves all that goes in
        row = led["options"][0]
        self.assertEqual(row["by_air_w"], [0, 0])
        self.assertAlmostEqual(row["by_walls_w"][0], 2, delta=0.05)

    def test_a_neighbour_takes_heat_and_warms(self):
        bare, led = chip_with(), chip_with(sink={"plug": 10})
        self.assertLess(rows_of(led, "chip")["as_built"][1], rows_of(bare, "chip")["as_built"][1])
        nodes = (heat.Node(2.0, 1e-3, .03, True, 0.0, ((1, 0.1),), ()),
                 heat.Node(0.0, 1e-3, .03, True, 0.0, ((0, 0.1),), ()))
        (hot, warm), leak = heat.network(box(.2, .15, .1), nodes, 5, 20, heat.KIND, CLOSED)
        self.assertAlmostEqual(leak, 0, places=6)
        self.assertTrue(hot > warm > 25)
        given = sum(heat.surface_w(t - 25, 1e-3, .03, 25, heat.KIND, False) for t in (hot, warm))
        self.assertAlmostEqual(given, 2, places=6)

    def test_needed_sizes_hold_the_limit_of_a_body_on_a_wall(self):
        answer = chip_with(sink={"box": 30})
        for row in answer["needed"]:
            size = row["size"][1]
            if isinstance(size, str) or row["way"] != "vents_cm2_each":
                continue
            scene, state = model(options={"that": Cooling(low_cm2=size, high_cm2=size)})
            chip = scene.instances[1]
            parts = (scene.instances[0], replace(chip, body=replace(chip.body, sink={"box": 30})),
                     *scene.instances[2:])
            checked = thermal.answer(replace(scene, instances=parts), state)["options"][1]
            self.assertNotIn("chip", checked["over_at_typical"])

    def test_a_metal_shell_by_its_own_balance(self):
        # Three nodes: the board, the air, a metal shell of one temperature
        # without its covered floor; 4 W, 5 K/W from the board to the shell.
        cool = Cooling()
        shell = heat.Box({"+X": .0032, "-X": .0032, "+Y": .0048, "-Y": .0048, "+Z": .0096,
                          "-Z": 0.0}, .04, .024, .002, 150, .9)
        area = sum(shell.area.values())
        board = 2 * (50 * 40 + 50 * 4 + 40 * 4) * 1e-6
        answer = metal(sink={"box": 5})
        for e, end in enumerate((heat.KIND, heat.HARSH)):
            def balance(x):
                body, air, wall = x
                inner = heat._inside(shell, abs(air - wall), 273.15 + wall, end, cool)
                own = heat.surface_w(body - air, board, .04, air, end, False)
                led, to_wall = (body - wall) / 5, inner * area * (air - wall)
                return [4 - own - led, own - to_wall,
                        led + to_wall - heat._outside(shell, wall - 25, 298.15, end)]

            body, air, _ = fsolve(balance, [60, 40, 35])
            self.assertAlmostEqual(rows_of(answer, "b")["as_built"][e], body, delta=2.5)
            self.assertAlmostEqual(rows_of(answer, "air")["as_built"][e], air, delta=2.5)

    def test_a_path_of_no_use_changes_nothing(self):
        bare, far = metal(), metal(sink={"box": 1e6})
        for row in bare["temperatures_c"]:
            other = rows_of(far, row["body"])["as_built"]
            self.assertLessEqual(max(abs(a - b) for a, b in zip(row["as_built"], other)), 1)

    def test_two_boards_on_one_wall_warm_each_other(self):
        second = (70, 115, 20, 60, 2, 6)
        one = metal(power_w=8, sink={"box": 1})
        two = metal(power_w=4, sink={"box": 1}, more=[("c", second, dict(power_w=4,
                                                                         sink={"box": 1}))])
        for end in (0, 1):
            self.assertAlmostEqual(rows_of(two, "air")["as_built"][end],
                                   rows_of(one, "air")["as_built"][end], delta=2)
            self.assertAlmostEqual(rows_of(two, "b")["as_built"][end] + 4,
                                   rows_of(one, "b")["as_built"][end], delta=2)

    def test_both_ends_of_a_k_per_w(self):
        cell = [("c", (70, 115, 20, 60, 2, 12), dict(max_c=45))]
        low, high, both = (metal(power_w=2, sink={"c": k}, more=cell)
                           for k in (2, 50, (2, 50)))
        for key in ("b", "c"):
            found = rows_of(both, key)["as_built"]
            for end, pick in ((0, min), (1, max)):
                self.assertEqual(found[end], pick(rows_of(low, key)["as_built"][end],
                                                  rows_of(high, key)["as_built"][end]))

    def test_heat_led_in_from_outside(self):
        dock = [("dock", (125, 165, 20, 60, 2, 12), dict(power_w=4, sink={"b": 2}))]
        idle = metal(power_w=0, more=dock)
        self.assertGreater(rows_of(idle, "air")["as_built"][0], 27)

    def test_a_spot_on_a_covered_plastic_floor_has_one_face(self):
        side, floor = (chip_with(sink={"box": 5}), chip_with(sink={"box": 5}))
        self.assertEqual(side, floor)
        kt, inner = 4e-4, 10
        self.assertLess(heat._outer_share((.055, 1.0), .017, kt, inner), .01)
        self.assertGreater(heat._outer_share((.055, 1.0), .017, .3, inner), .7)

    def test_a_big_body_that_heats_nothing_inside_the_hull_is_said(self):
        scene, state = model()
        dock = Instance("dock", (5, 95, 5, 75, 2, 36), body=Body(material="bought_generic"))
        scene = replace(scene, instances=(*scene.instances, dock))
        state = replace(state, installed=(*state.installed, "dock"))
        said = thermal.answer(scene, state)
        self.assertEqual(list(said["enclosure"]["unpowered_in_air_cm3"]), ["dock"])
        self.assertIn("Enclosure.outside", " ".join(said["notes"]))
        named = thermal.answer(replace(scene, heat=replace(scene.heat, outside=("dock",))), state)
        self.assertNotIn("unpowered_in_air_cm3", named["enclosure"])
        self.assertGreater(named["enclosure"]["free_air_cm3"], said["enclosure"]["free_air_cm3"])
        self.assertNotIn("unpowered_in_air_cm3", thermal.answer(*model())["enclosure"])

    def test_a_side_covered_in_part(self):
        facts = lambda covered: thermal.answer(*model(covered=covered))
        self.assertEqual(facts({"-Z": 1.0})["enclosure"], facts(("-Z",))["enclosure"])
        self.assertEqual(facts(("-Z",))["enclosure"]["covered"], ["-Z"])
        self.assertEqual(facts({"-Z": 1, "+Y": 0.5})["enclosure"]["covered"], {"-Z": 1, "+Y": 0.5})
        air = {name: facts(covered)["options"][0]["air_c"][1] for name, covered in (
            ("open", {"-Z": 1}), ("half", {"-Z": 1, "+Y": 0.5, "-Y": 0.5}),
            ("whole", ("-Z", "+Y", "-Y")))}
        self.assertTrue(air["open"] < air["half"] < air["whole"], air)

    def test_a_spot_on_a_half_covered_side_has_half_an_outer_face(self):
        kt, inner = 4e-4, 10
        whole = heat._outer_share((.055, 1.0), .017, kt, inner)
        half = heat._outer_share((.055, 0.5), .017, kt, inner)
        self.assertAlmostEqual(half, 1 - 0.5 * (1 - whole))
        self.assertEqual(heat._outer_share((.055, 0.0), .017, kt, inner), 1.0)

    def test_fins(self):
        bare, fins = chip_with(), chip_with(surface_cm2=200)
        low, high = rows_of(bare, "chip")["as_built"], rows_of(fins, "chip")["as_built"]
        self.assertLess(high[0], low[0])
        self.assertLessEqual(abs(high[1] - low[1]), 1)  # choked fins: the box

    def test_loads_of_a_state(self):
        charging = chip_with(state_w={"chip": 0.5, "plug": (1, 2)})
        self.assertEqual(charging["power_w"], {"typical": 1.5, "peak": 2.5})
        self.assertEqual(charging["no_power"], [])
        self.assertEqual(rows_of(charging, "chip")["power_w"], [0.5, 0.5])

    def test_the_fan_gives_off_its_own_heat(self):
        answer = chip_with()
        scene, state = model(options={"fan": Cooling(low_cm2=4, high_cm2=4, fan_m3_h=5),
                                      "motor": Cooling(low_cm2=4, high_cm2=4, fan_m3_h=5,
                                                       fan_w=1)})
        rows = thermal.answer(scene, state)["options"][1:]
        self.assertGreater(rows[1]["air_c"][1], rows[0]["air_c"][1])
        self.assertAlmostEqual(sum(row for row in (rows[1]["by_air_w"][0],
                                                   rows[1]["by_walls_w"][0])), 3, delta=0.11)
        self.assertNotIn("openings_pa", answer["options"][0])

    def test_wrong_declarations_are_refused(self):
        for fields in (dict(sink={"box": 1}, power_w=1, made="virtual"),
                       dict(sink={"ghost": 1}), dict(sink={"box": 0}), dict(sink={"box": (3, 1)}),
                       dict(surface_cm2=-1), dict(state_w={"ghost": 1})):
            with self.subTest(fields), self.assertRaises(ValueError):
                chip_with(**fields)


def sunk_peaks(minutes, mass=50, k_w=20):
    """(answer, the calls of _peak_rise with what they returned) of the box whose
    chip peaks at 8 W and leads heat into the wall by k_w K/W (None: no sink)."""
    scene, state = model(peak_min=minutes)
    parts = [replace(p, body=replace(p.body, mass_g=mass)) for p in scene.instances]
    said = dict(power_w=(1, 8), mass_g=1e-9 if k_w is None else None,
                sink=None if k_w is None else {"box": k_w})
    parts[1] = replace(parts[1], body=replace(parts[1].body, **said))
    calls, real = [], thermal._peak_rise

    def spy(*args):
        calls.append((args, real(*args)))
        return calls[-1][1]

    with mock.patch.object(thermal, "_peak_rise", spy):
        return thermal.answer(replace(scene, instances=tuple(parts)), state), calls


class ShortPeakWithPaths(unittest.TestCase):
    def test_two_bodies_by_their_exact_solution(self):
        # A housing of 40 J/K, 0.5 W/K to the room, a chip joined by 2 W/K; the
        # chip's power steps from 1 to 8 W. Exact: the matrix exponential.
        g, k, c = 0.5, 2.0, 40.0
        rate = heat.fastest_w_k(lambda x: 8 - g * x, 8 / g)
        self.assertAlmostEqual(rate, g)
        start, end = np.array([2.0, 2.5]), np.array([16.0, 20.0])
        for chip in (0.01, 3.0, 100.0):
            matrix = np.array([[-(g + k) / c, k / c], [k / chip, -k / chip]])
            for seconds in (0, 5, 60, 300, 1e5):
                exact = (end + expm(matrix * seconds) @ (start - end))[0]
                lump = 16 - 14 * math.exp(-rate * seconds / c)
                self.assertGreaterEqual(lump, exact - 1e-9)
                if chip == 0.01:  # a chip of no capacity: the bound is exact
                    self.assertAlmostEqual(lump, exact, delta=0.05)

    def test_between_the_typical_and_the_steady(self):
        steady = sunk_peaks(None)[0]["options"][0]
        said = [sunk_peaks(minutes)[0]["options"][0] for minutes in (0, 5, 1e5)]
        self.assertEqual(said[2]["air_peak_c"], steady["air_peak_c"])
        self.assertLess(said[1]["air_peak_c"][1], steady["air_peak_c"][1])
        # no time: only what the walls, still as they were, leave in the air at once
        self.assertLess(said[0]["air_peak_c"][1], said[1]["air_peak_c"][1])
        for (load, _, typical, peak, *_), rise in sunk_peaks(0)[1][:2]:
            self.assertTrue(typical < rise < peak, (typical, rise, peak))

    def test_a_heavy_body_apart_slows_nothing_the_walls_do_not(self):
        # A loose kilogram that hardly takes part, 15 min: a network with the
        # walls, the air and every body apart gives the chip about 70 °C.
        scene, state = model(peak_min=15, vents=Cooling(stir=True))
        parts = [replace(p, body=replace(p.body, mass_g=90)) for p in scene.instances]
        parts[1] = replace(parts[1], body=replace(parts[1].body, power_w=(.2, 4), max_c=68,
                                                  mass_g=10, sink={"air": 5}))
        parts[3] = replace(parts[3], body=replace(parts[3].body, mass_g=1000))
        answer = thermal.answer(replace(scene, instances=tuple(parts)), state)
        self.assertGreater(rows_of(answer, "chip")["as_built_peak"][1], 69.7)
        self.assertEqual(answer["result"], "at_risk")

    def test_the_joined_body_needs_no_mass_and_the_others_do(self):
        answer = sunk_peaks(5)[0]  # the chip has no mass
        self.assertIn("minutes", answer["time_constant"])
        self.assertIn("air_peak_c", " ".join(answer["notes"]))
        lacking = sunk_peaks(5, mass=None)[0]
        self.assertIn("box", lacking["time_constant"]["reason"])
        self.assertIn("the walls have no mass", " ".join(lacking["notes"]))

    def test_a_path_of_no_use_keeps_the_peak(self):
        bare, far = (sunk_peaks(5, mass=200, k_w=k)[0]["options"][0] for k in (None, 1e9))
        for end in (0, 1):  # never cooler than without the path, and near it
            self.assertGreaterEqual(far["air_peak_c"][end], bare["air_peak_c"][end])
            self.assertLessEqual(far["air_peak_c"][end], bare["air_peak_c"][end] + 3)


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
        self.assertEqual({row["way"] for row in answer["needed"]},
                         {"vents_cm2_each", "fan_m3_h"})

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

    def test_a_flat_body_is_as_long_lying_down_as_on_edge(self):
        def rise(bounds):
            scene, state = model()
            flat = replace(scene.instances[1], bounds=bounds)
            parts = (scene.instances[0], flat, *scene.instances[2:])
            table = thermal.answer(replace(scene, instances=parts), state)["temperatures_c"]
            return next(row["as_built"] for row in table if row["body"] == "chip")

        self.assertEqual(rise((10, 40, 10, 40, 10, 14)), rise((10, 40, 10, 14, 5, 35)))

    def test_the_needed_sizes_agree_with_the_options(self):
        scene, state = model()
        for row in thermal.answer(scene, state)["needed"]:
            size = row["size"][1]
            if isinstance(size, str) or "chip" in row["not_helped"]:
                continue
            fan = row["way"] == "fan_m3_h"
            cooling = Cooling(low_cm2=4 if fan else size, high_cm2=4 if fan else size,
                              fan_m3_h=size if fan else 0)
            housing = replace(scene.heat, options={"that": cooling})
            checked = thermal.answer(replace(scene, heat=housing), state)["options"][1]
            with self.subTest(row["way"]):
                self.assertNotIn("chip", checked["over_at_typical"])

    def test_a_body_that_touches_is_never_exceeded(self):
        scene, state = model()
        hot = replace(scene.instances[1], body=replace(scene.instances[1].body, power_w=9))
        for bounds, expected in (((10, 40, 10, 40, 10, 14), "exceeded"),
                                 ((2, 32, 10, 40, 10, 14), "at_risk")):  # on the wall
            parts = (scene.instances[0], replace(hot, bounds=bounds), *scene.instances[2:])
            answer = thermal.answer(replace(scene, instances=parts), state)
            with self.subTest(expected):
                self.assertEqual(answer["result"], expected)
        self.assertIn("chip (box)", " ".join(answer["notes"]))

    def test_a_short_peak_reaches_less(self):
        scene, state = model()
        parts = tuple(replace(p, body=replace(p.body, mass_g=50, power_w=(1, 8)
                                              if p.id == "chip" else p.body.power_w))
                      for p in scene.instances)
        scene = replace(scene, instances=parts)
        peaks = [thermal.answer(replace(scene, heat=replace(scene.heat, peak_min=minutes)),
                                state)["options"][0]["air_peak_c"][1]
                 for minutes in (1, 5, None)]
        typical = thermal.answer(scene, state)["options"][0]["air_c"][1]
        self.assertTrue(typical < peaks[0] < peaks[1] < peaks[2], (typical, peaks))

    def test_a_state_says_how_long_the_peak_lasts(self):
        scene, state = model(peak_min=1)
        parts = tuple(replace(p, body=replace(p.body, mass_g=50, power_w=(1, 8)
                                              if p.id == "chip" else p.body.power_w))
                      for p in scene.instances)
        scene = replace(scene, instances=parts)
        peak = {name: thermal.answer(scene, replace(state, peak_min=minutes))
                ["options"][0]["air_peak_c"][1]
                for name, minutes in (("enclosure", None), ("one", 1), ("five", 5),
                                      ("good", FOR_GOOD))}
        self.assertEqual(peak["enclosure"], peak["one"])
        self.assertTrue(peak["one"] < peak["five"] < peak["good"], peak)
        loose = replace(scene, heat=replace(scene.heat, peak_min=None))
        self.assertEqual(thermal.answer(loose, replace(state, peak_min=FOR_GOOD))
                         ["options"][0]["air_peak_c"], thermal.answer(loose, state)
                         ["options"][0]["air_peak_c"])
        with self.assertRaises(ValueError):
            thermal.answer(scene, replace(state, peak_min=-1))

    def test_a_body_of_a_mass_warms_over_a_short_peak(self):
        # 10 g of 800 J/(kg K) is 8 J/K; 2 cm² give 0.003 W/K: τ over half an hour.
        scene, state = model(peak_min=1)
        parts = [replace(p, body=replace(p.body, mass_g=90)) for p in scene.instances]
        told = {}
        for name, sink, grams in (("free", None, 10), ("free", None, None),
                                  ("joined", {"box": 20}, 500), ("joined", {"box": 20}, None)):
            chip = replace(parts[1].body, power_w=(.2, 4), mass_g=grams, sink=sink)
            answer = thermal.answer(replace(scene, instances=(
                parts[0], replace(parts[1], body=chip), *parts[2:])), state)
            told[name, grams] = rows_of(answer, "chip")["as_built_peak"][1]
            self.assertEqual("chip" in " ".join(n for n in answer["notes"] if "no mass" in n),
                             grams is None)
        self.assertLess(told["free", 10], told["free", None] - 10)
        self.assertLess(told["joined", 500], told["joined", None] - 10)

    def test_what_cannot_be_is_refused(self):
        for spec in (dict(vents=Cooling(fan_m3_h=5)),
                     dict(covered=("+X", "-X", "+Y", "-Y", "+Z", "-Z")),
                     dict(covered=dict.fromkeys(("+X", "-X", "+Y", "-Y", "+Z", "-Z"), 1)),
                     dict(covered={"-Z": 0}), dict(covered={"-Z": 1.2}), dict(covered={"up": 1})):
            with self.subTest(spec), self.assertRaises(ValueError):
                thermal.answer(*model(**spec))
        scene, state = model()
        with self.assertRaisesRegex(Refusal, "not installed"):
            thermal.answer(scene, State("open", installed=("chip",)))

    def test_small_things_are_said(self):
        answer = thermal.answer(*model(vents=Cooling(low_cm2=5), outside=("chip",)))
        self.assertIn("only low or only high", " ".join(answer["notes"]))
        self.assertEqual(answer["power_w"]["typical"], 0)
        self.assertEqual(thermal.powers(Body(power_w=1e-5), "x"), (0.0, 0.0))
        scene, state = model()
        mast = cad.box(0, 10, 0, 10, 40, 160) + scene.instances[0].shape
        parts = (cad.solid("box", mast, scene.instances[0].body), *scene.instances[1:])
        answer = thermal.answer(replace(scene, instances=parts), state)
        self.assertIn("convex hull", " ".join(answer["notes"]))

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
