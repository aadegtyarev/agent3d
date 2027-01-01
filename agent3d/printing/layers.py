"""A body cut into level layers, as a slicer sees it: thin walls, narrow gaps
and what has nothing under it. Offsets of the layers are Clipper2's, through
Manifold's CrossSection."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math

import manifold3d
import numpy as np

STEP_MM, MOST_LAYERS = 0.25, 400
"""the distance between layers looked at; a part above 100 mm gets wider ones"""
TRIM_MM = 0.005
"""how much narrower than the limit must be: a wall of the limit itself passes"""
PERSIST_MM = 1.0
"""a narrow place lower than this is the tip of a chamfer, a fillet or a ball"""
LOOK_DOWN_MM = 1.0
SLOPE_MARGIN_DEG = 2.5
"""a slope this much past the printer's angle is an overhang"""
BRIDGE_MM = 10.0
"""a bridge shorter than this is not reported"""
FREE_END = 2.2
"""a narrow piece with an area of this many squares of its width is a leg, not
what rounding leaves at a corner of 25 degrees or more"""
_ROUND = 64


def cut(solid):
    """(heights, step, cross-sections) of a solid that stands on z = 0."""
    height = solid.bounding_box()[5]
    step = max(STEP_MM, height / MOST_LAYERS)
    heights = np.arange(step / 2, height, step)
    return heights, step, [solid.slice(float(z)) for z in heights]


def _grown(section, mm, join=manifold3d.JoinType.Round):
    return section.offset(mm, join, 2.0, _ROUND)


def _bisected(too_small, high):
    """The value from which too_small(value) is no longer true, to 1/500 of high."""
    low = 0.0
    for _ in range(9):
        middle = (low + high) / 2
        low, high = (middle, high) if too_small(middle) else (low, middle)
    return high


def signed(ring):
    x, y = np.asarray(ring).T
    return float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2


def _place(piece, section, z):
    """A point of the surface at the piece: the middle of its longest edge whose ends are both corners
    of the section (its other edges are contours grown from the layer below, inside the material);
    the middle of a ring would be in the air."""
    corners = {tuple(np.round(corner, 6)) for ring in section.to_polygons() for corner in ring}
    ring = max(piece.to_polygons(), key=signed)
    edges = [(a, b) for a, b in zip(ring, np.roll(ring, -1, axis=0))
             if tuple(np.round(a, 6)) in corners and tuple(np.round(b, 6)) in corners]
    a, b = max(edges, key=lambda edge: np.hypot(*(edge[1] - edge[0])), default=(ring[0], ring[0]))
    x, y = (a + b) / 2
    return (float(x), float(y), float(z))


def _diagonal(piece):
    x0, y0, x1, y1 = piece.bounds()
    return math.hypot(x1 - x0, y1 - y0)


def _widest(piece, limit):
    """The diameter of the largest circle inside, up to the limit."""
    return 2 * _bisected(lambda r: not _grown(piece, -r).is_empty(), limit / 2)


def _residue(section, width, kind):
    """What of the material (or of the air) is narrower than the width."""
    radius = width / 2 - TRIM_MM
    if kind == "thin_wall":
        return section - _grown(_grown(section, -radius), radius)
    return _grown(_grown(section, radius), -radius) - section


def _parts(section, limit):
    return sum(one.area() > limit ** 2 for one in section.decompose())


def _is_wall(piece, section, limit):
    """A wall, a free leg or a neck, not what rounding takes off a sharp corner."""
    area = piece.area()
    if area > limit ** 2:
        return True
    if area <= 0.05:
        return False  # most pieces, and measuring them takes the longest
    # Or a neck: without it the section falls apart.
    return (area > FREE_END * _widest(piece, limit) ** 2 > 0.05
            or _parts(section - _grown(piece, 0.02), limit) > _parts(section, limit))


def _thin(section, limit):
    """Where the material is narrower than the limit."""
    found = [one for one in _residue(section, limit, "thin_wall").decompose()
             if _is_wall(one, section, limit)]
    return found + [one for one in section.decompose()
                    if one.area() < limit ** 2 and _vanishes(one, limit)]


def _vanishes(section, width):
    return _grown(section, -(width / 2 - TRIM_MM)).is_empty()


def _narrow(section, limit):
    """Where the air between material is narrower than the limit."""
    found = [one for one in _residue(section, limit, "narrow_gap").decompose()
             if one.area() > limit ** 2]
    holes = (manifold3d.CrossSection([ring[::-1]]) for ring in section.to_polygons()
             if signed(ring) < 0)
    return found + [one for one in holes if 0.001 < one.area() < limit ** 2
                    and _vanishes(one, limit)]


def _narrowest(piece, section, limit, kind):
    """(the width of the narrowest place of the piece, a part of that place):
    the least width that still leaves more than a square of itself."""
    around = section ^ _grown(piece, 2 * limit)
    reach = _grown(piece, 0.02)

    def places(width):
        found = (_residue(around, width, kind) ^ reach).decompose()
        return [one for one in found if one.area() > 0.65 * (width - 2 * TRIM_MM) ** 2]

    if not places(limit):  # too short to say more than its widest
        return _widest(piece, limit), piece
    width = _bisected(lambda w: not places(w), limit)
    return width - 2 * TRIM_MM, max(places(width), key=lambda one: one.area())


