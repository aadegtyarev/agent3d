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
from fluids.atmosphere import ATMOSPHERE_1976 as AIR
from scipy.optimize import brentq

G = 9.80665
CP_AIR = 1006.0
ZERO_C = 273.15
FLAT = ("+Z", "-Z")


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


KIND = End(1.6, 1.55, 1.0, 0.05, 0.75, 2.0, 0.8, 1.5, 1.0, 1.0)
HARSH = End(0.85, 0.8, 0.3, -0.1, 0.6, 1.0, 0.5, 0.5, 0.75, 0.5)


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


def _convection(rise, t_k, length, end, stirred):
    """h inside a housing: natural, or that of the air a fan stirs if larger
    (a laminar stream of end.stir_m_s over a plate, Baehr)."""
    natural = end.inner * _natural(rise, t_k, length)
    if not stirred:
        return natural
    k, nu, pr, _ = _air(t_k)
    return max(natural, ht.Nu_horizontal_plate_laminar_Baehr(
        end.stir_m_s * length / nu, pr) * k / length)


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


def _inside(box, rise, t_wall_k, end, cooling):
    """h from the air and the parts to the inner surface of the walls."""
    conv = _convection(rise, t_wall_k, box.height, end, cooling.stir or cooling.fan_m3_h)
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


def air_w(box, rise, t0_k, end, cooling):
    """W carried out by the air through the openings (buoyancy: Linden, Annu.
    Rev. Fluid Mech. 31, 1999; two openings in series) or by the fan."""
    flow = end.fan * cooling.fan_m3_h / 3600
    low, high = cooling.low_cm2 * 1e-4, cooling.high_cm2 * 1e-4
    if low and high:
        height = (cooling.height_mm / 1000 if cooling.height_mm is not None
                  else 0.8 * box.height)
        pressure = G * height * rise / (t0_k + rise)  # per unit density
        flow = max(flow, end.cd * math.sqrt(2 * pressure / (low ** -2 + high ** -2)))
    return _air(t0_k)[3] * CP_AIR * flow * end.outlet * rise


def air_rise(box, power, t0_c, end, cooling):
    """(rise of the mean air inside over the room in K, W of it through the walls)."""
    if power <= 0:
        return 0.0, 0.0
    t0 = t0_c + ZERO_C

    def surplus(rise):
        return walls_w(box, rise, t0, end, cooling) + air_w(box, rise, t0, end, cooling) - power

    rise = brentq(surplus, 1e-4, 2000.0, xtol=1e-4)
    return rise, walls_w(box, rise, t0, end, cooling)


def part_rise(power, area, length, t_air_c, end, stirred):
    """K of a body above the air around it, by its own surface alone."""
    if power <= 0:
        return 0.0
    t = t_air_c + ZERO_C

    def surplus(rise):
        h = (_convection(rise, t, length, end, stirred)
             + end.part_rad * _radiation(0.9, t, rise))
        return area * end.part_area * h * rise - power

    return brentq(surplus, 1e-6, 1e5, xtol=1e-4)


def smallest(excess, largest):
    """The smallest size from 0 to `largest` at which excess(size) is not above
    0; None when even the largest is not enough."""
    if excess(0.0) <= 0:
        return 0.0
    if excess(largest) > 0:
        return None
    return round(brentq(excess, 0.0, largest, xtol=0.05), 1)
