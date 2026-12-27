"""What `heat` reads from the model: the enclosure and its heat sources, and
the answer about them."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import numpy as np

from . import cad, heat, materials
from .boxes import AXES, is_number
from .checks import triangles
from .rest import _hull, centroid_of, mass_of
from .scene import Cooling

TOUCH_MM = 0.5
FAN_M3_H = 5.0
"""the default fan to compare with: a 30–40 mm one"""
VERDICTS = ("exceeded", "at_risk", "unknown", "within_limit")
"""the worst first"""
LIMITATION = ("Steady heat of one mixed volume of air, handbook coefficients, no flow "
              "simulation; no sun, no heat through touching bodies or heatsinks. A range "
              "is not a promise: measure the first print.")
WHY = ["room temperature: ambient_c from its low to its high end",
       "convection correlations are good to about ±20 %, drafts help outside",
       "inside, parts block or stir the air and radiate to the walls more or less",
       "openings: discharge coefficient 0.6–0.75, warm air mixed or collected at the top",
       "a fan in openings delivers 50–80 % of its free-air rating",
       "a body: all of its surface or half of it, with or without radiation"]


def powers(body, key):
    """(typical, peak) watts of a body, or None when it declares none."""
    given = None if body is None else body.power_w
    if given is None:
        return None
    pair = given if isinstance(given, (tuple, list)) else (given, given)
    if len(pair) != 2 or not all(is_number(v) and v >= 0 for v in pair) or pair[0] > pair[1]:
        raise ValueError(f"power_w of {key!r}: watts or (typical, peak): {given!r}")
    return float(pair[0]), float(pair[1])


def _checked(scene):
    """The Enclosure of the scene, refused when it says something impossible."""
    spec = scene.heat
    ids = {part.id for part in scene.instances}
    if not spec.bodies or set(spec.bodies) - ids:
        raise ValueError(f"Enclosure.bodies are IDs of the scene: {spec.bodies!r}")
    low, high = spec.ambient_c
    if not (is_number(low) and is_number(high) and low <= high):
        raise ValueError(f"Enclosure.ambient_c is (lowest, highest): {spec.ambient_c!r}")
    if set(spec.covered) - set(AXES):
        raise ValueError(f"Enclosure.covered holds sides {list(AXES)}: {spec.covered!r}")
    for cooling in (spec.vents, *(spec.options or {}).values()):
        if cooling is not None:
            for name in ("low_cm2", "high_cm2", "fan_m3_h", "height_mm"):
                value = getattr(cooling, name)
                if value is not None:
                    materials.nonnegative(value, name)
    return spec


def _shape(part):
    return part.shape if part.shape is not None else cad.box(*part.bounds)


def _volume_area(part):
    shape = _shape(part)
    return shape.volume, shape.area


def _walls(parts):
    """(thickness m, conductivity, emissivity) of the walls, or why not known."""
    found = [((materials.entry(p.body) or {}).get("thermal") or {}) if p.body else {}
             for p in parts]
    missing = [p.id for p, one in zip(parts, found) if "conductivity_w_mk" not in one]
    if missing:
        return (f"no thermal conductivity of the material of {', '.join(missing)}: give "
                'material_data={"thermal": {"conductivity_w_mk": …, "emissivity": …}}')
    volume, area = map(sum, zip(*map(_volume_area, parts)))
    return (2 * volume / area / 1000,  # a thin shell has two faces of the same area
            min(one["conductivity_w_mk"] for one in found),
            min(one.get("emissivity", 0.9) for one in found))


def enclosure(parts, covered):
    """(Box of the balance or why there is none, the facts of the answer, the
    hull's (points, normals)): outer area and height come from the convex hull
    of the walls."""
    walls = _walls(parts)
    if isinstance(walls, str):
        return walls, None, None
    clouds = [np.asarray((triangles.box(p.bounds) if p.shape is None
                          else triangles.mesh(p.shape)[0]).to_mesh64().vert_properties)[:, :3]
              for p in parts]
    corners, faces, normals = _hull(np.vstack(clouds))
    a, b, c = (corners[faces[:, i]] for i in range(3))
    areas = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
    main = np.argmax(np.abs(normals), axis=1)
    sides = [("+" if n[i] > 0 else "-") + "XYZ"[i] for n, i in zip(normals, main)]
    total = {side: float(areas[[s == side for s in sides]].sum()) * 1e-6 for side in AXES}
    size = np.ptp(corners, axis=0) / 1000
    box = heat.Box({s: 0.0 if s in covered else v for s, v in total.items()}, float(size[2]),
                   float(size[0] * size[1] / (2 * (size[0] + size[1]))), *walls)
    facts = dict(area_cm2={s: round(v * 1e4) for s, v in total.items()},
                 covered=list(covered), height_mm=round(size[2] * 1000),
                 wall_mm=round(walls[0] * 1000, 1), conductivity_w_mk=walls[1])
    volume = float((np.cross(b, c) * a).sum()) / 6
    return box, dict(facts, hull_cm3=round(abs(volume) / 1000)), (a, normals)


def _inside(part, hull):
    points, normals = hull
    return bool((((centroid_of(part) - points) * normals).sum(axis=1) <= 0.01).all())


def _bodies(scene, installed, spec, hull):
    """One record per body that is not a wall: power, size, place."""
    walls = [p for p in scene.instances if p.id in spec.bodies]
    found = []
    for part in scene.instances:
        body = part.body
        if part.id not in installed or body is not None and body.made == "virtual":
            continue
        watts = powers(body, part.id)
        limit = None if body is None else body.max_c
        if limit is not None and not is_number(limit):
            raise ValueError(f"max_c of {part.id!r} is a temperature in °C: {limit!r}")
        wall = part.id in spec.bodies
        one = dict(id=part.id, power=watts, max_c=limit, wall=wall,
                   inside=wall or _inside(part, hull), part=part)
        if watts and watts[1] and not wall:
            shape = _shape(part)
            one.update(area=shape.area * 1e-6,
                       height=max(part.bounds[5] - part.bounds[4], 1.0) / 1000,
                       touches=min(shape.distance_to(_shape(w)) for w in walls) <= TOUCH_MM)
        found.append(one)
    return found


def _rows(cooling, bodies, box, spec, total):
    """{id or 'air': temperatures [low, high] at typical and at peak power}."""
    ends = ((heat.KIND, spec.ambient_c[0]), (heat.HARSH, spec.ambient_c[1]))
    stirred = cooling.stir or bool(cooling.fan_m3_h)
    air, by_walls = [], []
    for level in (0, 1):
        solved = [heat.air_rise(box, total[level], room, end, cooling) for end, room in ends]
        air.append([room + rise for (rise, _), (_, room) in zip(solved, ends)])
        by_walls.append([w for _, w in solved])
    rows = {"air": air}
    for one in bodies:
        if not (one["power"] or one["max_c"] is not None):
            continue
        rows[one["id"]] = []
        for level in (0, 1):
            pair = []
            for (end, room), t_air in zip(ends, air[level]):
                around = t_air if one["inside"] else room
                watts = 0.0 if one["wall"] or not one["power"] else one["power"][level]
                pair.append(around + (heat.part_rise(
                    watts, one["area"], one["height"], around, end, stirred) if watts else 0.0))
            rows[one["id"]].append(pair)
    return rows, by_walls


def verdict(row, limit):
    """By the range from the low end at typical to the high end at peak power."""
    if limit is None:
        return "unknown"
    if row[1][1] <= limit:
        return "within_limit"
    return "exceeded" if row[0][0] > limit else "at_risk"


def _shown(pair):
    return [round(pair[0]), round(pair[1])]


def _options(spec, box):
    """{name: Cooling}: as built first, then what to compare it with."""
    built = spec.vents or Cooling()
    other = spec.options
    if other is None:
        area = max(1.0, round(sum(box.area.values()) * 1e4 / 50))
        opened = dict(low_cm2=area, high_cm2=area)
        other = {"fan_inside": Cooling(stir=True),
                 f"vents_{area:g}cm2": Cooling(**opened),
                 f"fan_{FAN_M3_H:g}m3h": Cooling(fan_m3_h=FAN_M3_H, **opened)}
    if "as_built" in other or "air" in other:
        raise ValueError("Enclosure.options: \"as_built\" and \"air\" are the tool's names")
    return {"as_built": built, **other}


def _limit(rows, limits, spec, level, e):
    """(the warmest the air may be, what sets it, the bodies that are over their
    limit even in air at room temperature) at one load by one end."""
    found, hopeless = [], []
    for key, limit in limits.items():
        if key != "air" and limit is not None:
            allowed = limit - (rows[key][level][e] - rows["air"][level][e])
            (found.append((allowed, key)) if allowed > spec.ambient_c[1]
             else hopeless.append(key))
    if spec.max_air_c is not None:
        (found.append((spec.max_air_c, "max_air_c")) if spec.max_air_c > spec.ambient_c[1]
         else hopeless.append("max_air_c"))
    return (*min(found, default=(None, None)), hopeless)


def _needed(rows, limits, spec, box, total):
    """The reverse question: what openings or fan keep the air within the
    limit on the warmest day; [by the kind end, by the harsh one]."""
    if spec.max_air_c is None and all(v is None for v in limits.values()):
        return []
    out = []
    for level, load in enumerate(("typical", "peak")[:1 + (total[1] > total[0])]):
        ends = [(end, _limit(rows, limits, spec, level, e))
                for e, end in enumerate((heat.KIND, heat.HARSH))]
        row = dict(load=load, air_limit_c=[None if air is None else round(air)
                                           for _, (air, _, _) in ends],
                   set_by=[by for _, (_, by, _) in ends])
        for kind, key in (("vents", "vents_cm2_each"), ("fan", "fan_m3_h")):
            row[key] = [_size(box, total[level], spec.ambient_c[1], air, end, kind)
                        for end, (air, _, _) in ends]
        row["not_helped_by_air"] = ends[1][1][2]
        out.append(row)
    return out


def _size(box, power, room, limit, end, kind):
    if limit is None:
        return "none"
    size = heat.needed(box, power, room, limit - room, end, kind)
    return "too much" if size is None else size


def _minutes(scene_parts, rows, total):
    """The time to 63 % of the rise, from the masses, or why it is not told."""
    masses = [mass_of(p) for p in scene_parts]
    unknown = [p.id for p, m in zip(scene_parts, masses) if isinstance(m, str)]
    if unknown or not total[0]:
        return dict(reason="not told: give mass_g or fill to " + ", ".join(unknown)
                    if unknown else "not told: no power at typical load")
    rise = rows["air"][0]
    return {"minutes": [round(sum(masses) / 1000 * c * kelvin / total[0] / 60)
                        for c, kelvin in zip((800, 1400), rise)],
            "meaning": "63 % of the rise is reached after this long; a peak much "
                       "shorter does not reach the peak column"}


def _notes(spec, bodies, built, limits):
    notes = []
    if spec.vents is None:
        notes.append("as_built is closed: openings are not looked for in the geometry, "
                     "declare them in Enclosure.vents")
    closed = not (spec.vents and (spec.vents.low_cm2 or spec.vents.fan_m3_h))
    if closed and any(verdict(built[k], v) in ("at_risk", "exceeded") for k, v in limits.items()):
        notes.append("A fan inside a closed housing only mixes the air: the heat still "
                     "leaves through the walls. Try openings before a fan.")
    touching = [one["id"] for one in bodies if one.get("touches")]
    if touching:
        notes.append(f"{', '.join(touching)} touch a wall; the heat that goes into it "
                     "directly is not counted, their temperature may be overstated")
    outside = [one["id"] for one in bodies if not one["inside"]]
    if outside:
        notes.append(f"outside the enclosure, not heating its air: {', '.join(outside)}")
    return notes


def answer(scene, state):
    """The whole answer about the enclosure of the scene in one state."""
    spec = _checked(scene)
    walls = [p for p in scene.instances if p.id in spec.bodies]
    box, facts, hull = enclosure(walls, spec.covered)
    if isinstance(box, str):
        return dict(result="unknown", reason=box)
    bodies = _bodies(scene, set(state.installed), spec, hull)
    no_power = [one["id"] for one in bodies
                if one["power"] is None and not one["wall"] and one["part"].body is not None
                and one["part"].body.made == "bought" and not one["part"].body.thread]
    total = [sum(one["power"][i] for one in bodies if one["power"] and one["inside"])
             for i in (0, 1)]
    if not any(one["power"] for one in bodies):
        return dict(result="unknown", no_power=no_power,
                    reason="no body declares power_w: nothing is known about the heat")
    solids = sum(_volume_area(one["part"])[0] for one in bodies if one["inside"])
    facts["free_air_cm3"] = round(max(facts.pop("hull_cm3") - solids / 1000, 0))
    return _answer(scene, spec, box, bodies, total, dict(enclosure=facts, no_power=no_power))


def _answer(scene, spec, box, bodies, total, known):
    options = _options(spec, box)
    solved = {name: _rows(one, bodies, box, spec, total) for name, one in options.items()}
    built = solved["as_built"][0]
    limits = {"air": spec.max_air_c,
              **{one["id"]: one["max_c"] for one in bodies if one["id"] in built}}
    table = []
    for key, limit in limits.items():
        watts = next((one["power"] for one in bodies if one["id"] == key), None)
        table.append(dict(body=key, power_w=list(watts) if watts else None, max_c=limit,
                          **{name: _shown(rows[key][0]) for name, (rows, _) in solved.items()}))
    if total[1] > total[0]:
        for row in table:
            row["as_built_peak"] = _shown(built[row["body"]][1])
    judged = {k: v for k, v in limits.items() if k != "air" or v is not None}
    problems = [dict(body=key, status=verdict(built[key], limit), max_c=limit,
                     typical_c=_shown(built[key][0]), peak_c=_shown(built[key][1]))
                for key, limit in judged.items() if verdict(built[key], limit) != "within_limit"]
    compared = []
    for name, (rows, by_walls) in solved.items():
        states = {key: verdict(rows[key], limit) for key, limit in judged.items()}
        compared.append(dict(
            option=name, air_c=_shown(rows["air"][0]), air_peak_c=_shown(rows["air"][1]),
            by_walls_w=[round(v, 1) for v in by_walls[0]],
            by_air_w=[round(max(total[0] - v, 0), 1) for v in by_walls[0]],
            result=_worst(states.values()),
            **_over(rows, judged)))
    return dict(result=compared[0]["result"], power_w=dict(typical=round(total[0], 2),
                                                          peak=round(total[1], 2)),
                ambient_c=list(spec.ambient_c), problems=problems, options=compared,
                temperatures_c=table, needed=_needed(built, limits, spec, box, total),
                time_constant=_minutes([one["part"] for one in bodies if one["inside"]],
                                       built, total),
                **known, why_ranges=WHY, notes=_notes(spec, bodies, built, limits),
                limitation=LIMITATION)


def _over(rows, judged):
    """The bodies not within their limit: at the typical load, and only at the peak."""
    typical = [k for k, v in judged.items() if v is None or rows[k][0][1] > v]
    return dict(over_at_typical=typical,
                over_only_at_peak=[k for k, v in judged.items()
                                   if k not in typical and rows[k][1][1] > v])


def _worst(found):
    return min(found, key=VERDICTS.index, default="unknown")
