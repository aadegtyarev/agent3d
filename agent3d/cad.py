"""Solids for a project's model3d.py: a box, the instance of a shape, its
bounds, volume and version, and edits of a solid.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
import sys
from dataclasses import replace
from hashlib import sha256

import build123d as cad
from nanocct.BRepGProp import BRepGProp
from nanocct.GProp import GProp_GProps
from nanocct.gp import gp_Trsf

from . import wires
from .boxes import along, grown_box, is_number
from .operation import is_axis
from .scene import Body, Instance, Wire


def box(x0, x1, y0, y1, z0, z1):
    """The solid of a box given by its bounds."""
    return (cad.Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
            * cad.Box(x1 - x0, y1 - y0, z1 - z0))


def cylinder(diameter, z0, z1):
    """A cylinder on the Z axis between two heights."""
    return cad.Pos(0, 0, (z0 + z1) / 2) * cad.Cylinder(diameter / 2, z1 - z0)


def drill(start, end, diameter):
    """The cylinder between two points: what a hole takes out of a wall."""
    way = cad.Vector(*end) - cad.Vector(*start)
    return cad.Solid.make_cylinder(diameter / 2, way.length,
                                   cad.Plane(origin=start, z_dir=way))


def ball(point, radius):
    return cad.Pos(*point) * cad.Sphere(radius)


def vertex(point):
    return cad.Vertex(*point)


def placed(shape, at, axis):
    """A solid drawn around Z with its foot down, turned so that its -Z points
    along the signed axis, its origin at the point."""
    return shape.moved(cad.Plane(origin=at, z_dir=along(axis, -1.0)).location)


def posed(shape, pose):
    """The solid moved by a rigid 4 × 4 matrix."""
    trsf = gp_Trsf()
    trsf.SetValues(*(float(value) for value in pose[:3].ravel()))
    return shape.moved(cad.Location(trsf))


def bounds(shape):
    bb = shape.bounding_box()
    return tuple(v for pair in zip(bb.min, bb.max) for v in pair)


def volume(shape):
    value = shape.volume
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"invalid volume {value}")
    return value


VERSION_DIGITS = 5
"""the digits after the point (mm) that count as another geometry"""
_BY_EDGES = {cad.GeomType.PLANE, cad.GeomType.CYLINDER, cad.GeomType.CONE,
             cad.GeomType.SPHERE, cad.GeomType.TORUS}


def _measured(measure, shape):
    """The size of a face, an edge or a solid, its centre and its spread."""
    found = GProp_GProps()
    measure(shape.wrapped, found)
    size, centre, spread = found.Mass(), found.CentreOfMass(), found.MatrixOfInertia()
    return _rounded(size, centre.X(), centre.Y(), centre.Z(), *(
        spread.Value(row, column) / size if size else 0.0
        for row in (1, 2, 3) for column in range(row, 4)))


def _rounded(*values):
    return tuple(round(value, VERSION_DIGITS) + 0.0 for value in values)  # no -0.0


def _inside(face):
    """Points on a free-form face: a bulge that balances itself out changes
    neither its measures nor its edges. Other kinds are given by those."""
    if face.geom_type in _BY_EDGES:
        return ()
    return tuple(number for u in (.21, .57) for v in (.33, .79)
                 for number in _rounded(*face.position_at(u, v)))


def version(shape):
    """The version of the geometry of a solid, the same in every process: the
    hash of its measured solids, faces, edges and corners. The BREP itself will
    not do: the kernel writes it in the order of addresses in memory."""
    kinds = (("solid", shape.solids(), BRepGProp.VolumeProperties_s),
             ("face", shape.faces(), BRepGProp.SurfaceProperties_s),
             ("edge", shape.edges(), BRepGProp.LinearProperties_s))
    rows = [(kind, str(item.geom_type), *_measured(measure, item))
            for kind, items, measure in kinds for item in items]
    rows += [("inside", *_inside(face)) for face in shape.faces()]
    rows += [("corner", *_rounded(*corner)) for corner in shape.vertices()]
    return sha256(repr(sorted(rows)).encode()).hexdigest()[:16]


_KNOWN = {}
"""(id of a shape, its hash) -> (the shape, kept so that the id stays its own,
{measure: value}) for the whole run; the hash follows a shape that is moved in place"""


def _known(name, shape):
    """version or bounds of a shape, measured once in a run, or given by the cache of parts."""
    _, values = _KNOWN.setdefault((id(shape), hash(shape)), (shape, {}))
    if name not in values:
        values[name] = {"version": version, "bounds": bounds}[name](shape)
    return values[name]


def version_of(shape):
    return _known("version", shape)


def bounds_of(shape):
    return _known("bounds", shape)


def measures(shape):
    """What the cache of parts keeps of a shape beside it."""
    return version_of(shape), bounds_of(shape)


def remember(shape, kept):
    """Take the measures of a shape from the cache of parts."""
    _KNOWN[id(shape), hash(shape)] = shape, dict(zip(("version", "bounds"), kept))


MESH_FACES = 100
"""a shape with more faces is likely read from a mesh"""


def _enclosing(id, shape):
    """The shape, refused by the name of its body when it encloses no volume."""
    if not shape.solids():  # a solid made of an open shell cannot be; inside out is told later
        hint = (": a mesh read with Mesher can come out open, try another `simplify` tolerance"
                if len(shape.faces()) > MESH_FACES else "")
        raise ValueError(f"{id}: a {type(shape).__name__} without a volume, not a solid{hint}")
    return shape


def solid(id, shape, body=None):
    """The instance of a solid: its bounds and its version come from the shape."""
    return Instance(id, bounds_of(_enclosing(id, shape)), shape, body=body,
                    geometry=version_of(shape), built_in=_built_in(shape))


def _built_in(shape):
    """"file:function:line" of the part function that gave the shape (see build), else of the
    function that called solid."""
    # not imported here: a project that never imported build is told to (project._advise_build)
    if made := getattr(sys.modules.get("agent3d.build"), "MADE_BY", {}).get(id(shape)):
        return made[1]
    frame = sys._getframe(2)
    while frame.f_globals.get("__name__", "").startswith("agent3d."):  # a helper of the tool
        frame = frame.f_back
    code = frame.f_code
    return f"{code.co_filename}:{code.co_name}:{code.co_firstlineno}"


def reshaped(instance, shape):
    """The same body with another solid."""
    if instance.wire:  # its points would stay where they were
        raise ValueError(f"wire {instance.id!r} cannot be moved or reshaped: move its points "
                         "and call cad.wire again")
    return replace(instance, shape=shape, bounds=bounds_of(_enclosing(instance.id, shape)),
                   geometry=version_of(shape))


def is_box(instance):
    """True when the solid of the body is exactly its bounding box."""
    return instance.shape is None or math.isclose(
        volume(instance.shape), volume(box(*instance.bounds)), abs_tol=1e-6)


def moved(instance, axis, mm=None, id=None):
    """The body shifted by mm along "+X" to "-Z" or any vector; id: that of the copy."""
    way = tuple(axis) if hasattr(axis, "__iter__") and not isinstance(axis, str) else axis
    if not (is_axis(way) and is_number(mm)):
        raise ValueError('cad.moved(instance, axis, mm, id=None): axis is "+X" to "-Z" or a '
                         f"vector (x, y, z), mm the distance along it; got {axis!r}, {mm!r}")
    copy = reshaped(instance, instance.shape.moved(cad.Location(along(way, mm))))
    return copy if id is None else replace(copy, id=id)


def grown(instance, axis, mm):
    """A solid that is exactly a box, grown along a signed axis.

    Any other shape is refused: an offset fails on a thin plate, and a sweep
    of the faces fills the pockets and reports a clash that is not there.
    """
    if not is_box(instance):
        raise ValueError(f"{instance.id} is not a box: it can be moved, not grown")
    return reshaped(instance, box(*grown_box(instance.bounds, axis, mm)))


def wire(id, points, ends, diameter_mm=None, *, ribbon_mm=None, across=None, kind="wire",
         bend_mm=None, end_mm=2.0, slack_mm=0.0, bought_mm=None, g_per_m=None):
    """The body of a wire through the points, from the end in ends[0] to the end
    in ends[1]: guide/wires.md. Round: diameter_mm over the insulation; flat:
    ribbon_mm=(width, thickness) and across, the direction of the width."""
    size = tuple(ribbon_mm) if ribbon_mm else (diameter_mm,)
    kind = "ffc" if ribbon_mm else kind
    points = [tuple(point) for point in points]
    _refuse_wire(id, points, ends, size, ribbon_mm, diameter_mm, across, kind)
    _refuse_numbers(id, dict(bend_mm=bend_mm, bought_mm=bought_mm),
                    dict(end_mm=end_mm, slack_mm=slack_mm, g_per_m=g_per_m))
    points = [tuple(map(float, point)) for point in points]
    thick = size[-1]
    factor, what = wires.BEND[kind]
    allowed, source = (factor * thick, f"assumed: {factor} x {thick:g} mm, {what}") \
        if bend_mm is None else (bend_mm, "the project's")
    kept, radii, length = wires.route(points, allowed + thick / 2)
    # A centreline tighter than half the section cannot be swept: a sharp corner.
    radii = [r if r > 0.51 * thick else 0.0 for r in radii]
    record = Wire(tuple(ends), tuple(kept), size, kind, allowed, source,
                  tuple(max(r - thick / 2, 0.0) for r in radii), length, end_mm, slack_mm,
                  bought_mm)
    shape = _swept(kept, radii, size, across)
    if not shape.is_valid:
        raise ValueError(f"wire {id!r}: it cannot be drawn: a leg of its path is shorter "
                         "than the wire is thick; move or drop a point")
    instance = solid(id, shape, Body(material="bought_generic", made="bought",
                                     mass_g=None if g_per_m is None else g_per_m * length / 1000))
    both = sha256(repr((instance.geometry, record)).encode()).hexdigest()[:16]
    return replace(instance, wire=record, geometry=both)


def _refuse_numbers(id, positive, or_zero):
    """Every number of a wire beside its size and points; None where it may be left out."""
    bad = [name for name, value in positive.items()
           if value is not None and not (is_number(value) and value > 0)]
    bad += [name for name, value in or_zero.items()
            if not (value is None and name == "g_per_m")
            and not (is_number(value) and value >= 0)]
    if bad:
        raise ValueError(f"wire {id!r}: not a usable number: {', '.join(bad)}; bend_mm and "
                         "bought_mm are above zero, end_mm, slack_mm and g_per_m zero or above")


def _refuse_wire(id, points, ends, size, ribbon_mm, diameter_mm, across, kind):
    if bool(ribbon_mm) == (diameter_mm is not None) or len(size) != 1 + bool(ribbon_mm) \
            or not all(is_number(v) and v > 0 for v in size):
        raise ValueError(f"wire {id!r}: give diameter_mm, or ribbon_mm=(width, thickness)")
    if len(ends) != 2 or kind not in wires.BEND or len(points) < 2 \
            or not all(len(p) == 3 and all(map(is_number, p)) for p in points):
        raise ValueError(f"wire {id!r}: points are (x, y, z), two or more; ends two IDs or "
                         f"None; kind one of {sorted(wires.BEND)}")
    if ribbon_mm and (across is None or any(
            abs(sum(u * (b - a) for u, a, b in zip(along(across, 1.0), one, other))) > 1e-6
            for one, other in zip(points, points[1:]))):
        raise ValueError(f"wire {id!r}: a ribbon needs across=\"+Y\" or the like, and every "
                         "leg of its path at right angles to it: it cannot bend sideways")


def _swept(points, radii, size, across):
    path = (cad.FilletPolyline(*points, radius=radii) if radii
            else cad.Polyline(*points))
    start = cad.Vector(*points[1]) - cad.Vector(*points[0])
    if len(size) == 1:
        section = cad.Plane(origin=points[0], z_dir=start) * cad.Circle(size[0] / 2)
    else:
        section = cad.Plane(origin=points[0], x_dir=along(across, 1.0), z_dir=start) \
            * cad.Rectangle(*size)
    return cad.sweep(section, path, transition=cad.Transition.RIGHT)
