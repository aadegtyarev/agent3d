"""What `heat` reads from the model: the enclosure and its heat sources, and
the answer about them."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from collections import Counter
from dataclasses import replace
from typing import NamedTuple

import numpy as np
from scipy.optimize import brentq

from . import cad, heat, materials
from .answer import BAD_REQUEST, Refusal
from .boxes import AXES, is_number
from .checks import triangles
from .printing import fill
from .rest import _hull, centroid_of, mass_of
from .scene import FOR_GOOD, Cooling, in_state

TOUCH_MM = 0.5
AIR_SHARE = 0.1
"""the share of the hull's volume that one unpowered body inside may take before the answer says it"""
HULL_EXCESS = 1.3
"""the hull's area over half the walls' surface, above which it is doubted"""
NO_POWER_W = 1e-3
NO_MASS_J_K = 1e-3
"""of a body of no mass between bodies that have one: less is never colder"""
FAN_M3_H = 5.0
"""the default fan to compare with: a 30–40 mm one"""
ENDS = (heat.KIND, heat.HARSH)
MASS_J_PER_KG_K = (800, 1400)
VERDICTS = ("exceeded", "at_risk", "unknown", "within_limit")
"""the worst first"""
LIMITATION = ("Steady heat of one mixed volume of air, handbook coefficients, no flow "
              "simulation; no sun; heat through touching bodies only by the K/W you declare "
              "(Body.sink). A range is not a promise: measure the first print.")
WHY = ["room temperature: ambient_c from its low to its high end",
       "convection: 0.85 to 1.6 of the textbook value outside, 0.8 to 1.55 inside",
       "radiation from hot parts straight to the walls: all of it or 30 %",
       "openings: discharge coefficient 0.6 to 0.75 (the other way for the leak beside a fan's openings), warm air mixed or collected at the top",
       "a fan in openings delivers 50 to 80 % of its free-air rating",
       "a body: 100 or 75 % of its surface, 100 or 50 % of its radiation",
       "Body.sink and surface_cm2: the two ends of a K/W; the fins' area or the box's; "
       "heat into a wall spreads from the largest or the smallest face of the body"]


class Load(NamedTuple):
    """What the air of the enclosure is solved for."""
    box: heat.Box
    total: tuple
    """(typical, peak) W inside"""
    peak_s: float
    """how long the peak lasts; None: for good"""
    mass_kg: float
    """of the walls and what is inside; None: not known"""
    ids: tuple = ()
    """the IDs of the bodies of the declared heat paths"""
    nodes: tuple = ()
    """nodes[end][K/W][level]: their heat.Node list; a second K/W only when a
    path is declared as a range"""
    walls_kg: float = None
    """of the walls alone, what a short peak warms; None: not known"""
    j_k: tuple = ()
    """the heat capacity of each body of ids, J/K; None: its mass is not known"""


def powers(body, key, state_w=None):
    """(typical, peak) watts of a body, or None when neither the state (state_w:
    State.power_w) nor the body declares any."""
    given = (state_w or {}).get(key, None if body is None else body.power_w)
    if given is None:
        return None
    pair = given if isinstance(given, (tuple, list)) else (given, given)
    if len(pair) != 2 or not all(is_number(v) and v >= 0 for v in pair) or pair[0] > pair[1]:
        raise ValueError(f"power_w of {key!r}: watts or (typical, peak): {given!r}")
    return tuple(float(v) if v >= NO_POWER_W else 0.0 for v in pair)


def _checked(scene, state):
    """The Enclosure of the scene, refused when it says something impossible."""
    spec = scene.heat
    ids = {part.id for part in scene.instances}
    installed = set(state.installed)
    if set(state.max_c) - installed:
        raise ValueError(f"State.max_c of bodies that are not installed in {state.name!r}: "
                         f"{', '.join(sorted(set(state.max_c) - installed))}")
    if set(state.power_w) - installed:
        raise ValueError(f"State.power_w of bodies that are not installed in {state.name!r}: "
                         f"{', '.join(sorted(set(state.power_w) - installed))}")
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
    covered = covers(spec.covered)
    if set(covered) - set(AXES) or not all(is_number(v) and 0 < v <= 1 for v in covered.values()) \
            or sum(covered.values()) >= len(AXES):
        raise ValueError(f"Enclosure.covered holds some of the sides {list(AXES)}, not all, "
                         f"whole (a tuple) or by a share above 0 to 1 (a dict): {spec.covered!r}")
    peak = spec.peak_min if state.peak_min is None else state.peak_min
    if peak is not None and peak != FOR_GOOD:
        materials.nonnegative(peak, "peak_min")
    for cooling in (spec.vents, *(spec.options or {}).values()):
        _check_cooling(cooling or Cooling())
    _check_sink_air(scene, spec)
    _check_in_jet(scene, spec)
    return replace(spec, covered=covered, peak_min=peak)


def covers(covered):
    """{side: the share of it that is covered} of Enclosure.covered, a tuple of
    whole sides or that dict."""
    return dict(covered) if isinstance(covered, dict) else dict.fromkeys(covered, 1.0)


