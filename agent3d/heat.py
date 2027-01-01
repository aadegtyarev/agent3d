"""The steady heat balance of an enclosure: how warm the air inside and each
hot body get, closed, with openings or with a fan.

One air temperature inside: heat leaves it through the walls (convection,
conduction, radiation) and with the air that passes through openings. Every
result is computed twice, with the kind and with the harsh set of
coefficients below; the two are its range. No flow is simulated.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from typing import NamedTuple

import ht
import numpy as np
from fluids.atmosphere import ATMOSPHERE_1976 as AIR
from scipy.integrate import solve_ivp
from scipy.optimize import brentq, root
from scipy.special import k0e, k1e

from .boxes import is_number

G = 9.80665
CP_AIR = 1006.0
ZERO_C = 273.15
FLAT = ("+Z", "-Z")
LAMINAR_RE = 5e5


class End(NamedTuple):
    """One end of a range: what multiplies or replaces the textbook value."""
    outer: float
    """outside convection: drafts and the ±20 % of the correlations"""
    inner: float
    """inside convection: the parts stand in the way or stir it"""
    inner_rad: float
    """the share of radiation from the hot parts straight to the walls"""
    emissivity: float
    """added to that of the material"""
    cd: float
    """discharge coefficient of an opening (CIBSE AM10 gives 0.6 for a sharp one)"""
    outlet: float
    """outlet air rise / mean rise: 2 warm air collects at the top, 1 mixed"""
    fan: float
    """the share of a fan's free-air rating that gets through"""
    stir_m_s: float
    """the air speed a fan inside makes over walls and parts"""
    part_area: float
    """the share of a body's surface that the air reaches"""
    part_rad: float
    """the share of a body's radiation that finds a colder surface"""
    leak_cd: float
    """discharge coefficient of the open area beside a fan's openings"""


KIND = End(1.6, 1.55, 1.0, 0.05, 0.75, 2.0, 0.8, 1.5, 1.0, 1.0, 0.6)
HARSH = End(0.85, 0.8, 0.3, -0.1, 0.6, 1.0, 0.5, 0.5, 0.75, 0.5, 0.75)


class Box(NamedTuple):
    """The enclosure as the balance sees it, m and m²."""
    area: dict
    """side ('+Z', '-X'…) -> the open outer area"""
    height: float
    plate: float
    """area / perimeter of the top, the length of a horizontal plate"""
    wall: float
    """thickness"""
    k: float
    emissivity: float


class Node(NamedTuple):
    """A body joined to others by declared thermal paths, at one load and end."""
    power: float
    area: float
    """m² of its own surface; 0: its path to "air" stands for it"""
    length: float
    inside: bool
    air: float
    """W/K of the declared paths to the air around it"""
    links: tuple
    """(index of another node, W/K)"""
    walls: tuple
    """(K/W to the spot it touches, radius m of the spot, k·thickness W/K of
    that wall, (radius m of the covered side the spot is on, the share of that
    side covered) or None, m² of the wall that is this spot's to use)"""
    speed: float = 0.0
    """m/s of the jet of a fan that blows through, where the body stands in it"""
    size: float = 0.0
    """m, the largest size of the body's box: the length the jet flows over"""


def _air(t_k):
    """(conductivity, kinematic viscosity, Prandtl, density) of air at sea level."""
    rho = AIR.density(t_k, 101325.0)
    mu, k = AIR.viscosity(t_k), AIR.thermal_conductivity(t_k)
    return k, mu / rho, CP_AIR * mu / k, rho


def _natural(rise, t_k, length, side="+X"):
    """h of natural convection on a plate warmer than the air around it."""
    k, nu, pr, _ = _air(t_k + rise / 2)
    gr = G * rise * length ** 3 / ((t_k + rise / 2) * nu * nu)
    if side in FLAT:
        nusselt = ht.Nu_free_horizontal_plate(pr, gr, side == "+Z", Method="McAdams")
    else:
        nusselt = ht.Nu_vertical_plate_Churchill(pr, gr)
    return nusselt * k / length


