"""Where a wire could run between two places the developer names: one search over
a grid of small cubes, one straightening to a few points, holes through printed
walls, then one judgement on the solids by what `ready` judges a wire with. A
proposal: nothing in the model changes. Said for a reader in guide/route.md.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
import warnings
from dataclasses import replace
from itertools import pairwise

import dijkstra3d
import numpy as np
import pyvista as pv
from nanocct.BRep import BRep_Tool
from scipy import ndimage

from . import cad, wires
from .boxes import along
from .checks import probe, triangles
from .checks.engine import overlap_at_rest

CUBES = 8e6
"""the most cubes of a grid; their edge is a quarter of the wire, or larger"""
ROOM_MM = 0.5
"""left round the wire, and round it in a hole: the clearance of a bought body"""
OUTSIDE = 3
"""how many times dearer a mm is outside the product"""


class Grid:
    """Which body fills every cube, and what a mm of wire costs there."""

    def __init__(self, parts, diameter, wall_cost, points):
        self.parts, self.radius = parts, diameter / 2 + ROOM_MM
        self.wall, self.behind = wall_cost or np.inf, []
        bounds = np.array([part.bounds for part in parts])
        low = np.vstack([bounds[:, ::2], points]).min(0) - self.radius - 4
        size = np.vstack([bounds[:, 1::2], points]).max(0) + self.radius + 4 - low
        self.step = math.ceil(10 * max(diameter / 4, float(np.prod(size) / CUBES) ** (1 / 3))) / 10
        # An end, the last point but one, lies on the grid: no jog at it.
        end = np.asarray(points[-2])
        self.low = end - np.ceil((end - low) / self.step) * self.step
        size += low - self.low
        self.shape = tuple(int(n) for n in np.ceil(size / self.step) + 1)
        self.owner = np.full(self.shape, -1, np.int16)
        printed = [_printed(p) for p in parts]
        # The printed first: where two share a cube, it is not to be drilled.
        for number in sorted(range(len(parts)), key=lambda n: not printed[n]):
            self._fill(number)
        full = self.owner >= 0
        self.soft = np.isin(self.owner, np.flatnonzero(printed))
        sides = np.zeros(self.shape, np.int8)  # with nothing of the product on them
        for axis in range(3):
            sides += ~np.maximum.accumulate(full, axis)
            sides += ~np.flip(np.maximum.accumulate(np.flip(full, axis), axis), axis)
        self.outside = sides >= 4
        # The way keeps half a step farther off than its straight pieces may:
        # room to straighten it. A cube is marked half a step round a body.
        base = np.where(self.outside, OUTSIDE, 1).astype(np.float32)
        self.cost, self.loose = base, base.copy()
        for mask, value in ((self.soft, self.wall), (full & ~self.soft, np.inf)):
            if mask.any():
                off = ndimage.distance_transform_edt(~mask, sampling=self.step)
                self.cost[off < self.radius + self.step] = value
                self.loose[off < self.radius + self.step / 2] = value

    def _fill(self, number):
        part = self.parts[number]
        mesh = _mesh(part).to_mesh64()
        surface = pv.PolyData.from_regular_faces(
            np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts).astype(int))
        first = np.maximum(self.index(part.bounds[::2]) - 1, 0)
        last = np.minimum(self.index(part.bounds[1::2]) + 2, self.shape)
        box = pv.ImageData(dimensions=tuple(last - first), spacing=(self.step,) * 3,
                           origin=tuple(self.point(first)))
        inside = surface.voxelize_binary_mask(reference_volume=box)["mask"]
        inside = inside.reshape(tuple(last - first), order="F").astype(bool)
        self.owner[tuple(map(slice, first, last))][inside] = number
        # And every cube the surface touches: a wall between the grid points.
        for dots in _dots(surface, self.step / 2):
            self.owner[tuple(self.index(dots).T)] = number

    def index(self, point):
        return np.round((np.asarray(point) - self.low) / self.step).astype(int)

    def point(self, index):
        return self.low + np.asarray(index) * self.step

    def open(self, point, radius):
        """Free the cubes round a connector, but for those of a printed wall."""
        index = np.indices(self.shape, sparse=True)
        far = sum((i - c) ** 2 for i, c in zip(index, self.index(point)))
        near = far <= (radius / self.step) ** 2
        for cost in (self.cost, self.loose):
            cost[near & ~(cost == self.wall)] = 1

    def search(self, start, end, cost=None):
        """The cheapest cubes from a point to a point, or None."""
        cost = self.cost if cost is None else cost
        a, b = (tuple(self.index(point)) for point in (start, end))
        if not (np.isfinite(cost[a]) and np.isfinite(cost[b])):
            return None
        path = dijkstra3d.dijkstra(cost, a, b, anisotropy=(self.step,) * 3).astype(int)
        return path if len(path) and np.isfinite(cost[tuple(path.T)]).all() else None

    def clear(self, start, end, limit):
        """Is the straight piece no dearer anywhere than the limit?"""
        count = 2 + int(2 * math.dist(start, end) / self.step)
        cubes = self.index(np.linspace(start, end, count))
        return bool((self.loose[tuple(cubes.T)] <= limit).all())


def _printed(part):
    return bool(part.body and part.body.made == "printed")


def _mesh(part):
    return probe._mesh(part)[0]


def _dots(surface, apart):
    """Points all over the triangles of a surface, no farther apart than that."""
    corners = surface.points[surface.regular_faces]
    edges = np.linalg.norm(corners - np.roll(corners, 1, axis=1), axis=2).max(1)
    cuts = np.maximum(np.ceil(edges / apart), 1).astype(int)
    for n in np.unique(cuts):
        u, v = np.array([(i, j) for i in range(n + 1) for j in range(n + 1 - i)]).T / n
        a, b, c = (corners[cuts == n, k, None] for k in range(3))
        yield (a + u[:, None] * (b - a) + v[:, None] * (c - a)).reshape(-1, 3)


def _straight(grid, cubes, start, end):
    """The points of a free run of cubes, as few as stay as cheap."""
    points = [np.array(start), *(grid.point(cube) for cube in cubes[1:-1]), np.array(end)]
    costs = grid.cost[tuple(cubes.T)]
    kept, here = [points[0]], 0
    while here < len(points) - 1:
        here = next((j for j in range(len(points) - 1, here + 1, -1)
                     if grid.clear(points[here], points[j], costs[here:j + 1].max())), here + 1)
        kept.append(points[here])
    # A cube beside an end off the grid is no corner of the wire.
    for near, end in ((1, 0), (-2, -1)):
        if len(kept) > 2 and math.dist(kept[near], kept[end]) < 2 * grid.step:
            del kept[near]
    return kept


def _crossing(grid, cubes, run):
    """The two ends of the straight piece through the wall that a run of cubes
    crosses: along the axis of its thinnest side there, from free to free."""
    middle = cubes[run[len(run) // 2]]
    lines = [grid.soft[tuple(slice(None) if a == axis else middle[a] for a in range(3))]
             for axis in range(3)]
    thick = [(labels == labels[at]).sum() for line, at in zip(lines, middle)
             for labels in [ndimage.label(line)[0]]]
    axis = int(np.argmin(thick))
    sign = 1 if cubes[min(run[-1] + 1, len(cubes) - 1)][axis] >= cubes[max(run[0] - 1, 0)][axis] \
        else -1
    free = np.flatnonzero(grid.cost[tuple(slice(None) if a == axis else middle[a]
                                          for a in range(3))] < grid.wall)
    before, after = free[free < middle[axis]], free[free > middle[axis]]
    if not len(before) or not len(after):
        return None
    ends = []
    for found in (before[-1], after[0])[::sign]:
        cube = middle.copy()
        cube[axis] = found
        ends.append(grid.point(cube))
    line = grid.owner[tuple(slice(before[-1], after[0]) if a == axis else middle[a]
                            for a in range(3))]
    grid.behind = sorted({grid.parts[n].id for n in line[line >= 0]
                          if not _printed(grid.parts[n])})
    return None if grid.behind else ends


def _leg(grid, start, end, walls=6, cost=None):
    """The points from start to end: straight pieces in the free space, and
    across every wall on the way, of no more than `walls`, a piece along an axis."""
    cubes = grid.search(start, end, cost)
    if cubes is None:
        return None
    inside = grid.soft[tuple(cubes.T)]
    if not inside.any():
        return _straight(grid, cubes, start, end)
    if not walls or cost is not None:
        return None
    first = int(np.argmax(inside))
    run = range(first, first + int(np.argmin([*inside[first:], False])))
    across = _crossing(grid, cubes, run)
    if across is None:
        return None
    free = np.where(grid.cost < grid.wall, grid.cost, np.inf).astype(np.float32)
    one = _leg(grid, start, across[0], walls, free)
    other = _leg(grid, across[1], end, walls - 1)
    return None if one is None or other is None else [*one, *other]


def _clean(point):
    """Without the noise of the arithmetic; a developer's numbers stay."""
    return tuple(round(float(v), 3) for v in point)


