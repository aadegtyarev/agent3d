"""A PNG of the model, drawn off screen by PyVista (VTK has a depth buffer, so
a thin cap on a wheel does not look sunk into it).
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from dataclasses import replace
from itertools import product
from pathlib import Path

import numpy as np
import pyvista as pv
from build123d import Location
from vtkmodules.vtkCommonCore import vtkLogger

from agent3d import cad, sight
from agent3d.answer import BAD_REQUEST, NOT_FOUND, Refusal
from agent3d.boxes import along, box_gap
from agent3d.checks import turning
from agent3d.checks.engine import bad_pairs
from agent3d.operation import Operation, Step
from agent3d.render import scalar

from . import layers, model, stressmap

VIEWS = {"front": (0, -90), "back": (0, 90), "right": (0, 0), "left": (0, 180),
         "top": (90, -90), "bottom": (-90, -90), "iso": (35.264, -45)}
"""name -> (elevation, azimuth) of the camera, degrees; azimuth from +X to +Y"""
PAIR = ("#e6261f", "#1f4fe0")
OVERLAP = "#ffe000"
_GHOST = "#a0a0a0"
_CUT_SHADE = 0.6
_LEGEND = 16
_LEGEND_WIDTH = 0.23
# What VTK logs about the display is noise in the terminal of a person.
vtkLogger.SetStderrVerbosity(vtkLogger.VERBOSITY_ERROR)


def camera(text):
    """(direction from the model to the camera, up) of a --from."""
    try:
        elevation, azimuth = map(math.radians,
                                 VIEWS.get(text) or map(float, text.split(",")))
    except ValueError:
        raise Refusal(BAD_REQUEST, f"--from takes {', '.join(VIEWS)} or "
                                   f'"elevation,azimuth", not {text!r}') from None
    c, s = math.cos(azimuth), math.sin(azimuth)
    return ((math.cos(elevation) * c, math.cos(elevation) * s, math.sin(elevation)),
            (-math.sin(elevation) * c, -math.sin(elevation) * s, math.cos(elevation)))


def plane(text):
    """(axis 0..2, coordinate) of a --cut such as "Y=0"."""
    name, _, value = text.upper().partition("=")
    try:
        return {"X": 0, "Y": 1, "Z": 2}[name.strip()], float(value)
    except (KeyError, ValueError):
        raise Refusal(BAD_REQUEST, f'--cut takes a plane such as "Y=0", not {text!r}') from None


def kept(shape, cut, direction):
    """The half behind the plane, seen from the camera."""
    axis, value = cut
    bounds = [-1e5, 1e5] * 3
    bounds[2 * axis + (direction[axis] >= 0)] = value
    return shape & cad.box(*bounds)


def seen(cut, direction):
    """Where one looks from and which half `kept` leaves, in words."""
    axis, value = cut
    name = "xyz"[axis]
    sides = " ".join(("+" if d > 0 else "-") + one
                     for d, one in zip(direction, "XYZ") if abs(d) > 1e-6)
    return f"seen from {sides}, kept {name} {'<' if direction[axis] >= 0 else '>'} {value:g}"


def _on_plane(face, cut):
    box = face.bounding_box()
    axis, value = cut
    return all(abs(tuple(end)[axis] - value) < 1e-3 for end in (box.min, box.max))


def mesh(surfaces):
    corners, triangles, count = [], [], 0
    for _, points, faces in surfaces:
        corners.append(points)
        triangles.append(np.insert(faces + count, 0, 3, axis=1).ravel())
        count += len(points)
    return pv.PolyData(np.vstack(corners), np.hstack(triangles))


def draw(plot, shape, colour, cut=None, opacity=1.0, edges="#222222"):
    """One body with its edges; the faces of a section darker and flat."""
    surfaces = model.surfaces(shape)
    if not surfaces:
        return
    section = [one for one in surfaces if cut and _on_plane(one[0], cut)]
    rest = [one for one in surfaces if one not in section]
    if rest:
        plot.add_mesh(mesh(rest), color=colour, opacity=opacity, smooth_shading=True,
                      split_sharp_edges=True, ambient=0.3, diffuse=0.7)
    if section:
        dark = [_CUT_SHADE * c for c in pv.Color(colour).float_rgb]
        plot.add_mesh(mesh(section), color=dark, opacity=opacity, lighting=False)
    if edges:
        outline = mesh(surfaces).extract_feature_edges(25, non_manifold_edges=False)
        plot.add_mesh(outline, color=edges, line_width=1.3 if opacity else 3)


def problem(record, of=None):
    """(the worst pair of an answer of a request, or of the one that moves the
    body `of`; the other pairs)."""
    # A pair of bodies, or one with places to mark (a wire).
    pairs = [pair for pair in bad_pairs(record) if len(pair[1]) == 2 or "at" in pair[2]]
    if not pairs:
        raise Refusal(BAD_REQUEST, "there is no pair to show", result=record["result"])
    if of:
        pairs.sort(key=lambda pair: pair[1][0] != of)
        if pairs[0][1][0] != of:
            raise Refusal(NOT_FOUND, "no pair of the answer moves this body", body=of,
                          bodies=sorted({pair[1][0] for pair in pairs}))
    (result, bodies, row), *others = pairs
    return dict(row, result=result, bodies=bodies), [other[1] for other in others]


def way_of(row, record, request):
    """(the group, the operation) along which a row was met: of an apart:
    answer the row says both, else the request does."""
    if "group" in row:
        moves = row.get("moves", ((row["axis"], row["stroke_mm"]),))
        return row["group"], Operation(row["operation"], tuple(Step(*move) for move in moves))
    return record.get("group", ()), next(
        (one for one in request.get("paths", ()) if one.name == record.get("operation")), None)


def posed(parts, row, group, operation):
    """The bodies where the answer met the problem: the group moved along the
    path to the pose of the row, or to where its pair is nearest."""
    if operation is None or "step" not in row:
        return parts
    if operation.turns:
        return _turned(parts, row, group, operation)
    offset = row.get("offset_mm")
    if offset is None:
        offset = _nearest_offset(parts, row, operation)
    way = Location(_way(operation, row["step"], offset))
    return [replace(part, shape=model.solid(part).moved(way)) if part.id in group else part
            for part in parts]


def _turned(parts, row, group, operation):
    """The same for a path with a turning step."""
    motion = next(motion for index, _, motion, _ in turning.motions(operation)
                  if index == row["step"])
    pose = motion.at(_fraction(parts, row, motion))
    return [replace(part, shape=cad.posed(model.solid(part), pose)) if part.id in group else part
            for part in parts]


def _fraction(parts, row, motion):
    """How far along its step the row is, or where its pair is nearest."""
    step = motion.step
    if "angle_deg" in row and step.angle_deg:
        return row["angle_deg"] / step.angle_deg
    if "offset_mm" in row:
        return row["offset_mm"] / step.stroke
    solids = {part.id: model.solid(part) for part in parts}
    moving, fixed = (solids[key] for key in row["bodies"])
    return min(np.linspace(0, 1, 41),
               key=lambda t: cad.posed(moving, motion.at(t)).distance_to(fixed))


def _way(operation, number, offset):
    """Where a body has got to at offset mm along step number of a path."""
    *before, last = operation.steps[:number]
    ways = [along(step.axis, step.stroke) for step in before]
    ways.append(along(last.axis, offset))
    return tuple(map(sum, zip(*ways)))


def _nearest_offset(parts, row, operation):
    """The offset along the step of the row at which its two bodies are nearest;
    of equally near ones the middle. The boxes say where the solids are worth
    measuring."""
    solids = {part.id: model.solid(part) for part in parts}
    moving, fixed = (solids[key] for key in row["bodies"])
    step = operation.steps[row["step"] - 1]
    target = cad.bounds(fixed)
    poses = []
    for offset in np.linspace(0, step.stroke, 201):
        way = _way(operation, row["step"], float(offset))
        box = np.add(cad.bounds(moving), np.repeat(way, 2))
        poses.append((box_gap(box, target), float(offset), way))
    best, found = math.inf, []
    for bound, offset, way in sorted(poses):
        if bound > best + 1e-6:
            break
        gap = moving.moved(Location(way)).distance_to(fixed)
        if gap < best - 1e-6:
            best, found = gap, [offset]
        elif gap <= best + 1e-6:
            found.append(offset)
    return sorted(found)[len(found) // 2]


def _mark(plot, shapes, colours, gap_mm=None):
    """Draw the pair see-through, what the two share solid, and label the place
    above everything."""
    if len(shapes) < 2:  # an answer may name one body, after a CAD error
        for shape, colour in zip(shapes, colours):
            draw(plot, shape, colour)
        return
    first, second = shapes
    at, gap, common = meeting(first, second)
    shared = common is not None
    for shape, colour in zip(shapes, colours):
        draw(plot, shape - common if shared else shape, colour, opacity=0.2, edges=None)
        draw(plot, shape, colour, opacity=0, edges=colour)  # the whole outline
    if shared:
        draw(plot, common, OVERLAP)
        text = f"overlap {common.volume:.3g} mm3"
    else:
        text = f"gap {scalar(gap if gap_mm is None else gap_mm)} mm"
    plot.add_point_labels([at], [text], always_visible=True, font_size=22, point_size=18,
                          point_color="#ff00ff", text_color="black", shape_color="white")


def meeting(first, second):
    """(where two solids meet or are nearest, the gap, what they share or None)."""
    common = first & second
    if common is not None and common.faces():
        return tuple(common.bounding_box().center()), 0.0, common
    gap, a, b = first.distance_to_with_closest_points(second)
    return tuple((a + b) * 0.5), gap, None


def box_of(shapes):
    """((x0, x1), (y0, y1), (z0, z1)) around the shapes."""
    ends = np.array([cad.bounds(shape) for shape in shapes]).T
    return tuple((ends[i].min(), ends[i + 1].max()) for i in (0, 2, 4))


def frame(plot, box, direction, up, aside=0.0, margin=1.12):
    """A parallel camera with this box filling the window; return the function
    that says where a point of the model is in the picture, pixels."""
    corners = np.array(list(product(*box)))
    centre = corners.mean(axis=0)
    wide, high = (np.abs((corners - centre) @ axis).max()
                  for axis in (np.cross(up, direction), up))
    plot.enable_parallel_projection()
    distance = 4 * np.linalg.norm(corners - centre, axis=1).max()
    plot.camera_position = [centre + distance * np.array(direction), centre, up]
    width, height = plot.window_size
    scale = margin * max(high, wide * height / (width * (1 - aside)))
    plot.camera.parallel_scale = scale
    # The picture stands in the part of the window that the legend leaves.
    shift = -np.cross(up, direction) * aside * scale * width / height
    plot.camera_position = [np.add(plot.camera_position[0], shift),
                            np.add(centre, shift), up]
    plot.camera.parallel_scale = scale
    plot.reset_camera_clipping_range()
    right, middle, per_mm = np.cross(up, direction), centre + shift, height / 2 / scale

    def pixel(point):
        offset = np.subtract(point, middle)
        return (float(width / 2 + offset @ right * per_mm),
                float(height / 2 - offset @ np.array(up) * per_mm))
    return pixel


def _beams(plot, sights, box):
    """Draw the fields of view see-through; return the box that holds them too."""
    plot.enable_depth_peeling(20)
    longest = math.dist(*zip(*box))
    for one in sights:
        cone = sight.beam(one, longest)
        plot.add_mesh(cone, color=OVERLAP, opacity=0.3, lighting=False)
        plot.add_mesh(cone.extract_feature_edges(), color=OVERLAP, line_width=2)
        box = tuple((min(low, cone.bounds[2 * i]), max(high, cone.bounds[2 * i + 1]))
                    for i, (low, high) in enumerate(box))
    return box


def write(path, parts, colours, *, view="iso", cut=None, pair=(), gap_mm=None, layer=None, marks=(),
          sights=(), half=()):
    """Draw the bodies into a PNG; return what was drawn and what the cut took
    away. With a pair, its two bodies are strong and the others transparent.
    With a layer and its fields, bodies are coloured by their values or grey;
    those of half are see-through."""
    direction, up = camera(view)
    cut = None if cut is None else plane(cut)
    plot = pv.Plotter(off_screen=True, window_size=(1600, 1200))
    plot.set_background("white")
    drawn, gone, shapes = {}, [], {}
    for part in parts:
        shape = model.solid(part) if cut is None else kept(model.solid(part), cut, direction)
        strong = part.id in pair
        colour = colours[part.id] if not pair else PAIR[pair.index(part.id)] if strong else _GHOST
        if layer:
            colour = layers.GREY
        if shape is None or not shape.faces():
            gone.append(part.id)
            continue
        drawn[part.id], shapes[part.id] = colour, shape
        if layer and part.id in layer["values"]:
            stressmap.draw(plot, layer["fields"][part.id], layer["values"][part.id], layer)
            plot.add_mesh(mesh(list(model.faces(shape))).extract_feature_edges(
                25, non_manifold_edges=False), color="#222222", line_width=1.3)
        elif not strong or len(pair) == 1:  # a pair is drawn by _mark
            solid = strong or not pair
            draw(plot, shape, colour, cut, 0.2 if part.id in half else 1.0 if solid else 0.07,
                 "#222222" if solid else None)
    if not drawn:
        raise Refusal(BAD_REQUEST, "nothing is left to draw", cut_away=gone)
    named = [key for key in drawn if not pair or key in pair]
    legend = len(named) <= _LEGEND and not layer
    if legend:
        plot.add_legend([[key, drawn[key]] for key in named], bcolor="white", face="rectangle",
                        size=(0.22, 0.026 * len(named) + 0.01), loc="upper left")
    for point in marks:
        plot.add_mesh(pv.Sphere(radius=1.0, center=point), color=OVERLAP)
    if pair or half:
        plot.enable_depth_peeling(20)
    if len(pair) == 2:
        _mark(plot, [shapes[key] for key in named], [drawn[key] for key in named], gap_mm)
    if layer:
        stressmap.peaks(plot, layer["marks"])
    box = box_of([shapes[key] for key in named] or shapes.values())
    if sights:
        box = _beams(plot, sights, box)
    plot.enable_anti_aliasing("msaa", multi_samples=8)
    plot.add_axes(color="black")
    frame(plot, box, direction, up,
          _LEGEND_WIDTH if legend else stressmap.ASIDE if layer else 0.0)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    plot.screenshot(path)
    plot.close()
    if layer:
        stressmap.footer(path, layer)
    return drawn, gone