def _convection(rise, t_k, length, end, stirred, jet=()):
    """h inside a housing: natural, or that of the air a fan stirs if larger
    (a laminar stream of end.stir_m_s over a plate, Baehr), or that of a jet,
    jet = (m/s, m of the plate it flows over): average Nu = 0.664·Re^½·Pr^⅓, times
    end.inner like the natural term (parts in the way, as for it; the stir term is
    a speed of its own for each end). It is laminar below Re 5e5; above, refused."""
    natural = end.inner * _natural(rise, t_k, length)
    k, nu, pr, _ = _air(t_k)
    forced = [ht.Nu_horizontal_plate_laminar_Baehr(end.stir_m_s * length / nu, pr) * k / length
              ] if stirred else []
    if jet:
        speed, plate = jet
        if speed * plate / nu > LAMINAR_RE:
            raise ValueError(f"Cooling.in_jet: air at {speed:.0f} m/s over {plate * 1000:.0f} mm is "
                             "not laminar (Re over 5e5), the formula does not hold: give the "
                             "jet a larger cross-section")
        forced.append(end.inner * 0.664 * math.sqrt(speed * plate / nu) * pr ** (1 / 3) * k / plate)
    return max([natural, *forced])


def _radiation(emissivity, t_k, rise):
    """h of radiation to surroundings at t_k."""
    return ht.q_rad(min(emissivity, 1.0), t_k + rise, t_k) / rise


def _outside(box, rise, t0_k, end):
    """W from the outer surface, `rise` above the room."""
    rad = _radiation(box.emissivity + end.emissivity, t0_k, rise)
    return rise * sum(
        area * (rad + end.outer * _natural(
            rise, t0_k, box.plate if side in FLAT else box.height, side))
        for side, area in box.area.items() if area)


def stirs(cooling):
    """Does the cooling stir the air inside? A fan outside, whose air may escape
    beside the openings, is counted as not stirring: the warm side."""
    return bool(cooling.stir or cooling.fan_m3_h and not cooling.fan_leak_cm2)


def _inside(box, rise, t_wall_k, end, cooling):
    """h from the air and the parts to the inner surface of the walls."""
    conv = _convection(rise, t_wall_k, box.height, end, stirs(cooling))
    return conv + end.inner_rad * _radiation(0.9, t_wall_k, rise)


def surface_rise(box, rise, t0_k, end, cooling):
    """K of the outer surface above the room when the air inside is `rise`."""
    area = sum(box.area.values())

    def surplus(surface):
        inner = rise - surface
        resistance = 1 / _inside(box, inner, t0_k + surface, end, cooling) + box.wall / box.k
        return _outside(box, surface, t0_k, end) - area * inner / resistance

    return brentq(surplus, rise * 1e-6, rise * (1 - 1e-6))


def walls_w(box, rise, t0_k, end, cooling):
    """W through the walls when the air inside is `rise` above the room."""
    return _outside(box, surface_rise(box, rise, t0_k, end, cooling), t0_k, end)


def slits(slot_mm):
    """The slits of Cooling.slot_mm as ((width, gap, length[, vent names]), …): one or several."""
    if not slot_mm:
        return ()
    return (slot_mm,) if is_number(slot_mm[0]) else tuple(slot_mm)


def vent_names(slit):
    """The vents a slit names: a tuple, empty when it names none."""
    names = slit[3] if len(slit) > 3 else ()
    return (names,) if isinstance(names, str) else tuple(names)


def vents_of(area):
    """{name: cm²} of low_cm2 or high_cm2: a number is one vent with no name."""
    return area if isinstance(area, dict) else {"": area} if area else {}


def unnamed(slot_mm):
    """The same slits with their names taken off: every one in series with all the air."""
    return tuple(one[:3] for one in slits(slot_mm)) or None


class Way(NamedTuple):
    """The pressure drop of the air's way: a·Q² + b·Q in series, and `rows` of vents
    side by side, each (a, b) of one vent with its slits; Q m³/s, Pa."""
    a: float
    b: float
    rows: tuple = ()

    def drop(self, q):
        return self.a * q * q + self.b * q + sum(_row_drop(row, q) for row in self.rows)

    def flow(self, pressure, extra_b=0.0):
        """Q with drop(Q) + extra_b·Q = pressure; 0 when nothing resists."""
        if not self.rows:
            return _flow(pressure, self.a, self.b + extra_b)
        if not pressure:
            return 0.0
        high = 1e-9
        while self.drop(high) + extra_b * high < pressure:
            high *= 2
        return brentq(lambda q: self.drop(q) + extra_b * q - pressure, 0.0, high)