def _holes(parts, points, diameter):
    """What the pieces along an axis take out of printed bodies, a wall each."""
    found, size = [], round(diameter + 2 * ROOM_MM, 1)
    for a, b in pairwise(points):
        axes = [i for i in range(3) if a[i] != b[i]]
        if len(axes) != 1:
            continue
        axis, = axes
        tool = triangles.mesh(cad.drill(a, b, size))[0]
        for part in filter(_printed, parts):
            for piece in (_mesh(part) ^ tool).decompose():
                if piece.volume() < 0.01:
                    continue
                low, high = piece.bounding_box()[axis], piece.bounding_box()[axis + 3]
                at = lambda v: (*a[:axis], round(v, 2), *a[axis + 1:])
                found.append(dict(body=part.id, at=at((low + high) / 2), axis="XYZ"[axis],
                                  diameter_mm=size, wall_mm=round(high - low, 2),
                                  span=[at(low), at(high)], ends=[at(low - 1), at(high + 1)]))
    return found


def _solid(part):
    return part.shape if part.shape is not None else cad.box(*part.bounds)


def _near(one, other, mm):
    """May two bodies be nearer than that? By their bounds."""
    return all(one[i] < other[i + 1] + mm and other[i] < one[i + 1] + mm for i in (0, 2, 4))


