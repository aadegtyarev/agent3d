"""A PNG of the model, drawn off screen by PyVista (VTK has a depth buffer, so
a thin cap on a wheel does not look sunk into it). Needs the extra [picture].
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

from agent3d import cad
from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.boxes import along
from agent3d.checks.engine import EVIDENCE

from . import model

VIEWS = {"front": (0, -90), "back": (0, 90), "right": (0, 0), "left": (0, 180),
         "top": (90, -90), "bottom": (-90, -90), "iso": (35.264, -45)}
"""name -> (elevation, azimuth) of the camera, degrees; azimuth from +X to +Y"""
PAIR = ("#e6261f", "#1f4fe0")
OVERLAP = "#ffe000"
_GHOST = "#a0a0a0"
_CUT_SHADE = 0.6
_LEGEND = 16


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


def _kept(shape, cut, direction):
    """The half behind the plane, seen from the camera."""
    axis, value = cut
    bounds = [-1e5, 1e5] * 3
    bounds[2 * axis + (direction[axis] >= 0)] = value
    return shape & cad.box(*bounds)


def _on_plane(face, cut):
    box = face.bounding_box()
    axis, value = cut
    return all(abs(tuple(end)[axis] - value) < 1e-3 for end in (box.min, box.max))


def _mesh(surfaces):
    corners, triangles, count = [], [], 0
    for _, points, faces in surfaces:
        corners.append(points)
        triangles.append(np.insert(faces + count, 0, 3, axis=1).ravel())
        count += len(points)
    return pv.PolyData(np.vstack(corners), np.hstack(triangles))


def _draw(plot, shape, colour, cut=None, opacity=1.0, edges="#222222"):
    """One body with its edges; the faces of a section darker and flat."""
    surfaces = list(model.faces(shape))
    if not surfaces:
        return
    section = [one for one in surfaces if cut and _on_plane(one[0], cut)]
    rest = [one for one in surfaces if one not in section]
    if rest:
        plot.add_mesh(_mesh(rest), color=colour, opacity=opacity, smooth_shading=True,
                      split_sharp_edges=True, ambient=0.3, diffuse=0.7)
    if section:
        dark = [_CUT_SHADE * c for c in pv.Color(colour).float_rgb]
        plot.add_mesh(_mesh(section), color=dark, opacity=opacity, lighting=False)
    if edges:
        outline = _mesh(surfaces).extract_feature_edges(25, non_manifold_edges=False)
        plot.add_mesh(outline, color=edges, line_width=1.3 if opacity == 1 else 3)


def problem(record):
    """(the worst pair of an answer of a request, the other pairs)."""
    rows = [row for kind in EVIDENCE for row in record.get(kind) or ()]
    if not rows:
        raise Refusal(BAD_REQUEST, "there is no pair to show", result=record["result"])
    worst = max(rows[:len(record.get("witnesses") or ()) or len(rows)],
                key=lambda row: row.get("overlap_mm3", 0))
    others = [_pair(row) for row in rows if row is not worst]
    return dict(worst, bodies=_pair(worst)), others


def _pair(row):
    return list(row.get("bodies") or (row["moving"], row["obstacle"]))


def posed(parts, row, group, operation):
    """The bodies where the answer met the problem: the group moved along the
    path to the pose of the row."""
    if operation is None or "step" not in row:
        return parts
    *before, last = operation.steps[:row["step"]]
    ways = [along(step.axis, step.stroke) for step in before]
    ways.append(along(last.axis, row.get("offset_mm", 0.0)))
    way = Location(tuple(map(sum, zip(*ways))))
    return [replace(part, shape=model.solid(part).moved(way)) if part.id in group else part
            for part in parts]


def _mark(plot, shapes, colours):
    """Draw the pair see-through, what the two share solid, and label the place
    above everything."""
    if len(shapes) < 2:  # an answer may name one body, after a CAD error
        for shape, colour in zip(shapes, colours):
            _draw(plot, shape, colour)
        return
    first, second = shapes
    common = first & second
    shared = common is not None and bool(common.faces())
    for shape, colour in zip(shapes, colours):
        _draw(plot, shape - common if shared else shape, colour, opacity=0.2, edges=None)
        _draw(plot, shape, colour, opacity=0, edges=colour)  # the whole outline
    if shared:
        _draw(plot, common, OVERLAP)
        at, text = tuple(common.bounding_box().center()), f"overlap {common.volume:.3g} mm3"
    else:
        gap, a, b = first.distance_to_with_closest_points(second)
        at, text = tuple((a + b) * 0.5), f"gap {gap:.3g} mm"
    plot.add_point_labels([at], [text], always_visible=True, font_size=22, point_size=18,
                          point_color="#ff00ff", text_color="black", shape_color="white")


def _frame(plot, shapes, direction, up):
    """A parallel camera with these shapes filling the window."""
    ends = np.array([cad.bounds(shape) for shape in shapes]).T
    corners = np.array(list(product(*((ends[i].min(), ends[i + 1].max()) for i in (0, 2, 4)))))
    centre = corners.mean(axis=0)
    wide, high = (np.abs((corners - centre) @ axis).max()
                  for axis in (np.cross(up, direction), up))
    plot.enable_parallel_projection()
    distance = 4 * np.linalg.norm(corners - centre, axis=1).max()
    plot.camera_position = [centre + distance * np.array(direction), centre, up]
    width, height = plot.window_size
    plot.camera.parallel_scale = 1.12 * max(high, wide * height / width)
    plot.reset_camera_clipping_range()


def write(path, parts, colours, *, view="iso", cut=None, pair=()):
    """Draw the bodies into a PNG; return what was drawn and what the cut took
    away. With a pair, its two bodies are strong and the others transparent."""
    direction, up = camera(view)
    cut = None if cut is None else plane(cut)
    plot = pv.Plotter(off_screen=True, window_size=(1600, 1200))
    plot.set_background("white")
    drawn, gone, shapes = {}, [], {}
    for part in parts:
        shape = model.solid(part) if cut is None else _kept(model.solid(part), cut, direction)
        strong = part.id in pair
        colour = colours[part.id] if not pair else PAIR[pair.index(part.id)] if strong else _GHOST
        if shape is None or not shape.faces():
            gone.append(part.id)
            continue
        drawn[part.id], shapes[part.id] = colour, shape
        if not strong:  # the pair is drawn by _mark
            _draw(plot, shape, colour, cut, 0.07 if pair else 1.0,
                  None if pair else "#222222")
    if not drawn:
        raise Refusal(BAD_REQUEST, "nothing is left to draw", cut_away=gone)
    named = [key for key in drawn if not pair or key in pair]
    if len(named) <= _LEGEND:
        plot.add_legend([[key, drawn[key]] for key in named], bcolor="white", face="rectangle",
                        size=(0.22, 0.026 * len(named) + 0.01), loc="upper left")
    if pair:
        plot.enable_depth_peeling(20)
        _mark(plot, [shapes[key] for key in named], [drawn[key] for key in named])
    plot.enable_anti_aliasing("msaa", multi_samples=8)
    plot.add_axes(color="black")
    _frame(plot, [shapes[key] for key in named] or list(shapes.values()), direction, up)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    plot.screenshot(path)
    plot.close()
    return drawn, gone