def _row_drop(row, q):
    """Pa that Q takes through vents side by side: the pressure at which their flows add to Q."""
    if not q:
        return 0.0
    alone = min(a * q * q + b * q for a, b in row)  # all of Q through one vent: more than the truth
    return brentq(lambda p: sum(_flow(p, a, b) for a, b in row) - q, 0.0, alone)


def _resistance(t_k, end, cooling):
    """The Way of all the air passes in series: the openings and each slit as
    orifices, and the laminar friction between each slit's two walls,
    12·µ·L·Q / (width·gap³); the pressure drops add. The vents of one row
    (`low_cm2` or `high_cm2` as a dict) are side by side, each with the slits that
    name it, and share the flow exactly; a slit that names none is in series with
    everything."""
    visc = AIR.viscosity(t_k)
    k = _air(t_k)[3] / 2 / end.cd ** 2

    def slit(one):
        width, gap, length = (v / 1000 for v in one[:3])
        return k / (width * gap) ** 2, 12 * visc * length / (width * gap ** 3)

    own = [(vent_names(one), slit(one)) for one in slits(cooling.slot_mm)]
    a, b = (sum(v) for v in zip((0, 0), *(ab for names, ab in own if not names)))
    rows = []
    for row in (cooling.low_cm2, cooling.high_cm2):
        ways = []
        for name, cm2 in vents_of(row).items():
            mine = [ab for names, ab in own if name in names]
            ways.append((k / (cm2 * 1e-4) ** 2 + sum(x for x, _ in mine), sum(y for _, y in mine)))
        if len(ways) == 1:
            a, b = a + ways[0][0], b + ways[0][1]
        elif ways:
            rows.append(tuple(ways))
    return Way(a, b, tuple(rows))


def _flow(pressure, a, b):
    """Q with a·Q² + b·Q = pressure; 0 when nothing resists: no way at all."""
    return 2 * pressure / (b + math.sqrt(b * b + 4 * a * pressure)) if pressure and a + b else 0.0


def fan_split(t0_k, end, cooling):
    """(the flow of the fan, the part of it that enters the openings) in m³/s,
    before end.fan. With fan_pa the fan's curve is a straight line from
    (0, fan_pa) to (free-air flow, 0) and meets the resistance of the way; with
    fan_leak_cm2 the way and the leak, both orifices, take the same pressure
    and share the flow."""
    free = cooling.fan_m3_h / 3600
    way = _resistance(t0_k, end, cooling)
    if not (free and (way.a or way.rows) and cooling.fan_pa is not None):
        return free, free
    if not cooling.fan_leak_cm2:
        into = way.flow(cooling.fan_pa, cooling.fan_pa / free)
        return into, into
    leak = _air(t0_k)[3] / 2 / end.leak_cd ** 2 / (cooling.fan_leak_cm2 * 1e-4) ** 2

    def surplus(pa):
        return way.flow(pa) + math.sqrt(pa / leak) - free * (1 - pa / cooling.fan_pa)

    pa = brentq(surplus, 0.0, cooling.fan_pa)
    return free * (1 - pa / cooling.fan_pa), way.flow(pa)


def fan_m3_s(t0_k, end, cooling):
    """(the flow into the openings the balance counts, Pa the way takes at that
    flow); end.fan cuts it."""
    flow = end.fan * fan_split(t0_k, end, cooling)[1]
    return flow, _resistance(t0_k, end, cooling).drop(flow)


def air_w(box, rise, t0_k, end, cooling):
    """W carried out by the air through the openings (buoyancy: Linden, Annu.
    Rev. Fluid Mech. 31, 1999; two openings in series) or by the fan."""
    flow = fan_m3_s(t0_k, end, cooling)[0] if cooling.fan_m3_h else 0.0
    if cooling.low_cm2 and cooling.high_cm2:
        height = (cooling.height_mm / 1000 if cooling.height_mm is not None
                  else 0.8 * box.height)
        pressure = _air(t0_k)[3] * G * height * rise / (t0_k + rise)
        flow = max(flow, _resistance(t0_k, end, cooling).flow(pressure))
    return _air(t0_k)[3] * CP_AIR * flow * end.outlet * rise


def gain(box, rise, power, t0_c, end, cooling, leak):
    """W the housing and what is in it still take in, the air `rise` above the
    room: the power less what leaves through the walls, with the air and past it."""
    t0 = t0_c + ZERO_C
    return (power - walls_w(box, rise, t0, end, cooling) - air_w(box, rise, t0, end, cooling)
            - leak(rise))


