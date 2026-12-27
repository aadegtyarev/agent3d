"""A sheet: views of a model side by side, with captions, labels and segments.
PyVista draws the bodies, Pillow the text and the marks on top of them, so a
segment is seen through everything. The font is DejaVu Sans, which comes with
matplotlib (a dependency of VTK).
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from pathlib import Path

import matplotlib
import numpy as np
import pyvista as pv
from PIL import Image, ImageDraw, ImageFont

from . import model, picture

SIZE = (800, 640)
_FONT = Path(matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans.ttf")
_GAP = 12
_INK = "#111111"


def _font(size):
    return ImageFont.truetype(str(_FONT), size)


def write(path, title, columns, panels):
    """Draw the panels, each a dict(caption, shapes: [(id, solid, colour,
    opacity)], view, cut, frame, marks), into one PNG."""
    heading, text = _font(26), _font(19)
    step = SIZE[0] + _GAP
    width = columns * step - _GAP
    title = _wrapped(title, heading, width - 2 * _GAP) if title else ""
    captions = [_wrapped(one["caption"], text, SIZE[0] - 2 * _GAP) for one in panels]
    top = _height(title, heading) + 2 * _GAP if title else 0
    below = max(_height(one, text) for one in captions) + _GAP
    rows = -(-len(panels) // columns)
    sheet = Image.new("RGB", (width, top + rows * (below + SIZE[1])), "white")
    pen = ImageDraw.Draw(sheet)
    _centred(pen, title, heading, width / 2, _GAP)
    for number, (panel, caption) in enumerate(zip(panels, captions)):
        row, column = divmod(number, columns)
        x, y = column * step, top + row * (below + SIZE[1])
        _centred(pen, caption, text, x + SIZE[0] / 2, y)
        sheet.paste(_view(panel), (x, y + below))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path)


def _wrapped(text, font, width):
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            longer = f"{line} {word}" if line else word
            if line and font.getlength(longer) > width:
                lines.append(line)
                longer = word
            line = longer
        lines.append(line)
    return "\n".join(lines)


def _extent(text, font):
    box = ImageDraw.Draw(Image.new("RGB", (1, 1))).multiline_textbbox((0, 0), text, font=font)
    return box[2], box[3]


def _height(text, font):
    return _extent(text, font)[1]


def _centred(pen, text, font, middle, y):
    pen.multiline_text((middle - _extent(text, font)[0] / 2, y), text, font=font, fill=_INK,
                       align="center")


def _plotter(panel, shapes):
    """A plotter with the camera of the panel, and where points are in it."""
    direction, up = picture.camera(panel["view"])
    plot = pv.Plotter(off_screen=True, window_size=SIZE)
    plot.set_background("white")
    box = panel["frame"] or _around(shapes, panel["marks"])
    labelled = any("at" in mark for mark in panel["marks"])  # room for the texts
    pixel = picture.frame(plot, box, direction, up,
                          margin=1.0 if panel["frame"] else 1.45 if labelled else 1.08)
    return plot, pixel


def _around(shapes, marks):
    """The box of the bodies and of the points of the marks."""
    points = [mark[key] for mark in marks for key in ("a", "b", "at")
              if key in mark and not isinstance(mark[key], str)]
    return tuple((min(low, *(p[i] for p in points)), max(high, *(p[i] for p in points)))
                 if points else (low, high)
                 for i, (low, high) in enumerate(picture.box_of(shapes)))


def _view(panel):
    shapes = [shape for _, shape, _, _ in panel["shapes"]]
    plot, pixel = _plotter(panel, shapes)
    if any(opacity < 1 for *_, opacity in panel["shapes"]):
        plot.enable_depth_peeling(20)
    for _, shape, colour, opacity in panel["shapes"]:
        picture.draw(plot, shape, colour, panel["cut"], opacity,
                     "#222222" if opacity == 1 else "#777777")
    plot.enable_anti_aliasing("msaa", multi_samples=8)
    image = Image.fromarray(plot.screenshot(return_img=True))
    plot.close()
    if panel["marks"]:
        _marks(image, panel, pixel)
    return image


def _seen(panel, names):
    """{ID: the pixel of the body nearest to the middle of what is seen of it};
    a body that is behind others is left out."""
    plot, _ = _plotter(panel, [shape for _, shape, _, _ in panel["shapes"]])
    plot.disable_anti_aliasing()
    for number, (_, shape, _, _) in enumerate(panel["shapes"]):
        surfaces = list(model.faces(shape))
        if surfaces:
            plot.add_mesh(picture.mesh(surfaces), color=(number / 255, 0, 0), lighting=False)
    flat = plot.screenshot(return_img=True)
    plot.close()
    found = {}
    for number, (key, *_) in enumerate(panel["shapes"]):
        rows, cols = np.nonzero((flat[:, :, 0] == number) & (flat[:, :, 1] == 0))
        if key in names and len(rows):
            nearest = np.argmin((rows - rows.mean()) ** 2 + (cols - cols.mean()) ** 2)
            found[key] = (float(cols[nearest]), float(rows[nearest]))
    return found


def _anchor(panel, pixel, seen, at):
    """Where the arrow of a label ends: on the body, else in its middle."""
    if not isinstance(at, str):
        return pixel(at)
    if at in seen:
        return seen[at]
    boxes = [picture.box_of([shape]) for key, shape, _, _ in panel["shapes"] if key == at]
    return pixel(np.mean(boxes[0], axis=1))


def _place(size, x, y, taken):
    """A box of the size at (x, y), moved up or down until it covers nothing."""
    w, h = size
    x = min(max(x, 2), SIZE[0] - w - 2)
    y = min(max(y, 2), SIZE[1] - h - 2)
    for step in sorted(range(-60, 61), key=abs):
        box = (x, y + step * 12, x + w, y + step * 12 + h)
        if 0 <= box[1] and box[3] <= SIZE[1] and not any(
                box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3]
                for b in taken):
            break
    else:
        box = (x, y, x + w, y + h)
    taken.append(box)
    return box


def _spot(point, r=5):
    return (point[0] - r, point[1] - r, point[0] + r, point[1] + r)


def _line(pen, a, b, colour, width):
    pen.line([a, b], fill="white", width=width + 3)
    pen.line([a, b], fill=colour, width=width)


def _marks(image, panel, pixel):
    """Segments first; then the texts, where they cover no segment, no target
    and no other text: labels beside the model, the arrow to the target."""
    font, pen = _font(17), ImageDraw.Draw(image)
    filled = np.nonzero((np.asarray(image) != 255).any(axis=2).any(axis=0))[0]
    left, right = (filled[0], filled[-1]) if len(filled) else (0, SIZE[0])
    segments = [(pixel(m["a"]), pixel(m["b"]), m) for m in panel["marks"] if "a" in m]
    labels = [m for m in panel["marks"] if "at" in m]
    seen = _seen(panel, {m["at"] for m in labels}) if labels else {}
    anchors = [(_anchor(panel, pixel, seen, m["at"]), m) for m in labels]
    taken = [_spot(point) for point, _ in anchors]
    for a, b, mark in segments:
        _line(pen, a, b, mark["color"], 3)
        taken += [_spot(np.add(a, np.subtract(b, a) * t)) for t in np.linspace(0, 1, 25)]
    texts = []
    for a, b, mark in segments:
        if mark["text"]:
            w, h = _extent(mark["text"], font)
            away = np.subtract(b, a) / max(np.linalg.norm(np.subtract(b, a)), 1e-9)
            centre = np.add(b, away * (np.array([w, h]) / 2 + 10))
            box = _place((w + 8, h + 6), centre[0] - w / 2, centre[1] - h / 2, taken)
            texts.append((box, mark["text"], mark["color"]))
    for point, mark in sorted(anchors, key=lambda one: one[0][1]):
        w, h = _extent(mark["text"], font)
        x = left - w - 30 if point[0] < (left + right) / 2 else right + 22
        box = _place((w + 8, h + 6), x, point[1] - h / 2, taken)
        end = (min(max(point[0], box[0]), box[2]), min(max(point[1], box[1]), box[3]))
        _line(pen, end, point, _INK, 2)
        pen.ellipse(_spot(point, 4), fill=_INK, outline="white")
        texts.append((box, mark["text"], _INK))
    for box, text, colour in texts:
        pen.rectangle(box, fill="white", outline="#bbbbbb")
        pen.multiline_text((box[0] + 4, box[1] + 2), text, font=font, fill=colour)