def _meet(a, b):
    return all(a[i] <= b[i + 2] + 0.5 and b[i] <= a[i + 2] + 0.5 for i in (0, 1))


def _touch(a, b):
    return _meet(a.bounds(), b.bounds()) and (_grown(a, 0.3) ^ b).area() > 0


def _groups(pieces):
    """[[(layer number, piece, tag)]]: pieces that lie over one another in
    neighbouring layers are one finding."""
    groups = []
    for number, found in enumerate(pieces):
        for piece, tag in found:
            near = [g for g in groups if number - g[-1][0] <= 1 and any(
                number - n <= 1 and _touch(piece, other) for n, other, _ in g[-6:])]
            if near:
                near[0].append((number, piece, tag))
            else:
                groups.append([(number, piece, tag)])
    return groups


SAMPLED = 12
"""layers of one finding in which its narrowest place is looked for"""


def _finding(group, layers, limit, kind):
    heights, step, sections = layers
    # Not the ends: the tip of a slanted wall or of a fillet is narrower than
    # the wall itself.
    end = round(PERSIST_MM / 2 / step)
    inner = group[end:-end] or group
    every = inner[::max(1, len(inner) // SAMPLED)]
    every.append(min(inner, key=lambda one: _widest(one[1], limit)))
    width, place, number = min(
        ((*_narrowest(piece, sections[n], limit, kind), n) for n, piece, _ in every),
        key=lambda one: one[0])
    return dict(kind=kind, value_mm=round(width, 2), at=_place(place, sections[number], heights[number]))


def narrow(layers, limit, kind):
    """[{kind, value_mm, at}] of walls ("thin_wall") or gaps ("narrow_gap")
    narrower than the limit that last PERSIST_MM; the value is the narrowest."""
    heights, step, sections = layers
    find = _thin if kind == "thin_wall" else _narrow
    pieces = [[(piece, None) for piece in find(section, limit)] for section in sections]
    lowest = min(PERSIST_MM, len(heights) * step)
    return [_finding(group, layers, limit, kind) for group in _groups(pieces)
            if (group[-1][0] - group[0][0] + 1) * step >= lowest - 1e-9]


def _in_air(section, below):
    """The pieces of a layer that nothing of the layer under it touches."""
    return [one for one in section.decompose()
            if one.area() > 1e-4 and (_grown(one, 0.02) ^ below).area() <= 0]


def _hanging(layers, back, gap):
    """Per layer [(piece, is it in the air)]: what has no layer under it."""
    _, _, sections = layers
    found = [[]]
    for number in range(1, len(sections)):
        section, below = sections[number], sections[max(0, number - back)]
        air = (section - _grown(below, gap)).decompose()
        found.append([(one, True) for one in _in_air(section, sections[number - 1])]
                     + [(one, False) for one in air if one.area() > 0.5])
    return found


def _kind(piece, below, gap):
    """(kind, mm) of what sticks out past the layer below."""
    anchors = _grown(piece, gap + 0.1) ^ below
    size = _diagonal(piece)
    if anchors.is_empty():
        return "in_air", size
    # By area: a large offset leaves crumbs, which are not "not empty".
    reach = _bisected(lambda r: (piece - _grown(below, r)).area() > 0.01, size + gap)
    # A bridge lies between what holds it; an overhang sticks out beyond it.
    between = (piece - anchors.hull()).area() < 0.35 * piece.area()
    return ("bridge", 2 * reach) if between else ("overhang", reach)


def _support(group, layers, back, gap):
    """The finding of one group, or None for a short bridge."""
    heights, _, sections = layers
    islands = [one for one in group if one[2]]
    if islands:
        number, piece, _ = max(islands, key=lambda one: _diagonal(one[1]))
        return dict(kind="in_air", value_mm=round(_diagonal(piece), 1),
                    at=_place(piece, sections[number], heights[number]))
    first = group[0][0]
    union = manifold3d.CrossSection.batch_boolean([p for _, p, _ in group], manifold3d.OpType.Add)
    kind, value = _kind(union, sections[max(0, first - back)], gap)
    if kind == "bridge" and value < BRIDGE_MM:
        return None
    # A ceiling that goes on for layer after layer is a slope, not a flat span.
    if kind == "bridge" and group[-1][0] - first > back + 2:
        kind, value = "overhang", value / 2
    number, piece, _ = group[len(group) // 2]
    return dict(kind=kind, value_mm=round(value, 1), at=_place(piece, sections[number], heights[number]))


def unsupported(layers, overhang_deg):
    """[{kind, value_mm, at}] of what has no layer under it: a long "bridge"
    (value: the span), an "overhang" (how far it reaches out) or "in_air"."""
    _, step, _ = layers
    back = max(1, round(LOOK_DOWN_MM / step))
    gap = back * step * math.tan(math.radians(min(overhang_deg + SLOPE_MARGIN_DEG, 89)))
    found = (_support(group, layers, back, gap)
             for group in _groups(_hanging(layers, back, gap)))
    return [one for one in found if one]