def _names(names):
    """Vent names of a slit: a name or a tuple of names, all text."""
    return isinstance(names, str) or isinstance(names, (tuple, list)) and all(
        isinstance(name, str) for name in names)


def _check_cooling(cooling):
    for name in ("low_cm2", "high_cm2", "fan_m3_h", "height_mm", "fan_w", "fan_pa", "fan_leak_cm2"):
        value = getattr(cooling, name)
        for one in value.values() if isinstance(value, dict) else (value,):
            if one is not None:
                materials.nonnegative(one, name)
    if cooling.fan_m3_h and not (cooling.low_cm2 or cooling.high_cm2):
        raise ValueError("Cooling(fan_m3_h=…) blows through openings: give low_cm2 and "
                         "high_cm2; a fan that only moves the air inside is stir=True")
    slot = cooling.slot_mm
    rows = [heat.vents_of(row) for row in (cooling.low_cm2, cooling.high_cm2)]
    both = set(rows[0]) & set(rows[1]) - {""}
    if both:
        raise ValueError(f"Cooling: a vent is in low_cm2 or in high_cm2, not both: {sorted(both)}")
    if any(v <= 0 for row in rows for v in row.values()):
        raise ValueError("Cooling: a named vent of low_cm2 or high_cm2 has an area above zero")
    known = (set(rows[0]) | set(rows[1])) - {""}
    if slot is not None and not all(
            isinstance(slit, (tuple, list)) and len(slit) in (3, 4)
            and all(is_number(v) and v > 0 for v in slit[:3])
            and (len(slit) == 3 or _names(slit[3]) and set(heat.vent_names(slit)) <= known)
            for slit in heat.slits(slot) or (None,)):
        raise ValueError(f"Cooling.slot_mm is (width, gap, length[, vent names]) in mm, or several "
                         f"of them in a tuple; a name is a key of low_cm2 or high_cm2 given "
                         f"as a dict: {slot!r}")
    if cooling.fan_pa is not None and not (cooling.fan_pa and cooling.fan_m3_h):
        raise ValueError("Cooling(fan_pa=…) is above zero and goes with fan_m3_h")
    if cooling.fan_leak_cm2 and cooling.fan_w:
        raise ValueError("Cooling(fan_leak_cm2=…) is a fan outside the housing: its motor "
                         "warms nothing inside, leave fan_w out")
    if cooling.fan_leak_cm2 is not None and not (cooling.fan_leak_cm2 and cooling.fan_pa):
        raise ValueError("Cooling(fan_leak_cm2=…) is above zero and needs fan_pa: the air "
                         "that escapes is the part of the fan's curve the openings leave")
    if cooling.sink_air is not None and not isinstance(cooling.sink_air, dict):
        raise ValueError(f"Cooling.sink_air is {{body ID: K/W}}: {cooling.sink_air!r}")
    for body, k_w in (cooling.sink_air or {}).items():
        _k_w_pair(k_w, f"Cooling.sink_air of {body!r}")


def _check_sink_air(scene, spec):
    """Cooling.sink_air names only bodies of the scene that have sink["air"]."""
    has = {p.id for p in scene.instances if p.body and "air" in (p.body.sink or {})}
    for cooling in (spec.vents, *(spec.options or {}).values()):
        bad = set(cooling and cooling.sink_air or ()) - has
        if bad:
            raise ValueError(f"Cooling.sink_air names bodies without sink[\"air\"]: {sorted(bad)}")


