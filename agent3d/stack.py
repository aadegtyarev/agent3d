"""Tolerance chains: do the deviations of several parts add up to a jam or a rattle?

The loop of a chain is found on the solids: two bodies touch along the axis
when flat faces of them that look at each other lie in one plane and overlap.
Each body of the path gives one link, the signed distance between the face
where the path enters it and the face where it leaves; the links add up to the
gap between the two ends.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from collections import Counter
from itertools import islice, permutations

import networkx

from . import cad, materials

TOUCH_MM = 0.01
"""faces this close lie in one plane"""
BODIES_IN_LOOP = 12
PATHS = 20000
"""the longest path and the most paths looked at before giving up"""


class Unknown(Exception):
    """Why a chain has no answer."""


def faces(part, k):
    """{+1 or -1: [(coordinate, face)]}: the flat faces of a body that look along
    the axis number k or against it."""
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


def contacts(sides, k):
    """The graph of touching bodies: an edge per pair and plane."""
    graph = networkx.MultiGraph()
    graph.add_nodes_from(sides)
    for u, v in permutations(sides, 2):
        for x, face in sides[u][1]:
            for y, other in sides[v][-1]:
                if abs(x - y) <= TOUCH_MM and common(face, other, k):
                    graph.add_edge(u, v, key=round(x, 2), at={u: x, v: y})
    return graph


def nearest(side, others, sign, k):
    """(distance, coordinate, other body, its coordinate, point) of the closest
    pair of faces that look at each other, from `side` in the direction sign."""
    found = None
    for x, face in side[sign]:
        for name, their in others.items():
            for y, other in their[-sign]:
                distance = sign * (y - x)
                if distance >= -TOUCH_MM and (found is None or distance < found[0]):
                    point = common(face, other, k)
                    if point:
                        found = (distance, x, name, y, point)
    return found


def ends(sides, a, b, k):
    """(sign from a to b, coordinate of the face of a, of b, a point of the gap).
    An open gap counts before faces that touch: a body that lies on the floor of
    a box is asked about the roof."""
    found = [(*one, sign) for sign in (1, -1)
             if (one := nearest(sides[a], {b: sides[b]}, sign, k))]
    if not found:
        raise Unknown(f"no flat faces of {a} and {b} look at each other along the axis")
    _, x, _, y, point, sign = min(found, key=lambda one: (one[0] <= TOUCH_MM, one[0]))
    return sign, x, y, point


def seat(graph, sides, name, other, sign, k):
    """A body that touches nothing is pushed away from the gap until it meets
    the other end: the gap is then its whole play, the two sides together.
    Returns how far, mm, or None."""
    found = nearest(sides[name], {other: sides[other]}, -sign, k)
    if not found:
        return None
    distance, x, _, y, _ = found
    graph.add_edge(name, other, key=round(x, 2), at={name: x, other: y})
    return distance


def _links(graph, path, b, xa, xb):
    """[(body, signed length)] of one path of the graph."""
    links, entry = [], xa
    for u, v, key in path:
        at = graph[u][v][key]["at"]
        links.append((u, at[u] - entry))
        entry = at[v]
    return [*links, (b, xb - entry)]


def loops(graph, a, b, xa, xb, through):
    """The different loops from a to b: each a list of links that are not zero.
    Paths that go through the same lengths of the same bodies are one loop."""
    paths = list(islice(networkx.all_simple_edge_paths(graph, a, b, BODIES_IN_LOOP), PATHS))
    found = {}
    for path in sorted(paths, key=len):
        if through is not None and {u for u, _, _ in path[1:]} != set(through):
            continue
        links = [(name, mm) for name, mm in _links(graph, path, b, xa, xb)
                 if abs(mm) > TOUCH_MM]
        found.setdefault(frozenset(Counter((n, round(mm, 2)) for n, mm in links).items()), links)
    if len(paths) == PATHS and through is None:
        raise Unknown("too many paths of touching bodies: name the links with through=")
    return list(found.values())


def _no_loop(graph, a, b, through):
    touching = "; ".join(f"{name} touches {', '.join(sorted(graph[name])) or 'nothing'}"
                         for name in (a, b))
    asked = f" through {', '.join(through)}" if through else ""
    return f"no loop of touching faces from {a} to {b}{asked} along the axis; {touching}"


def loop(parts, chain):
    """(links, drawn gap, point of the gap, seated) of a chain among the bodies."""
    k = "XYZ".index(chain.axis[-1])
    a, b = chain.between
    for name in (*chain.between, *(chain.through or ())):
        if name not in parts:
            raise Unknown(f"{name} is not in place in this state")
    sides = {name: faces(part, k) for name, part in parts.items()}
    sign, xa, xb, point = ends(sides, a, b, k)
    graph = contacts(sides, k)
    for key, edge in list(graph.get_edge_data(a, b, default={}).items()):
        if abs(edge["at"][a] - xa) <= TOUCH_MM and abs(edge["at"][b] - xb) <= TOUCH_MM:
            graph.remove_edge(a, b, key)  # the gap itself, when it is closed
    seated = []
    for name, other, toward in ((a, b, sign), (b, a, -sign)):
        if not graph[name]:
            moved = seat(graph, sides, name, other, toward, k)
            if moved is not None:
                seated.append(dict(body=name, moved_mm=round(moved, 4)))
    found = loops(graph, a, b, xa, xb, chain.through)
    if not found:
        raise Unknown(_no_loop(graph, a, b, chain.through))
    if len(found) > 1:
        ways = "; ".join(" + ".join(dict.fromkeys(n for n, _ in links)) for links in found[:4])
        raise Unknown(f"{len(found)} different loops ({ways}): name the links between the "
                      "ends with through=")
    links = [(name, sign * mm) for name, mm in found[0]]
    return links, sum(mm for _, mm in links), point, seated


def _made_tolerance(body, length):
    """(± of a length of a body, where it comes from); None when not known."""
    if body.made == "printed":
        return materials.DEFAULTS["printed_size_tol_mm"], "printed, assumed"
    if body.made == "bought":
        listed = materials.PURCHASED.get(body.material)
        if listed:
            return listed["tol_mm"], f"{body.material}, reference"
        return materials.DEFAULTS["bought_default_mm"], "bought, assumed"
    if body.made == "virtual":
        return 0.0, "a declared envelope"
    if body.it_grade is not None:
        return materials.it_tolerance_mm(length, body.it_grade), "ISO 286 grade"
    if body.iso2768 is not None:
        return materials.iso2768_tolerance_mm(length, body.iso2768), "ISO 2768 class"
    return None, "machined without it_grade or iso2768"


def tolerance(part, length):
    """(±mm of a length of a body, where it comes from)."""
    body = part.body
    if body is None or body.made is None:
        raise Unknown(f"the tolerance of {part.id} is not known: it has no Body(made=...)")
    if body.size_tol_mm is not None:
        return materials.nonnegative(body.size_tol_mm, "size_tol_mm"), "size_tol_mm"
    value, why = _made_tolerance(body, length)
    if value is None:
        raise Unknown(f"the tolerance of {part.id} is not known: {why}")
    if not body.measured:
        return value + materials.unmeasured_mm(body.unmeasured_mm), f"{why}, never measured"
    return value, why


def _shrink(body):
    """The share by which a print comes out smaller, when nothing makes up for it."""
    if body.made != "printed" or body.compensated:
        return 0.0
    return (materials.entry(body) or {}).get("shrink_xy") or 0.0


def link(part, mm, measured):
    """(the row of a link, how far it moves the middle of the range)."""
    if measured is not None:
        real = math.copysign(materials.nonnegative(measured, "measured_mm"), mm)
        row = dict(body=part.id, length_mm=mm, tol_mm=materials.DEFAULTS["measured_tol_mm"],
                   source="measured_mm")
        return row, real - mm
    value, why = tolerance(part, abs(mm))
    return dict(body=part.id, length_mm=mm, tol_mm=value, source=why), -_shrink(part.body) * mm


def _outside(chain, low, high):
    """What of the limits a range crosses."""
    found = []
    if chain.at_least_mm is not None and low < chain.at_least_mm - 1e-6:
        found.append(f"down to {low:.3g}, below at_least_mm {chain.at_least_mm:g}")
    if chain.at_most_mm is not None and high > chain.at_most_mm + 1e-6:
        found.append(f"up to {high:.3g}, above at_most_mm {chain.at_most_mm:g}")
    return " and ".join(found)


def judge(chain, centre, rows):
    """(verdict, why, worst-case range, RSS range)."""
    worst = sum(row["tol_mm"] for row in rows)
    rss = math.hypot(*(row["tol_mm"] for row in rows))
    ranges = [[round(centre - half, 4), round(centre + half, 4)] for half in (worst, rss)]
    for result, name, (low, high) in (("exceeded", "RSS", ranges[1]),
                                      ("at_risk", "worst case", ranges[0])):
        why = _outside(chain, low, high)
        if why:
            return result, f"{name}: {why}", *ranges
    return "within_limit", None, *ranges


def answer(parts, chain):
    """The record of one chain over the bodies {id: Instance} that are in place."""
    limits = {key: value for key in ("at_least_mm", "at_most_mm")
              if (value := getattr(chain, key)) is not None}
    try:
        links, gap, point, seated = loop(parts, chain)
        stray = set(chain.measured_mm) - {name for name, _ in links}
        if stray:
            raise Unknown(f"measured_mm names what is no link of this loop: {sorted(stray)}")
        found = [link(parts[name], mm, chain.measured_mm.get(name)) for name, mm in links]
    except Unknown as reason:
        return dict(chain=chain.name, result="unknown", why=str(reason), limits=limits), None
    rows = [row for row, _ in found]
    shift = sum(moves for _, moves in found)
    result, why, worst, rss = judge(chain, gap + shift, rows)
    squares = sum(row["tol_mm"] ** 2 for row in rows) or 1
    for row in rows:
        row.update(length_mm=round(row["length_mm"], 4), tol_mm=round(row["tol_mm"], 4),
                   share=f"{row['tol_mm'] ** 2 / squares:.0%}")
    open_links = [row for row in rows if row["source"] != "measured_mm" and row["tol_mm"]]
    first = max(open_links, key=lambda row: row["tol_mm"])["body"] if open_links else None
    return dict(chain=chain.name, result=result, why=why, axis=chain.axis[-1],
                between=list(chain.between), limits=limits, gap_mm=round(gap, 4),
                centre_mm=round(gap + shift, 4), worst_case_mm=worst, rss_mm=rss,
                links=rows, measure_first=first, seated=seated), point