def _edge_mm(tool, solid, mm):
    """How near to the drilled piece the wall ends, up to mm: the faces it does
    not cross, and the edges of those it does."""
    least = mm
    for face in solid.faces():
        if _near(cad.bounds(tool), cad.bounds(face), mm):
            gap = tool.distance_to(face)
            if gap < 1e-6:  # a seam of a round face is no edge of the wall
                gap = min((tool.distance_to(edge) for edge in face.edges()
                           if not BRep_Tool.IsClosed_s(edge.wrapped, face.wrapped)), default=mm)
            least = min(least, gap)
    return least


def _bad_holes(parts, holes):
    """(why, where) of holes that hit a body or come too near an edge."""
    named = {part.id: part for part in parts}
    for number, hole in enumerate(holes):
        tool, wall = cad.drill(*hole["span"], hole["diameter_mm"]), hole["wall_mm"]
        for part in parts:
            if not _printed(part) and _near(cad.bounds(tool), part.bounds, 0) \
                    and (_mesh(part) ^ triangles.mesh(tool)[0]).volume() > 0.01:
                yield f"the hole in {hole['body']} hits {part.id}", hole["at"]
        rest = drilled([named[hole["body"]]], holes[:number] + holes[number + 1:])[0]
        gap = _edge_mm(tool, _solid(rest), wall)
        if gap < wall - 0.01:
            yield (f"the hole in {hole['body']} is {gap:.2f} mm from an edge, a screw hole or "
                   f"another hole; the wall there is {wall} mm"), hole["at"]


def drilled(parts, holes):
    """The bodies with the holes taken out."""
    result = []
    for part in parts:
        own = [hole for hole in holes if hole["body"] == part.id]
        if own:
            shape = _solid(part)
            for hole in own:
                shape -= cad.drill(*hole["ends"], hole["diameter_mm"])
            part = replace(part, shape=shape)
        result.append(part)
    return result


