"""Sheets for checking printed parts: three first-angle views with dimensions and
an isometric view, one SVG page per part, sizes in mm.

Not a manufacturing drawing: no tolerances, sections, frame or title block.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
import textwrap
from pathlib import Path
from xml.sax.saxutils import escape

import build123d as cad

from .. import cad as solids
from .dimensions import AXES, Plan, axis_of, number

FONT, LETTER = 3.5, .64          # mm; the width of a letter per mm of font size
FIRST, STEP = 7, 5.5               # mm from a view to its rows of dimensions
PAGES = {"A4": (210, 297), "A3": (297, 420)}
# ISO 5455 scales: a smaller one on A4 before A3.
TRIES = (("A4", 1), ("A4", .5), ("A3", 1), ("A3", .5), ("A3", .2), ("A3", .1), ("A3", .05),
         ("A3", .02))


def width(text, size=FONT):
    return max(map(len, text.split("\n"))) * size * LETTER


def _places(a, b, w, xs, floor):
    """(middle, ends) for a text on a dimension a..b, best first: between the arrows
    (also slid off the lines xs), else outside on the right, else on the left, not beyond floor."""
    if b - a >= w + 6:
        yield (a + b) / 2, (a, b)
        for x in xs:
            for middle in (x - w / 2 - 1.5, x + w / 2 + 1.5):
                if a + 3 + w / 2 <= middle <= b - 3 - w / 2:
                    yield middle, (a, b)
    yield b + 5 + w / 2, (a - 4, b + 5 + w)
    if a - 5 - w >= floor:
        yield a - 5 - w / 2, (a - 5 - w, b + 4)


def pack(spans, k, floor=-1e9):
    """Put dimensions of one side into rows so that nothing in a row touches, short first.
    Then move each text off the extension lines of the outer rows, where it can go.
    spans: (low, high, dim) in mm of the model along the side."""
    rows = []
    for low, high, dim in sorted(spans, key=lambda s: s[1] - s[0]):
        a, b, text = low * k, high * k, dim.prefix + number(high - low)
        w = width(text)
        middle, ends = next(_places(a, b, w, [], floor))
        for row in rows:
            if all(ends[1] + 1 < other[3][0] or ends[0] - 1 > other[3][1] for other in row):
                break
        else:
            rows.append(row := [])
        row.append((a, b, middle, ends, text, dim))
    moved = set()
    while _settle(rows, moved, floor):
        pass
    return rows


def _settle(rows, moved, floor):
    """Move each text off the extension lines of the outer rows; a dimension whose text
    has no place goes into a new outer row, once. True when one went, and all starts again."""
    for n, row in enumerate(rows):
        lines = [x for outer in rows[n + 1:] for s in outer for x in s[:2]]
        for m, (a, b, _, _, text, dim) in enumerate(row):
            w = width(text)
            mates = row[:m] + row[m + 1:]
            for middle, ends in _places(a, b, w, lines, floor):
                if (not any(middle - w / 2 - 1 < x < middle + w / 2 + 1 for x in lines)
                        and all(ends[1] + 1 < o[3][0] or ends[0] - 1 > o[3][1] for o in mates)):
                    row[m] = (a, b, middle, ends, text, dim)
                    break
            else:
                if id(dim) not in moved:
                    moved.add(id(dim))
                    rows.append([row.pop(m)])
                    rows[:] = [r for r in rows if r]
                    return True
    return False


class View:
    """One view in paper mm around its centre, y up, with what surrounds it."""

    def __init__(self, plan, name, k):
        self.plan, self.name, self.k = plan, name, k
        to, up, right = plan.views[name]
        self.h, self.v = (axis_of(right), right), (axis_of(up), up)
        self.centre = [sum(pair) / 2 for pair in plan.box]
        self.half = [plan.size[axis] * k / 2 for axis, _ in (self.h, self.v)]
        dims = [d for d in plan.dims if d.view == name]
        spans = lambda way: [(*sorted((self.at(way, d.a), self.at(way, d.b))), d)
                             for d in dims if d.axis == way[0]]
        self.side = pack(spans(self.v), k)
        # A top text left of its dimension may not reach the corner where side texts go up.
        high = any(s[3][1] > self.half[1] for row in self.side for s in row)
        self.top = pack(spans(self.h), k, -self.half[0] if high else -1e9)
        self.notes = self._notes()
        self.extent = self._extent()

    def at(self, way, value):
        axis, vector = way
        return (value - self.centre[axis]) * (1 if vector.dot(AXES[axis]) > 0 else -1)

    def point(self, xyz):
        return tuple(self.at(way, xyz[way[0]]) * self.k for way in (self.h, self.v))

    def _notes(self):
        """The hole notes in a column on the right, top to bottom."""
        rows = self.top
        x = max([self.half[0]] + [s[3][1] for row in rows for s in row]) + 8
        out, last = [], 1e9
        found = [(max((self.point(r.at) + (r,) for r in rounds), key=lambda p: (p[0], p[1])), text)
                 for view, text, rounds in self.plan.callouts if view == self.name]
        # From the highest point pointed at, so the leaders do not cross.
        aimed = [((px + r.radius * self.k * .707, py + r.radius * self.k * .707), text)
                 for (px, py, r), text in found]
        for (px, py), text in sorted(aimed, key=lambda a: -a[0][1]):
            last = min(py + 4, last - 5)
            below = 4 * text.count("\n")
            out.append(((px, py), (x, last), text))
            last -= below
        return out

    def _extent(self):
        """(left, right, bottom, top) of the view with everything around it."""
        (w, h), spans = self.half, lambda rows: [s[3] for row in rows for s in row]
        deep = lambda rows: FIRST + STEP * (len(rows) - 1) + FONT + 2 if rows else 3
        return (min([-w - deep(self.side)] + [a for a, _ in spans(self.top)]),
                max([w + 3] + [b for _, b in spans(self.top)]
                    + [x + width(text, 3.2) + 1 for _, (x, _), text in self.notes]),
                min([-h - 3] + [a for a, _ in spans(self.side)] + [y - 6 for _, (_, y), _ in self.notes]),
                max([h + deep(self.top)] + [b for _, b in spans(self.side)]
                    + [y + 4 for _, (_, y), _ in self.notes]))


class Page:
    """Lines and texts in page mm; texts go last, on white, over the lines."""

    def __init__(self, width_mm, height_mm):
        self.width, self.height = width_mm, height_mm
        self.lines, self.texts = [], []

    def line(self, points, stroke=.18, extra=""):
        path = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
        self.lines.append(f'<polyline fill="none" stroke-width="{stroke}" {extra} points="{path}"/>')

    def arrow(self, tail, tip):
        self.line((tail, tip), extra='marker-end="url(#a)"')

    def text(self, x, y, text, size=FONT, anchor="middle", turned=False):
        turn = f' transform="rotate(-90 {x:.2f} {y:.2f})"' if turned else ""
        self.texts.append(f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}" '
                          f'text-anchor="{anchor}"{turn}>{escape(text)}</text>')

    def svg(self):
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}mm" height="{self.height}mm" '
                f'viewBox="0 0 {self.width} {self.height}" font-family="DejaVu Sans, sans-serif">'
                '<defs><marker id="a" markerUnits="userSpaceOnUse" markerWidth="3" markerHeight="2" '
                'refX="2.6" refY="1" orient="auto-start-reverse"><path d="M0 .5L2.6 1L0 1.5z"/></marker></defs>'
                f'<rect width="{self.width}" height="{self.height}" fill="#fff"/>'
                f'<g stroke="#000">{"".join(self.lines)}</g>'
                '<g stroke="#fff" stroke-width="1" paint-order="stroke">'
                f'{"".join(self.texts)}</g></svg>\n')


def edges(page, projected, k, ox, oy, hidden=True, thick=.5):
    """A projection with hidden lines dashed."""
    seen, behind = projected
    styles = [(seen, thick, "")]
    if hidden:
        styles.insert(0, (behind, .15, 'stroke="#888" stroke-dasharray="1.6 .9"'))
    for found, stroke, extra in styles:
        for edge in found:
            n = 2 if edge.geom_type == cad.GeomType.LINE else 30
            points = (edge @ (i / (n - 1)) for i in range(n))
            page.line([(ox + p.X * k, oy - p.Y * k) for p in points], stroke, extra)


def centre_lines(page, view, ox, oy):
    """A cross on a circle, a dash-dot line along the axis in the other views."""
    dash = 'stroke-dasharray="4 .8 .8 .8"'
    for r in view.plan.rounds:
        if not r.full:
            continue
        if view.plan.look[r.axis] == view.name:
            x, y = view.point(r.at)
            out = r.radius * view.k + 1.5
            page.line(((ox + x - out, oy - y), (ox + x + out, oy - y)), .13, dash)
            page.line(((ox + x, oy - y - out), (ox + x, oy - y + out)), .13, dash)
        else:
            ends = []
            for value, more in ((r.lo, -1.5), (r.hi, 1.5)):
                xyz = [value + more / view.k if i == r.axis else r.at[i] for i in range(3)]
                x, y = view.point(xyz)
                ends.append((ox + x, oy - y))
            page.line(ends, .13, dash)


def dimensions(page, view, ox, oy):
    """The rows above the view and on its left."""
    for turned, rows in ((False, view.top), (True, view.side)):
        way, other = (view.v, view.h) if turned else (view.h, view.v)
        for n, row in enumerate(rows):
            line = (-view.half[0] - FIRST - STEP * n) if turned else (view.half[1] + FIRST + STEP * n)
            put = lambda along, out: (ox + out, oy - along) if turned else (ox + along, oy - out)
            for a, b, middle, reach, text, dim in row:
                ends = sorted(zip((view.at(way, dim.a), view.at(way, dim.b)), dim.ends))
                for along, (_, start) in zip((a, b), ends):
                    out = view.at(other, start) * view.k
                    page.line((put(along, out), put(along, line + (-1 if turned else 1))), .13)
                if reach == (a, b):
                    page.line((put(a, line), put(b, line)), extra='marker-start="url(#a)" marker-end="url(#a)"')
                else:
                    page.arrow(put(a - 4, line), put(a, line))
                    page.arrow(put(b + 4, line), put(b, line))
                    page.line((put(a, line), put(b, line)))
                x, y = put(middle, line + (-1 if turned else 1))
                page.text(x, y, text, turned=turned)


def draw_view(page, view, ox, oy):
    edges(page, view.plan.projected[view.name], view.k, ox, oy)
    centre_lines(page, view, ox, oy)
    dimensions(page, view, ox, oy)
    for (px, py), (x, y), text in view.notes:
        page.arrow((ox + x, oy - y), (ox + px, oy - py))
        page.line(((ox + x, oy - y), (ox + x + width(text, 3.2), oy - y)))
        for n, line in enumerate(text.split("\n")):
            page.text(ox + x + .3, oy - y - 1 + 4.2 * n, line, 3.2, "start")


def footer(plan, ids, size):
    """The notes under the views, wrapped to the page."""
    notes = []
    if plan.arcs():
        notes.append(f"Скругления и дуги: {plan.arcs()}.")
    kinds = ", ".join(row[0] for row in plan.missing())
    notes.append(f"Показаны главные размеры. Без размера: {kinds}. Их сверяйте по модели." if kinds
                 else "Показаны главные размеры. Остальное сверяйте по модели.")
    if len(ids) > 1:
        notes.append(f"Это же тело: {', '.join(ids)}.")
    notes.append("Печать 100 %: отрезок ниже равен 50 мм.")
    letters = int((size - 20) / (3 * LETTER))
    return [line for note in notes for line in textwrap.wrap(note, letters)]


def layout(plan, ids, page):
    """The first format, orientation and scale at which the views fit; page "A3"
    skips A4."""
    small = max(plan.size) < 15       # too small to read at 1:1
    for name, k in ([(page, 5), (page, 2)] if small else []) + [t for t in TRIES if page in ("A4", t[0])]:
        views = {n: View(plan, n, k) for n in ("front", "left", "top")}
        f, l, t = (views[n].extent for n in ("front", "left", "top"))
        col1 = (min(f[0], t[0]), max(f[1], t[1]))
        row1 = (min(f[2], l[2]), max(f[3], l[3]))
        need_w = col1[1] - col1[0] + 6 + l[1] - l[0]
        need_h = row1[1] - row1[0] + 6 + t[3] - t[2]
        for pw, ph in (PAGES[name], PAGES[name][::-1]):
            notes = footer(plan, ids, pw)
            bottom = ph - 14 - 4 * len(notes)
            if need_w <= pw - 20 and need_h <= bottom - 20:
                break
        else:
            continue
        break
    ox, oy = 10 - col1[0], 20 + row1[1]
    places = {"front": (ox, oy), "left": (ox + col1[1] + 6 - l[0], oy),
              "top": (ox, oy - row1[0] + 6 + t[3])}
    below = oy - row1[0] + 6
    # Free rectangles: beside both columns, beside the top view, under it.
    cells = [(ox + col1[1] + 6, below, pw - 10, bottom),
             (ox + t[1] + 6, below, pw - 10, bottom),
             (10, below + t[3] - t[2] + 4, pw - 10, bottom)]
    right = ox + col1[1] + 6 - l[0] + l[1] + 4          # beside the left view
    cells.append((right, 20, pw - 10, bottom))
    if l[2] > row1[0]:
        cells.append((ox + col1[1] + 6, oy - l[2] + 4, pw - 10, bottom))
    return name, k, (pw, ph), views, places, cells, notes


def isometric(page, plan, k, cells):
    """In the free rectangle that takes it largest, at most at the scale of the views."""
    box = plan.part.bounding_box()
    to, up, right = plan.views["front"]
    look = (to - right + up).normalized()        # from the front, left and above
    upward = (up - look * up.dot(look)).normalized()
    across_ = upward.cross(look)
    corners = [cad.Vector(x, y, z) - box.center() for x in (box.min.X, box.max.X)
               for y in (box.min.Y, box.max.Y) for z in (box.min.Z, box.max.Z)]
    wide = max(abs(c.dot(across_)) for c in corners) * 2
    high = max(abs(c.dot(upward)) for c in corners) * 2
    fits = [(min(k, (x1 - x0 - 4) / wide, (y1 - y0 - 4) / high), (x0 + x1) / 2, (y0 + y1) / 2)
            for x0, y0, x1, y1 in cells if x1 - x0 > 25 and y1 - y0 > 25]
    if fits:
        scale, x, y = max(fits, key=lambda f: f[0])
        projected = plan.part.drawing_view(box.center() + look * 10000, upward, box.center())
        edges(page, projected, scale, x, y, hidden=False, thick=.3)


def scale_name(k):
    return f"{k:g}:1" if k >= 1 else f"1:{1 / k:g}"


def draw(part, title, ids, paper="A4"):
    """(SVG, facts) of the sheet of one solid."""
    plan = Plan(part)
    name, k, (pw, ph), views, places, cells, notes = layout(plan, ids, paper)
    page = Page(pw, ph)
    for key, view in views.items():
        draw_view(page, view, *places[key])
    isometric(page, plan, k, cells)
    page.text(10, 9, title[:int((pw - 20) / (5 * LETTER))], 5, "start")
    page.text(10, 15, f"Масштаб {scale_name(k)} · {name} · размеры в мм · метод первого угла (ISO)",
              3, "start")
    for n, line in enumerate(notes):
        page.text(10, ph - 10 - 4 * (len(notes) - n - 1) - 2, line, 3, "start")
    page.line(((10, ph - 7), (10, ph - 5), (60, ph - 5), (60, ph - 7)), .25)
    facts = dict(scale=scale_name(k), page=name,
                 not_dimensioned=[f"{what} — {n} из {total}" for _, what, n, total in plan.missing()])
    if name == "A4" and k < 1 and layout(plan, ids, "A3")[1] == 1:
        facts["a3"] = "на A3 помещается в масштабе 1:1: --page A3"
    return page.svg(), facts


def _local(part):
    """The solid in its own frame, where the CAD model kept one."""
    return part.shape.located(cad.Location()) if part.shape is not None else solids.box(*part.bounds)


def bodies(instances):
    """[(solid, [ID])]: copies of one solid, moved or turned, are one entry."""
    found = []
    for part in instances:
        shape = _local(part)
        for first, ids in found:
            if shape.wrapped.IsPartner(first.wrapped):
                ids.append(part.id)
                break
        else:
            found.append((shape, [part.id]))
    return found


def file_name(body_id, taken):
    """A name safe for any file system, new among those taken."""
    stem = re.sub(r"[^\w.-]+", "_", body_id).strip("._")[:80] or "body"
    name, n = stem, 1
    while name.lower() in taken:
        n += 1
        name = f"{stem}-{n}"
    taken.add(name.lower())
    return f"{name}.svg"


def write(instances, folder, paper):
    """One file per body; returns what each holds."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    taken, out = set(), []
    for shape, ids in bodies(instances):
        title = ids[0] + (f" (×{len(ids)})" if len(ids) > 1 else "")
        svg, facts = draw(shape, title, ids, paper)
        path = folder / file_name(ids[0], taken)
        path.write_text(svg, encoding="utf-8")
        out.append(dict(file=str(path), bodies=ids, **facts))
    return out
