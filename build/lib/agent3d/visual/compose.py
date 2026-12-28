"""A sheet: views of a model side by side, with captions, labels and segments.
PyVista draws the bodies, Pillow the text and the marks on top of them, so a
segment is seen through everything. The font is DejaVu Sans, which comes with
matplotlib (a dependency of VTK).
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from itertools import product
from pathlib import Path

import matplotlib
import numpy as np
import pyvista as pv
from PIL import Image, ImageDraw, ImageFont

from agent3d.answer import BAD_REQUEST, Refusal

from . import model, picture

SIZE = (800, 640)
_FONTS = Path(matplotlib.get_data_path(), "fonts", "ttf")
_GAP = 12
_INK = "#111111"
_GREY = "#777777"
_LEAD = 4  # between the parts of a caption


def _font(size, bold=False):
    return ImageFont.truetype(str(_FONTS / f"DejaVuSans{'-Bold' if bold else ''}.ttf"), size)


def write(path, title, columns, panels):
    """The sheet of the panels into one PNG; return what to say about the marks
    of each."""
    image, told = sheet(title, columns, panels)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    return told


def sheet(title, columns, panels, foot="", size=19):
    """(the image of the panels, each a dict(caption, shapes: [(id, solid,
    colour, opacity)], view, cut, frame, marks, at); what to say about the
    marks of each). A caption is a text or [(text, "", "bold" or "grey")]."""
    heading, text, title, captions, foot, top, below, end, under = _measured(
        title, columns, panels, foot, size)
    step = SIZE[0] + _GAP
    width = columns * step - _GAP
    image = Image.new("RGB", (width, end + under), "white")
    pen = ImageDraw.Draw(image)
    _centred(pen, title, heading, width / 2, _GAP)
    told = []
    for number, (panel, caption) in enumerate(zip(panels, captions)):
        row, column = divmod(number, columns)
        x, y = column * step, top + row * (below + SIZE[1])
        at = y
        for words, font, fill in caption:
            _centred(pen, words, font, x + SIZE[0] / 2, at, fill)
            at += _extent(words, font)[1] + _LEAD
        view, notes = _view(panel)
        image.paste(view, (x, y + below))
        told.append(notes)
    _centred(pen, foot, text, width / 2, end + _GAP)
    return image, told


def height(title, columns, panels, foot="", size=19):
    """How high the sheet of these would be, without drawing them."""
    *_, end, under = _measured(title, columns, panels, foot, size)
    return end + under


def _measured(title, columns, panels, foot, size):
    """The texts of a sheet, wrapped, and where its parts lie."""
    heading, text = _font(size + 7), _font(size)
    width = columns * (SIZE[0] + _GAP) - _GAP
    title = _wrapped(title, heading, width - 2 * _GAP) if title else ""
    captions = [_caption(one["caption"], size) for one in panels]
    top = _extent(title, heading)[1] + 2 * _GAP if title else 0
    below = max((sum(_extent(words, font)[1] + _LEAD for words, font, _ in one)
                 for one in captions), default=0) + _GAP
    foot = _wrapped(foot, text, width - 2 * _GAP) if foot else ""
    end = top + -(-len(panels) // columns) * (below + SIZE[1])
    under = _extent(foot, text)[1] + 2 * _GAP if foot else 0
    return heading, text, title, captions, foot, top, below, end, under


def _caption(caption, size):
    """[(wrapped text, font, ink)] of a caption."""
    parts = [(caption, "")] if isinstance(caption, str) else caption
    found = []
    for words, style in parts:
        font = _font(size, style == "bold")
        found.append((_wrapped(words, font, SIZE[0] - 2 * _GAP), font,
                      _GREY if style == "grey" else _INK))
    return found


def _wrapped(text, font, width):
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            while font.getlength(word) > width:  # an ID with no spaces
                cut = next(n for n in range(len(word) - 1, 0, -1)
                           if font.getlength(word[:n]) <= width)
                lines.extend([line] if line else [])
                line = ""
                lines.append(word[:cut])
                word = word[cut:]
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


def _centred(pen, text, font, middle, y, fill=_INK):
    pen.multiline_text((middle, y), text, font=font, fill=fill, anchor="ma", align="center")


def _plotter():
    plot = pv.Plotter(off_screen=True, window_size=SIZE)
    plot.set_background("white")
    return plot


def _aim(plot, panel):
    """The camera of the panel, set when its meshes are in the plot; return
    where points are in the picture."""
    direction, up = picture.camera(panel["view"])
    box = panel["frame"] or _around([shape for _, shape, _, _ in panel["shapes"]],
                                    panel["marks"])
    labelled = any("at" in mark for mark in panel["marks"])  # room for the texts
    pixel = picture.frame(plot, box, direction, up,
                          margin=1.0 if panel["frame"] else 1.45 if labelled else 1.08)
    # Behind everything drawn: a body in front of the box must not be behind the camera.
    _, focus, _ = plot.camera_position
    drawn = np.array(list(product(*np.reshape(plot.bounds, (3, 2)))))
    reach = 4 * np.linalg.norm(drawn - focus, axis=1).max()
    scale = plot.camera.parallel_scale
    plot.camera_position = [np.add(focus, reach * np.array(direction)), focus, up]
    plot.camera.parallel_scale = scale
    plot.reset_camera_clipping_range()
    return pixel


def _around(shapes, marks):
    """The box of the bodies and of the points of the marks."""
    points = [mark[key] for mark in marks for key in ("a", "b", "at")
              if key in mark and not isinstance(mark[key], str)]
    return tuple((min(low, *(p[i] for p in points)), max(high, *(p[i] for p in points)))
                 if points else (low, high)
                 for i, (low, high) in enumerate(picture.box_of(shapes)))


def _view(panel):
    plot = _plotter()
    if any(opacity < 1 for *_, opacity in panel["shapes"]):
        plot.enable_depth_peeling(20)
    for _, shape, colour, opacity in panel["shapes"]:
        picture.draw(plot, shape, colour, panel["cut"], opacity,
                     "#222222" if opacity == 1 else "#777777" if opacity else colour)
    pixel = _aim(plot, panel)
    plot.enable_anti_aliasing("msaa", multi_samples=8)
    image = Image.fromarray(plot.screenshot(return_img=True))
    plot.close()
    return image, _marks(image, panel, pixel) if panel["marks"] else {}


def seen(panel, names):
    """{ID: the pixel of the body nearest to the middle of what is seen of it},
    of its first pose that is seen; a body that is behind others is left out."""
    plot = _plotter()
    plot.disable_anti_aliasing()
    asked = []  # the IDs of the meshes that are numbered
    for key, shape, _, _ in panel["shapes"]:
        surfaces = list(model.faces(shape))
        if not surfaces:
            continue
        number, blue = (len(asked), 0) if key in names else (0, 255)
        if key in names:
            asked.append(key)
        plot.add_mesh(picture.mesh(surfaces), lighting=False,
                      color=(number % 256 / 255, number // 256 / 255, blue / 255))
    _aim(plot, panel)
    flat = plot.screenshot(return_img=True)[:, :, :3].astype(int)
    plot.close()
    numbers = np.where(flat[:, :, 2] == 0, flat[:, :, 0] + 256 * flat[:, :, 1], -1)
    found = {}
    for number, key in enumerate(asked):
        rows, cols = np.nonzero(numbers == number)
        if key not in found and len(rows):
            nearest = np.argmin((rows - rows.mean()) ** 2 + (cols - cols.mean()) ** 2)
            found[key] = (float(cols[nearest]), float(rows[nearest]))
    return found


def _inside(point):
    return 0 <= point[0] <= SIZE[0] and 0 <= point[1] <= SIZE[1]


def _crosses(a, b):
    """Whether the segment a-b has a point in the panel: the part of 0..1 along
    it that is inside all four sides is not empty."""
    start, end = 0.0, 1.0
    for axis in (0, 1):
        way = b[axis] - a[axis]
        if not way:
            if not 0 <= a[axis] <= SIZE[axis]:
                return False
            continue
        low, high = sorted(((0 - a[axis]) / way, (SIZE[axis] - a[axis]) / way))
        start, end = max(start, low), min(end, high)
    return start <= end


def _find(panel, pixel):
    """([(a, b, mark)] of the segments, [(target, mark, hidden)] of the labels),
    in pixels. A mark that would not be seen is refused."""
    segments = [(pixel(m["a"]), pixel(m["b"]), m) for m in panel["marks"] if "a" in m]
    for a, b, mark in segments:
        if not _crosses(a, b):
            raise Refusal(BAD_REQUEST, "a segment is outside the panel: widen its frame",
                          segment=mark["text"] or f"{mark['a']} - {mark['b']}", **panel["at"])
    labels = [m for m in panel["marks"] if "at" in m]
    names = {m["at"] for m in labels if isinstance(m["at"], str)}
    found = seen(panel, names) if names else {}
    targets = []
    for mark in labels:
        at = mark["at"]
        hidden = isinstance(at, str) and at not in found
        if hidden:  # in the middle of the body, whatever is in front of it
            at = np.mean(picture.box_of([s for key, s, _, _ in panel["shapes"] if key == at]), 1)
        point = found[at] if isinstance(at, str) else pixel(at)
        if not _inside(point):
            raise Refusal(BAD_REQUEST, "a label points outside the panel: widen its frame",
                          label=mark["text"], **panel["at"])
        targets.append((point, mark, hidden))
    return segments, targets


def _place(size, x, y, taken):
    """(a box of the size at (x, y), moved up or down until it covers nothing;
    whether there was such a place)."""
    w, h = size
    x = min(max(x, 2), SIZE[0] - w - 2)
    y = min(max(y, 2), SIZE[1] - h - 2)
    for step in sorted(range(-60, 61), key=abs):
        box = (x, y + step * 12, x + w, y + step * 12 + h)
        fits = 0 <= box[1] and box[3] <= SIZE[1] and not any(
            box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in taken)
        if fits:
            break
    else:
        box = (x, y, x + w, y + h)
    taken.append(box)
    return box, fits


def _spot(point, r=5):
    return (point[0] - r, point[1] - r, point[0] + r, point[1] + r)


def _line(pen, a, b, colour, width):
    pen.line([a, b], fill="white", width=width + 3)
    pen.line([a, b], fill=colour, width=width)


def _head(pen, a, b, colour):
    """The point of an arrow at b."""
    way = np.subtract(b, a) / max(np.linalg.norm(np.subtract(b, a)), 1e-9)
    base, side = np.subtract(b, way * 18), np.array((-way[1], way[0])) * 8
    pen.polygon([tuple(b), tuple(base + side), tuple(base - side)], fill=colour, outline="white")


def _layout(segments, targets, sides, font):
    """[(box, text, colour, target, fits)]: captions at the far end of their
    segments, then labels beside the model; none covers a segment, a target or
    another text."""
    taken = [_spot(point) for point, _, _ in targets]
    for a, b, _ in segments:
        taken += [_spot(np.add(a, np.subtract(b, a) * t)) for t in np.linspace(0, 1, 25)]
    wanted = []
    for a, b, mark in segments:
        if mark["text"]:
            away = np.subtract(b, a) / max(np.linalg.norm(np.subtract(b, a)), 1e-9)
            wanted.append((mark, mark["color"], None, lambda w, h, b=b, away=away: (
                b[0] + away[0] * (w / 2 + 10) - w / 2, b[1] + away[1] * (h / 2 + 10) - h / 2)))
    left, right = sides
    for point, mark, _ in sorted(targets, key=lambda one: one[0][1]):
        wanted.append((mark, _INK, point, lambda w, h, p=point: (
            left - w - 30 if p[0] < (left + right) / 2 else right + 22, p[1] - h / 2)))
    texts = []
    for mark, colour, target, where in wanted:
        text = _wrapped(mark["text"], font, SIZE[0] // 3)
        w, h = _extent(text, font)
        box, fits = _place((w + 8, h + 6), *where(w, h), taken)
        texts.append((box, text, colour, target, fits))
    return texts


def _marks(image, panel, pixel):
    """Draw the marks over the picture; return what to say about them."""
    font, pen = _font(17), ImageDraw.Draw(image)
    filled = np.nonzero((np.asarray(image) != 255).any(axis=2).any(axis=0))[0]
    sides = (filled[0], filled[-1]) if len(filled) else (0, SIZE[0])
    segments, targets = _find(panel, pixel)
    texts = _layout(segments, targets, sides, font)
    for a, b, mark in segments:
        _line(pen, a, b, mark["color"], 3)
        if mark.get("arrow"):
            _head(pen, a, b, mark["color"])
    hidden = {point for point, _, unseen in targets if unseen}
    for box, _, _, target, _ in texts:
        if target:
            end = (min(max(target[0], box[0]), box[2]), min(max(target[1], box[1]), box[3]))
            _line(pen, end, target, _INK, 2)
            if target in hidden:  # hollow: the arrow goes through what is in front
                pen.ellipse(_spot(target, 6), fill="white", outline=_INK, width=2)
            else:
                pen.ellipse(_spot(target, 4), fill=_INK, outline="white")
    for box, text, colour, _, _ in texts:
        pen.rectangle(box, fill="white", outline="#bbbbbb")
        pen.multiline_text((box[0] + 4, box[1] + 2), text, font=font, fill=colour)
    told = dict(hidden_labels=[mark["text"] for _, mark, unseen in targets if unseen],
                crowded_labels=[text.replace("\n", " ") for _, text, _, _, fits in texts if not fits])
    return {key: value for key, value in told.items() if value}