def fastest_w_k(gain_w, rise):
    """G such that gain_w(x) <= G·(rise − x) on the way up to `rise`, at which
    gain_w is 0. A lump of C J/K is then never further on after t seconds than
    rise − (rise − start)·exp(−G·t/C). Sampled: gain_w is nearly straight or
    bends down, so the point next to `rise` sets it."""
    return max(gain_w(rise * (1 - part)) / (rise * part) for part in (0.01, 0.3, 0.7))


def peak_rise(box, power, rises, t0_c, end, cooling, leak, capacity, seconds):
    """The rise of the air `seconds` after the power steps up to `power`, from
    the steady rises[0] towards the steady rises[1] of that power.

    Only the walls, capacity J/K, take time: the air and all inside follow them
    at once. So what stays inside at once is felt at once, and the walls warm
    against what takes their heat on. No capacity of a body makes it quicker."""
    typical, steady = rises
    t0 = t0_c + ZERO_C
    start, full = (surface_rise(box, rise, t0, end, cooling) if rise > 1e-3 else 0.0
                   for rise in rises)
    area = sum(box.area.values())

    def into_wall(air, wall):
        inner = air - wall
        return area * inner / (1 / _inside(box, inner, t0 + wall, end, cooling)
                               + box.wall / box.k)

    def air_at(wall):
        """The rise of the air when the outer surface of the walls is at `wall`."""
        def spare(air):
            return power - air_w(box, air, t0, end, cooling) - leak(air) - into_wall(air, wall)

        low = wall + 1e-4
        return brentq(spare, low, steady + 1, xtol=1e-5) if spare(low) > 0 else low

    def gain(warmed):
        wall = start + warmed
        return into_wall(air_at(wall), wall) - _outside(box, wall, t0, end)

    if full - start < 1e-3:
        return steady
    rate = fastest_w_k(gain, full - start)
    wall = full - (full - start) * math.exp(-rate * seconds / capacity)
    return min(max(air_at(wall), typical), steady)


def air_rise(box, power, t0_c, end, cooling, leak=lambda rise: 0.0):
    """(rise of the mean air inside over the room in K, W through the walls).
    `leak(rise)`: W of `power` that declared paths take out past the air."""
    t0 = t0_c + ZERO_C

    def surplus(rise):
        return -gain(box, rise, power, t0_c, end, cooling, leak)

    rise = brentq(surplus, 1e-4, 2000.0, xtol=1e-4) if surplus(1e-4) < 0 else 0.0
    return rise, walls_w(box, rise, t0, end, cooling) + leak(rise) if rise else power


def surface_w(rise, area, length, t_air_c, end, stirred, jet=()):
    """W a body `rise` above the air around it gives off by its own surface."""
    t = t_air_c + ZERO_C
    size = max(abs(rise), 1e-6)
    h = (_convection(size, t, length, end, stirred, jet)
         + end.part_rad * _radiation(0.9, t, size))
    return area * end.part_area * h * rise


def part_rise(power, area, length, t_air_c, end, stirred, jet=()):
    """K of a body above the air around it, by its own surface alone."""
    if power <= 0:
        return 0.0
    return brentq(lambda rise: surface_w(rise, area, length, t_air_c, end, stirred, jet) - power,
                  1e-6, 1e5, xtol=1e-4)


def spot_w_k(radius, kt, h):
    """W/K from a warm round spot of a thin wall to what is around it, both faces
    together giving h: the spot's own faces and an endless circular fin around
    it, temperature ∝ K0(m·r) with m² = h / (k·thickness)."""
    mr = math.sqrt(h / kt) * radius
    return h * math.pi * radius ** 2 + 2 * math.pi * kt * mr * k1e(mr) / k0e(mr)


def _wall_faces(box, rise, t0_k, end, cooling):
    """(h inside, h outside) of the walls when the air inside is `rise`."""
    rise = max(rise, 1e-3)
    surface = surface_rise(box, rise, t0_k, end, cooling)
    return (_inside(box, rise - surface, t0_k + surface, end, cooling),
            _outside(box, surface, t0_k, end) / surface / sum(box.area.values()))


