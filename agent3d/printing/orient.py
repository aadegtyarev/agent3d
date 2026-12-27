"""A printed body on the bed: which side goes down, and what each side costs."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from typing import NamedTuple

import numpy as np

from agent3d.boxes import AXES, along, is_number
from agent3d.checks import triangles
from agent3d.printing import layers

LARGE_FACE, MOST_FACES = 0.03, 8
"""flat faces with this share of the area, the largest first, are tried as the
bottom when none of the six sides holds them"""
SMALL_BASE_MM2, SMALL_BASE_PART = 20, 0.05
"""a rule of thumb, not physics: less on the bed than this, or than this share
of the height squared, does not hold a print"""


class Placed(NamedTuple):
    """A body turned and standing on z = 0, with its numbers."""
    row: dict
    solid: object
    """the Manifold in print coordinates"""
    turn: np.ndarray
    lift: np.ndarray
    """print = turn @ scene + lift"""
    layers: tuple
    supports: list

    def scene_point(self, at):
        return [round(float(v), 2) + 0.0 for v in self.turn.T @ (np.array(at) - self.lift)]


def mesh(part):
    """(the triangles of the body, how far they may lie from it)."""
    if part.shape is None:
        return triangles.box(part.bounds), 0.0
    return triangles.mesh(part.shape)


def declared(part):
    """The side of the body that the project puts on the bed, or None."""
    down = part.body.print_down if part.body else None
    if down is None:
        return None
    if isinstance(down, str) and down in AXES:
        return down
    if not isinstance(down, str) and len(down) == 3 and all(map(is_number, down)) and any(down):
        return tuple(down)
    raise ValueError(f"print_down of {part.id!r}: expected \"-Z\", \"+X\"… or three numbers: {down!r}")


def candidates(part):
    """The six sides, and the large flat faces that are on none of them."""
    sides = ("-Z", "+Z", *(side for side in AXES if side[1] != "Z"))  # a tie: as drawn
    found = {side: np.array(along(side, 1.0)) for side in sides}
    if part.shape is not None:
        flat = sorted((face for face in part.shape.faces() if face.geom_type.name == "PLANE"
                       and face.area >= LARGE_FACE * part.shape.area), key=lambda f: -f.area)
        for face in flat[:MOST_FACES]:
            normal = np.array(tuple(face.normal_at()))
            if all(normal @ other < 0.99999 for other in found.values()):  # 0.25 degrees
                found[tuple(round(float(v), 5) + 0.0 for v in normal)] = normal
    return list(found)


def _turn(down):
    """The rotation that points the direction `down` to -Z."""
    up = -np.array(along(down, 1.0) if isinstance(down, str) else down, dtype=float)
    up /= np.linalg.norm(up)
    x = np.cross((0, 1, 0) if abs(up[1]) < 0.9 else (1, 0, 0), up)
    x /= np.linalg.norm(x)
    return np.array([x, np.cross(up, x), up])


def _faces(solid, overhang_deg):
    """(area on the bed, area of overhang, its largest angle from the vertical)."""
    data = solid.to_mesh64()
    corners = np.asarray(data.vert_properties)[:, :3][np.asarray(data.tri_verts)]
    cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    twice = np.linalg.norm(cross, axis=1)
    down = -cross[:, 2] / np.where(twice > 0, twice, 1)
    bed = (down > 0.999) & (corners[:, :, 2].max(axis=1) < 0.05)
    over = ~bed & (down > math.sin(math.radians(overhang_deg + 0.5))) & (twice > 0)
    steepest = math.degrees(math.asin(min(1.0, float(down[over].max())))) if over.any() else 0.0
    return twice[bed].sum() / 2, twice[over].sum() / 2, steepest


def place(solid, down, printer):
    """The body with this side down."""
    turn = _turn(down)
    turned = solid.transform(np.column_stack([turn, np.zeros(3)]))
    low, high = np.reshape(turned.bounding_box(), (2, 3))
    lift = -low
    turned = turned.translate(lift)
    size = high - low
    bed = printer.bed_mm
    fits = size[2] <= bed[2] and all(a <= b for a, b in zip(sorted(size[:2]), sorted(bed[:2])))
    cut = layers.cut(turned)
    supports = layers.unsupported(cut, printer.overhang_deg)
    area, over, steepest = _faces(turned, printer.overhang_deg)
    bridges = [one["value_mm"] for one in supports if one["kind"] == "bridge"]
    row = dict(down=down if isinstance(down, str) else list(down), fits=bool(fits),
               bed_mm2=round(float(area)), overhang_mm2=round(float(over)),
               overhang_deg=round(steepest), long_bridges=len(bridges),
               longest_bridge_mm=max(bridges, default=0),
               size_mm=[round(float(v), 1) for v in size], height_mm=round(float(size[2]), 1))
    return Placed(row, turned, turn, lift, cut, supports)


def small_base(row):
    return row["bed_mm2"] < max(SMALL_BASE_MM2, SMALL_BASE_PART * row["height_mm"] ** 2)


def _cost(placed):
    row = placed.row
    return (not row["fits"], small_base(row), round(row["overhang_mm2"], -1), row["long_bridges"],
            -row["bed_mm2"], row["height_mm"])


def choose(part, solid, printer):
    """[Placed], the one to print first: the declared side, else the best."""
    wanted = declared(part)
    sides = [side for side in candidates(part) if side != wanted]
    ranked = sorted((place(solid, side, printer) for side in sides), key=_cost)
    return ([place(solid, wanted, printer)] if wanted is not None else []) + ranked
