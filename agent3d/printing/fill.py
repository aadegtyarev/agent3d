"""How much plastic a body takes with its PrintSettings: level layers in the
side it is printed, each split into walls, solid top and bottom, and infill.
An estimate, not a slicing; how far from a slicer: tools/print_mass."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from functools import cache

import manifold3d
import numpy as np
from build123d import Location

from agent3d import cad
from agent3d.printing import orient

ESTIMATE = ("Mass from print_settings is an estimate by layers, not a slicing: against "
            "PrusaSlicer 2.9 on parts the estimate was not fitted to, half were within 3 %, "
            "9 in 10 within 8 %, the worst 15 % off. Against Bambu Studio 2.9 (P2S, Generic "
            "PETG) on parts of 1.8 to 48 cm3: -2 to +7 %, one of one wall +16 %.")
_KNOWN = {}
"""(the solid, its side down, the settings) -> mm3: a command asks several times,
and copies are one solid"""

SOLID_BELOW_MM2 = 70
"""a smaller patch of infill is filled solid: the slicer's default"""
OVERLAP = 0.25
"""how far the infill reaches into the walls, in lines: the slicer's default"""
ANCHORS, MOST_ANCHORS = 5.0, 0.25
"""the infill is anchored along its edge: that many lines of the edge per 1 of
density, at most a quarter of one (fitted, tools/print_mass)"""
SLOPE = 0.75
"""a layer above or below covers this much of its walls inside its outline, and
no more: so a slope gets the solid shell the slicer gives it (fitted)"""


def of(part):
    """mm3 of plastic of a body with print_settings and print_down."""
    solid = tuple(part.bounds) if part.shape is None \
        else cad.version(part.shape.located(Location()))
    key = (solid, tuple(np.round(orient.own_down(part), 4)), part.body.print_settings)
    if key not in _KNOWN:
        _KNOWN[key] = volume(orient.stood(part), part.body.print_settings)
    return _KNOWN[key]


def note(parts):
    """What an answer that gives masses says of those from print_settings."""
    counted = any(p.body and p.body.print_settings and p.body.print_down is not None
                  and p.body.mass_g is None for p in parts)
    return {"mass_estimate": ESTIMATE} if counted else {}


def volume(solid, settings):
    """mm3 of plastic of a solid (Manifold) that stands on z = 0."""
    height = solid.bounding_box()[5]
    count = max(1, round(height / settings.layer_mm))
    step = height / count
    of, outlines = _levels(solid, count, step)
    space = settings.line_mm - step * (1 - math.pi / 4)  # between two lines
    inner = [_grown(one, -settings.walls * space) for one in outlines]
    covers = [_grown(one, -SLOPE * settings.walls * space) for one in outlines]
    # A solid layer laid over infill is a bridge: round lines, a nozzle thick.
    nozzle = settings.line_mm - 0.05
    bridge = max(0.0, math.pi * nozzle ** 2 / 4 / settings.line_mm - step)

    @cache
    def sparse(key):
        level, near = key
        if near is None:
            return manifold3d.CrossSection()
        core = inner[level]
        for other in near:
            core = core ^ covers[other]
        return _patches(core, settings)

    @cache
    def layer(key, under):
        own = sparse(key)
        area = outlines[key[0]].area() - own.area() * (1 - settings.infill)
        area += _edge(own) * space * min(MOST_ANCHORS, ANCHORS * settings.infill)
        over = ((inner[key[0]] - own) ^ sparse(under)).area() if under else 0.0
        return area * step + over * bridge

    keys = [(of[k], _near(of, k, settings)) for k in range(count)]
    return sum(layer(key, under) for key, under in zip(keys, [None, *keys]))


def _levels(solid, count, step):
    """(the outline of every layer as a number, the distinct outlines): a part
    with upright walls has few, and each is worked out once."""
    seen, of, outlines = {}, [], []
    for k in range(count):
        section = solid.slice((k + 0.5) * step).simplify(0.001)
        key = b"".join(np.round(ring, 3).tobytes() for ring in section.to_polygons())
        if key not in seen:
            seen[key] = len(outlines)
            outlines.append(section)
        of.append(seen[key])
    return of, outlines


def _near(of, k, settings):
    """The outlines of the `top` layers above k and the `bottom` layers below;
    None when the body ends among them, and the layer is solid."""
    near = [*range(k + 1, k + 1 + settings.top), *range(k - settings.bottom, k)]
    if near and (min(near) < 0 or max(near) >= len(of)):
        return None
    return frozenset(of[n] for n in near)


def _patches(core, settings):
    """The part of the core that gets infill: a small patch is filled solid."""
    if not settings.infill or core.is_empty():
        return core
    reach = OVERLAP * settings.line_mm
    large = [one for one in core.decompose() if _grown(one, reach).area() >= SOLID_BELOW_MM2]
    return manifold3d.CrossSection.batch_boolean(large, manifold3d.OpType.Add) \
        if large else manifold3d.CrossSection()


def _grown(section, mm):
    return section.offset(mm, manifold3d.JoinType.Miter, 2.0)


def _edge(section):
    """The length of the outlines of a section."""
    return sum(float(np.linalg.norm(np.diff(ring, axis=0, append=ring[:1]), axis=1).sum())
               for ring in map(np.asarray, section.to_polygons()))
