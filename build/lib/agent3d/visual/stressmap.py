"""The stress map of a picture: the surfaces of the fields coloured with their
scale, the peaks as numbered dots and their texts over the note."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import numpy as np
import pyvista as pv
from PIL import Image, ImageDraw

from . import layers

ASIDE = 0.2
"""the part of the picture the scale takes"""


def draw(plot, entry, values, layer):
    mesh = pv.PolyData(np.asarray(entry["xyz"], float),
                       np.insert(entry["tri"], 0, 3, axis=1).ravel())
    mesh.point_data["MPa"] = values
    plot.add_mesh(mesh, scalars="MPa", cmap=layers.MAP, clim=(0, layer["top"]),
                  above_color=layer["over"], ambient=0.55, diffuse=0.45,
                  scalar_bar_args=dict(
                      title=f"{layer['title']}\n{layer['unit']}", vertical=True, color="black",
                      above_label="above the limit", position_x=0.1, position_y=0.3,
                      height=0.6, width=0.05, title_font_size=22, label_font_size=20))


def peaks(plot, marks):
    if marks:
        plot.add_point_labels(
            [mark["at"] for mark in marks], [str(n) for n in range(1, len(marks) + 1)],
            always_visible=True, font_size=22, point_size=16, point_color="black",
            text_color="black", shape_color="white")


def footer(path, layer):
    """Add under the picture the text of every numbered peak and the note."""
    from .compose import _extent, _font, _wrapped  # compose imports the drawing of bodies
    image, font = Image.open(path).convert("RGB"), _font(22)
    lines = [f"{n}  {mark['text']}" for n, mark in enumerate(layer["marks"], start=1)]
    text = _wrapped("\n".join([*lines, f"{layer['note']} Grey: no field."]), font,
                    image.width - 80)
    below = _extent(text, font)[1] + 40
    sheet = Image.new("RGB", (image.width, image.height + below), "white")
    sheet.paste(image, (0, 0))
    ImageDraw.Draw(sheet).multiline_text((40, image.height + 10), text, font=font, fill="black")
    sheet.save(path)