def _check_in_jet(scene, spec):
    """Cooling.in_jet names bodies of the scene (one that the state does not install
    carries nothing there), in a Cooling whose fan blows through, with a cross-section
    above zero."""
    for cooling in (spec.vents, *(spec.options or {}).values()):
        jet = cooling.in_jet if cooling else None
        if jet is None:
            continue
        if not (isinstance(jet, dict) and all(is_number(a) and a > 0 for a in jet.values())):
            raise ValueError(f"Cooling.in_jet is {{body ID: cross-section of the jet, cm²}}: {jet!r}")
        if not cooling.fan_m3_h:
            raise ValueError("Cooling.in_jet is the stream of a fan that blows through "
                             "(fan_m3_h): this Cooling has none")
        unknown = set(jet) - {p.id for p in scene.instances if not _virtual(p)}
        if unknown:
            raise ValueError(f"Cooling.in_jet names bodies that are not bodies of the scene: "
                             f"{sorted(unknown)}")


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
    """covered is {side: share} (see covers). (Box of the balance or why there is none, the facts of the answer, the
    hull's (points, normals), is the hull far larger than the walls): outer
    area and height come from the convex hull of the walls."""
    walls = _walls(parts)
    if isinstance(walls, str):
        return walls, None, None, False
    thickness, k, emissivity, surface = walls
    points, normals, areas, sides, size, volume = _hull_of(parts)
    total = {side: float(areas[sides == side].sum()) for side in AXES}
    box = heat.Box({s: v * (1 - covered.get(s, 0.0)) for s, v in total.items()}, float(size[2]),
                   float(size[0] * size[1] / (2 * (size[0] + size[1]))), thickness, k,
                   emissivity)
    whole = all(v == 1.0 for v in covered.values())
    facts = dict(area_cm2={s: round(v * 1e4) for s, v in total.items()},
                 covered=list(covered) if whole else covered, height_mm=round(size[2] * 1000),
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


def _k_w_pair(value, what):
    """(lowest, highest) K/W of a number or such a pair."""
    pair = tuple(value) if isinstance(value, (tuple, list)) else (value, value)
    if len(pair) != 2 or not all(is_number(v) and v > 0 for v in pair) or pair[0] > pair[1]:
        raise ValueError(f"{what}: K/W above zero or (lowest, highest): {value!r}")
    return pair


def _paths(part, ids):
    """{target: (lowest, highest) K/W} of Body.sink."""
    given = (part.body and part.body.sink) or {}
    paths = {}
    for target, value in given.items():
        if target != "air" and target not in ids or target == part.id:
            raise ValueError(f"sink of {part.id!r} leads to \"air\" or to another real body "
                             f"of the scene: {target!r}")
        paths[target] = _k_w_pair(value, f"sink of {part.id!r}")
    return paths


def _size_of(part):
    """What the balance needs of a body's size: its area by the two ends (that
    of the fins, if declared, against that of the box), length, faces."""
    dims = _sizes(part)
    faces = dims * np.roll(dims, 1) * 1e-6
    area = min(_shape(part).area * 1e-6, 2 * float(faces.sum()))  # a hollow body
    fins = part.body.surface_cm2 if part.body else None
    if fins is not None:
        materials.nonnegative(fins, "surface_cm2")
    areas = (area, area) if not fins else (max(area, fins * 1e-4), min(area, fins * 1e-4))
    # a flat board is as long lying down as on edge
    return dict(areas=areas, length=max(dims[2], sorted(dims)[1], 1.0) / 1000,
                size=float(dims.max()) / 1000,
                faces=(float(faces.max()), float(faces.min())))


def _record(part, spec, hull, others, state, ids):
    """A body: power, limit, place, declared heat paths; for a heated one its
    size and neighbours."""
    body = part.body
    watts = powers(body, part.id, state.power_w)
    limit = state.max_c.get(part.id, None if body is None else body.max_c)
    if limit is not None and not is_number(limit):
        raise ValueError(f"max_c of {part.id!r} is a temperature in °C: {limit!r}")
    wall = part.id in spec.bodies
    one = dict(id=part.id, power=watts, max_c=limit, wall=wall, part=part,
               inside=wall or part.id not in spec.outside and _inside(part, hull),
               paths=_paths(part, ids), max_c_from=state.name if part.id in state.max_c else None)
    if wall and one["paths"]:
        raise ValueError(f"sink of {part.id!r}: a wall of the enclosure has no temperature "
                         "of its own; declare the path on the body that touches it")
    if not wall:
        one.update(_size_of(part))
        grams = mass_of(part)
        one["j_k"] = None if isinstance(grams, str) else grams / 1000 * MASS_J_PER_KG_K[0]
        if watts and watts[1]:
            one["touches"] = _touching(part, others)
    return one


def _virtual(part):
    return bool(part.wire or part.body and part.body.made == "virtual")


def _bodies(scene, state, spec, hull):
    """A record per installed body that is neither virtual nor a wire."""
    installed = [p for p in scene.instances if p.id in state.installed]
    heated = [p.id for p in installed if _virtual(p) and (
        p.id in state.power_w or p.body and (p.body.power_w is not None or p.body.sink))]
    if heated:
        raise ValueError(f"a virtual body or a wire gives off and passes no heat here: "
                         f"{', '.join(heated)}; put power_w and sink on a real body")
    there = [p for p in installed if not _virtual(p)]
    ids = {part.id for part in scene.instances if not _virtual(part)}
    return [_record(part, spec, hull, there, state, ids) for part in there]


def _edges(bodies):
    """(body, target ID or "air", K/W pair) of the paths that are there in this
    state: a target that is not installed leads nowhere."""
    there = {one["id"] for one in bodies} | {"air"}
    found = [(one["id"], target, pair) for one in bodies
             for target, pair in one["paths"].items() if target in there]
    twice = Counter(frozenset(edge[:2]) for edge in found if edge[1] != "air")
    if any(n > 1 for n in twice.values()):
        raise ValueError("sink: one path, declared on both bodies: "
                         + ", ".join(" - ".join(sorted(k)) for k, n in twice.items() if n > 1))
    return found


def _wall(part, walls_parts, spots):
    """What the paths into one wall need of it."""
    found = _walls([part])
    if isinstance(found, str):
        raise ValueError(f"sink: {found}")
    thickness, k, _, surface = found
    bounds = np.array([np.reshape(p.bounds, (3, 2)) for p in walls_parts])
    return dict(kt=thickness * k, area=surface / 2 / spots, own=np.reshape(part.bounds, (3, 2)),
                outer=np.stack([bounds[:, :, 0].min(axis=0), bounds[:, :, 1].max(axis=0)], 1))


def _covered_edge(part, wall, covered):
    """(the radius m of the covered side the spot of `part` is on, the share of
    that side covered), or None. The side: the nearest of those the wall reaches."""
    body, outer = np.reshape(part.bounds, (3, 2)), wall["outer"]
    away = {side: np.abs(body[i] - outer[i][end]).min()
            for i, axis in enumerate("XYZ") for end, side in enumerate(("-" + axis, "+" + axis))
            if abs(wall["own"][i][end] - outer[i][end]) <= TOUCH_MM}
    near = [side for side, d in away.items()
            if d <= min(away.values()) + TOUCH_MM and side in covered]
    if not near:
        return None
    sizes = np.delete(np.diff(outer).ravel(), "XYZ".index(near[0][1])) / 1000
    return math.sqrt(sizes[0] * sizes[1] / math.pi), covered[near[0]]


def _node(one, ids, edges, walls, covered, level, e, kw):
    """The heat.Node of one body at a load, by an end and a K/W."""
    air, links, spots = 0.0, [], []
    for source, target, pair in edges:
        if one["id"] not in (source, target):
            continue
        other = target if source == one["id"] else source
        if other == "air":
            air += 1 / pair[kw]
        elif other in walls:
            wall = walls[other]
            spots.append((pair[kw], math.sqrt(one["faces"][e] / math.pi), wall["kt"],
                          _covered_edge(one["part"], wall, covered), wall["area"]))
        else:
            links.append((ids.index(other), 1 / pair[kw]))
    own = 0.0 if "air" in one["paths"] else one["areas"][e]
    return heat.Node(one["power"][level] if one["power"] else 0.0, own, one["length"],
                     one["inside"], air, tuple(links), tuple(spots), 0.0, one["size"])


def _network(bodies, spec, open_m2):
    """(IDs, nodes[end][K/W][level]) of the bodies that declared heat paths
    join; their records lose the joined bodies from `touches`: that contact is
    counted. The paths into one wall share its area, never more than the open
    area of the enclosure."""
    edges = _edges(bodies)
    records = {one["id"]: one for one in bodies}
    shells = [one["part"] for one in bodies if one["wall"]]
    spots = Counter(end for edge in edges for end in edge[:2]
                    if end in records and records[end]["wall"])
    walls = {key: _wall(records[key]["part"], shells, n) for key, n in spots.items()}
    for key, wall in walls.items():
        wall["area"] = min(wall["area"], open_m2 / spots[key])
    joined = {end for source, target, _ in edges for end in (source, target)}
    ids = tuple(one["id"] for one in bodies if one["id"] in joined and not one["wall"])
    for source, target, _ in edges:
        for a, b in ((source, target), (target, source)):
            if a in records and b in records[a].get("touches", ()):
                records[a]["touches"] = [c for c in records[a]["touches"] if c != b]
    if not ids:
        return (), ()
    given = [_k_w_pair(value, "") for cooling in (spec.vents, *(spec.options or {}).values())
             if cooling for value in (cooling.sink_air or {}).values()]
    kws = range(1 + (any(low != high for _, _, (low, high) in edges)
                     or any(low != high for low, high in given)))
    return ids, tuple(tuple(tuple(
        [_node(records[i], ids, edges, walls, spec.covered, level, e, kw) for i in ids]
        for level in (0, 1)) for kw in kws) for e in (0, 1))


def _time_s(load, rise, power, c):
    """Seconds to 63 % of a rise that `power` holds."""
    return load.mass_kg * c * rise / power


def _kws(load):
    return range(len(load.nodes[0]) if load.ids else 1)


def _pick(end):
    """Of the answers by both K/W: the lower for the kind end, the higher for the
    harsh one."""
    return (min, max)[ENDS.index(end)]


def _jet(cooling, key, end, room):
    """m/s of the air of the fan that blows through, at a body of `cooling.in_jet`
    (the flow the balance counts over the cross-section given); 0 elsewhere."""
    area = (cooling.in_jet or {}).get(key)
    return heat.fan_m3_s(room + heat.ZERO_C, end, cooling)[0] / (area * 1e-4) if area else 0.0


def _sunk(load, nodes, cooling, kw, end, room):
    """The nodes with the K/W to the air that `cooling.sink_air` names, and the
    speed of the jet that `cooling.in_jet` puts them in."""
    named = cooling.sink_air or {}
    return [node._replace(speed=_jet(cooling, i, end, room),
                          **({"air": 1 / _k_w_pair(named[i], "")[kw]} if i in named else {}))
            for i, node in zip(load.ids, nodes)]


def _solved(load, kw, level, rise, room, end, cooling):
    """({id: °C}, W past the air) of the declared heat paths."""
    if not load.ids:
        return {}, 0.0
    temperatures, leak = heat.network(
        load.box, _sunk(load, load.nodes[ENDS.index(end)][kw][level], cooling, kw, end, room),
        rise, room, end, cooling)
    return dict(zip(load.ids, temperatures)), leak


def _air_rise(load, kw, level, room, end, cooling):
    """(the air rise of a load that lasts, W through the walls)."""
    return heat.air_rise(load.box, load.total[level], room, end, cooling,
                         lambda rise: _solved(load, kw, level, rise, room, end, cooling)[1])


def _peak_rise(load, kw, typical, peak, t0_k, end, cooling):
    """The air rise a peak of limited time reaches from the typical one: the
    walls warm, the air and what is inside follow them (heat.peak_rise)."""
    if load.peak_s is None or load.walls_kg is None or peak <= typical:
        return peak
    room = t0_k - heat.ZERO_C
    return heat.peak_rise(load.box, load.total[1], (typical, peak), room, end, cooling,
                          lambda rise: _solved(load, kw, 1, rise, room, end, cooling)[1],
                          load.walls_kg * MASS_J_PER_KG_K[0], load.peak_s)


def _with_fan(load, cooling):
    """The load with the heat of the fan's motor."""
    return load._replace(total=tuple(watts + cooling.fan_w for watts in load.total))


def _air(load, kw, cooling, end, room):
    """((the air rise at typical, at peak load), W through the walls at each)."""
    load = _with_fan(load, cooling)
    solved = [_air_rise(load, kw, level, room, end, cooling) for level in (0, 1)]
    typical, peak = (rise for rise, _ in solved)
    peak = _peak_rise(load, kw, typical, peak, room + heat.ZERO_C, end, cooling)
    return (typical, peak), [walls for _, walls in solved]


def _temperature(one, level, t_air, room, end, stirred, jet):
    around = t_air if one["inside"] else room
    watts = 0.0 if one["wall"] or not one["power"] else one["power"][level]
    if not watts:
        return around
    return around + heat.part_rise(
        watts, one["areas"][ENDS.index(end)], one["length"], around, end, stirred, jet)


def _short(load):
    """Does the peak end? Else every temperature is the steady one."""
    return load.peak_s is not None and load.walls_kg is not None


def _after_peak(load, nodes, j_k, rises, room, end, cooling):
    """°C of bodies when the peak has lasted; nodes: theirs at typical and at
    peak power; rises: the air's at typical load and its bound at the peak. With
    the air at the bound from the start they begin no colder than in truth and
    then warm with their own capacity."""
    typical, peak = nodes
    start = heat.network(load.box, typical, rises[1], room, end, cooling)[0]
    return heat.after(load.box, peak, start, [c or NO_MASS_J_K for c in j_k], rises, room, end,
                      cooling, load.peak_s)


def _alone(one, end, jet):
    """The nodes of a body of no declared path, at typical and at peak power."""
    return [(heat.Node(watts, one["areas"][ENDS.index(end)], one["length"], one["inside"],
                       0.0, (), (), *(jet or (0.0, 0.0))),) for watts in one["power"]]


def _one_end(cooling, bodies, load, end, room, kw):
    """({'air' or id: [°C at typical, at peak]}, W through the walls at typical)."""
    stirred = heat.stirs(cooling)
    rises, walls = _air(load, kw, cooling, end, room)
    air = [room + rise for rise in rises]
    paths = [_solved(load, kw, level, rises[level], room, end, cooling)[0] for level in (0, 1)]
    if _short(load) and any(load.j_k):
        nodes = [_sunk(load, level, cooling, kw, end, room)
                 for level in load.nodes[ENDS.index(end)][kw]]
        paths[1] = dict(zip(load.ids, _after_peak(load, nodes, load.j_k, rises, room, end,
                                                  cooling)))
    found = {"air": air}
    for one in bodies:
        key = one["id"]
        speed = _jet(cooling, key, end, room)
        jet = (speed, one["size"]) if speed and not one["wall"] else ()
        if one["power"] and one["power"][1] or one["max_c"] is not None:
            found[key] = [paths[level][key] if key in load.ids
                          else _temperature(one, level, air[level], room, end, stirred, jet)
                          for level in (0, 1)]
            if _short(load) and key not in load.ids and one["power"] and not one["wall"] \
                    and one["j_k"] and one["power"][1] > one["power"][0]:
                found[key][1], = _after_peak(load, _alone(one, end, jet), [one["j_k"]], rises,
                                             room, end, cooling)
    return found, walls[0]


def _rows(cooling, bodies, load, spec):
    """({id or 'air': [[low, high] at typical, [low, high] at peak]}, W through
    the walls at typical by both ends)."""
    ends = []
    for end, room in zip(ENDS, spec.ambient_c):
        found = [_one_end(cooling, bodies, load, end, room, kw) for kw in _kws(load)]
        rows = {key: [_pick(end)(one[key][level] for one, _ in found) for level in (0, 1)]
                for key in found[0][0]}
        ends.append((rows, _pick(end)(walls for _, walls in found)))
    return ({key: [[rows[key][level] for rows, _ in ends] for level in (0, 1)]
             for key in ends[0][0]}, [walls for _, walls in ends])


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


def _fan(cooling, spec):
    """The flow the balance counts and what the openings ask for it, by both
    ends: to hold against the fan's curve."""
    if not cooling.fan_m3_h:
        return {}
    found = [heat.fan_m3_s(room + heat.ZERO_C, end, cooling)
             for end, room in zip(ENDS, spec.ambient_c)]
    shown = dict(fan_flow_m3_h=[round(flow * 3600, 1) for flow, _ in found],
                 openings_pa=[round(pa, 1) for _, pa in found])
    if cooling.fan_leak_cm2:
        shown["fan_total_m3_h"] = [
            round(end.fan * heat.fan_split(room + heat.ZERO_C, end, cooling)[0] * 3600, 1)
            for end, room in zip(ENDS, spec.ambient_c)]
    return shown


def _options(spec, box):
    """{name: Cooling}: as built first, then what to compare it with."""
    other = spec.options
    if other is None:
        area = _opening_cm2(box)
        built = spec.vents or Cooling()
        opened = dict(low_cm2=area, high_cm2=area, slot_mm=heat.unnamed(built.slot_mm))
        # a declared pressure or motor is of the declared fan, with its flow
        flow = built.fan_m3_h if built.fan_m3_h and (built.fan_pa or built.fan_w) else FAN_M3_H
        other = {"fan_inside": Cooling(stir=True),
                 f"vents_{area:g}cm2": Cooling(**opened),
                 f"fan_{flow:g}m3h": Cooling(fan_m3_h=flow, fan_pa=built.fan_pa,
                                             fan_w=built.fan_w,
                                             fan_leak_cm2=built.fan_leak_cm2, **opened)}
    if "as_built" in other or "air" in other:
        raise ValueError("Enclosure.options: \"as_built\" and \"air\" are the tool's names")
    return {"as_built": spec.vents or Cooling(), **other}


def _air_at_limit(load, key, limit, level, room, end, cooling):
    """The air °C at which a body of the declared paths reaches its limit: it
    does not follow the air one to one. None: no air reaches it."""
    def reaches(kw):
        def excess(rise):
            return _solved(load, kw, level, rise, room, end, cooling)[0][key] - limit

        if excess(2000.0) <= 0:
            return math.inf
        return room + (brentq(excess, 0.0, 2000.0, xtol=0.05) if excess(0.0) < 0 else 0.0)

    # the kind end has the lower temperature of both K/W, so the higher air
    found = (max, min)[ENDS.index(end)](reaches(kw) for kw in _kws(load))
    return None if found == math.inf else found


def _limit(rows, limits, spec, level, e, through):
    """(the warmest the air may be, what sets it, the bodies that are over their
    limit even in air at room temperature) at one load by one end."""
    found, hopeless = [], []
    allowed = [(through[key] if key in through
                else limit - (rows[key][level][e] - rows["air"][level][e]), key)
               for key, limit in limits.items() if key != "air" and limit is not None]
    if spec.max_air_c is not None:
        allowed.append((spec.max_air_c, "max_air_c"))
    for air, key in allowed:
        if air is None:
            continue
        (found.append((air, key)) if air > spec.ambient_c[1] else hopeless.append(key))
    return (*min(found, default=(None, None)), hopeless)


def _ways(box, spec):
    """way -> (Cooling of a size, the largest size tried). The slot of the
    product stays, and for a fan its declared pressure and motor."""
    area, built = _opening_cm2(box), spec.vents or Cooling()
    return {"vents_cm2_each": (lambda s: Cooling(low_cm2=s, high_cm2=s, slot_mm=heat.unnamed(built.slot_mm)),
                               sum(box.area.values()) * 1e3),  # a tenth of the area
            "fan_m3_h": (lambda s: Cooling(low_cm2=area, high_cm2=area, fan_m3_h=s,
                                           slot_mm=heat.unnamed(built.slot_mm), fan_pa=built.fan_pa,
                                           fan_w=built.fan_w,
                                           fan_leak_cm2=built.fan_leak_cm2), 200.0)}


def _size(load, level, limit, room, end, cooling_of, largest):
    """The size that keeps the air at the load under `limit`, or why none."""
    if limit is None:
        return "none"

    def excess(size):
        rises = (_air(load, kw, cooling_of(size), end, room)[0][level] for kw in _kws(load))
        return _pick(end)(rises) - (limit - room)

    found = heat.smallest(excess, largest)
    return "too much" if found is None else found


def _reference(way, cooling_of):
    """The cooling at which the rises of the bodies over the air are taken."""
    return cooling_of(FAN_M3_H if way == "fan_m3_h" else 1.0)


def _need(load, level, way, rows, limits, spec):
    """One row of `needed`: by the kind end, then by the harsh one."""
    cooling_of, largest = _ways(load.box, spec)[way]
    room, cooling = spec.ambient_c[1], _reference(way, cooling_of)
    through = [{key: _air_at_limit(load, key, limits[key], level, room, end, cooling)
                for key in load.ids if limits.get(key) is not None} for end in ENDS]
    ends = [(end, _limit(rows, limits, spec, level, e, through[e]))
            for e, end in enumerate(ENDS)]
    sizes = [_size(load, level, air, room, end, cooling_of, largest) for end, (air, _, _) in ends]
    return dict(load=("typical", "peak")[level], way=way,
                air_limit_c=[None if air is None else round(air) for _, (air, _, _) in ends],
                set_by=[by for _, (_, by, _) in ends], size=sizes,
                not_helped=ends[1][1][2], **_fan_must_give(sizes, way, cooling_of, room))


def _fan_must_give(sizes, way, cooling_of, room):
    """The pressure a needed fan has to give at the flow counted for its size."""
    if way != "fan_m3_h":
        return {}
    return dict(openings_pa=[
        None if isinstance(size, str) else
        round(heat.fan_m3_s(room + heat.ZERO_C, end, cooling_of(size))[1], 1)
        for end, size in zip(ENDS, sizes)])


def _needed(load, bodies, limits, spec):
    """The reverse question: what openings or fan keep the air within the
    limit on the warmest day. Each way has its own bodies' rises: a fan also
    stirs the air around them."""
    if spec.max_air_c is None and all(v is None for v in limits.values()):
        return []
    rows = {way: _rows(_reference(way, cooling_of), bodies, load, spec)[0]
            for way, (cooling_of, _) in _ways(load.box, spec).items()}
    return [_need(load, level, way, rows[way], limits, spec)
            for level in range(1 + (load.total[1] > load.total[0])) for way in rows]


def _mass(bodies, joined):
    """(kg of the walls and what is inside, None) or (None, why not known). The
    bodies of the declared paths are left out: how warm they are is not known."""
    masses = {one["id"]: mass_of(one["part"]) for one in bodies
              if one["inside"] and one["id"] not in joined}
    unknown = [f"{key}: {why}" for key, why in masses.items() if isinstance(why, str)]
    if unknown:
        return None, "; ".join(unknown)
    return sum(masses.values()) / 1000, None


def _minutes(load, rows, why, rooms):
    """The time to 63 % of the rise, or why it is not told."""
    if why or not load.total[0]:
        return dict(reason=f"not told: {why or 'no power at typical load'}")
    rise = rows["air"][0]
    short = ("; bodies joined by sink are left out of the mass, so it takes at least this long"
             if load.ids else "")
    return {"minutes": [round(_time_s(load, t_air - room, load.total[0], c) / 60)
                        for t_air, room, c in zip(rise, rooms, MASS_J_PER_KG_K)],
            "meaning": "63 % of the rise is reached after this long" + short}


def _peak_note(load, spec):
    if load.total[1] <= load.total[0]:
        return None
    if load.peak_s is None:
        if spec.peak_min == FOR_GOOD:  # said on purpose
            return None
        return ("the peak is taken as lasting for good; Enclosure.peak_min or State.peak_min "
                "says how long it lasts")
    if load.walls_kg is None:
        return ("peak_min is not used, the peak is taken as lasting: the walls have no "
                "mass, see time_constant")
    return (f"air_peak_c and the peak temperatures: what a peak of {load.peak_s / 60:g} min "
            "reaches from the typical state; a body with a mass warms with it")


def _takes_air(bodies, hull_cm3):
    """{ID: cm³} of the bodies inside the hull that give no heat and are each a
    tenth of it or more: a station or a stand that was not named in outside. One
    body at a time: of several small ones the sum of what gives no heat is too
    much like any robot's own parts to say anything."""
    sizes = {one["id"]: _shape(one["part"]).volume / 1000 for one in bodies
             if one["inside"] and not one["wall"] and not any(one["power"] or ())}
    return {key: round(size) for key, size in sizes.items() if size >= AIR_SHARE * hull_cm3}


def _notes(spec, bodies, load, over_built, doubtful_hull, takes):
    built = spec.vents or Cooling()
    notes = [_peak_note(load, spec)]
    if takes:
        notes.append("bodies that give no heat take much of the air inside the hull of the walls "
                     f"(cm³): {', '.join(f'{key} {size}' for key, size in takes.items())}; if one "
                     "stands outside the housing (a station, a table), name it in "
                     "Enclosure.outside")
    heavy = [one["id"] for one in bodies if _short(load) and not one["wall"] and one["power"]
             and one["power"][1] > one["power"][0] and not one["j_k"]]
    if heavy:
        notes.append("no mass, so at the peak these are taken as warmed through at once "
                     f"(give mass_g): {', '.join(heavy)}")
    if built.fan_m3_h and built.fan_pa is None:
        notes.append("the fan's flow does not fall with the resistance of the openings: "
                     "hold openings_pa of the options against its curve, and give fan_pa "
                     "or the flow at that pressure as fan_m3_h")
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
                     "than said (an upper estimate, by how much is not known without "
                     "Body.sink) and are never `exceeded` (body (what it touches)): "
                     + "; ".join(touching))
    outside = [one["id"] for one in bodies if not one["inside"]]
    if outside:
        notes.append(f"outside the enclosure, not heating its air: {', '.join(outside)}")
    return [note for note in notes if note]


