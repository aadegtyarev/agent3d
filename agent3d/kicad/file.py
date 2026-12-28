"""Reading a .kicad_pcb: its tree, its drawings and drills, in the plane of
the board seen from above, Y up."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math

import build123d as bd
import sexpdata

from agent3d.boxes import is_number

OLDEST = 20211014
"""the file version that KiCad 6.0 writes"""


def _plain(node):
    if isinstance(node, list):
        return [_plain(one) for one in node]
    return node.value() if isinstance(node, sexpdata.Symbol) else node


def every(node, *keys):
    """The children of these names."""
    return [c for c in node if isinstance(c, list) and c and c[0] in keys]


def values(node, key):
    """The values of the first child of this name: [] when there is none."""
    found = every(node, key)
    return found[0][1:] if found else []


def parse(text, name):
    tree = _plain(sexpdata.loads(text, nil=None, true=None, false=None))
    if not (isinstance(tree, list) and tree[:1] == ["kicad_pcb"]):
        raise ValueError(f"{name} is not a KiCad board (.kicad_pcb)")
    version = (values(tree, "version") or [0])[0]
    if version < OLDEST or every(tree, "module"):
        raise ValueError(f"{name}: the file of an older KiCad (version {version}); open it and "
                         "save it in KiCad 6 or newer")
    return tree


def thickness(tree):
    return float((values(every(tree, "general")[0], "thickness") or [1.6])[0])


def frame(x=0.0, y=0.0, angle=0.0):
    """(px, py) of a footprint at (x, y, angle) -> the point seen from above,
    Y up; KiCad's Y runs down and its angles run counterclockwise on screen."""
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return lambda px, py: (x + c * px + s * py, -(y - s * px + c * py), 0.0)


# --- footprints -------------------------------------------------------------

def fields(footprint):
    """{name: value} of the texts of a footprint: Reference, Value and others."""
    found = {}
    for one in every(footprint, "property", "fp_text"):
        if len(one) > 2:
            key = str(one[1])
            if one[0] == "fp_text":  # KiCad 6 and 7 write (fp_text reference "R1" ...)
                key = {"reference": "Reference", "value": "Value"}.get(key)
            if key and str(one[2]):
                found.setdefault(key, str(one[2]))
    return found


def named(footprints):
    """{reference: footprint}; a repeated reference gets a number."""
    found = {}
    for footprint in footprints:
        reference, n = fields(footprint).get("Reference", "?"), 1
        key = reference
        while key in found:
            n += 1
            key = f"{reference}_{n}"
        found[key] = footprint
    return found


def is_bottom(footprint):
    return values(footprint, "layer") == ["B.Cu"]


def not_fitted(footprint):
    return "dnp" in values(footprint, "attr") or values(footprint, "dnp") == ["yes"]


def is_component(footprint):
    """Not a logo and not a mounting hole: it has a pad to solder, or a model."""
    return bool(every(footprint, "model")
                or any(pad[2] != "np_thru_hole" for pad in every(footprint, "pad")))


def nets(footprint):
    """{pad number: net name} of the pads that are on a net."""
    return {str(pad[1]): str(values(pad, "net")[-1])
            for pad in every(footprint, "pad") if values(pad, "net")}


# --- drawings ---------------------------------------------------------------

def _edges(item, to):
    """The edges of one drawn item (gr_line, fp_arc ...) in the plane z = 0."""
    kind = item[0].partition("_")[2]
    points = {key: to(*values(item, key)) for key in ("start", "mid", "end", "center")
              if values(item, key)}
    if kind == "line":
        return _lines([points["start"], points["end"]])
    if kind == "arc":
        return [bd.Edge.make_three_point_arc(points["start"], points["mid"], points["end"])]
    if kind == "circle":
        radius = math.dist(points["center"], points["end"])
        return [bd.Edge.make_circle(radius, bd.Plane(origin=points["center"]))]
    if kind == "rect":
        return _rect(*values(item, "start"), *values(item, "end"),
                     (values(item, "radius") or [0])[0], to)
    if kind == "curve":
        return [bd.Edge.make_bezier(*(to(*p[1:]) for p in every(every(item, "pts")[0], "xy")))]
    if kind == "poly":
        return _polygon(every(every(item, "pts")[0], "xy", "arc"), to)
    return []


def _lines(points):
    return [bd.Edge.make_line(a, b) for a, b in zip(points, points[1:]) if math.dist(a, b) > 1e-6]


