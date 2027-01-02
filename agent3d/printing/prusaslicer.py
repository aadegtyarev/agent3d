"""The adapter for PrusaSlicer: the print settings of the bodies of a 3MF file
as the slicer's own metadata file inside it. Other slicers ignore the file.
Another slicer is another module like this one."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from xml.etree import ElementTree

from agent3d.scene import Printer

NAME = "PrusaSlicer"
PATH = "/Metadata/Slic3r_PE_model.config"
RELATION = "http://schemas.prusa3d.com/3mf/model-config"
_WIDTHS = ("perimeter", "external_perimeter", "infill", "solid_infill", "top_infill")


def keys(settings, overhang_deg=Printer.overhang_deg):
    """{the slicer's key: value} of one PrintSettings."""
    # At 100 % the slicer fills by lines only.
    pattern = "rectilinear" if settings.infill == 1 else settings.pattern
    style = {"tree": "organic", "normal": "grid"}.get(settings.supports)
    return dict(
        # The threshold is from the horizontal, agent3d's overhang_deg from the vertical.
        **(dict(support_material=1, support_material_auto=1, support_material_style=style,
                dont_support_bridges=0, support_material_threshold=round(90 - overhang_deg))
           if style else {}),
        perimeters=settings.walls,
        top_solid_layers=settings.top, bottom_solid_layers=settings.bottom,
        # A profile may add layers up to a thickness: the counts must hold.
        top_solid_min_thickness=0, bottom_solid_min_thickness=0,
        fill_density=f"{round(settings.infill * 100, 2):g}%", fill_pattern=pattern,
        layer_height=settings.layer_mm,
        **{f"{name}_extrusion_width": settings.line_mm for name in _WIDTHS})


def config(objects, overhang_deg=Printer.overhang_deg):
    """objects: [(id in the 3MF, name, number of triangles, PrintSettings or None)]."""
    root = ElementTree.Element("config")
    for number, name, triangles, settings in objects:
        one = ElementTree.SubElement(root, "object", id=str(number))
        _metadata(one, "object", "name", name)
        for key, value in keys(settings, overhang_deg).items() if settings else ():
            _metadata(one, "object", key, value)
        volume = ElementTree.SubElement(one, "volume", firstid="0", lastid=str(triangles - 1))
        _metadata(volume, "volume", "name", name)
    return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)


def _metadata(parent, kind, key, value):
    ElementTree.SubElement(parent, "metadata", type=kind, key=key, value=str(value))