def _outer_share(cover, radius, kt, inner):
    """The share of a spot's fin that has an outer face. cover: None, or the
    radius of the covered side the spot is on and the share of that side covered.
    Where it is covered the fin has a face only beyond the side, r·K1(m·r) there
    over that at the spot; where it is open, everywhere."""
    if cover is None or cover[0] <= radius:
        return 1.0
    (edge, covered), m = cover, math.sqrt(inner / kt)
    reach = min(1.0, edge * k1e(m * edge) / (radius * k1e(m * radius))
                * math.exp(-m * (edge - radius)))
    return 1 - covered * (1 - reach)


def _spot(wall, rise, room, inner, outer):
    """(K/W to it, W/K from it, the share of that which goes to the air inside,
    the temperature °C the wall has there without it)."""
    given, radius, kt, cover, area = wall
    h = inner + outer * _outer_share(cover, radius, kt, inner)
    return given, min(spot_w_k(radius, kt, h), h * area), inner / h, room + rise * inner / h


def _balance(box, nodes, rise, room, end, cooling, low=None):
    """The nodes in air `rise` above the room: functions of their temperatures,
    surplus(t) (W each gives off above its power), to_air(i, t) and to_wall(i, t),
    and the temperature around each. A spot of a wall is warmer than the wall
    around it; that excess goes to both faces in the ratio of their h (what the
    wall passes without it is walls_w's). With `low` a spot's conductance is that
    at this rise or at `low`, whichever leaves the node warmer."""
    stirred = stirs(cooling)
    around = [room + rise if node.inside else room for node in nodes]
    faces = [_wall_faces(box, one, room + ZERO_C, end, cooling)
             for one in (rise, rise if low is None else low)]
    walls = [[[_spot(wall, rise, room, *one) for one in faces] for wall in node.walls]
             for node in nodes]

    def to_air(i, t):
        node, over = nodes[i], t[i] - around[i]
        return (surface_w(over, node.area, node.length, around[i], end, stirred,
                         (node.speed, node.size) if node.speed else ())
                + node.air * over)

    def to_wall(i, t):
        """[(W into the spot, the share of it that reaches the air)]"""
        return [(min((t[i] - between) / (given + 1 / g), (t[i] - between) / (given + 1 / weak)),
                 share) for (given, g, share, between), (_, weak, *_) in walls[i]]

    def surplus(t):
        return [to_air(i, t) + sum(g * (t[i] - t[j]) for j, g in node.links)
                + sum(q for q, _ in to_wall(i, t)) - node.power for i, node in enumerate(nodes)]

    return surplus, to_air, to_wall, around


def after(box, nodes, start, j_k, rises, room, end, cooling, seconds):
    """°C of every node, `seconds` after they were at `start`, each with its heat
    capacity, J/K. rises: (the lowest, the highest) the air can be above the room
    meanwhile. The air is taken at the highest all along; the walls pass heat
    worse in cooler air, so a spot takes the worse of the two."""
    surplus = _balance(box, nodes, rises[1], room, end, cooling, rises[0])[0]
    found = solve_ivp(lambda _, t: -np.divide(surplus(t), j_k), (0, seconds), start,
                      method="LSODA", rtol=1e-6, atol=1e-4)
    if not found.success:
        raise ValueError(f"the warming of the bodies was not solved: {found.message}")
    return [float(v) for v in found.y[:, -1]]


def network(box, nodes, rise, room, end, cooling):
    """(temperature °C of every node, W of the inside nodes that does not reach
    the air) when the air inside is `rise` above the room, for good."""
    surplus, to_air, to_wall, around = _balance(box, nodes, rise, room, end, cooling)
    for method in ("hybr", "lm"):  # hybr stalls on conductances far apart
        found = root(surplus, [a + 1.0 for a in around], method=method, tol=1e-10)
        if max(map(abs, surplus(found.x))) <= 1e-4:
            break
    else:
        raise ValueError(f"the balance of the declared heat paths was not solved: {found.message}")
    t = [float(v) for v in found.x]
    leak = sum((node.power - to_air(i, t) if node.inside else 0.0)
               - sum(q * share for q, share in to_wall(i, t)) for i, node in enumerate(nodes))
    return t, leak


def smallest(excess, largest):
    """The smallest size from 0 to `largest` at which excess(size) is not above
    0; None when even the largest is not enough."""
    if excess(0.0) <= 0:
        return 0.0
    if excess(largest) > 0:
        return None
    return round(brentq(excess, 0.0, largest, xtol=0.05), 1)
