"""Where a face comes from: while `origin` builds the model, the build123d operations that make
shapes note their operands and the lines of the project that called them; `walk` goes back from
a point, asking the history that build123d keeps of each operation (`ShapeHistory`) which input
brought the face under the point. Off unless `recording` runs."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import functools
import inspect
import math
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass

import build123d as cad
from build123d.topology import three_d

_OWN = os.path.dirname(__file__) + os.sep
TOLERANCE_MM = 0.05
"""a point is on a surface within this: findings are rounded to 0.01 mm"""
SNAP_MM = 0.15
"""a point of a finding may lie this far off the surface: the nearest point of it is asked about"""
FRAMES = 3
"""the lines of the project kept for an operation, the nearest first"""
STEPS = 10000
JOINS = {"cut": "the tool", "fuse": "the added body", "intersect": "the other body"}
"""the operations of two bodies: what the face came from when it is not the first one's"""
HOOKS = {cad.Shape: ("cut", "fuse", "intersect", "moved", "located", "mirror", "clean", "fix"),
         three_d.Mixin3D: ("fillet", "chamfer", "offset_3d"),
         cad.Solid: ("extrude", "revolve", "sweep", "loft", "make_box", "make_cylinder", "make_cone",
                     "make_sphere")}
"""the operations that make a shape, by the class that has them"""
ALIAS = {"__add__": "fuse"}
"""a compound fuses by its own `+`"""
KEEPS = ("moved", "located", "mirror", "clean", "fix")
"""these and the shapes put together by `Compound(...)` keep the faces of their operand"""


@dataclass(frozen=True)
class Record:
    op: str
    operands: tuple
    frames: tuple
    """(file under the project, line, function), the nearest first"""
    keeps: bool
    back: object = None
    """where a point of the result was before the operation, when it moves the shape"""


RECORDS = {}
"""shape -> its Record; a shape is the same by its place in the kernel, so `.solids()` of a
compound is found too"""
_ROOT = None
_depth = 0


def _frames(frame):
    """The lines of the project (not its libraries, not agent3d) up the stack."""
    found = []
    while frame and len(found) < FRAMES:
        file = frame.f_code.co_filename
        if file.startswith(_ROOT) and "site-packages" not in file and not file.startswith(_OWN):
            found.append((file[len(_ROOT):], frame.f_lineno, frame.f_code.co_name))
        frame = frame.f_back
    return tuple(found)


def _operands(args, kwargs):
    """The solids and faces given to an operation: what it could take a face from."""
    found = []
    for value in (*args, *kwargs.values()):
        found += [one for one in (value if isinstance(value, (list, tuple)) else (value,))
                  if isinstance(one, cad.Shape) and not isinstance(one, (cad.Edge, cad.Wire, cad.Vertex))]
    return tuple(found)


def _back(name, one, operands, args, kwargs):
    """The function that takes a point of `one` back to its operand, for a move or a mirror."""
    if name == "mirror":
        plane = next(iter(args[1:]), kwargs.get("mirror_plane")) or cad.Plane.XY

        def reflected(point):
            v = cad.Vector(*point)
            there = v - plane.z_dir * (2 * (v - plane.origin).dot(plane.z_dir))
            return there.X, there.Y, there.Z
        return reflected
    if name in ("moved", "located") and operands:
        before = (one.location * operands[0].location.inverse()).inverse()

        def moved(point):
            there = cad.Vertex(*point).moved(before)
            return there.X, there.Y, there.Z
        return moved
    return None


def _note(name, args, kwargs, result, keeps):
    """Note the shapes that the call gave (`intersect` gives a list of them)."""
    pieces = [one for one in (result if isinstance(result, (list, tuple)) else [result])
              if isinstance(one, cad.Shape)]
    if not pieces or not (frames := _frames(sys._getframe(2))):
        return
    made = name == "__init__"  # a shape drawn, not taken from another
    name = ALIAS.get(name, name)
    given = _operands(args, kwargs)
    for one in pieces:
        operands = () if made and isinstance(one, (cad.BasePartObject, cad.BaseSketchObject)) \
            else tuple(other for other in given if other != one)
        record = RECORDS.setdefault(one, Record(
            type(one).__name__ if made else name, operands, frames, keeps or name in KEEPS,
            _back(name, one, operands, args, kwargs)))
        if not made and not isinstance(one, cad.Solid):  # `.solids()` of a result gives them again
            for solid in one.solids():
                RECORDS.setdefault(solid, record)


