"""What a picture and a page share: the bodies of a model, their colours and
their surfaces."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from collections import Counter
from functools import lru_cache

import numpy as np

from agent3d import cad
from agent3d.boxes import box_gap

PALETTE = ("#4e79a7", "#f28e2b", "#59a14f", "#b07aa1", "#76b7b2",
           "#edc948", "#9c755f", "#ff9da7", "#bab0ac", "#8cd17d")
_NEAR_MM = 0.5


def colours(parts):
    """{ID: "#rrggbb"}: the project's own colour (Body.color), else the least
    used colour of the palette that no neighbouring body has. The same model
    gets the same colours."""
    out = {part.id: part.body.color for part in parts if part.body and part.body.color}
    used = Counter(out.values())
    for part in sorted(parts, key=lambda part: part.id):
        if part.id not in out:
            near = {out.get(other.id) for other in parts
                    if box_gap(part.bounds, other.bounds) <= _NEAR_MM}
            out[part.id] = min(PALETTE, key=lambda colour: (colour in near, used[colour]))
            used[out[part.id]] += 1
    return out


def solid(part):
    return cad.box(*part.bounds) if part.shape is None else part.shape


def faces(shape):
    """(face, corners, triangles) of every face. Faces share no corners, so an
    edge between two of them stays sharp."""
    if not shape.faces():
        return
    shape.tessellate(0.001, 0.2)  # all at once: neighbouring faces agree
    for face in shape.faces():
        corners, triangles = face.tessellate(0.001, 0.2)
        if triangles:
            yield face, np.array([tuple(c) for c in corners]), np.array(triangles)


@lru_cache(maxsize=1024)
def surfaces(shape):
    """faces() of a shape drawn more than once, meshed once."""
    return tuple(faces(shape))
