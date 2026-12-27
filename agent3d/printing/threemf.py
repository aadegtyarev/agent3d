"""A 3MF file for a slicer: named meshes in millimetres, material and colour,
laid on the bed. Written by lib3mf, the library of the 3MF Consortium."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import numpy as np
from lib3mf import Lib3MF

GAP_MM = 5.0
"""between the bodies on the bed"""


def row_of(sizes, bed):
    """[(x, y)] of the corner of every body: one row along X from the front left
    corner. The margin shrinks for a body that only fits without it."""
    places, x = [], None
    for width, depth in sizes:
        if x is None:
            x = max(0.0, min(GAP_MM, (bed[0] - width) / 2))
        places.append((float(x), float(max(0.0, min(GAP_MM, (bed[1] - depth) / 2)))))
        x += width + GAP_MM
    return places


def write(path, items, bed):
    """items: [{name, vertices, faces (of a body on z = 0 at x, y = 0),
    material, color, count}]. Copies are one mesh placed several times."""
    wrapper = Lib3MF.Wrapper()
    model = wrapper.CreateModel()
    model.SetUnit(Lib3MF.ModelUnit.MilliMeter)
    materials = model.AddBaseMaterialGroup()
    places = iter(row_of([np.ptp(i["vertices"], axis=0)[:2]
                          for i in items for _ in range(i["count"])], bed))
    for item in items:
        mesh = _mesh(model, item)
        colour = wrapper.RGBAToColor(*bytes.fromhex(item["color"].lstrip("#")), 255)
        index = materials.AddMaterial(item["material"] or "unknown", colour)
        mesh.SetObjectLevelProperty(materials.GetResourceID(), index)
        for _ in range(item["count"]):
            model.AddBuildItem(mesh, _shift(wrapper, *next(places)))
    model.QueryWriter("3mf").WriteToFile(str(path))


def _mesh(model, item):
    mesh = model.AddMeshObject()
    mesh.SetName(item["name"])
    mesh.SetGeometry(
        [Lib3MF.Position((float(x), float(y), float(z))) for x, y, z in item["vertices"]],
        [Lib3MF.Triangle(tuple(int(i) for i in face)) for face in item["faces"]])
    return mesh


def _shift(wrapper, x, y):
    transform = wrapper.GetIdentityTransform()
    transform.Fields[3][0], transform.Fields[3][1] = x, y
    return transform
