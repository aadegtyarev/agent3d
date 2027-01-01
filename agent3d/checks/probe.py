"""What happens between a moving body and a fixed one along one step, when at
least one of them is a solid.

Triangles find where the bodies may meet and how far apart they stay; the CAD
kernel confirms an overlap on the solids themselves, in one pose.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math

import build123d
import numpy as np

from dataclasses import replace
from functools import partial

from agent3d.boxes import AXES, along, parse_axis, shifted, swept_box, unit
from agent3d.cad import bounds, box, volume
from . import sweep, triangles
from .memo import kept

CLOSE_MM, FAR_MM = 2.0, 20.0
"""a gap is measured up to the latter; within the former first, since a search
that far compares nearly every triangle of a small product with every other"""

NOISE_MM3 = 1e-6
"""the volume the kernel may find between bodies that only touch"""

TOUCH_MM = 1e-4
"""solids this near touch"""

CRUMB_MM = 0.05
"""the size down to which a narrow place is looked for"""

# id of a shape -> what was computed of it. The shape is kept too, so that its
# id cannot be reused by another body.
_MESHES, _SWEEPS = {}, {}


@kept
def probe(moving, fixed, axis, stroke, limit, offset=(0.0, 0.0, 0.0), upto=FAR_MM):
    """Decide one pair against a real solid.

    Triangles that stay apart by more than they are inexact are free. Anything
    closer is decided by the solids, in the poses where they may meet. upto: a
    larger gap is of no interest; at 0 neither is the exact volume shared.
    """
    obstacle, more = _mesh(fixed)
    slack = more + (_mesh(moving)[1] if moving.shape is not None else 0.0)
    reach = slack + 1e-3 + upto
    space, _ = _space(moving, axis, stroke, offset, obstacle, reach)
    gap = _gap(space, obstacle, reach)
    if gap > slack:
        return dict(reason="no_overlap", gap_mm=gap - slack)
    common = space ^ obstacle
    touch = _only_touch(common, slack)
    upper = common.volume() + slack * common.surface_area()
    if slack or not touch:  # flat triangles are the solid itself
        least = max(limit, NOISE_MM3)
        found = _witness(moving, fixed, slack, axis, offset, least, upto, obstacle,
                         _poses(moving, fixed, axis, stroke, common, offset))
        if not found and upper > limit and not touch:  # a thin meeting between the grid poses
            found = _witness(moving, fixed, slack, axis, offset, least, upto, obstacle,
                             _piece_poses(moving, axis, stroke, common, offset))
        if found:
            return found
    if upper > limit and not touch:
        return dict(reason="no_pose_witness", passed_overlap_mm3=upper, gap_mm=0.0)
    return dict(reason="no_overlap", gap_mm=0.0)


def _witness(moving, fixed, slack, axis, offset, least, upto, obstacle, poses):
    """The first pose of these where the solids share more than least, or None."""
    for distance, sure in _met(moving, obstacle, slack, axis, offset, least, poses):
        if sure and not upto:
            return dict(method="triangles", offset_mm=distance,
                        overlap_mm3=sure.volume(), at=point_in(sure))
        shared = _pose(moving, axis, distance, offset) & solid(fixed)
        overlap = volume(shared)
        if overlap > least:
            return dict(method="CAD_pose", offset_mm=distance, overlap_mm3=overlap,
                        at=point_in(shared))


@kept
def overlap(first, second, limit):
    """The overlap of two bodies where they stand: evidence, or None."""
    one, slack = _mesh(first)
    other, more = _mesh(second)
    slack += more
    if one.min_gap(other, 2 * slack + 1e-3) > slack:
        return None
    common = one ^ other
    touch = _only_touch(common, slack)
    if touch and not slack:
        return None
    shared = solid(first) & solid(second)
    found = volume(shared)
    if found > max(limit, NOISE_MM3):
        return dict(method="CAD", overlap_mm3=found, at=point_in(shared))
    if touch or common.volume() <= limit:
        return None
    return dict(reason="the triangles overlap and the solids do not",
                triangles_overlap_mm3=common.volume())


CLEARS_MAX_MM, CLEARS_STEP_MM = 2.0, 0.1
"""a body that a shift this small frees of its partner is only drawn a little off"""


@kept
def clears(first, second, limit):
    """{body, axis, mm}: the smallest shift of the smaller body, along one of
    the six axis directions, up to twice the depth of the overlap and 0.1 mm more (a
    crescent is thicker than the ray measures it; at most CLEARS_MAX_MM), after which it shares no more than the limit; None
    when none does: a fit that holds overlaps on both sides, and pulling it out
    along itself is not a slip of the drawing."""
    size = lambda part: np.prod([part.bounds[i + 1] - part.bounds[i] for i in (0, 2, 4)])
    small, big = sorted((first, second), key=size)
    depth = rest_depth(small, big)
    if depth is None:
        return None
    count = round(min(2 * depth + CLEARS_STEP_MM, CLEARS_MAX_MM) / CLEARS_STEP_MM)
    least, found = max(limit, NOISE_MM3), []
    for axis in AXES:
        ways = [along(axis, n * CLEARS_STEP_MM) for n in range(1, count + 1)]
        for n, (common, inexact, _) in enumerate(shared_at(small, big, ways), start=1):
            if common - 4 * inexact <= limit and volume(
                    solid(small).moved(build123d.Location(ways[n - 1])) & solid(big)) <= least:
                found.append((n, axis))
                break
    if found:
        n, axis = min(found)
        return dict(body=small.id, axis=axis, mm=round(n * CLEARS_STEP_MM, 1))


@kept
def centred(moving, fixed, axis, cleared, limit):
    """The shift (mm along axis, from where it is drawn) that centres the moving body between
    two faces of the fixed one: it was freed at `cleared` mm, and a further shift of up to
    CLEARS_MAX_MM meets the fixed body again, so it sits in an opening and overlaps the near
    side only. The middle of the free stretch; None when nothing is met."""
    start = round(cleared / CLEARS_STEP_MM)
    ways = [along(axis, n * CLEARS_STEP_MM) for n in range(start + 1, start + 1 + round(CLEARS_MAX_MM / CLEARS_STEP_MM))]
    for n, (common, inexact, _) in enumerate(shared_at(moving, fixed, ways), start=start + 1):
        if common - 4 * inexact > limit:
            return round((cleared + (n - 1) * CLEARS_STEP_MM) / 2, 1)


def rest_depth(first, second):
    """mm one of the two must give where they stand."""
    return thickness(_mesh(first)[0] ^ _mesh(second)[0])


def thickness(solid, along_it=None):
    """The thickness, mm, of a solid across its largest face, by rays inwards
    from the faces in the plane of that one, of the worst piece: a ring says its
    wall, a turned layer its thickness, a box its narrowest side. along_it: a
    direction whose own faces do not count. None when no ray tells."""
    found = []
    for piece in solid.decompose():
        if piece.volume() <= NOISE_MM3:
            continue
        mesh = piece.to_mesh()
        corners = np.asarray(mesh.vert_properties, float)[:, :3][np.asarray(mesh.tri_verts)]
        base, u, v = corners[:, 0], corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
        normals = np.cross(u, v)
        areas = np.linalg.norm(normals, axis=1)
        units = normals / np.maximum(areas, 1e-12)[:, None]
        counted = areas if along_it is None else areas * (np.abs(units @ along_it) < 0.9)
        largest = units[np.argmax(counted)]
        plane = corners.mean(axis=1) @ largest - corners[np.argmax(counted)].mean(axis=0) @ largest
        for index in np.flatnonzero((np.abs(units @ largest) > 0.999) & (counted > 1e-6)
                                    & (np.abs(plane) < 1e-3)):
            way = -units[index]
            start = corners[index].mean(axis=0) - base
            # Moller-Trumbore of one ray with every triangle it leaves through
            side, turned = np.cross(way, v), np.cross(start, u)
            det = (u * side).sum(axis=1)
            leaves = det < -1e-3 * areas
            with np.errstate(divide="ignore", invalid="ignore"):
                a, b = (start * side).sum(axis=1) / det, turned @ way / det
                far = (v * turned).sum(axis=1) / det
                met = far[leaves & (a >= -1e-6) & (b >= -1e-6) & (a + b <= 1 + 1e-6) & (far > 1e-3)]
            if met.size:
                found.append(float(met.min()))
    return round(max(found), 2) if found else None


def passed(placed, moving, fixed, axis, stroke, offset):
    """(volume the two share where they stand, volume of the fixed body in the
    space the moving one passes beyond that, what the triangles may add to the
    latter). placed has its box at the offset, moving is as drawn."""
    body, slack = _mesh(moving)
    obstacle, more = _mesh(fixed)
    rest = body ^ obstacle
    space, _ = _space(placed, axis, stroke, offset)
    new = (space ^ obstacle) - rest
    # A new piece may be a skin the triangles made up, but only as thick as
    # they are inexact, over half of its surface.
    skin = sum(min(piece.volume(), (slack + more) * piece.surface_area() / 2)
               for piece in new.decompose())
    return rest.volume(), new.volume(), skin


def shared_at(moving, fixed, ways):
    """(volume the two share, what the triangles may add, a call for the
    volume of it outside the overlap at rest) with the moving body, as drawn,
    shifted by each way. The call keeps the shared solid; the volume is not
    paid for unless it is called."""
    body, slack = _mesh(moving)
    obstacle, more = _mesh(fixed)
    rest = body ^ obstacle
    for way in ways:
        common = body.translate(way) ^ obstacle
        yield (common.volume(), (slack + more) * common.surface_area() / 2,
               partial(_outside, common, rest, way))


def _outside(common, rest, way):
    """New to the fixed body, or to the moving one, which carries rest along."""
    return max((common - rest).volume(), (common - rest.translate(way)).volume())


@kept
def narrow_point(moving, fixed, axis, stroke, offset, gap):
    """The middle of the narrowest place between the space the moving body passes
    and the fixed one; gap: about how far apart the two are there."""
    obstacle = _mesh(fixed)[0]
    reach = gap + slack(moving, fixed) + 0.1
    space = _space(moving, axis, stroke, offset, obstacle, reach)[0]
    there = _nearest_part(obstacle, space, reach)
    here = _nearest_part(space, there, reach)
    middle = sum(np.array(part.bounding_box()) for part in (there, here)).reshape(2, 3).mean(0) / 2
    return [round(float(value), 2) + 0.0 for value in middle]


def _nearest_part(body, other, reach):
    """A crumb of the body as near to the other one as the body is: halves are
    cut off while what is left stays that near, the middle half first, so that a
    flat narrow place gives its middle."""
    while True:
        low, high = np.array(body.bounding_box()).reshape(2, 3)
        k = int(np.argmax(high - low))
        size, way = (high - low)[k], np.eye(3)[k]
        if not size > CRUMB_MM:  # also the nan of an empty body
            return body
        cut = lambda part, start, end: part.trim_by_plane(tuple(way), start).trim_by_plane(
            tuple(-way), -end)
        parts = [cut(body, low[k] + a * size, low[k] + b * size)
                 for a, b in ((0.25, 0.75), (0.0, 0.5), (0.5, 1.0))]
        gaps = [np.inf if part.is_empty() else part.min_gap(other, reach) for part in parts]
        body = parts[next(n for n, found in enumerate(gaps) if found <= min(gaps) + 1e-5)]


def point_in(common):
    """A point inside a common part (a shape of the kernel or triangles), to two
    places: halfway in from the middle of the largest triangle of its largest piece."""
    try:
        if not hasattr(common, "decompose"):
            common = triangles.mesh(common)[0]
        piece = max(common.decompose(), key=lambda one: one.volume()).to_mesh64()
        corners = np.asarray(piece.vert_properties)[:, :3][np.asarray(piece.tri_verts)]
        normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        largest = np.linalg.norm(normals, axis=1).argmax()
        point = corners[largest].mean(axis=0)
        way = -normals[largest] / np.linalg.norm(normals[largest])
        point = point + way * _depth_in(corners, point, way) / 2
    except ValueError:  # a skin too thin to be triangles: the middle of its box
        low, high = np.array(common.bounding_box()).reshape(2, 3) \
            if hasattr(common, "decompose") else np.array(bounds(common)).reshape(3, 2).T
        point = (low + high) / 2
    return [round(float(value), 2) + 0.0 for value in point]


def carried_point(point, body, axis, start, offset):
    """A point of a space the body, at `start`, passes moving against the axis,
    carried along the axis into the middle of the body; then moved by offset."""
    way, one = np.array(unit(axis)), _mesh(body)[0].translate(start).to_mesh64()
    hits = _hits(np.asarray(one.vert_properties)[:, :3][np.asarray(one.tri_verts)],
                 np.array(point), way)
    far = (hits[0] + hits[1]) / 2 if len(hits) > 1 else 0.0
    return [round(float(value), 2) + 0.0 for value in point + far * way + offset]


def _depth_in(corners, point, way):
    """How far from a point on the surface the ray goes before it leaves."""
    found = _hits(corners, point, way)
    return found[0] if len(found) else 0.0


def _hits(corners, point, way):
    """The distances, in order, at which a ray from a point crosses triangles."""
    one, two = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    across = np.cross(way, two)
    scale = np.einsum("ij,ij->i", one, across)
    hit = np.abs(scale) > 1e-12
    one, two, across, scale = one[hit], two[hit], across[hit], scale[hit]
    off = point - corners[hit, 0]
    u = np.einsum("ij,ij->i", off, across) / scale
    turned = np.cross(off, one)
    v = turned @ way / scale
    far = np.einsum("ij,ij->i", two, turned) / scale
    found = far[(u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (far > 1e-7)]
    return np.unique(found.round(6))


def passed_point(moving, fixed, axis, stroke, offset):
    """A point of what the moving body passes of the fixed one beyond the overlap
    at rest; the moving body as drawn."""
    space, _ = _space(replace(moving, bounds=shifted(moving.bounds, offset)), axis, stroke, offset)
    obstacle = _mesh(fixed)[0]
    return point_in((space ^ obstacle) - (_mesh(moving)[0] ^ obstacle))


def grown_point(moving, fixed, way):
    """A point of what the two share with the moving body shifted by a way,
    outside what they share at rest."""
    body, obstacle = _mesh(moving)[0], _mesh(fixed)[0]
    common = body.translate(way) ^ obstacle
    grown = common - (body ^ obstacle)
    return point_in(common if grown.is_empty() else grown)


@kept
def slack(one, other):
    """How far the triangles of two bodies may lie from them."""
    return _mesh(one)[1] + _mesh(other)[1]


@kept
def distance(moving, fixed, axis, travel):
    """The distance of the solids after the moving one, as drawn, went so far."""
    return _pose(moving, axis, travel, (0.0, 0.0, 0.0)).distance_to(solid(fixed))


@kept
def touching(one, other):
    """Do the solids touch or overlap where they stand?"""
    return solid(one).distance_to(solid(other)) <= TOUCH_MM


def _gap(space, obstacle, upto):
    gap = space.min_gap(obstacle, min(CLOSE_MM, upto))
    return gap if gap < CLOSE_MM or upto <= CLOSE_MM else space.min_gap(obstacle, upto)


def _met(moving, obstacle, slack, axis, offset, least, distances):
    """(distance, what the triangles share there if surely the solids do, or None)
    of the poses worth a boolean of the kernel: up to the first sure one.

    The solids differ from the triangles only within slack of the surface, so
    what the triangles share beyond such a skin (twice, for inner corners) the
    solids share too."""
    doubted, body = [], _mesh(moving)[0]
    for distance in distances:
        way = along(axis, distance)
        if moving.shape is not None:  # the bounds of a box already hold the offset
            way = tuple(o + s for o, s in zip(offset, way))
        placed = body.translate(way)
        common = placed ^ obstacle
        if common.volume() - 2 * slack * common.surface_area() > least:
            return doubted + [(distance, common)]
        if not common.is_empty() or placed.min_gap(obstacle, slack + 1e-3) <= slack:
            doubted.append((distance, None))
    return doubted


def remember(shape, mesh):
    """The triangles of a shape, made earlier: (the mesh, its deflection)."""
    _MESHES[id(shape)] = mesh, shape


@kept
def nearest(first, second):
    """[the distance of the solids, the nearest point of each]."""
    gap, one, other = solid(first).distance_to_with_closest_points(solid(second))
    return [gap, [round(c, 2) for c in one], [round(c, 2) for c in other]]


def solid(part):
    return part.shape if part.shape is not None else box(*part.bounds)


def _only_touch(common, slack):
    """True when every piece of the common part is as thin as the triangles
    are inexact: surfaces that slide along each other."""
    return all(2 * piece.volume() <= max(slack, 1e-6) * piece.surface_area()
               for piece in common.decompose())


def _mesh(part):
    """(the triangles of a body, how far they may lie from it)."""
    if part.shape is None:
        return triangles.box(part.bounds), 0.0
    if id(part.shape) not in _MESHES:
        _MESHES[id(part.shape)] = triangles.mesh(part.shape), part.shape
    return _MESHES[id(part.shape)][0]


def _space(moving, axis, stroke, offset, near=None, reach=0.0):
    """(the space the moving body passes through in one step, its slack); near:
    only its pieces whose boxes come within reach of the box of that body."""
    if moving.shape is None:
        return triangles.box(swept_box(moving.bounds, axis, stroke)), 0.0
    body, slack = _mesh(moving)
    key = id(moving.shape), axis, stroke
    if key not in _SWEEPS:
        pieces = triangles.swept_pieces(body, along(axis, stroke))
        _SWEEPS[key] = pieces, np.array([piece.bounding_box() for piece in pieces]), {}
    pieces, boxes, spaces = _SWEEPS[key]
    wanted = np.ones(len(pieces), bool)
    if near is not None:
        low, high = np.array(near.bounding_box()).reshape(2, 3) - offset
        wanted = ((boxes[:, :3] <= high + reach) & (boxes[:, 3:] >= low - reach)).all(axis=1)
    kept = wanted.tobytes()
    if kept not in spaces:
        spaces[kept] = triangles.joined([pieces[n] for n in np.flatnonzero(wanted)])
    return spaces[kept].translate(offset), slack


def _pose(moving, axis, distance, offset):
    """The moving body at one distance along the step."""
    step = along(axis, distance)
    if moving.shape is None:
        # The bounds of a moving box already stand at the offset.
        return box(*shifted(moving.bounds, step))
    return moving.shape.moved(build123d.Location(tuple(o + s for o, s in zip(offset, step))))


def _poses(moving, fixed, axis, stroke, common, offset):
    """The distances along the step where a contact is possible: where the
    triangles overlap, or anywhere along the obstacle if they only come close."""
    extent = (moving.bounds if moving.shape is None
              else shifted(bounds(moving.shape), offset))
    low_high = common.bounding_box()  # x0, y0, z0, x1, y1, z1
    meeting = (fixed.bounds if common.is_empty()
               else tuple(low_high[i] for i in (0, 3, 1, 4, 2, 5)))
    window = sweep.contact_window(sweep.extent_along(extent, axis),
                                  sweep.extent_along(meeting, axis), axis, stroke)
    return sweep.pose_offsets(stroke, window)


POSES_MAX = 200
"""the poses tried for the pieces of a common part, the largest piece first"""


def _piece_poses(moving, axis, stroke, common, offset):
    """The distances where a contact is possible, found for each piece of the
    common part with only the part of the moving body that can reach it: a thin
    wall meets a thin rib in a window far narrower than the body is long. The
    poses of a window are no further apart than the piece is long."""
    if moving.shape is None:
        return []
    index, _ = parse_axis(axis)
    body, poses = _mesh(moving)[0].translate(offset), []
    for piece in sorted(common.decompose(), key=lambda one: -one.volume()):
        if piece.volume() <= NOISE_MM3 or len(poses) >= POSES_MAX:
            continue
        low, high = np.array(piece.bounding_box()).reshape(2, 3)
        length = high[index // 2] - low[index // 2]
        low[index // 2], high[index // 2] = -1e4, 1e4
        reach = body ^ triangles.box(np.column_stack((low, high)).ravel())
        if reach.is_empty():
            continue
        here = np.array(piece.bounding_box())[[0, 3, 1, 4, 2, 5]]
        there = np.array(reach.bounding_box())[[0, 3, 1, 4, 2, 5]]
        window = sweep.contact_window(sweep.extent_along(there, axis),
                                      sweep.extent_along(here, axis), axis, stroke)
        if window:
            count = math.ceil((window[1] - window[0]) / max(length, CRUMB_MM)) + 1
            poses += [window[0] + (window[1] - window[0]) * k / max(count - 1, 1)
                      for k in range(count)]
    return list(dict.fromkeys(poses))[:POSES_MAX]