def _rect(x0, y0, x1, y1, radius, to):
    (x0, x1), (y0, y1) = sorted((x0, x1)), sorted((y0, y1))
    if not radius:
        return _lines([to(*p) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))])
    edges, k = [], radius * (1 - math.sqrt(0.5))
    edges += _lines([to(x0 + radius, y0), to(x1 - radius, y0)])
    edges += _lines([to(x1, y0 + radius), to(x1, y1 - radius)])
    edges += _lines([to(x1 - radius, y1), to(x0 + radius, y1)])
    edges += _lines([to(x0, y1 - radius), to(x0, y0 + radius)])
    for x, y, sx, sy in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x1, y1, -1, -1), (x0, y1, 1, -1)):
        edges.append(bd.Edge.make_three_point_arc(
            to(x + sx * radius, y), to(x + sx * k, y + sy * k), to(x, y + sy * radius)))
    return edges


def _polygon(items, to):
    edges, ends = [], []
    for item in items:
        if item[0] == "xy":
            first = last = to(*item[1:])
        else:
            first, mid, last = (to(*values(item, key)) for key in ("start", "mid", "end"))
            edges.append(bd.Edge.make_three_point_arc(first, mid, last))
        if ends:
            edges += _lines([ends[-1], first])
        ends += [first, last]
    return edges + _lines([ends[-1], ends[0]])


def drawn(node, prefix, layer, to):
    """The edges of the items of a layer: "gr_" of the board, "fp_" of a footprint."""
    return [edge for item in node if isinstance(item, list) and item
            and str(item[0]).startswith(prefix) and values(item, "layer") == [layer]
            for edge in _edges(item, to)]


def _faces(edges, name):
    """The faces of the outline, its inner cut-outs taken out."""
    if not edges:
        raise ValueError(f"{name} has no outline on Edge.Cuts")
    wires = bd.Wire.combine(edges, tol=0.01)
    for wire in wires:
        if not wire.is_closed:
            point = wire.position_at(0)
            raise ValueError(f"{name}: the outline on Edge.Cuts is open at x {point.X:.2f}, "
                             f"y {-point.Y:.2f} (KiCad's coordinates)")
    rings = []  # (face, how many are round it, its holes), the biggest first
    for face in sorted((bd.Face(w) for w in wires), key=lambda one: -one.area):
        point = face.outer_wire().position_at(0)
        around = [one for one in rings if one[0].distance_to(point) < 1e-6]
        if len(around) % 2:  # a cut-out of the smallest round it; else material
            around[-1][2].append(face.outer_wire())
        rings.append((face, len(around), []))
    return [bd.Face(face.outer_wire(), holes) for face, depth, holes in rings if not depth % 2]


# --- the board itself -------------------------------------------------------

def _drills(footprints, min_hole):
    """(centre, width, length, angle) of the pads that are holes of the board."""
    for footprint in footprints:
        to = frame(*values(footprint, "at"))
        for pad in every(footprint, "pad"):
            sizes = [v for v in values(pad, "drill") if is_number(v)]
            if not sizes or pad[2] != "np_thru_hole" and min(sizes[:2]) < min_hole:
                continue
            x, y, *angle = values(pad, "at")
            width = sizes[0]
            length = sizes[1] if "oval" in values(pad, "drill") and len(sizes) > 1 else width
            yield to(x, y), width, length, (angle or [0])[0]


def _hole(centre, width, length, angle, height):
    """The solid that a drill, or a slot, takes out of the board."""
    if abs(width - length) < 1e-6:
        face = bd.Pos(*centre) * bd.Circle(width / 2)
    else:
        face = bd.Pos(*centre) * bd.Rot(0, 0, angle + (90 if length > width else 0)) \
            * bd.SlotOverall(max(width, length), min(width, length))
    return bd.extrude(face, amount=height + 2, dir=(0, 0, 1)).moved(bd.Location((0, 0, -1)))


def slab(tree, min_hole, name):
    """(the solid of the board from z = 0, its holes)."""
    footprints = every(tree, "footprint")
    height = thickness(tree)
    edges = drawn(tree, "gr_", "Edge.Cuts", frame())
    for footprint in footprints:
        edges += drawn(footprint, "fp_", "Edge.Cuts", frame(*values(footprint, "at")))
    solid = bd.Compound([bd.extrude(face, amount=height, dir=(0, 0, 1))
                         for face in _faces(edges, name)])
    holes = list(_drills(footprints, min_hole))
    if holes:
        solid = bd.Compound((solid - [_hole(*hole, height) for hole in holes]).solids())
    return solid, holes
