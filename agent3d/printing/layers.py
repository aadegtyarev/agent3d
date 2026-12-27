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
BEYOND_MM = 0.5
"""a layer may reach this far past what the layer LOOK_DOWN_MM below allows"""
BRIDGE_MM = 10.0
"""a bridge shorter than this is not reported"""
_ROUND = 64


def cut(solid):
    """(heights, step, cross-sections) of a solid that stands on z = 0."""
    height = solid.bounding_box()[5]
    step = max(STEP_MM, height / MOST_LAYERS)
    heights = np.arange(step / 2, height, step)
    return heights, step, [solid.slice(float(z)) for z in heights]


def _grown(section, mm, join=manifold3d.JoinType.Round):
    return section.offset(mm, join, 2.0, _ROUND)


def _vanishes(section, width):
    return _grown(section, -(width / 2 - TRIM_MM)).is_empty()


def _thin(section, limit):
    """Where the material is narrower than the limit."""
    radius = limit / 2 - TRIM_MM
    rest = section - _grown(_grown(section, -radius), radius)
    # The area tells a wall from what rounding a sharp corner takes off.
    found = [one for one in rest.decompose() if one.area() > limit ** 2]
    return found + [one for one in section.decompose()
                    if one.area() < limit ** 2 and _vanishes(one, limit)]


def _narrow(section, limit):
    """Where the air between material is narrower than the limit."""
    radius = limit / 2 - TRIM_MM
    rest = _grown(_grown(section, radius), -radius) - section
    found = [one for one in rest.decompose() if one.area() > limit ** 2]
    holes = (manifold3d.CrossSection([ring[::-1]]) for ring in section.to_polygons()
             if _signed(ring) < 0)
    return found + [one for one in holes if 0.001 < one.area() < limit ** 2
                    and _vanishes(one, limit)]


def _signed(ring):
    x, y = np.asarray(ring).T
    return float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2


def _bisected(too_small, high):
    """The value from which too_small(value) is no longer true, to 1/500 of high."""
    low = 0.0
    for _ in range(9):
        middle = (low + high) / 2
        low, high = (middle, high) if too_small(middle) else (low, middle)
    return high


def _groups(layers):
    """[[(layer number, piece, value)]]: pieces that lie over one another in
    neighbouring layers are one finding."""
    groups = []
    for number, pieces in enumerate(layers):
        for piece, value in pieces:
            box = piece.bounds()
            near = [g for g in groups if number - g[-1][0] <= 1 and _meet(box, g[-1][1].bounds())]
            if near:
                near[0].append((number, piece, value))
            else:
                groups.append([(number, piece, value)])
    return groups


def _closed(section, mm):
    """The section with its gaps narrower than 2 mm filled, corners kept."""
    miter = manifold3d.JoinType.Miter
    return _grown(_grown(section, mm, miter), -mm, miter)


def _meet(a, b):
    return all(a[i] <= b[i + 2] + 0.5 and b[i] <= a[i + 2] + 0.5 for i in (0, 1))


def _place(piece, z):
    """A point of the piece itself: the middle of a ring would be in the air."""
    x, y = max(piece.to_polygons(), key=_signed)[0]
    return (float(x), float(y), float(z))


def narrow(layers, limit, kind):
    """[{kind, value_mm, at}] of walls ("thin_wall") or gaps ("narrow_gap") narrower than the limit that last PERSIST_MM."""
    heights, step, sections = layers
    find = _thin if kind == "thin_wall" else _narrow
    pieces = [[(piece, 2 * _bisected(lambda r: not _grown(piece, -r).is_empty(), limit / 2))
               for piece in find(section, limit)] for section in sections]
    lowest = min(PERSIST_MM, len(heights) * step)
    out = []
    for group in _groups(pieces):
        tall = (group[-1][0] - group[0][0] + 1) * step
        if tall < lowest - 1e-9:
            continue
        number, piece, width = sorted(group, key=lambda one: one[2])[len(group) // 2]
        out.append(dict(kind=kind, value_mm=round(width, 2), at=_place(piece, heights[number])))
    return out


def unsupported(layers, overhang_deg):
    """[{kind, value_mm, at}] of what has no layer under it: a long "bridge"
    (value: the span), an "overhang" (how far it reaches out) or "in_air"."""
    heights, step, sections = layers
    back = max(1, round(LOOK_DOWN_MM / step))
    tan = math.tan(math.radians(overhang_deg))
    pieces = []
    for number, section in enumerate(sections):
        below = sections[max(0, number - back)]
        gap = back * step * tan + BEYOND_MM
        air = [one for one in (section - _grown(below, gap)).decompose() if one.area() > 1.0]
        # What lies in a gap shorter than a long bridge is bridged.
        held = _closed(below, BRIDGE_MM / 2) if air else None
        pieces.append([(one, _kind(one, below, gap)) for one in air
                       if (one - held).area() > 0.35 * one.area()])
    out = []
    for group in _groups(pieces):
        number, piece, (kind, value) = max(group, key=lambda one: one[2][1])
        if kind != "bridge" or value >= BRIDGE_MM:
            out.append(dict(kind=kind, value_mm=round(value, 1),
                            at=_place(piece, heights[number])))
    return out


def _kind(piece, below, gap):
    """(kind, mm) of a piece of a layer that sticks out past the layer below."""
    anchors = _grown(piece, gap + 0.1) ^ below
    wide = piece.bounds()
    size = math.hypot(wide[2] - wide[0], wide[3] - wide[1])
    if anchors.is_empty():
        return "in_air", size
    # By area: a large offset leaves crumbs, which are not "not empty".
    reach = _bisected(lambda r: (piece - _grown(below, r)).area() > 0.01, size + gap)
    # A bridge lies between what holds it; an overhang sticks out beyond it.
    between = (piece - anchors.hull()).area() < 0.1 * piece.area()
    return ("bridge", 2 * reach) if between else ("overhang", reach)
