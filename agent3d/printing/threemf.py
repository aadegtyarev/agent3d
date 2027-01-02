"""A 3MF file for a slicer: named meshes in millimetres, material and colour,
laid on the bed. Written by lib3mf, the library of the 3MF Consortium."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import locale
import zipfile

import numpy as np
from lib3mf import Lib3MF

from agent3d.printing import bambustudio, prusaslicer
from agent3d.scene import Printer

SLICERS = (prusaslicer, bambustudio)
"""each writes its own file of settings; a slicer reads its own only"""
PLATE_MARK = "/Metadata/agent3d-plate.txt"
"""in every plate file, so that a later export knows its own; a slicer that
saves the file again drops it"""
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


def write(path, items, bed, places=None, plate=False, named=False,
          overhang_deg=Printer.overhang_deg):
    """items: [{name, vertices, faces (of a body on z = 0 at x, y = 0),
    material, color, count, settings}]. Copies are one mesh placed several
    times, at places [(x, y)] in the order of the copies, or in one row. named:
    the names of the bodies go into the files of the slicers also without
    settings, else a slicer names a lone body after the file."""
    wrapper = Lib3MF.Wrapper()
    model = wrapper.CreateModel()
    model.SetUnit(Lib3MF.ModelUnit.MilliMeter)
    materials = model.AddBaseMaterialGroup()
    places = iter(places or row_of([np.ptp(i["vertices"], axis=0)[:2]
                                    for i in items for _ in range(i["count"])], bed))
    filled = named or any(item["settings"] for item in items)
    objects = []
    for item in items:
        # A plate is one plastic: a slicer asks for a filament per colour, so
        # bodies with no declared colour must not differ on it.
        shade = items[0]["color"] if plate else item["color"]
        colour = wrapper.RGBAToColor(*bytes.fromhex(shade.lstrip("#")), 255)
        index = materials.AddMaterial(item["material"] or "unknown", colour)
        # The slicer gives the settings to one placing of an object only: a
        # file with settings has an object per copy.
        for count in [1] * item["count"] if filled else [item["count"]]:
            mesh = _mesh(model, item)
            mesh.SetObjectLevelProperty(materials.GetResourceID(), index)
            for _ in range(count):
                model.AddBuildItem(mesh, _shift(wrapper, *next(places)))
            objects.append((mesh.GetModelResourceID(), item["name"], len(item["faces"]),
                            item["settings"]))
    if filled:
        _settings(model, objects, overhang_deg)
    if plate:
        model.AddCustomContentType("txt", "text/plain")
        model.AddAttachment(PLATE_MARK, "http://schemas.agent3d/3mf/plate") \
            .ReadFromBuffer(b"A plate written by agent3d export 3mf.")
    before = locale.setlocale(locale.LC_ALL)
    model.QueryWriter("3mf").WriteToFile(str(path))
    locale.setlocale(locale.LC_ALL, before)  # lib3mf leaves it "C"


def _settings(model, objects, overhang_deg):
    model.AddCustomContentType("config", "text/xml")
    for slicer in SLICERS:
        data = slicer.config(objects, overhang_deg)
        model.AddAttachment(slicer.PATH, slicer.RELATION).ReadFromBuffer(data)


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


def is_plate(path):
    """Is this a plate file that an export wrote."""
    if not zipfile.is_zipfile(path):
        return False
    with zipfile.ZipFile(path) as packed:
        return PLATE_MARK[1:] in packed.namelist()
