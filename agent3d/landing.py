"""Landings of the whole assembly on a flat floor, simulated in time (R-DROP-006).

The assembly is one rigid body: mass, centre of mass and inertia tensor from
its bodies, as `rest` weighs them. The floor is a plane without friction. It
reaches the thing in three ways:

- a hard body: its hull corners, each with a penalty force K_HARD · (how far
  it is under the floor). K_HARD says "hard", not a number: the peak force of a
  hard hit goes with its square root, so only the order of that g is meant; a
  hard touch is judged `short` whatever the number.
- a squashed soft body: its `force` curve on how far the floor has gone into
  it, applied at the middle of its corners that are under the floor.
- a sprung (axis) or radial group: the same, but the depth is d = s · cos a and
  the force on the floor F(s) / cos a (a: the angle of the floor's push to the
  axis, of a radial one to the plane across it), hard beyond 45°. A group has no
  mass of its own: its travel s follows the floor at once.

Beyond its travel a soft thing is hard (the penalty again). A wall (`wall_mm`)
sets a hard body back as the static analysis has it, but once, for the
direction the thing arrives from. The run goes by symplectic Euler steps, each
so short that the stiffest contact that is on has 30 steps in a period.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from typing import NamedTuple

import numpy as np
from scipy.spatial.transform import Rotation

from . import rest

K_HARD = 2e4
"""N/mm of a hard corner under the floor"""
GRAVITY = 9.81
_MM = 1000.0  # mm per m, and mN per N: a [mm/s2] = 1000 · F [N] / m [kg]
_DT_MAX, _T_MAX = 5e-5, 0.05
"""s: the longest step; the longest landing"""
_PER_PERIOD = 30
_AZIMUTHS, _TILTS = 8, 3


class Thing(NamedTuple):
    mass: float
    """kg"""
    centre: np.ndarray
    """mm, in the axes of the model"""
    inertia: np.ndarray
    """kg·mm² about the centre"""


def weigh(parts):
    """The Thing of the bodies, which all have a known mass."""
    masses = np.array([rest.mass_of(p) for p in parts]) / 1000
    centres = np.array([rest.centroid_of(p) for p in parts])
    centre = masses @ centres / masses.sum()
    inertia = np.zeros((3, 3))
    for part, mass, at in zip(parts, masses, centres):
        if part.shape is None:
            x, y, z = np.diff(np.reshape(part.bounds, (3, 2)))[:, 0] ** 2
            own = mass / 12 * np.diag([y + z, x + z, x + y])
        else:
            own = np.array(part.shape.matrix_of_inertia) * mass / rest._volume(part)
        arm = at - centre
        inertia += own + mass * (arm @ arm * np.eye(3) - np.outer(arm, arm))
    return Thing(float(masses.sum()), centre, inertia)


class Soft(NamedTuple):
    name: str
    where: slice
    """its corners among the points"""
    spring: object
    """a drop.Spring with a curve and a travel"""
    slope: float
    """N/mm, the steepest of its curve"""


class Contacts(NamedTuple):
    points: np.ndarray
    """the corners of all, from the centre of mass: the hard ones first"""
    wall: np.ndarray
    """of each hard corner: how much sooner than the body it is reached, mm"""
    hard: list
    """the body of each hard corner"""
    soft: list


def contacts(thing, clouds, stops, walls=None):
    """What the floor may meet. walls: {hard body: mm}."""
    softs = {key for spring in stops.springs for key in spring.ids}
    hard = [key for key in sorted(clouds) if key not in softs]
    points = [clouds[key] - thing.centre for key in hard]
    named = [key for key, cloud in zip(hard, points) for _ in cloud]
    pieces, start = [], sum(map(len, points))
    for spring in stops.springs:
        groups = [spring.ids] if spring.axis is not None else [(key,) for key in spring.ids]
        for ids in groups:
            cloud = np.vstack([clouds[key] - thing.centre for key in ids])
            slope = float(np.max(np.diff(spring.curve[:, 1]) / np.diff(spring.curve[:, 0])))
            pieces.append(Soft(ids[0], slice(start, start + len(cloud)), spring, max(slope, 1.0)))
            points.append(cloud)
            start += len(cloud)
    wall = np.array([(walls or {}).get(key, 0.0) for key in named])
    return Contacts(np.vstack(points), wall, named, pieces)


def _push(soft, depth, cos, cos_min):
    """(N on the floor, the travel used, N/mm) of a soft thing the floor is `depth` deep in."""
    spring = soft.spring
    if cos < cos_min:  # beyond 45°: hard
        return K_HARD * depth, 0.0, K_HARD
    used = depth / cos
    if used <= spring.travel:
        return float(np.interp(used, *spring.curve.T)) / cos, used, soft.slope / cos ** 2
    return (float(np.interp(spring.travel, *spring.curve.T)) / cos
            + K_HARD * (depth - spring.travel * cos), used, K_HARD)


def _turn(w):
    """The matrix of a turn by the vector w, rad."""
    return Rotation.from_rotvec(w).as_matrix() if w @ w > 1e-24 else np.eye(3)


def run(thing, floor, cos_min, spin, speed):
    """A landing from the arrival: spin = the matrix R (body to world) and the
    angular velocity of the body, rad/s; speed in mm/s down. -> the record."""
    (R, w_body), inverse = spin, np.linalg.inv(thing.inertia)
    points, hard = floor.points, len(floor.wall)
    arm = (points ** 2).sum(axis=1).max()
    reach = 1 / thing.mass + arm / np.linalg.eigvalsh(thing.inertia)[0]
    z0 = -(points @ R[2]).min()
    v, w, t = -speed, R @ w_body, 0.0
    log, deepest = [], np.zeros(hard)
    used = np.zeros(len(floor.soft))
    hit = np.zeros(len(floor.soft))
    while t < _T_MAX:
        z = z0 + points @ R[2]
        depth = np.maximum(floor.wall - z[:hard], 0.0)
        pressed = depth > 0
        force, torque, stiff = 0.0, np.zeros(2), K_HARD * pressed.sum()
        if pressed.any():
            f = K_HARD * depth[pressed]
            at = (R @ points[:hard][pressed].T)[:2]
            force, torque = f.sum(), np.array([at[1] @ f, -(at[0] @ f)])
            deepest = np.maximum(deepest, depth)
        for i, soft in enumerate(floor.soft):
            under = z[soft.where] < 0
            if not under.any():
                continue
            d = -z[soft.where].min()
            cos = R[2] @ soft.spring.axis if soft.spring.axis is not None else 1.0
            if soft.spring.radial:
                cos = math.sqrt(max(1 - cos * cos, 0.0))
            n, s, k = _push(soft, d, cos, cos_min)
            at = R @ points[soft.where][under].mean(axis=0)
            force, torque, stiff = force + n, torque + n * np.array([at[1], -at[0]]), stiff + k
            used[i] = max(used[i], s)
            hit[i] = max(hit[i], d if s == 0 else 0.0)
        if force == 0 and log:
            break  # it has left the floor
        inertia = R @ thing.inertia @ R.T
        torque = np.array([*torque, 0.0]) * _MM
        alpha = R @ inverse @ R.T @ (torque - np.cross(w, inertia @ w))
        if force:
            log.append((force, alpha, w, R))
        dt = min(_DT_MAX, 1 / (_PER_PERIOD * math.sqrt(_MM * stiff * reach))) if stiff else _DT_MAX
        v += (_MM * force / thing.mass - GRAVITY * _MM) * dt
        z0 += v * dt
        w = w + alpha * dt
        R = _turn(w * dt) @ R
        t += dt
    return log, deepest, used, hit


def record(thing, floor, log, deepest, used, hit, far):
    """The numbers of a landing from its log."""
    force = np.array([row[0] for row in log])
    alpha, omega, R = (np.array([row[i] for row in log]) for i in (1, 2, 3))
    peak = int(force.argmax())
    reach = np.einsum("tij,j->ti", R, far)
    felt = (force[:, None] / thing.mass * np.array([0, 0, 1.0])
            + (np.cross(alpha, reach) + np.cross(omega, np.cross(omega, reach))) / _MM)
    weight = thing.mass * GRAVITY
    return dict(
        g=float(force[peak] / weight), g_far=float(np.linalg.norm(felt, axis=1).max() / GRAVITY),
        load=dict(accel_g=(-force[peak] / weight * R[peak][2]).tolist(),
                  angular_rad_s2=(-R[peak].T @ alpha[peak]).tolist(),
                  about=thing.centre.tolist()),
        hard=sorted({floor.hard[j] for j in np.flatnonzero(deepest > rest.TOUCH_MM)}
                    | {s.name for s, d in zip(floor.soft, hit) if d > rest.TOUCH_MM}),
        bottoms_out=[s.name for s, u in zip(floor.soft, used) if u > s.spring.travel],
        soft_mm={s.name: float(min(u, s.spring.travel)) for s, u in zip(floor.soft, used) if u})


def _basis(down):
    """Two axes across `down`: the first the model axis least along it."""
    one = np.cross(down, np.eye(3)[np.abs(down).argmin()])
    one /= np.linalg.norm(one)
    return one, np.cross(down, one)


def arrivals(down, tilt_deg):
    """[(the way down at arrival, the way it is tilted to, the axis it tips about, tilt)] from a rest."""
    one, two = _basis(down)
    found = [(down, one, np.cross(down, one), 0.0)]
    for tilt in np.linspace(0, tilt_deg, _TILTS + 1)[1:]:
        for turn in np.arange(_AZIMUTHS) * 2 * math.pi / _AZIMUTHS:
            toward = math.cos(turn) * one + math.sin(turn) * two
            at = math.radians(tilt)
            found.append((math.cos(at) * down + math.sin(at) * toward, toward,
                          np.cross(down, toward), float(tilt)))
    return found if tilt_deg else found[:1]


def land(parts, clouds, stops, positions, drop, cos_min):
    """{"landings": …} of the worst landings, or why none were run."""
    if absent := [s.ids[0] for s in stops.springs if s.curve is None]:
        return dict(landings_not_known=f"no force curve of {', '.join(absent)}")
    thing = weigh(parts)
    far = np.vstack(list(clouds.values())) - thing.centre
    far = far[(far ** 2).sum(axis=1).argmax()]
    speed = math.sqrt(2 * GRAVITY * _MM * drop.height_mm)
    rows = []
    for number, position in enumerate(positions):
        for down, toward, axis, tilt in arrivals(np.array(position["down"]), drop.tilt_deg):
            down = down / np.linalg.norm(down)
            R = Rotation.align_vectors([[0, 0, -1.0]], [down])[0].as_matrix()
            walls = {key: sum(o.wall * b[0] for o, b in stops.between(key, None, down[None]))
                     for key in clouds} if any(s.wall for s in stops.springs) else None
            floor = contacts(thing, clouds, stops, walls)
            log, deepest, used, hit = run(thing, floor, cos_min,
                                          (R, drop.spin_rad_s * axis / np.linalg.norm(axis)), speed)
            if log:  # else it did not reach the floor within the run
                    rows.append(dict(rest=number, tilt_deg=round(tilt, 1), toward=_round(toward), down=_round(down),
                                 **record(thing, floor, log, deepest, used, hit, far)))
    return dict(rows=rows)


def _round(values, digits=3):
    return [round(float(v), digits) + 0.0 for v in values]
