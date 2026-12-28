"""A product, or a part of it, that stands tilted comes apart along its own
axes. Their directions are taken from the flat faces of the bodies; the moves
along them are judged by paths.py on a copy of the state turned back, so that
they are answered as of the same bodies standing straight.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace
from itertools import permutations, product

import numpy as np

from agent3d.boxes import AXES, said, unit
from .prints import print_of

_FRAMES = {}
SAME = 1e-9
"""1 - the cosine of two directions that are one (about 0.003 degrees)"""
SHARED = 0.25
"""of the bodies with two flat faces at right angles, at least this share (and
two) must stand in one tilted frame to make it one of the state: a product or a
large part of it, not a pair of angled sensors"""


def normals(part):
    """(normals, mm2) of the flat faces, those of one line added up, the
    largest first."""
    if part.shape is None:
        return np.eye(3), np.ones(3)
    from agent3d import cad
    faces = [f for f in part.shape.faces() if f.geom_type == cad.cad.GeomType.PLANE]
    if not faces:
        return np.empty((0, 3)), np.empty(0)
    found = np.array([tuple(face.normal_at()) for face in faces])
    # One line, whichever way it looks: the first component that is not zero is positive.
    lead = found[np.arange(len(found)), np.argmax(np.abs(found) > 1e-5, axis=1)]
    found = found * np.sign(lead)[:, None]
    _, first, group = np.unique(found.round(5), axis=0, return_index=True, return_inverse=True)
    areas = np.bincount(group.ravel(), [face.area for face in faces])
    order = np.argsort(-areas, kind="stable")
    return found[first[order]], areas[order]


def own_frame(faces):
    """The turn whose axes are those of the largest faces, the nearest to none;
    None when the faces do not give two directions at right angles."""
    ordered = faces[0]
    for i, first in enumerate(ordered):
        square = np.flatnonzero(np.abs(ordered[i + 1:] @ first) < 1e-5)
        if len(square):
            second = ordered[i + 1 + square[0]]
            second = second - (first @ second) * first
            second /= np.linalg.norm(second)
            return _nearest(np.array((first, second, np.cross(first, second))).T)
    return None


def _nearest(axes):
    """Of the 24 ways to name the three axes, the turn nearest to none."""
    turns = (axes[:, order] * signs for order in permutations(range(3))
             for signs in product((1, -1), repeat=3))
    return max((turn for turn in turns if np.linalg.det(turn) > 0), key=np.trace)


def _straight(turn):
    return np.trace(turn) > 3 - SAME


def _same(one, other):
    return one is not None and np.trace(one.T @ other) > 3 - 4 * SAME


def _remembered(part, kept):
    """own_frame of a body, found once for a shape in its place."""
    known = print_of(part)
    if known not in _FRAMES or known is None:
        key = known and f"frame {known}"
        if key and kept is not None and key in kept:
            turn = kept.take(key)
        else:
            turn = own_frame(normals(part))
            turn = None if turn is None else turn.tolist()
        _FRAMES[known] = turn
    if known and kept is not None:
        kept.asked[f"frame {known}"] = _FRAMES[known]
    turn = _FRAMES[known]
    return None if turn is None else np.array(turn)


class Tilted:
    """The tilted frames of the bodies of a state. paths_of(scene) gives the
    Paths that judges a turned copy of it."""

    def __init__(self, scene, order, paths_of, kept=None):
        self.scene, self.order, self.paths_of = scene, order, paths_of
        self.parts = {part.id: part for part in scene.instances}
        self.own = {key: _remembered(self.parts[key], kept) for key in order}
        self.frames, self.copies = [], {}
        turns = [turn for turn in self.own.values() if turn is not None]
        for turn in turns:
            if _straight(turn) or any(_same(one, turn) for one in self.frames):
                continue
            if sum(_same(other, turn) for other in turns) >= max(2, SHARED * len(turns)):
                self.frames.append(turn)
        self.parts_of = {}
        """{moves: {id: body turned back}} of the ways judged in a frame"""

    def straight(self, key):
        """Do the faces of the body not say that it stands tilted?"""
        return self.own[key] is None or _straight(self.own[key])

    def bounds(self, key):
        """The box of a body in its own frame: its size however it stands."""
        for n, turn in enumerate(self.frames):
            if _same(self.own[key], turn):
                return self._copy(n).parts[key].bounds
        return self.parts[key].bounds

    def _copy(self, n):
        """The Paths of the state turned back by the frame n."""
        if n not in self.copies:
            turn = self.frames[n]
            parts = tuple(_turned(part, turn.T) if part.id in self.own else part
                          for part in self.scene.instances)
            screws = tuple(replace(screw, at=tuple(map(float, turn.T @ screw.at)),
                                   axis=_direction(turn.T, screw.axis))
                           for screw in self.scene.screws)
            self.copies[n] = self.paths_of(replace(self.scene, instances=parts, screws=screws))
        return self.copies[n]

    def ways(self, groups):
        """{(group, direction): way} along the axes of every frame: a body of a
        tilted product moves along them however its own faces stand."""
        found = {}
        for n, turn in enumerate(self.frames):
            asked = [(group, axis) for group in groups for axis in AXES
                     if _direction(turn, axis) not in AXES]
            paths = self._copy(n)
            for (group, axis), way in paths.straight(asked).items():
                found.setdefault((group, _direction(turn, axis)), self._back(n, paths, way))
        return found

    def shifted(self, units, standing):
        """{(group, name): way} of the two moves along the axes of a frame."""
        found = {}
        for n in range(len(self.frames)):
            paths = self._copy(n)
            for (group, _), way in paths.shifted(units, standing).items():
                way = self._back(n, paths, way)
                name = "shift " + " then ".join(f"{said(axis)} {mm:g}" for axis, mm in way["moves"])
                found[group, name] = way
        return found

    def _back(self, n, paths, way):
        """A way of the turned copy as it is said of the state."""
        turn = self.frames[n]
        moves = tuple((_direction(turn, axis), mm) for axis, mm in way["moves"])
        short = paths.short.get(way["moves"], {})
        self.parts_of[moves] = paths.parts
        paths.outer.short.setdefault(moves, {}).update(
            {pair: _at(turn, row) for pair, row in short.items()})
        return dict(way, moves=moves,
                    seen={pair: _at(turn, row) for pair, row in way["seen"].items()})


def _direction(turn, axis):
    """A direction turned: a signed axis where it is one, else a short vector."""
    way = turn @ unit(axis)
    for name in AXES:
        if way @ unit(name) > 1 - SAME:
            return name
    return tuple(round(float(value), 6) + 0.0 for value in way)


def _at(turn, row):
    if "at" not in row:
        return row
    return dict(row, at=[round(float(value), 2) + 0.0 for value in turn @ row["at"]])


def _turned(part, turn):
    from agent3d import cad
    if part.wire:
        return part
    pose = np.eye(4)
    pose[:3, :3] = turn
    solid = part.shape if part.shape is not None else cad.box(*part.bounds)
    return cad.reshaped(part, cad.posed(solid, pose))