def _within(bodies, no_power):
    """{body: its components that have no power}: what a board does not draw,
    and what is merged into a body that got none."""
    found = {}
    for one in bodies:
        body = one["part"].body
        if body is None:
            continue
        merged = body.components if one["id"] in no_power else None
        if refs := [*(body.undrawn or ()), *(merged or ())]:
            found[one["id"]] = refs
    return found


def answer(scene, state):
    """The whole answer about the enclosure of the scene in one state."""
    scene = in_state(scene, state)
    spec = _checked(scene, state)
    walls = [p for p in scene.instances if p.id in spec.bodies]
    box, facts, hull, doubtful = enclosure(walls, spec.covered)
    if isinstance(box, str):
        return dict(result="unknown", reason=box)
    bodies = _bodies(scene, state, spec, hull)
    no_power = [one["id"] for one in bodies
                if one["power"] is None and not one["wall"] and one["part"].body is not None
                and one["part"].body.made == "bought" and not one["part"].body.thread]
    within = _within(bodies, no_power)
    unpowered = dict(no_power=no_power, **({"no_power_within": within} if within else {}))
    if not any(one["power"] for one in bodies):
        return dict(result="unknown", **unpowered,
                    reason="no body declares power_w: nothing is known about the heat")
    total = tuple(sum(one["power"][i] for one in bodies if one["power"] and one["inside"])
                  for i in (0, 1))
    solids = sum(_shape(one["part"]).volume for one in bodies if one["inside"])
    hull_cm3 = facts.pop("hull_cm3")
    facts["free_air_cm3"] = round(max(hull_cm3 - solids / 1000, 0))
    if takes := _takes_air(bodies, hull_cm3):
        facts["unpowered_in_air_cm3"] = takes
    ids, nodes = _network(bodies, spec, sum(box.area.values()))
    mass, why = _mass(bodies, ids)
    peak_s = None if spec.peak_min in (None, FOR_GOOD) else spec.peak_min * 60
    walls_kg = _mass([one for one in bodies if one["wall"]], ())[0]
    j_k = {one["id"]: one.get("j_k") for one in bodies}
    load = Load(box, total, peak_s, mass, ids, nodes, walls_kg, tuple(j_k[i] for i in ids))
    return _answer(spec, load, bodies, why, doubtful,
                   dict(enclosure=facts, **unpowered,
                        **fill.note([one["part"] for one in bodies if one["inside"]])))


