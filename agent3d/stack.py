"""Tolerance chains: do the deviations of several parts add up to a jam or a rattle?

The project names the bodies of the loop in order; the tool finds the flat faces
where neighbours meet, measures each body between them and adds the tolerances up.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math

from . import cad, materials
from .boxes import along
from .checks.probe import overlap, probe

TOUCH_MM, PLAY_MM = 0.02, 0.5  # faces that touch; the widest clearance that is closed
ASSUMED = ("printed", "bought", "reference", "never measured")  # nobody's measurement


class Unknown(Exception):
    """Why a chain has no answer."""


def faces(part, k):
    """{+1 or -1: [(coordinate, face)]}: the flat faces along or against axis k."""
    shape = part.shape if part.shape is not None else cad.box(*part.bounds)
    found = {1: [], -1: []}
    for face in shape.faces():
        if face.geom_type != cad.cad.GeomType.PLANE:
            continue
        normal = tuple(face.normal_at())[k]
        if abs(normal) > 1 - 1e-6:
            found[round(normal)].append((tuple(face.center())[k], face))
    return found


def common(face, other, k):
    """A point of the area that two faces share when seen along the axis, or None."""
    a, b = cad.bounds(face), cad.bounds(other)
    if any(a[2 * i] >= b[2 * i + 1] or b[2 * i] >= a[2 * i + 1] for i in range(3) if i != k):
        return None
    shift = [0.0, 0.0, 0.0]
    shift[k] = a[2 * k] - b[2 * k]
    shared = face.intersect(other.moved(cad.cad.Location(tuple(shift))))
    shared = [one for one in shared or () if getattr(one, "area", 0) > 1e-6]
    return tuple(max(shared, key=lambda one: one.area).center()) if shared else None


def meetings(one, two, k):
    """[(distance, on one, on two, side of one, point)] of facing faces, closest first."""
    found = [(sign * (y - x), x, y, sign, point) for sign in (1, -1)
             for x, face in one[sign] for y, other in two[-sign]
             if sign * (y - x) > -PLAY_MM and (point := common(face, other, k))]
    return sorted(found, key=lambda meeting: abs(meeting[0]))


def _reachable(one, two, distance, direction, seat=()):
    """Refuse bodies that meet before their flat faces do (a rib, a dome, an
    overlap): their link would be measured to the wrong face."""
    stroke = distance - TOUCH_MM
    shared = overlap(one, two, 0.0)
    if seat and stroke > 0:  # the move must not stop on the seat the body is already on
        shape = one.shape if one.shape is not None else cad.box(*one.bounds)
        for face in seat:
            shape -= cad.cad.extrude(face, amount=distance, dir=along(direction, -1.0))
        one = cad.reshaped(one, shape)
    if shared or stroke > 0 and probe(one, two, direction, stroke, 0.0).get("reason") != "no_overlap":
        raise Unknown(f"{one.id} and {two.id}: they meet sooner than their flat faces")


def joint(one, two, sides, k, behind):
    """The meeting of two neighbours of the loop; `behind` is the side to look at
    first, when the gap is between the same two bodies."""
    found = meetings(sides[one.id], sides[two.id], k)
    found = [meeting for meeting in found if meeting[3] == behind] or found
    if not found:
        raise Unknown(f"{one.id} and {two.id} have no flat faces that meet along the axis")
    distance, _, _, sign, _ = found[0]
    if abs(distance) > PLAY_MM:
        raise Unknown(f"{one.id} and {two.id} are {distance:.3g} mm apart: name the body "
                      "between them, or draw them together")
    _reachable(one, two, distance, f"{'+' if sign > 0 else '-'}{'XYZ'[k]}")
    return found[0]


def measure(parts, chain):
    """(links, the gap faces, the closed clearances, a point of the gap). A link
    is (body, length in the direction of the gap, where it begins, ends)."""
    if absent := [name for name in chain.loop if name not in parts]:
        raise Unknown(f"{', '.join(absent)}: not in place in this state")
    sign, k = (-1 if chain.axis[0] == "-" else 1), "XYZ".index(chain.axis[1])
    bodies = [parts[name] for name in chain.loop]
    sides = {part.id: faces(part, k) for part in bodies}
    two, (first, last) = len(bodies) == 2, (chain.loop[0], chain.loop[-1])
    joints = [joint(a, b, sides, k, -sign if two else None) for a, b in zip(bodies, bodies[1:])]
    gaps = [meeting for meeting in meetings(sides[first], sides[last], k)
            if meeting[3] == sign and not (two and meeting[:3] == joints[0][:3])]
    if not gaps:
        raise Unknown(f"no flat face of {last} looks at the {chain.axis} side of {first}")
    distance, start, end, _, point = gaps[0]
    seat = [face for x, face in sides[first][sign]
            if two and joints[0][3] == sign and abs(x - joints[0][1]) <= TOUCH_MM]
    _reachable(bodies[0], bodies[-1], distance, chain.axis, seat)
    entries = [start, *(meeting[2] for meeting in joints)]
    exits = [*(meeting[1] for meeting in joints), end]
    links = [(name, sign * (b - a), a, b) for name, a, b in zip(chain.loop, entries, exits)
             if abs(b - a) > TOUCH_MM]
    at = f"at {chain.axis[1]}="
    gap = dict(side=f"{chain.axis} of {first}", from_face=f"{first} {at}{start:.6g}",
               to_face=f"{last} {at}{end:.6g}")
    moved = [dict(bodies=[a, b], moved_mm=round(one[0], 4))
             for a, b, one in zip(chain.loop, chain.loop[1:], joints) if one[0] > TOUCH_MM]
    return links, gap, moved, point


def tolerance(part, length):
    """(±mm of a length of a body, where it comes from)."""
    body = part.body
    if body is None or body.made is None:
        raise Unknown(f"the tolerance of {part.id} is not known: it has no Body(made=...)")
    if body.size_tol_mm is not None:
        return materials.nonnegative(body.size_tol_mm, "size_tol_mm"), "size_tol_mm"
    if body.made == "printed":
        value, why = materials.DEFAULTS["printed_size_tol_mm"], "printed, assumed"
    elif body.made == "bought":
        listed = materials.PURCHASED.get(body.material)
        value, why = ((listed["tol_mm"], f"{body.material}, reference") if listed else
                      (materials.DEFAULTS["bought_default_mm"], "bought, assumed"))
    elif body.made == "virtual":
        value, why = 0.0, "a declared envelope"
    elif body.it_grade is not None:
        value, why = materials.it_tolerance_mm(length, body.it_grade), "ISO 286 grade"
    elif body.iso2768 is not None:
        value, why = materials.iso2768_tolerance_mm(length, body.iso2768), "ISO 2768 class"
    else:
        raise Unknown(f"the tolerance of {part.id} is not known: machined without "
                      "it_grade or iso2768")
    if not body.measured:
        return value + materials.unmeasured_mm(body.unmeasured_mm), f"{why}, never measured"
    return value, why


def link(part, found, measured, axis):
    """(the row of a link, how far it moves the middle of the range)."""
    mm, start, end = found
    value, why = tolerance(part, abs(mm))
    row = dict(body=part.id, length_mm=round(mm, 4), tol_mm=round(value, 4), source=why,
               span=f"{axis} {start:.6g} to {end:.6g}")
    if measured is None:  # a print nothing compensates comes out smaller
        printed = part.body.made == "printed" and not part.body.compensated
        return row, -mm * ((printed and (materials.entry(part.body) or {}).get("shrink_xy")) or 0)
    real = materials.nonnegative(measured, "measured_mm")
    calliper = materials.DEFAULTS["measured_tol_mm"]
    if abs(real - abs(mm)) > 3 * max(value, calliper):
        raise Unknown(f"measured_mm of {part.id} is {real:g}, its link is {abs(mm):.6g} mm long, "
                      f"from {axis}={start:.6g} to {axis}={end:.6g}: measure that length")
    row.update(tol_mm=calliper, source="measured_mm")
    return row, math.copysign(real, mm) - mm


def judge(chain, centre, rows):
    """(verdict, why, worst-case range, RSS range)."""
    halves = (sum(row["tol_mm"] for row in rows), math.hypot(*(row["tol_mm"] for row in rows)))
    worst, rss = ([round(centre - half, 4) + 0.0, round(centre + half, 4)] for half in halves)
    for result, name, (low, high) in (("exceeded", "the middle", (centre, centre)),
                                      ("at_risk", "RSS", rss),
                                      ("at_risk", "worst case only", worst)):
        found = []
        if chain.at_least_mm is not None and low < chain.at_least_mm - 1e-6:
            found.append(f"down to {low:.3g}, below at_least_mm {chain.at_least_mm:g}")
        if chain.at_most_mm is not None and high > chain.at_most_mm + 1e-6:
            found.append(f"up to {high:.3g}, above at_most_mm {chain.at_most_mm:g}")
        if found:
            return result, f"{name}: {' and '.join(found)}", worst, rss
    return "within_limit", None, worst, rss


def answer(parts, chain):
    """(the record of one chain over the bodies {id: Instance} in place, a point
    of its gap or None)."""
    limits = {k: v for k in ("at_least_mm", "at_most_mm") if (v := getattr(chain, k)) is not None}
    try:
        links, gap, moved, point = measure(parts, chain)
        stray = set(chain.measured_mm) - {name for name, *_ in links}
        if stray:
            raise Unknown(f"measured_mm names what has no length in this loop: {sorted(stray)}")
        found = [link(parts[name], span, chain.measured_mm.get(name), chain.axis[1])
                 for name, *span in links]
    except Unknown as reason:
        return dict(chain=chain.name, result="unknown", why=str(reason), limits=limits), None
    rows, drawn = [row for row, _ in found], sum(mm for _, mm, *_ in links)
    centre = drawn + sum(moves for _, moves in found)
    result, why, worst, rss = judge(chain, centre, rows)
    squares = sum(row["tol_mm"] ** 2 for row in rows) or 1
    for row in rows:
        row["share"] = f"{row['tol_mm'] ** 2 / squares:.0%}"
    open_links = [row for row in rows if row["source"] != "measured_mm" and row["tol_mm"]]
    first = max(open_links, key=lambda row: row["tol_mm"], default={}).get("body")
    assumed = [row["body"] for row in rows if any(word in row["source"] for word in ASSUMED)]
    return dict(chain=chain.name, result=result, why=why, assumed=assumed, gap=gap,
                gap_mm=round(drawn, 4), centre_mm=round(centre, 4), worst_case_mm=worst,
                rss_mm=rss, limits=limits, links=rows, moved=moved, measure_first=first), point