def _judge(grid, name, points, ids, diameter):
    """(the wire or None, the holes, [(why, where)] of what is wrong)."""
    holes = _holes(grid.parts, points, diameter)
    try:
        with warnings.catch_warnings():  # a wire that cannot be drawn is refused
            warnings.simplefilter("ignore")
            wire = cad.wire(name, points, ids, diameter)
    except ValueError as error:
        return None, holes, [(str(error), points[len(points) // 2])]
    bad = list(_bad_holes(grid.parts, holes))
    if holes and grid.wall == np.inf:
        bad.append(("a hole would be needed", holes[0]["at"]))
    for part in drilled(grid.parts, holes):
        if _near(part.bounds, wire.bounds, 0) and overlap_at_rest(wire, part, 0):
            common = _mesh(wire) ^ _mesh(part)
            box = common.bounding_box()
            where = [(box[i] + box[i + 3]) / 2 for i in range(3)] if common.volume() \
                else wire.wire.points[0]
            bad.append((f"the wire overlaps {part.id}", _clean(where)))
    return wire, holes, bad


def _stubs(grid, ends, diameter):
    """The point the search starts from at each end: straight out along the
    named direction far enough for a bend, never past half way to the other,
    on through a thin wall that stands there."""
    # The legs of a right angle, and a millimetre for one a little sharper.
    reach = max(grid.radius + grid.step,
                math.ceil((wires.BEND["wire"][0] + 0.5) * diameter) + 1)
    reach = min(reach, math.dist(ends[0][1], ends[1][1]) / 2)
    stubs, walled = [], lambda point: grid.cost[tuple(grid.index(point))] == grid.wall < np.inf
    for _, point, way in ends:
        stub = np.add(point, along(way, reach)) if way else np.array(point, float)
        if way:
            beyond = stub.copy()
            while walled(beyond):
                beyond += along(way, grid.step)
            if math.dist(stub, beyond) <= 2 * reach:  # through a wall that faces the end
                stub = beyond
            while walled(stub) and math.dist(point, stub) - grid.step > grid.radius:
                stub -= along(way, grid.step)  # short of a wall that runs on
        stubs.append(stub)
    return stubs


def _path(grid, ends, stubs, through):
    """The points of the wire, or None."""
    legs = [_leg(grid, a, b) for a, b in pairwise([stubs[0], *through, stubs[1]])]
    if any(leg is None for leg in legs):
        return None
    inner = [*legs[0], *(p for leg in legs[1:] for p in leg[1:])]
    points = [tuple(ends[0][1]), *map(_clean, inner), tuple(ends[1][1])]
    return [p for n, p in enumerate(points) if not n or p != points[n - 1]]


def _in_the_way(grid, stubs, through):
    """The bodies that the cheapest way would have to go through."""
    cost = np.where(np.isfinite(grid.cost), grid.cost, 1000).astype(np.float32)
    cubes = np.concatenate([grid.search(a, b, cost)
                            for a, b in pairwise([stubs[0], *through, stubs[1]])])
    cubes = cubes[~np.isfinite(grid.cost[tuple(cubes.T)])]
    nearest = ndimage.distance_transform_edt(grid.owner < 0, return_distances=False,
                                             return_indices=True)
    owners = grid.owner[tuple(nearest[(slice(None), *cubes.T)])]
    return ", ".join(sorted({grid.parts[n].id for n in owners}))


def swept(parts, requests, state, ends):
    """The volumes that moving bodies sweep on the paths of the requests of a state, as
    boxes of their own with no gaps: each is the box round two poses next to each other
    (about every 10 degrees of a turn, and every twice the body's size along a stroke),
    so a body is kept out of more than it sweeps. A request that moves an end body of
    the wire takes the wire along: not one."""
    from .checks.turning import motions
    found, by_id = [], {part.id: part for part in parts}
    for request in requests.values():
        group = request.get("group", ())
        if request.get("state") != state or "scene" in request or set(group) & set(ends):
            continue
        for part in (by_id[i] for i in group if i in by_id):
            solid = _solid(part)
            size = max(b - a for a, b in zip(part.bounds[::2], part.bounds[1::2]))
            for path in request["paths"]:
                for _, step, motion, _ in motions(path):
                    count = math.ceil(step.stroke / (2 * size)) + math.ceil(step.angle_deg / 10)
                    boxes = [cad.bounds(cad.posed(solid, motion.at(t)))
                             for t in np.linspace(0, 1, 1 + max(1, count))]
                    found += [replace(part, id=f"{part.id}~swept", shape=None, body=None,
                                      geometry=None,
                                      bounds=tuple(f(pair) for f, pair in zip(
                                          (min, max) * 3, zip(one, other))))
                              for one, other in pairwise(boxes)]
    return found


def find(parts, ends, diameter, name, through=(), wall_cost=20):
    """(the proposal or None, [why there is none]). parts: the bodies that are
    in the way; ends: two of (body ID or None, point, "+X"… or None)."""
    grid = Grid(parts, diameter, wall_cost, [*through, *(point for _, point, _ in ends)])
    stubs = _stubs(grid, ends, diameter)
    for stub, (_, point, way) in zip(stubs, ends):
        grid.open(stub if way else point, grid.radius + grid.step)
    points = _path(grid, ends, stubs, through)
    if points is None:
        blocked = _in_the_way(grid, stubs, through)
        why = (f"behind the wall is {', '.join(grid.behind)}" if grid.behind else
               f"in it are {blocked}" if blocked else
               "a wall on it cannot be crossed straight along X, Y or Z")
        return None, [f"no way found at a grid of {grid.step:.2g} mm: {why}"]
    wire, holes, bad = _judge(grid, name, points, tuple(body for body, _, _ in ends), diameter)
    if bad:
        return None, list(dict.fromkeys(f"{text} at {_clean(round(float(v), 1) for v in at)}"
                                        for text, at in bad))
    return dict(wire=wire, holes=holes, grid=grid), []


def tight(wire):
    """The corners bent tighter than the rule."""
    return [dict(at=list(point), radius_mm=round(radius, 2), min_mm=round(wire.wire.bend_mm, 2))
            for point, radius in zip(wire.wire.points[1:-1], wire.wire.radii_mm)
            if radius < wire.wire.bend_mm - 1e-3]


def _outside(grid, point):
    index = grid.index(point)
    return bool(((index >= 0) & (index < grid.shape)).all() and grid.outside[tuple(index)])


def _through_outside(grid, hole):
    """Is one of the mouths outside the product?"""
    return any(_outside(grid, mouth) for mouth in hole["ends"])


def leaves(proposal):
    """The first point where the wire is outside the product, or None."""
    wire, grid = proposal["wire"].wire, proposal["grid"]
    for a, b in pairwise(wire.points):
        for point in np.linspace(a, b, 2 + int(math.dist(a, b) / grid.step)):
            if _outside(grid, point):
                return [round(float(v), 1) for v in point]
    return None


def room_mm(proposal, most=5.0):
    """The least gap round the wire, up to `most`; its ends' contact aside."""
    wire, least = proposal["wire"], most
    for part in drilled(proposal["grid"].parts, proposal["holes"]):
        one, other = wires.clear_of_ends(wire, part)
        if one and other and _near(one.bounds, other.bounds, least):
            least = min(least, _mesh(one).min_gap(_mesh(other), least))
    return round(least, 2)


def described(proposal):
    """The holes as the answer says them."""
    grid = proposal["grid"]
    return [dict(body=hole["body"], at=list(hole["at"]), axis=hole["axis"],
                 diameter_mm=hole["diameter_mm"], wall_mm=hole["wall_mm"],
                 outside="through the outside" if _through_outside(grid, hole) else "",
                 cut=f"cad.drill({hole['ends'][0]}, {hole['ends'][1]}, {hole['diameter_mm']})")
            for hole in proposal["holes"]]