def _limits(spec, bodies, rows):
    """{'air' or ID: (max_c, what it touches)} of the rows of the answer."""
    return {"air": (spec.max_air_c, ()),
            **{one["id"]: (one["max_c"], one.get("touches", ()))
               for one in bodies if one["id"] in rows}}


def _table(bodies, limits, solved, peaked):
    """A row per body: a column per option, at typical load."""
    watts = {one["id"]: list(one["power"]) for one in bodies if one["power"]}
    limit_from = {one["id"]: one["max_c_from"] for one in bodies}
    table = []
    for key, (limit, _) in limits.items():
        row = dict(body=key, power_w=watts.get(key), max_c=limit,
                   **{name: _shown(rows[key][0]) for name, (rows, _) in solved.items()})
        if limit_from.get(key):
            row["max_c_from"] = f"state {limit_from[key]}"
        if peaked:
            row["as_built_peak"] = _shown(solved["as_built"][0][key][1])
        table.append(row)
    return table


def _compared(name, rows, by_walls, judged, total):
    """The row of one option."""
    states = [verdict(rows[key], limit, touches) for key, (limit, touches) in judged.items()]
    return dict(option=name, air_c=_shown(rows["air"][0]), air_peak_c=_shown(rows["air"][1]),
                by_walls_w=[round(v, 1) + 0.0 for v in by_walls],
                by_air_w=[round(max(total[0] - v, 0), 1) for v in by_walls],
                result=_worst(states), **_over(rows, judged))


