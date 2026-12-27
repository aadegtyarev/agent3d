"""A 3MF file for a slicer: named meshes in millimetres, material and colour,
laid on the bed. Written by lib3mf, the library of the 3MF Consortium."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import numpy as np
from lib3mf import Lib3MF

GAP_MM = 5.0
"""between the bodies on the bed"""


def layout(sizes, bed_x):
    """[(x, y)] of the corner of every body, in rows from the front left corner."""
    places, x, y, deep = [], GAP_MM, GAP_MM, 0.0
    for width, depth in sizes:
        if x > GAP_MM and x + width + GAP_MM > bed_x:
            x, y, deep = GAP_MM, y + deep + GAP_MM, 0.0
        places.append((x, y))
        x, deep = x + width + GAP_MM, max(deep, depth)
    return places


def write(path, items, bed_x):
    """items: [{name, solid (Manifold on z = 0 at x, y = 0), material, color,
    count}]. Copies are one mesh placed several times. Returns the corners."""
    wrapper = Lib3MF.Wrapper()
    model = wrapper.CreateModel()
    model.SetUnit(Lib3MF.ModelUnit.MilliMeter)
    materials = model.AddBaseMaterialGroup()
    sizes = [np.ptp(np.reshape(i["solid"].bounding_box(), (2, 3)), axis=0)[:2]
             for i in items for _ in range(i["count"])]
    places = iter(layout(sizes, bed_x))
    used = []
    for item in items:
        mesh = _mesh(model, item["name"], item["solid"])
        colour = wrapper.RGBAToColor(*bytes.fromhex(item["color"].lstrip("#")), 255)
        index = materials.AddMaterial(item["material"] or "unknown", colour)
        mesh.SetObjectLevelProperty(materials.GetResourceID(), index)
        for _ in range(item["count"]):
            x, y = next(places)
            model.AddBuildItem(mesh, _shift(wrapper, x, y))
            used.append((float(x), float(y)))
    model.QueryWriter("3mf").WriteToFile(str(path))
    return used


def _mesh(model, name, solid):
    data = solid.to_mesh64()
    mesh = model.AddMeshObject()
    mesh.SetName(name)
    vertices, faces = [], []
    for corner in np.asarray(data.vert_properties)[:, :3]:
        vertices.append(Lib3MF.Position((float(corner[0]), float(corner[1]), float(corner[2]))))
    for triangle in np.asarray(data.tri_verts):
        faces.append(Lib3MF.Triangle(tuple(int(i) for i in triangle)))
    mesh.SetGeometry(vertices, faces)
    return mesh


def _shift(wrapper, x, y):
    transform = wrapper.GetIdentityTransform()
    transform.Fields[3][0], transform.Fields[3][1] = float(x), float(y)
    return transform
