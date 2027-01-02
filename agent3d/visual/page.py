"""One HTML file that turns, zooms and cuts the model and hides its bodies:
three-cad-viewer (MIT, vendor/, unmodified) with the triangles of the bodies.
It opens from file:// and needs no network.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import base64
import json
from html import escape
from pathlib import Path

import numpy as np

from . import layers, model

_HERE = Path(__file__).parent
_STILL = [[0, 0, 0], [0, 0, 0, 1]]
_HOUSING = ("printed", "machined")  # made for this product


def _packed(arrays, dtype):
    """Numbers as the viewer decodes them (three-cad-viewer's base64 codec): a phone reads
    them with a fifth of the memory a list of numbers in the script takes."""
    flat = np.concatenate([np.ravel(a) for a in arrays]) if len(arrays) else np.zeros(0)
    return dict(buffer=base64.b64encode(flat.astype(dtype).tobytes()).decode(), dtype=dtype,
                codec="b64")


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
    """A solid in the form the viewer reads: flat arrays, counts per face."""
    corners, normals, triangles, per_face, count = [], [], [], [], 0
    for _, points, faces in model.faces(solid):
        corners.append(points)
        normals.append(_normals(points, faces))
        triangles.append(faces + count)
        per_face.append(len(faces))
        count += len(points)
    edges = [_segments(edge) for edge in solid.edges()]
    return dict(vertices=_packed(corners, "float32"), normals=_packed(normals, "float32"),
                triangles=_packed(triangles, "uint32"),
                triangles_per_face=per_face, face_types=[0] * len(per_face),
                edges=_packed([piece for edge in edges for piece in edge], "float32"),
                segments_per_edge=[len(edge) for edge in edges], edge_types=[0] * len(edges),
                obj_vertices=_packed([tuple(v) for v in solid.vertices()], "float32"))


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


def _electric(part):
    """What the project says (Body.electronics), else what it declared: a wire
    of cad.wire and, unless printed or machined, a body of a KiCad board, of
    board material or one that takes power."""
    body = part.body
    if body and body.electronics is not None:
        return body.electronics
    if part.wire or not body or body.made in _HOUSING:
        return bool(part.wire)
    power = body.power_w if isinstance(body.power_w, (tuple, list)) else (body.power_w or 0,)
    return (body.material == "pcb_fr4" or str(body.source).endswith(".kicad_pcb")
            or max(power) > 0)


def views(parts):
    """The buttons of the page that show a group of bodies: {title, off: keys
    not shown, ghost: keys see-through, note}; none that would change nothing."""
    every = {layers.key(part.id) for part in parts}
    housing = {layers.key(part.id) for part in parts
               if part.body and part.body.made in _HOUSING}
    electric = {layers.key(part.id) for part in parts if _electric(part)}
    found = []
    if housing and housing < every:
        found += [dict(title="See-through", ghost=sorted(housing)),
                  dict(title="No housing", off=sorted(housing))]
    if electric and electric < every:
        unsaid = sum(1 for part in parts if part.body and part.body.made == "bought"
                     and part.body.electronics is None and not _electric(part))
        # The housing stays as a ghost: the wires and boards are placed in it, and the camera
        # has something to frame when what is picked is small.
        ghost = housing - electric
        found.append(dict(title="Electronics", off=sorted(every - electric - ghost), ghost=sorted(ghost),
                          note=f"Not shown, unmarked bought bodies: {unsaid}. Mark each with "
                               "Body(electronics=True): guide picture.md, Electronics" if unsaid else ""))
    return [dict(title="All"), *found] if found else []


def _inline(value):
    return json.dumps(value, separators=(",", ":")).replace("<", "\\u003c")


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
              for name in ("steps", "apart", "layers", "views", "tools")),
            # No "<": a name must not end or open anything inside the script.
            ("DATA", _inline(dict(data, views=views(parts)))),
            ("SHAPES", _inline(_tree(title, parts, colours)))):
        text = text.replace(f"@{key}@", value)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8")
    return Path(path).stat().st_size
