"""What to dimension on a part, read from its exact geometry.

Sizes are edges between coordinates of one axis. Coordinates closer than 0.05 mm
are one, and an edge that would close a loop is dropped, so no dimension repeats
or follows from the others. Needs the extra [cad].
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from collections import Counter
from dataclasses import dataclass

import build123d as cad
from nanocct.BRepTools import BRepTools

SAME = .05          # mm: closer coordinates are one
CAP = 8             # dimensions on one side of a view
MOST = 12           # the same for holes and windows, which matter more than steps
NEAR = 1.0          # mm: no shorter dimension, no face this close to a dimensioned one
AXES = (cad.Vector(1, 0, 0), cad.Vector(0, 1, 0), cad.Vector(0, 0, 1))


def number(value):
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def axis_of(vector):
    """The index of the model axis along the vector; None when it is slanted."""
    return next((i for i in range(3) if abs(vector.dot(AXES[i])) > .9999), None)


def across(i):
    return [j for j in range(3) if j != i]


@dataclass
class Dim:
    axis: int
    a: float
    b: float
    view: str
    prefix: str = ""
    ends: tuple = None      # where the extension lines start, across the dimension


@dataclass
class Round:
    """A cylinder around a model axis: a hole, a boss, or only an arc."""
    axis: int
    at: tuple               # a point of its axis
    radius: float
    lo: float
    hi: float
    angle: float = 0.0
    hole: bool = True
    depth: float = None     # of a blind hole
    sides: int = 0          # of a polygon hole; the radius is then to its flats
    outer: bool = False     # the outline of the part itself

    @property
    def full(self):
        return self.angle > 2 * math.pi - .01


def _solid_at(part, point):
    return any(solid.is_inside(point) for solid in part.solids())


def _blind(part, r):
    """Is one end of the hole closed: solid all around just past it, not only on
    the axis (a counterbore, a drill point)?"""
    j, k = across(r.axis)
    past = SAME + .03 * r.radius
    for end in (r.lo - past, r.hi + past):
        ring = []
        for n in range(8):
            point = list(r.at)
            point[r.axis] = end
            point[j] += .97 * r.radius * math.cos(n * math.pi / 4 + .2)
            point[k] += .97 * r.radius * math.sin(n * math.pi / 4 + .2)
            ring.append(cad.Vector(*point))
        if all(_solid_at(part, point) for point in ring):
            return True
    return False


def _rounds(part):
    """The cylinders along model axes, faces of one surface joined; also how
    many whole ones lie along slanted axes."""
    found, slanted = {}, 0
    for face in part.faces().filter_by(cad.GeomType.CYLINDER):
        axis = face.axis_of_rotation
        i = axis_of(axis.direction)
        u0, u1, *_ = BRepTools.UVBounds_s(face.wrapped)
        if i is None:
            slanted += u1 - u0 > 2 * math.pi - .01
            continue
        lo, hi = _extent(face)[i]
        at = tuple(0.0 if j == i else tuple(axis.position)[j] for j in range(3))
        key = (i, tuple(round(v, 2) for v in at), round(face.radius, 2), round(lo, 1), round(hi, 1))
        item = found.setdefault(key, Round(i, at, face.radius, lo, hi))
        item.angle += u1 - u0
        point = face.position_at(.5, .5)
        radial = point - cad.Vector(*at) - AXES[i] * tuple(point)[i]
        item.hole = face.normal_at(point).dot(radial) < 0
    return list(found.values()), slanted


def _planes(part):
    """(axis, coordinate, outward sign, face) of the faces across a model axis,
    and the slanted flat faces."""
    out, slanted = [], []
    for face in part.faces().filter_by(cad.GeomType.PLANE):
        normal = face.normal_at()
        i = axis_of(normal)
        if i is None:
            slanted.append(face)
        else:
            out.append((i, tuple(face.center())[i], 1 if normal.dot(AXES[i]) > 0 else -1, face))
    return out, slanted


def _polygons(planes):
    """Regular polygon holes, the printable way to draw a round one."""
    found = {}
    for i, level, _, face in planes:
        for wire in face.inner_wires():
            edges = wire.edges()
            if len(edges) < 6 or any(e.geom_type != cad.GeomType.LINE for e in edges):
                continue
            centre = sum((e @ .5 for e in edges), cad.Vector()) / len(edges)
            flats = [(e @ .5 - centre).length for e in edges]
            if max(flats) - min(flats) > SAME:
                continue
            at = tuple(0.0 if j == i else tuple(centre)[j] for j in range(3))
            key = (i, tuple(round(v, 1) for v in at), round(flats[0], 1))
            found.setdefault(key, (Round(i, at, flats[0], level, level, 2 * math.pi,
                                         sides=len(edges)), []))[1].append(level)
    for item, levels in found.values():
        item.lo, item.hi = min(levels), max(levels)
    return [item for item, _ in found.values()]


def _inside_polygon(face, holes):
    """Is this slanted face a side of one of the polygon holes?"""
    centre, normal = tuple(face.center()), face.normal_at()
    return any(abs(normal.dot(AXES[r.axis])) < SAME
               and math.dist([centre[j] for j in across(r.axis)],
                             [r.at[j] for j in across(r.axis)]) < r.radius * 1.2 for r in holes)


def _extent(shape):
    box = shape.bounding_box()
    return tuple(zip(tuple(box.min), tuple(box.max)))


def _polygons(part, planes):
    """Regular polygon holes, the printable way to draw a round one, and their
    side faces; polygon bosses are left out."""
    owners = {}
    for face in part.faces():
        for edge in face.edges():
            owners.setdefault(edge, []).append(face)
    found, sides = {}, []
    for i, _, _, face in planes:
        for wire in face.inner_wires():
            edges = wire.edges()
            if len(edges) < 6 or any(e.geom_type != cad.GeomType.LINE for e in edges):
                continue
            centre = sum((e @ .5 for e in edges), cad.Vector()) / len(edges)
            flats = [(e @ .5 - centre).length for e in edges]
            walls = [f for e in edges for f in owners[e] if not f.is_same(face)]
            if max(flats) - min(flats) > SAME or any(
                    f.geom_type != cad.GeomType.PLANE or abs(f.normal_at().dot(AXES[i])) > .01
                    or f.normal_at().dot(f.center() - centre) > 0 for f in walls):
                continue
            ends = [end for f in walls for end in _extent(f)[i]]
            at = tuple(0.0 if j == i else tuple(centre)[j] for j in range(3))
            key = (i, tuple(round(v, 1) for v in at), round(flats[0], 1), round(min(ends), 1), round(max(ends), 1))
            found[key] = Round(i, at, flats[0], min(ends), max(ends), 2 * math.pi, sides=len(edges))
            sides += walls
    return list(found.values()), sides


def _openings(planes):
    """Rectangular windows and slots: (axis of view, extent)."""
    out = {}
    for i, _, _, face in planes:
        for wire in face.inner_wires():
            edges = wire.edges()
            lines = [e for e in edges if e.geom_type == cad.GeomType.LINE]
            arcs = [e for e in edges if e.geom_type == cad.GeomType.CIRCLE]
            rectangle = len(lines) == 4 and not arcs
            slot = len(lines) == 2 and len(arcs) == 2
            if (rectangle or slot) and all(axis_of(e % 0) is not None for e in lines):
                extent = _extent(wire)
                out[(i,) + tuple(round(v, 1) for j in across(i) for v in extent[j])] = (i, extent)
    return list(out.values())


class Plan:
    """The views, the dimensions, the hole notes and what stays without one."""

    def __init__(self, part):
        self.part = part
        self.box = _extent(part)
        self.size = [b - a for a, b in self.box]
        self.rounds, self.slanted_rounds = _rounds(part)
        self.planes, slanted = _planes(part)
        polygons, sides = _polygons(part, self.planes)
        self.slanted = sum(not any(f.is_same(s) for s in sides) for f in slanted)
        # The flats of a polygon hole are not steps of the part.
        self.planes = [p for p in self.planes if not any(p[3].is_same(s) for s in sides)]
        self.rounds += polygons
        for r in self.rounds:
            if r.full and r.hole and _blind(part, r):
                r.depth = r.hi - r.lo
        self.dims, self.callouts = [], []
        self._middle = set()        # inside a row of equal windows: left to the reader
        self._values, self._parent = ([], [], []), ({}, {}, {})
        self._views()
        self._base = [self.box[i][self.low_end[i]] for i in range(3)]
        self._round_body()
        for i in range(3):
            if not self.known(i, *self.box[i]):
                self.join(i, *self.box[i])
                self.dims.append(Dim(i, *self.box[i], self.view_of[i]))
        self._holes()
        self._windows()
        self._levels()
        self._anchor()

    def _views(self):
        """The main view looks where most round features are, then along the
        thinnest side; first angle places the other two."""
        round_along = Counter(r.axis for r in self.rounds if r.full)
        depth = min(range(3), key=lambda i: (-round_along[i], self.size[i]))
        up = AXES[1 if depth == 2 else 2]
        centre = self.part.bounding_box().center()
        to = max((AXES[depth], -AXES[depth]), key=lambda t: len(
            self.part.drawing_view(centre + t * 1000, up, centre)[0]))
        right = up.cross(to)
        self.views = {"front": (to, up, right), "left": (-right, up, to), "top": (up, -to, right)}
        h, v = axis_of(right), axis_of(up)
        self.depth = depth
        self.look = {depth: "front", h: "left", v: "top"}
        self.view_of = {h: "front", v: "front", depth: "left"}
        faces = [(f.area, c) for i, c, _, f in self.planes if i == depth]
        big = max(faces)[1] if faces else self.box[depth][0]
        self.low_end = {h: int(right.dot(AXES[h]) < 0), v: 0,
                        depth: int(big - self.box[depth][0] > self.box[depth][1] - big)}
        self.projected, self.seen, self.behind = {}, {}, {}
        for name, (to, up, right) in self.views.items():
            self.projected[name] = self.part.drawing_view(centre + to * 10000, up, centre)
            for store, edges in zip((self.seen, self.behind), self.projected[name]):
                points = [edge @ (n / 8) for edge in edges for n in range(9)]
                store[name] = [{axis_of(way): tuple(centre)[axis_of(way)] + shift * way.dot(AXES[axis_of(way)])
                                for way, shift in ((right, p.X), (up, p.Y))} for p in points]

    def _node(self, i, value):
        for n, known in enumerate(self._values[i]):
            if abs(known - value) < SAME:
                return n
        self._values[i].append(value)
        return len(self._values[i]) - 1

    def _root(self, i, value):
        node = self._node(i, value)
        while node in self._parent[i]:
            node = self._parent[i][node]
        return node

    def known(self, i, a, b):
        return self._root(i, a) == self._root(i, b)

    def join(self, i, a, b):
        if not self.known(i, a, b):
            self._parent[i][self._root(i, a)] = self._root(i, b)

    def _centres(self, view, i, value, j):
        """Where along j the holes seen as circles have this coordinate of i."""
        return [r.at[j] for r in self.rounds
                if r.full and self.look[r.axis] == view and abs(r.at[i] - value) < SAME]

    def _on_view(self, dim, value):
        """Is this end of a dimension something the view shows?"""
        return (dim.axis == self.depth        # a floor inside a shell is hidden
                or any(abs(value - end) < SAME for end in self.box[dim.axis])
                or any(r.full and self.look[r.axis] == dim.view and abs(r.at[dim.axis] - value) < SAME
                       for r in self.rounds)
                or any(abs(p[dim.axis] - value) < .06 for p in self.seen[dim.view]))

    def add(self, *dims, cap=MOST):
        """Draw all of these, or none: nothing short or unseen, no crowded side.
        What follows from dimensions already there is not drawn again."""
        new = [d for d in dims if not self.known(d.axis, d.a, d.b)]
        for dim in new:
            side = [d for d in self.dims + new if (d.view, d.axis) == (dim.view, dim.axis)]
            if (len(side) > cap or abs(dim.b - dim.a) < NEAR
                    or not (self._on_view(dim, dim.a) and self._on_view(dim, dim.b))):
                return False
        for dim in new:
            if not self.known(dim.axis, dim.a, dim.b):
                self.join(dim.axis, dim.a, dim.b)
                self.dims.append(dim)
        return True

    def _round_body(self):
        """A part with a round outline is dimensioned by a diameter from its axis."""
        for r in self.rounds:
            perp = across(r.axis)
            if r.full and not r.hole and all(abs(2 * r.radius - self.size[j]) < SAME for j in perp):
                r.outer = True
                for j in perp:
                    self._base[j] = r.at[j]
                    for end in self.box[j]:
                        self.join(j, r.at[j], end)

    def _holes(self):
        """Centres from the base, and one note per kind of hole or boss."""
        groups = {}
        for r in self.rounds:
            if not r.full:
                continue
            view = self.look[r.axis]
            for j in across(r.axis):
                self.add(Dim(j, self._base[j], r.at[j], view))
            depth = None if r.depth is None else round(r.depth, 2)
            key = (view, round(2 * r.radius, 2), r.hole and not r.outer, r.outer, depth, r.sides)
            # A through hole in two walls is one; blind ones from both sides are two.
            place = (tuple(round(v, 1) for v in r.at), None if depth is None else round(r.lo, 1))
            groups.setdefault(key, {})[place] = r
        for (view, diameter, hole, outer, depth, sides), found in groups.items():
            count = len(found)
            name = "отв. " if hole else "бобышки " if count < 5 else "бобышек "
            text = (f"{count} {name}" if count > 1 else "" if hole or outer else "бобышка ") \
                + f"⌀{number(diameter)}"
            more = [f"глубина {number(depth)}"] if depth is not None else []
            if sides:
                more.append(f"{sides} граней")
            if more:
                text += "\n" + ", ".join(more)     # the second line goes under the leader
            self.callouts.append((view, text, list(found.values())))

    def _windows(self):
        """Size and position of the rectangular windows and slots: of equal
        ones the size once, with their number, and the first and the last."""
        groups = {}
        for i, extent in _openings(self.planes):
            size = tuple(round(extent[j][1] - extent[j][0], 2) for j in across(i))
            groups.setdefault((i, size), []).append(extent)
        for (i, _), found in groups.items():
            count = f"{len(found)}× " if len(found) > 1 else ""
            dims, rest = [], []
            for j in across(i):
                spots = sorted({e[j] for e in found}, key=lambda pair: abs(pair[0] - self._base[j]))
                dims.append(Dim(j, *spots[0], self.look[i], count))
                dims += [Dim(j, self._base[j], low, self.look[i])
                         for low in dict.fromkeys((spots[0][0], spots[-1][0]))]
                rest += [(j, *pair) for pair in spots[1:]]
                self._middle |= {(j, round(c, 2)) for pair in spots[1:-1] for c in pair}
            if self.add(*dims):
                for same in rest:
                    self.join(*same)

    def _levels(self):
        """The remaining flat faces, the largest first, from the base."""
        for i, level, _, _ in sorted(self.planes, key=lambda p: -p[3].area):
            drawn = [c for d in self.dims if d.axis == i for c in (d.a, d.b)]
            if (i, round(level, 2)) not in self._middle and all(abs(level - c) >= NEAR for c in drawn):
                self.add(Dim(i, self._base[i], level, self.view_of[i]), cap=CAP)

    def _anchor(self):
        """An extension line starts at the feature: the outermost visible point
        of that coordinate towards the dimension line (a hidden one if the view
        shows none), or the hole's centre."""
        for dim in self.dims:
            to, up, right = self.views[dim.view]
            vector = up if axis_of(right) == dim.axis else -right
            j = axis_of(vector)
            outward = 1 if vector.dot(AXES[j]) > 0 else -1
            ends = []
            for value in (dim.a, dim.b):
                found = (self._centres(dim.view, dim.axis, value, j)
                         or [p[j] for p in self.seen[dim.view] if abs(p[dim.axis] - value) < .06]
                         or [p[j] for p in self.behind[dim.view] if abs(p[dim.axis] - value) < .06])
                ends.append(max(found or [self.box[j][outward > 0]], key=lambda c: c * outward))
            dim.ends = tuple(ends)

    def arcs(self):
        """'R2 — 4×' for the rounded corners and other arcs."""
        count = Counter(round(r.radius, 2) for r in self.rounds if not r.full)
        return "; ".join(f"R{number(r)} — {n}×" for r, n in sorted(count.items()))

    def missing(self):
        """[(kind, what it counts, how many, of how many)] without a dimension,
        counted from the geometry."""
        levels = {(i, self._node(i, c)): not self.known(i, self._base[i], c)
                  for i, c, _, _ in self.planes if abs(c - self._base[i]) >= SAME}
        centres = {(r.axis, tuple(round(v, 1) for v in r.at)):
                   not all(self.known(j, self._base[j], r.at[j]) for j in across(r.axis))
                   for r in self.rounds if r.full}
        arcs = sum(not r.full for r in self.rounds)
        curved = sum(f.geom_type not in (cad.GeomType.PLANE, cad.GeomType.CYLINDER)
                     or f.geom_type == cad.GeomType.CYLINDER
                     and axis_of(f.axis_of_rotation.direction) is None for f in self.part.faces())
        rows = [("часть уступов", "положений плоских граней", sum(levels.values()), len(levels)),
                ("центры отверстий", "центров отверстий и бобышек", sum(centres.values()), len(centres)),
                ("центры дуг", "центров дуг и скруглений", arcs, arcs),
                ("косые отверстия", "отверстий и бобышек вдоль косых осей", self.slanted_rounds,
                 self.slanted_rounds),
                ("наклонные грани", "наклонных граней", self.slanted, self.slanted),
                ("кривые поверхности", "прочих кривых поверхностей", curved, curved)]
        return [row for row in rows if row[2]]
