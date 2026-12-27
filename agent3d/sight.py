"""Fields of view: what stands in them and where their spot lies on the floor.

Rays from the eye, on a grid of angles, against the triangles of the bodies.
Directions of a field are kept in its own frame (right, up, forward along the
axis); `frame` turns them into the coordinates of the model.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math

import numpy as np
import pyvista as pv
from vtkmodules.vtkCommonCore import mutable
from vtkmodules.vtkCommonDataModel import vtkStaticCellLocator

from . import cad
from .answer import BAD_REQUEST, Refusal
from .boxes import along
from .checks import triangles

STEP_DEG = 0.5  # the widest angle between neighbouring rays
_OUTLINE = 3600  # points of an outline of a spot
_SLICE_MM = 0.001  # the lowest part of a wheel, where it touches the floor
_ON_MM = 1e-3  # nearer to a face than this the eye is on it, a floor hit is the floor


class Unknown(Exception):
    """Why a sight has no answer."""


def vector(axis):
    """A signed axis or any vector, as Step.turn_axis, made one long."""
    found = np.array(along(axis, 1.0) if isinstance(axis, str) else axis, float)
    return found / np.linalg.norm(found)


def frame(sight):
    """The rows right, up and forward of the picture of a sight."""
    axis, up = vector(sight.axis), vector(sight.up)
    if np.linalg.norm(np.cross(up, axis)) < 1e-6:
        if sight.cone_deg is None:
            raise Unknown(f"up {sight.up!r} lies along the axis: give up=, the way that is up "
                          "in the picture")
        up = np.eye(3)[np.abs(axis).argmin()]  # a cone has no top: any way across will do
    up = up - (up @ axis) * axis
    up /= np.linalg.norm(up)
    return np.array([np.cross(axis, up), up, axis])


def _steps(low, high, step=STEP_DEG):
    """Angles in radians from low to high degrees, both included, at most a step apart."""
    return np.radians(np.linspace(low, high, max(math.ceil((high - low) / step), 1) + 1))


def _polar(theta, phi):
    """Unit directions at theta from the axis and phi clockwise from up."""
    return np.stack([np.sin(theta) * np.sin(phi), np.sin(theta) * np.cos(phi),
                     np.cos(theta) * np.ones_like(phi)], axis=-1)


def _directions(sight, across, high):
    """Local directions seen at these angles of a rectangular picture: of a flat
    lens they are the angles of its planes, of a fisheye (equidistant) the angle
    off the axis is proportional to the distance from the centre."""
    if sight.lens == "fisheye":
        return _polar(np.hypot(across, high), np.arctan2(across, high))
    local = np.stack([np.tan(across), np.tan(high), np.ones_like(across)], axis=-1)
    return local / np.linalg.norm(local, axis=-1, keepdims=True)


def _angles(sight, local):
    """(across, high) of local directions in the picture: _directions backwards."""
    x, y, z = local.T
    if sight.lens == "fisheye":
        side = np.hypot(x, y)
        theta = np.arctan2(side, z)
        off = theta / np.maximum(side, 1e-12)
        # exactly behind the eye there is no way across: it is theta away, not 0
        return np.where((side < 1e-12) & (z < 0), theta, x * off), y * off
    return np.arctan2(x, z), np.arctan2(y, z)


def rays(sight):
    """(local directions, the share of the solid angle of each, the largest
    angle between neighbours in degrees). The edges of the field are rays."""
    if sight.cone_deg is not None:
        return _cone_rays(sight.cone_deg / 2)
    across, high = (_steps(-fov / 2, fov / 2) for fov in sight.fov_deg)
    spacing = max(math.degrees(one[1] - one[0]) for one in (across, high))
    across, high = (one.ravel() for one in np.meshgrid(across, high))
    if sight.lens == "fisheye":
        share = np.sinc(np.hypot(across, high) / math.pi)
    else:
        x, y = np.tan(across), np.tan(high)
        share = (1 + x * x) * (1 + y * y) / (1 + x * x + y * y) ** 1.5
    return _directions(sight, across, high), share / share.sum(), spacing


def _cone_rays(half):
    rings = _steps(0, half)
    step = math.radians(STEP_DEG)
    found, share = [], []
    for number, theta in enumerate(rings):
        count = max(math.ceil(2 * math.pi * math.sin(theta) / step), 1)
        found.append(_polar(theta, np.arange(count) * 2 * math.pi / count))
        # the cap of the axis and the ring of the edge are half as wide as the others
        area = (math.sin(theta) if number else math.sin(rings[1] / 4)) \
            * (0.5 if number in (0, len(rings) - 1) else 1)
        share.append(np.full(count, area / count))
    share = np.concatenate(share)
    return np.vstack(found), share / share.sum(), math.degrees(rings[1])


def outline(sight, count=_OUTLINE):
    """Local directions along the edge of the field, in order."""
    if sight.cone_deg is not None:
        phi = np.linspace(0, 2 * math.pi, count, endpoint=False)
        return _polar(math.radians(sight.cone_deg / 2), phi)
    a, b = np.radians(sight.fov_deg) / 2
    s = np.linspace(-1, 1, count // 4, endpoint=False)
    return _directions(sight, np.concatenate([a * s, np.full_like(s, a), -a * s, np.full_like(s, -a)]),
                       np.concatenate([np.full_like(s, b), -b * s, np.full_like(s, -b), b * s]))


def inside(sight, local):
    """Which of the local vectors point into the field."""
    z = local[:, 2]
    if sight.cone_deg is not None:
        return z >= math.cos(math.radians(sight.cone_deg / 2)) * np.linalg.norm(local, axis=1)
    across, high = _angles(sight, local)
    a, b = np.radians(sight.fov_deg) / 2 + 1e-9
    return (np.abs(across) <= a) & (np.abs(high) <= b) & ((sight.lens == "fisheye") | (z > 0))


def surface(part):
    """(the triangles of a body, how far they may lie from it)."""
    body, off = ((triangles.box(part.bounds), 0.0) if part.shape is None
                 else triangles.mesh(part.shape))
    found = body.to_mesh64()
    corners = np.asarray(found.vert_properties)[:, :3]
    return pv.PolyData.from_regular_faces(corners, np.asarray(found.tri_verts, np.int64)), off


def holds(part, point):
    """Whether a point is inside a body, not on its surface."""
    b = part.bounds
    if not all(b[2 * i] + _ON_MM < point[i] < b[2 * i + 1] - _ON_MM for i in range(3)):
        return False
    if part.shape is None:
        return True
    at = cad.cad.Vector(*point)
    return (any(solid.is_inside(at) for solid in part.shape.solids())
            and min(face.distance_to(at) for face in part.shape.faces()) > _ON_MM)


def _towards_box(eye, directions, bounds, reach):
    """Numbers of the rays that pass through the box of a body."""
    low, high = np.array(bounds[::2]) - 1e-6, np.array(bounds[1::2]) + 1e-6
    with np.errstate(divide="ignore", invalid="ignore"):
        a, b = (low - eye) / directions, (high - eye) / directions
    near = np.nanmax(np.minimum(a, b), axis=1)
    far = np.nanmin(np.maximum(a, b), axis=1)
    return np.flatnonzero((near <= far) & (far >= 0) & (near <= reach))


def distances(mesh, eye, directions, bounds, reach):
    """How far each ray meets the body within reach; inf where it does not.

    A ray starts just off the eye, so a face the eye lies on does not stop a
    ray that leaves it. By a body that holds the eye in its box the first face
    met tells more: seen from behind, the ray began inside: 0.
    """
    locator = vtkStaticCellLocator()
    locator.SetDataSet(mesh)
    locator.BuildLocator()
    near = all(bounds[2 * i] - _ON_MM <= eye[i] <= bounds[2 * i + 1] + _ON_MM for i in range(3))
    length = max(reach, 2 * math.dist(bounds[::2], bounds[1::2])) if near else reach
    corners = mesh.points[mesh.regular_faces]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    found = np.full(len(directions), np.inf)
    t, cell, sub = mutable(0.0), mutable(0), mutable(0)
    x, coords = [0.0] * 3, [0.0] * 3
    ways = _towards_box(eye, directions, bounds, reach)
    starts, ends = eye + directions[ways] * _ON_MM, eye + directions[ways] * length
    for number, start, end in zip(ways, starts.tolist(), ends.tolist()):
        if locator.IntersectWithLine(start, end, 1e-6, t, x, coords, sub, cell):
            distance = _ON_MM + float(t) * (length - _ON_MM)
            if near and normals[int(cell)] @ directions[number] > 0:
                distance = 0.0
            if distance <= reach:
                found[number] = distance
    return found


def _degrees(value):
    return round(float(value), 2) + 0.0


def cut(sight, local):
    """How far the rays that a body stops reach into the field, from each edge."""
    if sight.cone_deg is not None:
        x, y, z = local.T
        theta = np.arctan2(np.hypot(x, y), z)
        deep = dict(cut_deg=_degrees(sight.cone_deg / 2 - math.degrees(theta.min())))
        # the middle of the deepest; of a body that reaches the axis, of all of it
        step = math.radians(STEP_DEG)
        near = theta <= (math.inf if theta.min() <= step else theta.min() + step)
        side, high = x[near].mean(), y[near].mean()
        if math.hypot(side, high) > 0.01:  # clockwise from up
            deep["toward_deg"] = round(math.degrees(math.atan2(side, high))) % 360
        return deep
    across, high = np.degrees(_angles(sight, local))
    h, v = (fov / 2 for fov in sight.fov_deg)
    return dict(cut_deg={side: _degrees(value) for side, value in (
        ("left", h + across.max()), ("right", h - across.min()),
        ("up", v - high.min()), ("down", v + high.max()))})


def _floor_distances(eye, directions, floor, reach):
    """How far each ray meets the floor within reach; inf where it does not."""
    with np.errstate(divide="ignore"):
        t = np.where(directions[:, 2] < 0, (floor - eye[2]) / directions[:, 2], np.inf)
    return np.where(t <= reach, t, np.inf)


def spot_points(sight, eye, turn):
    """(points of the edge of the spot, whether the field goes beyond it): the
    edge of the field where it meets the floor within reach_mm, and the circle of
    reach_mm on the floor where it lies in the field."""
    height = eye[2] - sight.floor_mm
    if height <= 0:
        raise Unknown("the eye is not above the floor")
    edge = outline(sight) @ turn
    t = _floor_distances(eye, edge, sight.floor_mm, sight.reach_mm)
    points = eye + edge[np.isfinite(t)] * t[np.isfinite(t), None]
    opened = not np.isfinite(t).all()
    if height < sight.reach_mm:
        radius = math.sqrt(sight.reach_mm ** 2 - height ** 2)
        phi = np.linspace(0, 2 * math.pi, _OUTLINE, endpoint=False)
        ring = np.stack([eye[0] + radius * np.cos(phi), eye[1] + radius * np.sin(phi),
                         np.full_like(phi, sight.floor_mm)], axis=1)
        ring = ring[inside(sight, (ring - eye) @ turn.T)]
        points, opened = np.vstack([points, ring]), opened or bool(len(ring))
    if not len(points):
        raise Unknown("the field does not meet the floor within reach_mm")
    return points, opened


def spot(sight, eye, turn, points, opened):
    """The record of the spot: its extent and the distances to it."""
    x, y = points[:, 0], points[:, 1]
    ground = np.hypot(x - eye[0], y - eye[1])
    under = bool(inside(sight, np.array([[0, 0, -1.0]]) @ turn.T)[0])
    found = dict(x_mm=[round(float(x.min()), 2), round(float(x.max()), 2)],
                 y_mm=[round(float(y.min()), 2), round(float(y.max()), 2)],
                 nearest_ground_mm=0.0 if under else round(float(ground.min()), 2),
                 farthest_ground_mm=round(float(ground.max()), 2), open=opened)
    axis = turn[2]
    t = _floor_distances(eye, axis[None], sight.floor_mm, sight.reach_mm)[0]
    if math.isfinite(t):
        centre = eye + t * axis
        found.update(centre_mm=[round(float(v), 2) for v in centre[:2]],
                     axis_mm=round(float(t), 2),
                     ground_mm=round(math.hypot(*(centre - eye)[:2]), 2))
    if opened:
        found["cut_at_mm"] = sight.reach_mm
    return found


def contact(part):
    """([(x, y)] around the lowest points of a wheel, their height Z): the
    corners of the box of them, so the worst of them is never better than real."""
    if part.shape is None:
        lowest = part.bounds
        low = lowest[4]
    else:
        x0, x1, y0, y1, low, _ = cad.bounds(part.shape)
        lowest = cad.bounds(part.shape & cad.box(x0 - 1, x1 + 1, y0 - 1, y1 + 1,
                                                 low - 1, low + _SLICE_MM))
    return [(x, y) for x in lowest[:2] for y in lowest[2:4]], low


def edge_margins(spot_xy, wheels_xy, forward, edges):
    """Travel left between the sensor losing the floor and a wheel at the edge.

    The robot drives along f (l is its left); the edge is a straight line whose
    normal n, towards the void, is turned from f by a, to the left when a > 0:
    n = cos(a) f + sin(a) l. After a travel s the edge is at n·p = c - s cos(a)
    in the frame of the robot, so a point p is over the void from s = (c - n·p)
    / cos(a) on. The first wheel gets there at the largest n·w, the spot first
    at its largest n·p and wholly at its smallest; the margin is the difference:
    (n·p - max n·w) / cos(a).
    """
    f = np.array(forward[:2]) / np.linalg.norm(forward[:2])
    left = np.array([-f[1], f[0]])
    found = []
    for angle in dict.fromkeys(sign * edge for edge in edges for sign in (1, -1)):
        a = math.radians(angle)
        n = math.cos(a) * f + math.sin(a) * left
        over, wheel = spot_xy @ n, (wheels_xy @ n).max()
        found.append(dict(edge_deg=angle + 0, **{
            key: round(float((value - wheel) / math.cos(a)), 2) + 0.0
            for key, value in (("first_mm", over.max()), ("all_mm", over.min()))}))
    return found


def _wheels(sight, parts, points):
    touch = [contact(parts[name]) for name in sight.wheels]
    for name, (_, z) in zip(sight.wheels, touch):
        if abs(z - sight.floor_mm) > 0.5:
            raise Unknown(f"the wheel {name} does not stand on the floor: its lowest point "
                          f"is at Z={z:.6g}, floor_mm is {sight.floor_mm:g}")
    return edge_margins(points[:, :2], np.vstack([xy for xy, _ in touch]), vector(sight.forward),
                        sight.edge_deg)


def _cast(parts, sight, eye, directions):
    """({ID: distances along the rays}, the largest deflection, what failed)."""
    hits, off, failed = {}, 0.0, []
    for part in parts.values():
        try:
            mesh, deflection = surface(part)
        except ValueError as error:
            failed.append(f"{part.id}: {error}")
            continue
        off = max(off, deflection)
        found = distances(mesh, eye, directions, part.bounds, sight.reach_mm)
        if np.isfinite(found).any():
            hits[part.id] = found
    return hits, off, failed


def _floor(sight, parts, eye, turn, local, share, hits):
    """The part of the answer about the floor."""
    points, opened = spot_points(sight, eye, turn)
    found = spot(sight, eye, turn, points, opened)
    ground = _floor_distances(eye, local @ turn, sight.floor_mm, sight.reach_mm)
    on, whole = np.isfinite(ground), share[np.isfinite(ground)].sum()
    if whole:
        stopped = {name: t < ground - _ON_MM for name, t in hits.items()}
        stopped = {name: rays_ for name, rays_ in stopped.items() if (rays_ & on).any()}
        any_ = np.logical_or.reduce([*stopped.values(), np.zeros_like(on)])
        found["shadowed_pct"] = round(float(share[any_ & on].sum() / whole * 100), 2)
        if stopped:
            found["shadowed_by"] = {name: round(float(share[rays_ & on].sum() / whole * 100), 2)
                                    for name, rays_ in stopped.items()}
    if not sight.wheels:
        return dict(spot=found)
    try:
        return dict(spot=found, edge=_wheels(sight, parts, points))
    except Unknown as reason:
        return dict(spot=found, no_edge=str(reason))


def answer(parts, sight):
    """The record of one sight over the bodies {id: Instance} in place."""
    head = dict(sight=sight.name, reach_mm=sight.reach_mm)
    try:
        turn = frame(sight)
    except Unknown as reason:
        return dict(head, result="unknown", why=str(reason))
    eye = np.array(sight.at, float)
    seen = {name: part for name, part in parts.items() if name not in sight.ignore}
    if within := [name for name, part in seen.items() if holds(part, sight.at)]:
        return dict(head, result="blocked", inside=within,
                    why=f"the eye is inside {', '.join(within)}: move the point out, or name "
                        "the body in ignore if it is the sensor or its own window")
    local, share, spacing = rays(sight)
    directions = local @ turn
    hits, off, failed = _cast(seen, sight, eye, directions)
    idle = [name for name in sight.ignore if not holds(parts[name], sight.at)
            and not _cast({name: parts[name]}, sight, eye, directions)[0]]
    bodies = [dict(body=name, share_pct=round(float(share[np.isfinite(t)].sum() * 100), 2),
                   nearest_mm=round(float(t.min()), 2), **cut(sight, local[np.isfinite(t)]))
              for name, t in hits.items()]
    record = dict(head, result="blocked" if bodies else "unknown" if failed else "clear",
                  step_deg=round(spacing, 3),
                  # the diagonal of a cell of the grid
                  missed_below_mm=round(sight.reach_mm * math.radians(spacing) * math.sqrt(2), 1),
                  bodies=sorted(bodies, key=lambda row: row["nearest_mm"]))
    if failed:
        record["why"] = f"not looked at, no triangles: {'; '.join(failed)}"
    if off:
        record["curved_mm"] = round(off, 3)
    if idle:
        record["ignored_for_nothing"] = idle
    if sight.floor_mm is not None:
        try:
            record.update(_floor(sight, parts, eye, turn, local, share, hits))
        except Unknown as reason:
            record["no_spot"] = str(reason)
    return record


def beam(sight, longest):
    """The field as a surface to draw: from the eye to the floor, to reach_mm
    or to longest mm, whichever comes first."""
    eye, reach = np.array(sight.at, float), min(sight.reach_mm, longest)
    try:
        edge = outline(sight, 120) @ frame(sight)
    except Unknown as reason:
        raise Refusal(BAD_REQUEST, f"sight {sight.name!r}: {reason}") from None
    t = np.full(len(edge), reach)
    if sight.floor_mm is not None:
        t = np.minimum(t, _floor_distances(eye, edge, sight.floor_mm, reach))
    ring = np.arange(len(edge))
    faces = np.stack([np.zeros_like(ring), ring + 1, (ring + 1) % len(edge) + 1], axis=1)
    return pv.PolyData.from_regular_faces(np.vstack([eye, eye + edge * t[:, None]]), faces)
