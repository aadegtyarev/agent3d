"""One HTML file that turns, zooms and cuts the model and hides its bodies:
three-cad-viewer (MIT, vendor/, unmodified) with the triangles of the bodies.
It opens from file:// and needs no network.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
from html import escape
from pathlib import Path

import numpy as np

from . import layers, model

_HERE = Path(__file__).parent
_STILL = [[0, 0, 0], [0, 0, 0, 1]]


def _numbers(array):
    return np.round(array, 3).ravel().tolist()


def _normals(corners, triangles):
    a, b, c = (corners[triangles[:, i]] for i in range(3))
    normals = np.zeros_like(corners)
    for i in range(3):
        np.add.at(normals, triangles[:, i], np.cross(b - a, c - a))
    return normals / np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)


def _segments(edge):
    """The pieces of an edge: one for a straight line."""
    count = 1 if edge.geom_type.name == "LINE" else 24
    points = [tuple(edge.position_at(i / count)) for i in range(count + 1)]
    return list(zip(points, points[1:]))


def _shape(solid):
    """A solid in the form the viewer reads: flat lists, counts per face."""
    corners, normals, triangles, per_face, count = [], [], [], [], 0
    for _, points, faces in model.faces(solid):
        corners += _numbers(points)
        normals += _numbers(_normals(points, faces))
        triangles += (faces + count).ravel().tolist()
        per_face.append(len(faces))
        count += len(points)
    edges = [_segments(edge) for edge in solid.edges()]
    return dict(vertices=corners, normals=normals, triangles=triangles,
                triangles_per_face=per_face, face_types=[0] * len(per_face),
                edges=_numbers([piece for edge in edges for piece in edge]),
                segments_per_edge=[len(edge) for edge in edges], edge_types=[0] * len(edges),
                obj_vertices=_numbers([tuple(v) for v in solid.vertices()]))


def _tree(title, parts, colours):
    root = "/" + title.replace("/", "|")
    leaves = [dict(version=3, name=layers.key(part.id), id=f"{root}/{layers.key(part.id)}",
                   type="shapes", subtype="solid", shape=_shape(model.solid(part)),
                   color=colours[part.id], alpha=1.0, state=[1, 1], loc=_STILL,
                   renderback=False)
              for part in parts]
    ends = np.array([part.bounds for part in parts]).T
    box = {f"{'xyz'[i // 2]}{('min', 'max')[i % 2]}": float((min, max)[i % 2](ends[i]))
           for i in range(6)}
    return dict(version=3, name=root[1:], id=root, parts=leaves, loc=_STILL, bb=box)


def _inline(value):
    return json.dumps(value).replace("<", "\\u003c")


def write(path, title, parts, colours, data):
    """Write the page; return its size in bytes."""
    vendor = _HERE / "vendor"
    text = (_HERE / "page.html").read_text(encoding="utf-8")
    for key, value in (
            ("TITLE", escape(title)),
            ("LICENSE", (vendor / "LICENSE").read_text(encoding="utf-8")),
            ("THIRD_PARTY", (vendor / "THIRD_PARTY_LICENSES").read_text(encoding="utf-8")),
            ("CSS", (vendor / "three-cad-viewer.css").read_text(encoding="utf-8")),
            ("JS", (vendor / "three-cad-viewer.min.js").read_text(encoding="utf-8")),
            *((name.upper(), (_HERE / f"{name}.js").read_text(encoding="utf-8"))
              for name in ("steps", "apart", "layers")),
            # No "<": a name must not end or open anything inside the script.
            ("DATA", _inline(data)), ("SHAPES", _inline(_tree(title, parts, colours)))):
        text = text.replace(f"@{key}@", value)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8")
    return Path(path).stat().st_size
