"""What `heat` reads from the model: the enclosure and its heat sources, and
the answer about them."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from typing import NamedTuple

import numpy as np

from . import cad, heat, materials
from .answer import BAD_REQUEST, Refusal
from .boxes import AXES, is_number
from .checks import triangles
from .printing import fill
from .rest import _hull, centroid_of, mass_of
from .scene import Cooling, in_state

TOUCH_MM = 0.5
HULL_EXCESS = 1.3
"""the hull's area over half the walls' surface, above which it is doubted"""
NO_POWER_W = 1e-3
FAN_M3_H = 5.0
"""the default fan to compare with: a 30–40 mm one"""
MASS_J_PER_KG_K = (800, 1400)
VERDICTS = ("exceeded", "at_risk", "unknown", "within_limit")
"""the worst first"""
LIMITATION = ("Steady heat of one mixed volume of air, handbook coefficients, no flow "
              "simulation; no sun, no heat through touching bodies or heatsinks. A range "
              "is not a promise: measure the first print.")
WHY = ["room temperature: ambient_c from its low to its high end",
       "convection: 0.85 to 1.6 of the textbook value outside, 0.8 to 1.55 inside",
       "radiation from hot parts straight to the walls: all of it or 30 %",
       "openings: discharge coefficient 0.6 to 0.75, warm air mixed or collected at the top",
       "a fan in openings delivers 50 to 80 % of its free-air rating",
       "a body: 100 or 75 % of its surface, 100 or 50 % of its radiation"]


class Load(NamedTuple):
    """What the air of the enclosure is solved for."""
    box: heat.Box
    total: tuple
    """(typical, peak) W inside"""
    peak_s: float
    """how long the peak lasts; None: for good"""
    mass_kg: float
    """of the walls and what is inside; None: not known"""


def powers(body, key):
    """(typical, peak) watts of a body, or None when it declares none."""
    given = None if body is None else body.power_w
    if given is None:
        return None
    pair = given if isinstance(given, (tuple, list)) else (given, given)
    if len(pair) != 2 or not all(is_number(v) and v >= 0 for v in pair) or pair[0] > pair[1]:
        raise ValueError(f"power_w of {key!r}: watts or (typical, peak): {given!r}")
    return tuple(float(v) if v >= NO_POWER_W else 0.0 for v in pair)


def _checked(scene, installed):
    """The Enclosure of the scene, refused when it says something impossible."""
    spec = scene.heat
    ids = {part.id for part in scene.instances}
    if not spec.bodies or (set(spec.bodies) | set(spec.outside)) - ids:
        raise ValueError(f"Enclosure.bodies and .outside are IDs of the scene: "
                         f"{spec.bodies!r}, {spec.outside!r}")
    absent = sorted(set(spec.bodies) - installed)
    if absent:
        raise Refusal(BAD_REQUEST, f"walls of the enclosure are not installed in this "
                                   f"state: {', '.join(absent)}; take another --state")
    low, high = spec.ambient_c
    if not (is_number(low) and is_number(high) and low <= high):
        raise ValueError(f"Enclosure.ambient_c is (lowest, highest): {spec.ambient_c!r}")
    if set(spec.covered) - set(AXES) or set(spec.covered) >= set(AXES):
        raise ValueError(f"Enclosure.covered holds some of the sides {list(AXES)}, "
                         f"not all: {spec.covered!r}")
    if spec.peak_min is not None:
        materials.nonnegative(spec.peak_min, "peak_min")
    for cooling in (spec.vents, *(spec.options or {}).values()):
        _check_cooling(cooling or Cooling())
    return spec


def _check_cooling(cooling):
    for name in ("low_cm2", "high_cm2", "fan_m3_h", "height_mm"):
        value = getattr(cooling, name)
        if value is not None:
            materials.nonnegative(value, name)
    if cooling.fan_m3_h and not (cooling.low_cm2 or cooling.high_cm2):
        raise ValueError("Cooling(fan_m3_h=…) blows through openings: give low_cm2 and "
                         "high_cm2; a fan that only moves the air inside is stir=True")


def _shape(part):
    return part.shape if part.shape is not None else cad.box(*part.bounds)


def _sizes(part):
    return np.diff(np.reshape(part.bounds, (3, 2))).ravel()


def _walls(parts):
    """(thickness m, conductivity, emissivity, their surface m²), or why not."""
    found = [((materials.entry(p.body) or {}).get("thermal") or {}) if p.body else {}
             for p in parts]
    missing = [p.id for p, one in zip(parts, found) if "conductivity_w_mk" not in one]
    if missing:
        return (f"no thermal conductivity of the material of {', '.join(missing)}: give "
                'material_data={"thermal": {"conductivity_w_mk": …, "emissivity": …}}')
    shapes = [_shape(p) for p in parts]
    volume, area = sum(s.volume for s in shapes), sum(s.area for s in shapes)
    return (2 * volume / area / 1000,  # a thin shell has two faces of the same area
            min(one["conductivity_w_mk"] for one in found),
            min(one.get("emissivity", 0.9) for one in found), area * 1e-6)


def _hull_of(parts):
    """(points, normals, areas m², the side of each face, size m, volume cm³)
    of the convex hull of the walls."""
    clouds = [np.asarray((triangles.box(p.bounds) if p.shape is None
                          else triangles.mesh(p.shape)[0]).to_mesh64().vert_properties)[:, :3]
              for p in parts]
    corners, faces, normals = _hull(np.vstack(clouds))
    a, b, c = (corners[faces[:, i]] for i in range(3))
    areas = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2 * 1e-6
    sides = np.array([("+" if n[i] > 0 else "-") + "XYZ"[i]
                      for n, i in zip(normals, np.argmax(np.abs(normals), axis=1))])
    volume = abs(float((np.cross(b, c) * a).sum())) / 6000
    return a, normals, areas, sides, np.ptp(corners, axis=0) / 1000, volume


def enclosure(parts, covered):
    """(Box of the balance or why there is none, the facts of the answer, the
    hull's (points, normals), is the hull far larger than the walls): outer
    area and height come from the convex hull of the walls."""
    walls = _walls(parts)
    if isinstance(walls, str):
        return walls, None, None, False
    thickness, k, emissivity, surface = walls
    points, normals, areas, sides, size, volume = _hull_of(parts)
    total = {side: float(areas[sides == side].sum()) for side in AXES}
    box = heat.Box({s: 0.0 if s in covered else v for s, v in total.items()}, float(size[2]),
                   float(size[0] * size[1] / (2 * (size[0] + size[1]))), thickness, k,
                   emissivity)
    facts = dict(area_cm2={s: round(v * 1e4) for s, v in total.items()},
                 covered=list(covered), height_mm=round(size[2] * 1000),
                 wall_mm=round(thickness * 1000, 1), conductivity_w_mk=k,
                 hull_cm3=round(volume))
    return box, facts, (points, normals), areas.sum() > HULL_EXCESS * surface / 2


def _inside(part, hull):
    points, normals = hull
    return bool((((centroid_of(part) - points) * normals).sum(axis=1) <= 0.01).all())


def _touching(part, others):
    """The IDs of the bodies within TOUCH_MM of this one."""
    low, high = np.reshape(part.bounds, (3, 2)).T
    found = []
    for other in others:
        o_low, o_high = np.reshape(other.bounds, (3, 2)).T
        if other is not part and np.maximum(o_low - high, low - o_high).max() <= TOUCH_MM \
                and _shape(part).distance_to(_shape(other)) <= TOUCH_MM:
            found.append(other.id)
    return found


def _record(part, spec, hull, others):
    """A body: power, limit, place; for a heated one its size and neighbours."""
    body = part.body
    watts = powers(body, part.id)
    limit = None if body is None else body.max_c
    if limit is not None and not is_number(limit):
        raise ValueError(f"max_c of {part.id!r} is a temperature in °C: {limit!r}")
    wall = part.id in spec.bodies
    one = dict(id=part.id, power=watts, max_c=limit, wall=wall, part=part,
               inside=wall or part.id not in spec.outside and _inside(part, hull))
    if watts and watts[1] and not wall:
        dims = _sizes(part)
        box_area = 2 * float(dims @ np.roll(dims, 1))
        one.update(area=min(_shape(part).area, box_area) * 1e-6,  # a hollow body
                   # a flat board is as long lying down as on edge
                   length=max(dims[2], sorted(dims)[1], 1.0) / 1000,
                   touches=_touching(part, others))
    return one


def _bodies(scene, installed, spec, hull):
    """A record per installed body that is not virtual."""
    there = [p for p in scene.instances if p.id in installed
             and not (p.body and p.body.made == "virtual") and not p.wire]
    return [_record(part, spec, hull, there) for part in there]


def _time_s(load, rise, power, c):
    """Seconds to 63 % of a rise that `power` holds."""
    return load.mass_kg * c * rise / power


def _peak_rise(load, typical, peak, t0_k, end, cooling):
    """The air rise a peak of limited time reaches from the typical one: the
    drop from the air to the wall comes at once, the walls warm with their
    time constant (the shorter of the range)."""
    if load.peak_s is None or load.mass_kg is None or peak <= typical:
        return peak
    at_once = 1 - heat.surface_rise(load.box, peak, t0_k, end, cooling) / peak
    kind = heat.air_rise(load.box, load.total[1], t0_k - heat.ZERO_C, heat.KIND, cooling)[0]
    tau = _time_s(load, kind, load.total[1], MASS_J_PER_KG_K[0])
    share = at_once + (1 - at_once) * -math.expm1(-load.peak_s / tau)
    return typical + (peak - typical) * share


def _air(load, cooling, end, room):
    """((the air rise at typical, at peak load), W through the walls at each)."""
    solved = [heat.air_rise(load.box, watts, room, end, cooling) for watts in load.total]
    typical, peak = (rise for rise, _ in solved)
    peak = _peak_rise(load, typical, peak, room + heat.ZERO_C, end, cooling)
    return (typical, peak), [walls for _, walls in solved]


def _temperature(one, level, t_air, room, end, stirred):
    around = t_air if one["inside"] else room
    watts = 0.0 if one["wall"] or not one["power"] else one["power"][level]
    if not watts:
        return around
    return around + heat.part_rise(watts, one["area"], one["length"], around, end, stirred)


def _rows(cooling, bodies, load, spec):
    """({id or 'air': [[low, high] at typical, [low, high] at peak]}, W through
    the walls at typical by both ends)."""
    ends = ((heat.KIND, spec.ambient_c[0]), (heat.HARSH, spec.ambient_c[1]))
    stirred = bool(cooling.stir or cooling.fan_m3_h)
    solved = [_air(load, cooling, end, room) for end, room in ends]
    air = [[room + rises[level] for (rises, _), (_, room) in zip(solved, ends)]
           for level in (0, 1)]
    rows = {"air": air}
    for one in bodies:
        if one["power"] and one["power"][1] or one["max_c"] is not None:
            rows[one["id"]] = [
                [_temperature(one, level, t_air, room, end, stirred)
                 for (end, room), t_air in zip(ends, air[level])] for level in (0, 1)]
    return rows, [walls[0] for _, walls in solved]


def verdict(row, limit, touches=()):
    """By the range from the low end at typical to the high end at peak power.
    A body that touches another is never `exceeded`: heat it gives away that
    way is not counted, so its low end is no proof."""
    if limit is None:
        return "unknown"
    if row[1][1] <= limit:
        return "within_limit"
    return "exceeded" if row[0][0] > limit and not touches else "at_risk"


def _shown(pair):
    return [round(pair[0]), round(pair[1])]


def _opening_cm2(box):
    """The default opening, low and high each: 2 % of the outer area."""
    return max(1.0, round(sum(box.area.values()) * 1e4 / 50))


def _options(spec, box):
    """{name: Cooling}: as built first, then what to compare it with."""
    other = spec.options
    if other is None:
        area = _opening_cm2(box)
        opened = dict(low_cm2=area, high_cm2=area)
        other = {"fan_inside": Cooling(stir=True),
                 f"vents_{area:g}cm2": Cooling(**opened),
                 f"fan_{FAN_M3_H:g}m3h": Cooling(fan_m3_h=FAN_M3_H, **opened)}
    if "as_built" in other or "air" in other:
        raise ValueError("Enclosure.options: \"as_built\" and \"air\" are the tool's names")
    return {"as_built": spec.vents or Cooling(), **other}


def _limit(rows, limits, spec, level, e):
    """(the warmest the air may be, what sets it, the bodies that are over their
    limit even in air at room temperature) at one load by one end."""
    found, hopeless = [], []
    allowed = [(limit - (rows[key][level][e] - rows["air"][level][e]), key)
               for key, limit in limits.items() if key != "air" and limit is not None]
    if spec.max_air_c is not None:
        allowed.append((spec.max_air_c, "max_air_c"))
    for air, key in allowed:
        (found.append((air, key)) if air > spec.ambient_c[1] else hopeless.append(key))
    return (*min(found, default=(None, None)), hopeless)


def _ways(box):
    """way -> (Cooling of a size, the largest size tried)."""
    area = _opening_cm2(box)
    return {"vents_cm2_each": (lambda s: Cooling(low_cm2=s, high_cm2=s),
                               sum(box.area.values()) * 1e3),  # a tenth of the area
            "fan_m3_h": (lambda s: Cooling(low_cm2=area, high_cm2=area, fan_m3_h=s), 200.0)}


def _size(load, level, limit, room, end, cooling_of, largest):
    """The size that keeps the air at the load under `limit`, or why none."""
    if limit is None:
        return "none"
    found = heat.smallest(
        lambda s: _air(load, cooling_of(s), end, room)[0][level] - (limit - room), largest)
    return "too much" if found is None else found


def _need(load, level, way, rows, limits, spec):
    """One row of `needed`: by the kind end, then by the harsh one."""
    cooling_of, largest = _ways(load.box)[way]
    ends = [(end, _limit(rows, limits, spec, level, e))
            for e, end in enumerate((heat.KIND, heat.HARSH))]
    return dict(load=("typical", "peak")[level], way=way,
                air_limit_c=[None if air is None else round(air) for _, (air, _, _) in ends],
                set_by=[by for _, (_, by, _) in ends],
                size=[_size(load, level, air, spec.ambient_c[1], end, cooling_of, largest)
                      for end, (air, _, _) in ends],
                not_helped=ends[1][1][2])


def _needed(load, bodies, limits, spec):
    """The reverse question: what openings or fan keep the air within the
    limit on the warmest day. Each way has its own bodies' rises: a fan also
    stirs the air around them."""
    if spec.max_air_c is None and all(v is None for v in limits.values()):
        return []
    rows = {way: _rows(cooling_of(FAN_M3_H if way == "fan_m3_h" else 1.0),
                       bodies, load, spec)[0]
            for way, (cooling_of, _) in _ways(load.box).items()}
    return [_need(load, level, way, rows[way], limits, spec)
            for level in range(1 + (load.total[1] > load.total[0])) for way in rows]


def _mass(bodies):
    """(kg of the walls and what is inside, None) or (None, why not known)."""
    masses = {one["id"]: mass_of(one["part"]) for one in bodies if one["inside"]}
    unknown = [f"{key}: {why}" for key, why in masses.items() if isinstance(why, str)]
    if unknown:
        return None, "; ".join(unknown)
    return sum(masses.values()) / 1000, None


def _minutes(load, rows, why, rooms):
    """The time to 63 % of the rise, or why it is not told."""
    if why or not load.total[0]:
        return dict(reason=f"not told: {why or 'no power at typical load'}")
    rise = rows["air"][0]
    return {"minutes": [round(_time_s(load, t_air - room, load.total[0], c) / 60)
                        for t_air, room, c in zip(rise, rooms, MASS_J_PER_KG_K)],
            "meaning": "63 % of the rise is reached after this long"}


def _peak_note(load):
    if load.total[1] <= load.total[0]:
        return None
    if load.peak_s is None:
        return ("the peak is taken as lasting for good; Enclosure.peak_min says how long "
                "it lasts")
    if load.mass_kg is None:
        return "peak_min is not used, the peak is taken as lasting: masses are not known"
    return (f"air_peak_c: what a peak of {load.peak_s / 60:g} min reaches from the typical "
            "state; a body's own rise over the air is taken in full")


def _notes(spec, bodies, load, over_built, doubtful_hull):
    built = spec.vents or Cooling()
    notes = [_peak_note(load)]
    if spec.vents is None:
        notes.append("as_built is closed: openings are not looked for in the geometry, "
                     "declare them in Enclosure.vents")
    if bool(built.low_cm2) != bool(built.high_cm2) and not built.fan_m3_h:
        notes.append("openings only low or only high: no air is counted through them; "
                     "give both")
    if over_built and not (built.low_cm2 or built.fan_m3_h):
        notes.append("A fan inside a closed housing only mixes the air: the heat still "
                     "leaves through the walls. Try openings before a fan.")
    if doubtful_hull:
        notes.append("the convex hull of the walls is much larger than the walls (a mast, "
                     "feet, wheels, a wall missing): the outer area may be overstated; "
                     "leave such bodies out of Enclosure.bodies, name what is outside in "
                     "Enclosure.outside")
    touching = [f"{one['id']} ({', '.join(one['touches'])})" for one in bodies
                if one.get("touches") and one["max_c"] is not None]
    if touching:
        notes.append("heat given to touched bodies is not counted, so these may be cooler "
                     "than said and are never `exceeded` (body (what it touches)): "
                     + "; ".join(touching))
    outside = [one["id"] for one in bodies if not one["inside"]]
    if outside:
        notes.append(f"outside the enclosure, not heating its air: {', '.join(outside)}")
    return [note for note in notes if note]


def answer(scene, state):
    """The whole answer about the enclosure of the scene in one state."""
    scene = in_state(scene, state)
    installed = set(state.installed)
    spec = _checked(scene, installed)
    walls = [p for p in scene.instances if p.id in spec.bodies]
    box, facts, hull, doubtful = enclosure(walls, spec.covered)
    if isinstance(box, str):
        return dict(result="unknown", reason=box)
    bodies = _bodies(scene, installed, spec, hull)
    no_power = [one["id"] for one in bodies
                if one["power"] is None and not one["wall"] and one["part"].body is not None
                and one["part"].body.made == "bought" and not one["part"].body.thread]
    if not any(one["power"] for one in bodies):
        return dict(result="unknown", no_power=no_power,
                    reason="no body declares power_w: nothing is known about the heat")
    total = tuple(sum(one["power"][i] for one in bodies if one["power"] and one["inside"])
                  for i in (0, 1))
    solids = sum(_shape(one["part"]).volume for one in bodies if one["inside"])
    facts["free_air_cm3"] = round(max(facts.pop("hull_cm3") - solids / 1000, 0))
    mass, why = _mass(bodies)
    peak_s = None if spec.peak_min is None else spec.peak_min * 60
    return _answer(spec, Load(box, total, peak_s, mass), bodies, why, doubtful,
                   dict(enclosure=facts, no_power=no_power,
                        **fill.note([one["part"] for one in bodies if one["inside"]])))


def _limits(spec, bodies, rows):
    """{'air' or ID: (max_c, what it touches)} of the rows of the answer."""
    return {"air": (spec.max_air_c, ()),
            **{one["id"]: (one["max_c"], one.get("touches", ()))
               for one in bodies if one["id"] in rows}}


def _table(bodies, limits, solved, peaked):
    """A row per body: a column per option, at typical load."""
    watts = {one["id"]: list(one["power"]) for one in bodies if one["power"]}
    table = []
    for key, (limit, _) in limits.items():
        row = dict(body=key, power_w=watts.get(key), max_c=limit,
                   **{name: _shown(rows[key][0]) for name, (rows, _) in solved.items()})
        if peaked:
            row["as_built_peak"] = _shown(solved["as_built"][0][key][1])
        table.append(row)
    return table


def _compared(name, rows, by_walls, judged, total):
    """The row of one option."""
    states = [verdict(rows[key], limit, touches) for key, (limit, touches) in judged.items()]
    return dict(option=name, air_c=_shown(rows["air"][0]), air_peak_c=_shown(rows["air"][1]),
                by_walls_w=[round(v, 1) for v in by_walls],
                by_air_w=[round(max(total[0] - v, 0), 1) for v in by_walls],
                result=_worst(states), **_over(rows, judged))


def _problems(rows, judged):
    return [dict(body=key, status=verdict(rows[key], limit, touches), max_c=limit,
                 typical_c=_shown(rows[key][0]), peak_c=_shown(rows[key][1]))
            for key, (limit, touches) in judged.items()
            if verdict(rows[key], limit, touches) != "within_limit"]


def _answer(spec, load, bodies, why_no_mass, doubtful, known):
    solved = {name: _rows(one, bodies, load, spec)
              for name, one in _options(spec, load.box).items()}
    built = solved["as_built"][0]
    limits = _limits(spec, bodies, built)
    judged = {k: v for k, v in limits.items() if k != "air" or v[0] is not None}
    compared = [_compared(name, *one, judged, load.total) for name, one in solved.items()]
    over = compared[0]["over_at_typical"] or compared[0]["over_only_at_peak"]
    return dict(
        result=compared[0]["result"],
        power_w=dict(typical=round(load.total[0], 2), peak=round(load.total[1], 2)),
        ambient_c=list(spec.ambient_c), problems=_problems(built, judged), options=compared,
        temperatures_c=_table(bodies, limits, solved, load.total[1] > load.total[0]),
        needed=_needed(load, bodies, {k: v[0] for k, v in limits.items()}, spec),
        time_constant=_minutes(load, built, why_no_mass, spec.ambient_c), **known, why_ranges=WHY,
        notes=_notes(spec, bodies, load, over, doubtful), limitation=LIMITATION)


def _over(rows, judged):
    """The bodies not within their limit: at the typical load, and only at the peak."""
    typical = [k for k, (v, _) in judged.items() if v is None or rows[k][0][1] > v]
    return dict(over_at_typical=typical,
                over_only_at_peak=[k for k, (v, _) in judged.items()
                                   if k not in typical and rows[k][1][1] > v])


def _worst(found):
    return min(found, key=VERDICTS.index, default="unknown")