def _hook(owner, name, keeps=False):
    """`owner.name` noted when the project calls it, not when build123d calls it inside another."""
    original = inspect.getattr_static(owner, name)
    method = original.__func__ if isinstance(original, classmethod) else original

    @functools.wraps(method)
    def noted(*args, **kwargs):
        global _depth
        outer = not _depth
        _depth += 1
        try:
            result = method(*args, **kwargs)
        finally:
            _depth -= 1
        if outer:
            _note(name, args, kwargs, args[0] if name == "__init__" else result, keeps)
        return result

    setattr(owner, name, classmethod(noted) if isinstance(original, classmethod) else noted)
    return owner, name, original


@contextmanager
def recording(root):
    """Note the operations that the files under root call; forget them at the end."""
    global _ROOT
    _ROOT = str(root) + os.sep
    done = [_hook(owner, name) for owner, names in HOOKS.items() for name in names]
    done += [_hook(cad.Compound, "__init__", keeps=True), _hook(cad.BasePartObject, "__init__"),
             _hook(cad.BaseSketchObject, "__init__"), _hook(cad.Compound, "__add__")]
    try:
        yield
    finally:
        for owner, name, original in done:
            setattr(owner, name, original)
        _ROOT = None
        RECORDS.clear()


def under(shape, point):
    """(the distance, the face) of the surface of the shape nearest to the point. A solid measures
    0 from any point inside it, so the faces are asked."""
    vertex = cad.Vertex(*point)
    return min(((face.distance_to(vertex), number, face) for number, face in enumerate(shape.faces())),
               default=(math.inf, 0, None))[::2]


def nearest(shape, point):
    """(the distance, the point of the surface of the shape nearest to the point)."""
    gap, face = under(shape, point)
    _, on, _ = face.distance_to_with_closest_points(cad.Vertex(*point))
    return gap, (on.X, on.Y, on.Z)


def _holder(record, shape, point):
    """(the index of the operand that the face under the point came from, or None when the operation
    made it; how far the face is). The history of the operation says it; a shape without one is
    asked by the distance of each operand."""
    gap, face = under(shape, point)
    history = None if record.keeps else getattr(shape, "_history", None)
    if history is not None:
        if history.is_new(face.wrapped):
            return None, gap
        tools = record.operands[1:]
        gaps = [under(tool, point)[0] for tool in tools] if history.is_last(face.wrapped) else []
        # a face unified with the tool's (`clean`) is both; the point decides
        return (1 + gaps.index(min(gaps)) if gaps and min(gaps) <= TOLERANCE_MM else 0), gap
    near = min(((under(one, point)[0], number) for number, one in enumerate(record.operands)),
               default=(math.inf, None))
    return (near[1] if near[0] <= TOLERANCE_MM else None), near[0]


def walk(shape, point):
    """(steps, the shape that has no record or None): the operations whose surface holds the point,
    from the last back to the one that made the face. A step is a dict: the operation, its file,
    line and function, `via` (its callers), `role` (what a face that is not the first operand's
    came from) and the distance of the point from the face (none when it took nothing)."""
    global _depth
    steps, _depth = [], _depth + 1  # the walk makes shapes of its own
    try:
        for _ in range(STEPS):
            if (record := RECORDS.get(shape)) is None:
                return steps, shape
            if record.back:
                shape, point = record.operands[0], record.back(point)
                continue
            number, gap = _holder(record, shape, point)
            if number is None or (not record.keeps and number):  # made by it, or a tool's face
                file, line, function = record.frames[0]
                steps.append(dict(op=record.op, file=file, line=line, function=function,
                                  via=[f"{f}:{n} {c}()" for f, n, c in record.frames[1:]],
                                  role=None if number is None else JOINS.get(record.op),
                                  distance_mm=round(gap, 3) if record.operands else None))
            if number is None:
                return steps, None
            shape = record.operands[number]
        return steps, shape
    finally:
        _depth -= 1