def _problems(rows, judged):
    return [dict(body=key, status=verdict(rows[key], limit, touches), max_c=limit,
                 typical_c=_shown(rows[key][0]), peak_c=_shown(rows[key][1]))
            for key, (limit, touches) in judged.items()
            if verdict(rows[key], limit, touches) != "within_limit"]


def _answer(spec, load, bodies, why_no_mass, doubtful, known):
    options = _options(spec, load.box)
    solved = {name: _rows(one, bodies, load, spec) for name, one in options.items()}
    built = solved["as_built"][0]
    limits = _limits(spec, bodies, built)
    judged = {k: v for k, v in limits.items() if k != "air" or v[0] is not None}
    compared = [{**_compared(name, *one, judged, _with_fan(load, options[name]).total),
                 **_fan(options[name], spec)} for name, one in solved.items()]
    over = compared[0]["over_at_typical"] or compared[0]["over_only_at_peak"]
    load_built = _with_fan(load, options["as_built"])
    return dict(
        result=compared[0]["result"],
        power_w=dict(typical=round(load.total[0], 2), peak=round(load.total[1], 2)),
        ambient_c=list(spec.ambient_c), problems=_problems(built, judged), options=compared,
        temperatures_c=_table(bodies, limits, solved, load.total[1] > load.total[0]),
        needed=_needed(load, bodies, {k: v[0] for k, v in limits.items()}, spec),
        time_constant=_minutes(load_built, built, why_no_mass, spec.ambient_c), **known, why_ranges=WHY,
        notes=_notes(spec, bodies, load, over, doubtful, known["enclosure"].get("unpowered_in_air_cm3")),
        limitation=LIMITATION)


def _over(rows, judged):
    """The bodies not within their limit: at the typical load, and only at the peak."""
    typical = [k for k, (v, _) in judged.items() if v is None or rows[k][0][1] > v]
    return dict(over_at_typical=typical,
                over_only_at_peak=[k for k, (v, _) in judged.items()
                                   if k not in typical and rows[k][1][1] > v])


def _worst(found):
    return min(found, key=VERDICTS.index, default="unknown")
