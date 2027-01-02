"""The adapter for Bambu Studio: the print settings of the bodies of a 3MF file
as the slicer's own metadata file inside it. Other slicers ignore the file.
The file is not marked as Bambu Studio's own, and there are no project
settings in it: the printer, filament and process stay the person's."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from xml.etree import ElementTree

from agent3d.scene import Printer

NAME = "Bambu Studio"
PATH = "/Metadata/model_settings.config"
RELATION = "http://schemas.agent3d/3mf/bambu-model-config"
_WIDTHS = ("line_width", "outer_wall_line_width", "inner_wall_line_width",
           "sparse_infill_line_width", "internal_solid_infill_line_width",
           "top_surface_line_width")


def keys(settings, overhang_deg=Printer.overhang_deg):
    """{the slicer's key: value} of one PrintSettings."""
    # Its name of rectilinear, and the pattern of 100 %.
    pattern = settings.pattern
    if settings.infill == 1 or pattern == "rectilinear":
        pattern = "zig-zag"
    support = {"tree": "tree(auto)", "normal": "normal(auto)"}.get(settings.supports)
    return dict(
        # The threshold is from the horizontal, agent3d's overhang_deg from the vertical.
        **(dict(enable_support=1, support_type=support, bridge_no_support=0,
                support_threshold_angle=round(90 - overhang_deg)) if support else {}),
        wall_loops=settings.walls,
        top_shell_layers=settings.top, bottom_shell_layers=settings.bottom,
        # A profile may add layers up to a thickness: the counts must hold.
        top_shell_thickness=0, bottom_shell_thickness=0,
        sparse_infill_density=f"{round(settings.infill * 100, 2):g}%",
        sparse_infill_pattern=pattern, layer_height=settings.layer_mm,
        **{name: settings.line_mm for name in _WIDTHS})


def config(objects, overhang_deg=Printer.overhang_deg):
    """objects: [(id in the 3MF, name, number of triangles, PrintSettings or None)]."""
    root = ElementTree.Element("config")
    for number, name, _, settings in objects:
        one = ElementTree.SubElement(root, "object", id=str(number))
        for key, value in {"name": name, **(keys(settings, overhang_deg) if settings else {})}.items():
            ElementTree.SubElement(one, "metadata", key=key, value=str(value))
    return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True)
