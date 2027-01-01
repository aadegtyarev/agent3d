"""Where a face comes from: while `origin` builds the model, the build123d operations that make
shapes note their operands and the lines of the project that called them; `walk` goes back
from a point to the operation whose surface it lies on. Off unless `recording` runs."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import functools
import inspect
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass

import build123d as cad
from build123d.topology import three_d

TOLERANCE_MM = 0.05
"""a point is on a surface within this: findings are rounded to 0.01 mm"""
SNAP_MM = 3.0
"""a point of a finding may lie this far off the surface (the middle of a wall, the centre of an
overhanging piece of a layer): the nearest point of the surface is asked about"""
FRAMES = 3
"""the lines of the project kept for an operation, the nearest first"""
MOVES = ("moved", "located")
"""the operations that keep every face and put it elsewhere"""
JOINS = {"cut": "the tool", "fuse": "the added body", "intersect": "the other body"}
"""the operations of two bodies: what the face came from when it is not the first one's"""
HOOKS = {cad.Shape: ("cut", "fuse", "intersect", "moved", "located", "mirror", "clean", "fix"),
         three_d.Mixin3D: ("fillet", "chamfer", "offset_3d"),
         cad.Solid: ("extrude", "revolve", "sweep", "loft", "make_box", "make_cylinder", "make_cone",
                     "make_sphere")}
"""the operations that make a shape, by the class that has them"""
ALIAS = {"__add__": "fuse"}
"""a compound fuses by its own `+`"""
KEEPS = ("moved", "located", "clean", "fix")
"""these and the shapes put together by `Compound(...)` keep the faces of their operand"""


@dataclass(frozen=True)
class Record:
    op: str
    operands: tuple
    frames: tuple
    """(file under the project, line, function), the nearest first"""
    keeps: bool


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


_OWN = os.path.dirname(__file__) + os.sep


def _operands(args, kwargs):
    """The solids and faces given to an operation: what it could take a face from."""
    found = []
    for value in (*args, *kwargs.values()):
        found += [one for one in (value if isinstance(value, (list, tuple)) else (value,))
                  if isinstance(one, cad.Shape) and not isinstance(one, (cad.Edge, cad.Wire, cad.Vertex))]
    return tuple(found)


def _note(name, args, kwargs, result, keeps):
    """Note the shapes that the call gave (`intersect` gives a list of them)."""
    pieces = [one for one in (result if isinstance(result, (list, tuple)) else [result])
              if isinstance(one, cad.Shape)]
    if not pieces or not (frames := _frames(sys._getframe(2))):
        return
    made = name == "__init__"  # a shape drawn, not taken from another
    given = _operands(args, kwargs)
    for one in pieces:
        operands = () if made and isinstance(one, (cad.BasePartObject, cad.BaseSketchObject)) \
            else tuple(other for other in given if other is not one)
        record = RECORDS.setdefault(one, Record(type(one).__name__ if made else ALIAS.get(name, name),
                                                operands, frames, keeps or name in KEEPS))
        if not (record.keeps or isinstance(one, cad.Solid)):  # `.solids()` of a result gives them again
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
    """Note the operations that the files under root call."""
    global _ROOT
    _ROOT = str(root) + os.sep
    RECORDS.clear()
    done = [_hook(owner, name) for owner, names in HOOKS.items() for name in names]
    done += [_hook(cad.Compound, "__init__", keeps=True), _hook(cad.Compound, "__add__"), _hook(cad.BasePartObject, "__init__"),
             _hook(cad.BaseSketchObject, "__init__")]
    try:
        yield
    finally:
        for owner, name, original in done:
            setattr(owner, name, original)
        _ROOT = None


def distance(shape, point):
    """How far the point is from the surface of the shape, inside or out."""
    return shape.distance_to(cad.Vertex(*point))


def nearest(shape, point):
    """(the distance, the point of the surface of the shape nearest to the point)."""
    gap, on, _ = shape.distance_to_with_closest_points(cad.Vertex(*point))
    return gap, (on.X, on.Y, on.Z)


def _before(shape, operand, point):
    """The point where it was before a move."""
    there = cad.Vertex(*point).moved((shape.location * operand.location.inverse()).inverse())
    return there.X, there.Y, there.Z


def walk(shape, point):
    """(steps, the shape that has no record or None): the operations whose surface holds the point,
    from the last back to the one that made the face. A step is a dict: the operation, its
    file, line and function, `via` (its callers), and the distance of the point from the surface
    of what it took the face from (none when it took nothing)."""
    global _depth
    steps, _depth = [], _depth + 1  # the walk makes shapes of its own
    try:
        while (record := RECORDS.get(shape)) is not None:
            if record.op in MOVES:
                shape, point = record.operands[0], _before(shape, record.operands[0], point)
                continue
            gap, number = min(((distance(one, point), number)
                                    for number, one in enumerate(record.operands)), default=(None, None))
            made = gap is None or gap > TOLERANCE_MM  # no operand holds it: this did
            if made or (not record.keeps and number):  # a face of the tool, of the added body
                file, line, function = record.frames[0]
                steps.append(dict(op=record.op, file=file, line=line, function=function,
                                  via=[f"{f}:{n} {c}()" for f, n, c in record.frames[1:]],
                                  role=None if made else JOINS.get(record.op),
                                  distance_mm=None if gap is None else round(gap, 3)))
            if made:
                return steps, None
            shape = record.operands[number]
        return steps, shape
    finally:
        _depth -= 1
