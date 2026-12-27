"""The stress map of a picture: the surfaces of the fields coloured, the scale,
the peaks and the note."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import numpy as np
import pyvista as pv
from PIL import Image, ImageDraw

from . import layers

ASIDE = 0.2
"""the part of the picture the scale takes"""


def draw(plot, entry, values, top):
    mesh = pv.PolyData(np.asarray(entry["xyz"], float),
                       np.insert(entry["tri"], 0, 3, axis=1).ravel())
    mesh.point_data["rgb"] = (layers.colours(values, top) * 255).astype(np.uint8)
    plot.add_mesh(mesh, scalars="rgb", rgb=True, ambient=0.55, diffuse=0.45)


def peaks(plot, marks):
    if marks:
        plot.add_point_labels([mark["at"] for mark in marks], [mark["text"] for mark in marks],
                              always_visible=True, font_size=20, point_size=16,
                              point_color="#ff00ff", text_color="black", shape_color="white")


def legend(path, layer):
    """Draw the scale at the left of the picture and the note under it."""
    from .compose import _font, _wrapped  # compose imports the drawing of bodies
    image = Image.open(path).convert("RGB")
    pen, font = ImageDraw.Draw(image), _font(22)
    top, left, height = 110, 40, image.height - 380
    pen.multiline_text((left, 30), f"{layer['title']}\n{layer['unit']}", font=font, fill="black")
    for row in range(height):
        colour = layers.colours([1 - row / height], 1)[0]
        pen.line([(left, top + row), (left + 34, top + row)],
                 fill=tuple((colour * 255).astype(int)))
    for share in (1, 0.75, 0.5, 0.25, 0):
        y = top + (1 - share) * height
        pen.line([(left + 34, y), (left + 44, y)], fill="black")
        pen.text((left + 52, y), f"{share * layer['top']:.3g}", font=font, fill="black",
                 anchor="lm")
    for number, (colour, text) in enumerate(((layers.OVER, "above the limit"),
                                             (layers.GREY, "no field"))):
        y = top + height + 24 + 36 * number
        pen.rectangle((left, y, left + 34, y + 24), fill=colour)
        pen.text((left + 46, y + 12), text, font=font, fill="black", anchor="lm")
    note = _wrapped(layers.NOTE, font, image.width - 2 * left)
    pen.multiline_text((left, image.height - 20), note, font=font, fill="black", anchor="ld")
    image.save(path)
