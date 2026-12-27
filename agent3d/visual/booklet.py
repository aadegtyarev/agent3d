"""The order of assembly as pictures to print: the order of an `apart:` answer
reversed, one panel per step, on A4 pages of a PDF. compose.py draws the
panels.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import math
from datetime import datetime
from pathlib import Path

import numpy as np
import pyvista as pv
from build123d import Location
from PIL import Image

from agent3d.boxes import along, nearest_axis, parse_axis, shifted, unit
from agent3d.printing import parts as printed

from . import compose, model, picture
from .findings import moves_of

ADDED = "#e8400c"
_PALE = 0.65  # how much white is in what already stands
_THROUGH = 0.12
_PAGE = (1654, 2339)  # A4 at 200 dpi
_DPI = 200
_PER_PAGE = 6
_TEXT = 28  # of the captions: 10 pt on the page
_SHRINK = 25 / _TEXT  # a full page may be shrunk this far: never under 9 pt
_PROBE = (400, 320)  # the size of compose.SIZE halved: enough to count pixels
_OBLIQUE = ("iso", "35,45", "35,135", "35,-135", "-35,-45", "-35,135")
_HIDDEN = 0.4  # less of a body seen: what is in front of it is made see-through
_FEW = 30  # pixels of a probe: less is not seen
_NAMES = 8
_INK = "#111111"  # the arrows
_OFF, _AT = 0, 1  # the added bodies off their place and at it
UNKNOWN = ("Solder and tightening are not known to the tool, glue only where the model says so. "
           "This is one possible order, found by geometry.")


def order(record, instances, screws, pairs=()):
    """[(group, its start, its steps)] in the order of assembly: the groups put
    together aside first, the product (group None) last. A step is {bodies,
    moves, what, puts, snapped, held}; identical parts put in one after another the
    same way are one step."""
    what = _identical(instances, screws)
    scopes = {}  # the group -> its steps of taking apart, the last first
    for step in reversed(record["steps"]):
        scopes.setdefault(frozenset(step.get("within", ())), []).append(step)
    scopes[frozenset()] = scopes.pop(frozenset(), [])  # the product comes last
    letters = {group: chr(ord("A") + n) for n, group in enumerate(filter(None, scopes))}
    found = [(letters.get(group), *_scope(group, taken, instances, what, letters))
             for group, taken in scopes.items()]
    for pair in pairs:  # said where the second of the two is put in
        meet = [step for _, _, steps in found for step in steps
                if len({pair.part, pair.to} & set(step["bodies"])) == 1]
        if pair.kind == "held" and meet and pair.why not in meet[-1]["held"]:
            meet[-1]["held"].append(pair.why)
    return found


def _scope(group, taken, instances, what, letters):
    """(what stands at the start of a group or of the product, its steps)."""
    steps = []
    for step in taken:
        bodies, moves = step["bodies"], [tuple(move) for move in moves_of(step)]
        kin = what.get(bodies[0]) if len(bodies) == 1 else None
        alike = kin and (kin, [axis for axis, _ in moves], moves[:-1], "snapped" in step)
        if not (alike and steps and steps[-1]["alike"] == alike):
            steps.append(dict(bodies=[], moves=moves, alike=alike, what=kin[1] if kin else "", held=[],
                              snapped="snapped" in step, puts=letters.get(frozenset(bodies))))
        steps[-1]["bodies"] += bodies
    moved = {one for step in steps for one in step["bodies"]}
    start = [part.id for part in instances
             if part.id not in moved and (not group or part.id in group)]
    return start, steps


def title(head, state, good):
    """What every page says it is about, from project.head."""
    said = [f"{head['model']}: assembly", *_build(head), f"state {state}",
            f"{datetime.now():%Y-%m-%d %H:%M}"]
    return ("" if good else "DRAFT, not good to print. ") + ", ".join(said)


def file_name(head):
    """The words of the build, for a file name."""
    return "-".join([head["model"], *_build(head), "assembly"])


def _build(head):
    """What was asked beside the scene's own name: model, variant, params."""
    return [f"{key.replace('model_name', 'model')} "
            f"{value if isinstance(value, str) else json.dumps(value)}"
            for key, value in head.items() if key in ("model_name", "variant", "params")]


def foot(open_points, stuck, sequences):
    """The words under the last picture: of a draft what is not settled, and
    what no sheet knows."""
    return "\n".join([*_held(stuck, sequences),
                      *(f"{key.replace('_', ' ')}: {'; '.join(all_of)}"
                        for key, all_of in open_points.items()), UNKNOWN])


def _held(stuck, sequences):
    """The held bodies: those that never came off, and those a step puts in as
    one though they were not taken apart."""
    units = [step["bodies"] for _, _, steps in sequences for step in steps if not step["puts"]]
    units += [start for group, start, _ in sequences if group]
    moved = {key for _, _, steps in sequences for step in steps for key in step["bodies"]}
    never = sorted(set(stuck) - moved)
    as_one = [" + ".join(unit) for unit in units if len(unit) > 1 and set(unit) & set(stuck)]
    return [*([f"NOT TAKEN APART, their order is not known: {', '.join(never)}"] if never else []),
            *([f"put in as one, not taken apart: {'; '.join(as_one)}"] if as_one else [])]


def glue(pairs, drawn):
    """The words of preparation: what is glued to what, and why."""
    found = {}
    for pair in pairs:
        if pair.kind == "glued" and {pair.part, pair.to} <= set(drawn):
            found.setdefault((pair.to, pair.why), []).append(pair.part)
    return [f"glued: {', '.join(parts)} to {to} ({why})" for (to, why), parts in found.items()]


def _identical(instances, screws):
    """{ID: (the number of its kind, what to call it)} of the screws and of the
    printed parts: of a bought body the model does not say all that tells it
    from another."""
    sizes = {one.id: f"screw {one.thread_mm:g}x{one.length_mm:g}, head {one.head_mm[0]:g}"
             for one in screws}
    ours = [part for part in instances
            if part.id in sizes or (part.body and part.body.made == "printed")]
    return {part.id: (number, sizes.get(part.id, "identical"))
            for number, group in enumerate(printed.same(ours)) for part in group}


def write(path, title, prepare, wires, sequences, solids, colours, foot):
    """Draw the pages; return (their number, what was drawn for each step, the
    words of preparation). wires is {ID: (the IDs its ends go into, its box)}."""
    panels, told, listed = _draw(sequences, solids, colours)
    prepare = [*prepare, *_by_hand(wires, sequences, solids)]
    end = "\n".join([*listed, foot])
    return _save(path, title, prepare, panels, end), told, prepare


def _draw(sequences, solids, colours):
    """(the panels, what was drawn for each step, the lists of names that did
    not fit a caption)."""
    margin = 0.12 * max(high - low for low, high in picture.box_of(solids.values()))
    meshes = {key: _mesh(solid) for key, solid in solids.items()}
    panels, told, listed, made, view = [], [], [], {}, None
    for group, start, steps in sequences:
        standing, drawn, before = list(start), [], len(told)
        for step in steps:
            number = len(told) + 1
            text = _caption(number, group, step, made, listed)
            panel, said = _step(text, step, standing, view, solids, meshes, colours, margin)
            view = said["view"]
            drawn.append(panel)
            told.append(dict(step=number, bodies=step["bodies"], **said,
                             **({"group": group} if group else {})))
            standing += step["bodies"]
        if group:
            made[group] = (f"step {len(told)}" if len(drawn) == 1
                           else f"steps {before + 1}–{len(told)}")
        opening = (f"Sub-assembly {group}, put together aside. Start" if group else
                   "Now the product. Start" if made else "Start")
        first = told[before]["view"] if drawn else "iso"
        panels += [_first(opening, start, first, solids, colours, listed), *drawn]
    return panels, told, listed


def _step(text, step, standing, previous, solids, meshes, colours, margin):
    """(the panel of a step, its view and what is see-through or hardly seen)."""
    way = _path(step, standing, solids, margin)
    moved = {key: solids[key].moved(Location(way[-1])) for key in step["bodies"]}
    look, close = _probe([meshes[key] for key in standing],
                         [meshes[key].translate(way[-1], inplace=False) for key in moved],
                         [meshes[key] for key in moved])
    view = _best(look, step["moves"][-1][0], previous)
    hidden, seen = _reveal(look, view)
    close()
    if previous and view != previous:
        text.append((f"turned: {_side(view)}", "grey"))
    if not seen:
        text.append(("⚠ HARDLY SEEN in this picture", ""))
    through = {standing[n] for n in hidden}
    panel = _panel(text, step, moved, way, standing, through, view, solids, colours)
    said = dict(view=view, see_through=sorted(through), **({} if seen else {"hardly_seen": True}))
    return panel, said


def _by_hand(wires, sequences, solids):
    """The words about the wires, which are laid by hand: each with the step
    after which both its ends are in place, and the step before which it must
    lie, when one closes over it."""
    said = []
    for key, (ends, box) in wires.items():
        ends = {end for end in ends if end}
        if ends and (when := _when(ends, box, sequences, solids)):
            key += f" ({when})"
        said.append(key)
    return [f"lay by hand, not checked here: {', '.join(said)}"] if said else []


def _when(ends, box, sequences, solids):
    number, after = 0, None
    for group, start, steps in sequences:
        standing = set(start)
        scope = standing.union(*(step["bodies"] for step in steps))
        if not after and ends <= standing:
            after = f"at the start of sub-assembly {group}" if group else "from the start"
        for step in steps:
            number += 1
            standing.update(step["bodies"])
            if not after:
                after = f"after step {number}" if ends <= standing else None
            elif ends <= scope and not ends & set(step["bodies"]) and _closes(
                    step, box, solids):
                return f"{after}, before step {number}"
    return after


def _closes(step, box, solids):
    """Is one of the added bodies between the box and outside, on the way it
    was put in from?"""
    low, sign = parse_axis(nearest_axis(step["moves"][0][0]))
    for key in step["bodies"]:
        other = np.ravel(picture.box_of([solids[key]]))
        across = all(other[i] < box[i + 1] and box[i] < other[i + 1]
                     for i in (0, 2, 4) if i != low)
        if across and sign * other[low + (sign > 0)] > sign * box[low + (sign > 0)]:
            return True
    return False


def _first(opening, start, view, solids, colours, listed):
    """The picture of what stands at the start, every body of it named on paper."""
    panel = dict(view=view, cut=None, frame=None, marks=[], at={},
                 shapes=[(key, solids[key], _pale(colours[key]), 1.0) for key in start])
    found = compose.seen(panel, set(start))
    text = [(f"{opening} with: {_names(start, f'{opening} with', listed)}", "bold"),
            (_side(view), "")]
    if unseen := [key for key in start if key not in found]:
        text.append((f"not seen here: {_names(unseen, 'Not seen in a start picture', listed)}", ""))
    return dict(panel, caption=text)


def _side(view):
    direction = picture.camera(view)[0]
    words = [word for value, pair in zip((direction[2], direction[1], direction[0]),
                                         (("above", "below"), ("back", "front"),
                                          ("right", "left")))
             for word in (pair[value < 0],) if abs(value) > 0.1]
    return f"seen from {', '.join(words)}"


def _path(step, standing, solids, margin):
    """Where the added bodies pass, from their place to where they are drawn:
    the moves of taking apart, the last just far enough to stand clear."""
    points = [np.zeros(3)]
    for axis, mm in step["moves"][:-1]:
        points.append(points[-1] + along(axis, mm))
    axis = step["moves"][-1][0]
    box = [float(value) + points[-1][n // 2]
           for n, value in enumerate(np.ravel(picture.box_of([solids[key] for key in step["bodies"]])))]
    there = [np.ravel(picture.box_of([solids[key]])) for key in standing]
    points.append(points[-1] + along(axis, _clear(box, there, axis) + margin))
    return [tuple(float(value) for value in point) for point in points]


def _clear(box, there, axis):
    """How far along the axis the box must go to meet no box of those there."""
    steep = [(i, value) for i, value in enumerate(unit(axis)) if abs(value) > 1e-6]
    way = 0.0
    while True:
        now = shifted(box, along(axis, way))
        met = [other for other in there
               if all(now[i] < other[i + 1] - 0.05 and other[i] < now[i + 1] - 0.05
                      for i in (0, 2, 4))]
        if not met:
            return way
        way = max(min(((other[2 * i + 1] - box[2 * i]) if value > 0
                       else (box[2 * i + 1] - other[2 * i])) / abs(value) for i, value in steep)
                  for other in met)


def _probe(standing, moved, placed):
    """(look, close): look(view, _OFF or _AT, hidden) counts the pixels of the
    added bodies alone and those the standing ones, but the hidden, leave, and
    says which are in front."""
    plot = pv.Plotter(off_screen=True, window_size=_PROBE)
    plot.set_background("white")
    plot.disable_anti_aliasing()
    there = [plot.add_mesh(mesh, color=(n % 256 / 255, n // 256 / 255, 100 / 255), lighting=False)
             for n, mesh in enumerate(standing)]
    added = [[plot.add_mesh(mesh, color=colour, lighting=False) for mesh in meshes]
             for meshes, colour in ((moved, (0, 0, 1)), (placed, (0, 1, 0)))]
    box = np.reshape([mesh.bounds for mesh in (*standing, *moved, *placed)], (-1, 6)).T
    box = tuple((box[i].min(), box[i + 1].max()) for i in (0, 2, 4))

    def shot(shown):
        for actor in (*there, *added[_OFF], *added[_AT]):
            actor.visibility = actor in shown
        plot.reset_camera_clipping_range()
        plot.render()
        return plot.screenshot(return_img=True)[:, :, :3].astype(int)

    def look(view, which, hidden=()):
        picture.frame(plot, box, *picture.camera(view), margin=1.08)
        alone = (shot(added[which]) != 255).any(axis=2)
        among = shot(added[which] + [a for n, a in enumerate(there) if n not in hidden])
        front = alone & (among[:, :, 2] == 100)
        found, count = np.unique(among[:, :, 0][front] + 256 * among[:, :, 1][front],
                                 return_counts=True)
        return (int(alone.sum()), int(alone.sum() - front.sum()),
                {int(n) for n, c in zip(found, count) if c > 0.05 * alone.sum()})

    return look, plot.close


def _best(look, axis, previous):
    """The oblique view with the most of the added bodies to see; the previous
    one while it is nearly as good and hides them no more. A flat one would hide
    depth."""
    found = {view: _score(look, view, axis) for view in _OBLIQUE}
    best = max(found, key=lambda view: found[view][0])
    keep = (previous in found and found[previous][0] >= 0.75 * found[best][0]
            and found[previous][1] >= min(found[best][1], _HIDDEN))
    return previous if keep else best


def _score(look, view, axis):
    """(points of a view, the smaller part seen of the bodies off and at their place)."""
    seen = [look(view, which) for which in (_OFF, _AT)]
    direction = picture.camera(view)[0]
    across = math.sqrt(max(0.0, 1 - float(np.dot(direction, unit(axis))) ** 2))  # not end-on
    points = sum(s + 0.2 * a for a, s, _ in seen) * (0.25 + 0.75 * across)
    return points, min(s / max(a, 1) for a, s, _ in seen)


def _reveal(look, view):
    """(what is in front, layer after layer; whether the bodies are then seen)."""
    hidden = set()
    while True:
        seen = [look(view, which, hidden) for which in (_OFF, _AT)]
        more = set().union(*(front for a, s, front in seen if s < _HIDDEN * a)) - hidden
        if not more:
            return hidden, min(s for _, s, _ in seen) >= _FEW
        hidden |= more


def _mesh(solid):
    return picture.mesh(model.surfaces(solid))


def _pale(colour):
    return "#" + "".join(f"{round(255 * (c + (1 - c) * _PALE)):02x}"
                         for c in pv.Color(colour).float_rgb)


def _panel(caption, step, moved, way, standing, through, view, solids, colours):
    # Identical parts get an arrow each, what moves as one gets one; the outline
    # of the places of a set that moves as one would be a tangle.
    arrows = [[key] for key in moved] if step["alike"] else [list(moved)]
    shapes = [(key, solids[key], _pale(colours[key]), _THROUGH if key in through else 1.0)
              for key in standing]
    shapes += [(key, solids[key], ADDED, 0.0) for key in moved if len(arrows) == len(moved)]
    shapes += [(key, solid, ADDED, 1.0) for key, solid in moved.items()]
    marks = []
    for keys in arrows:  # an arrow for every move, towards the place
        at = [tuple(np.add(_middle([solids[key] for key in keys]), point)) for point in way]
        marks += [dict(a=far, b=near, text="", color=_INK, arrow=True)
                  for near, far in zip(at, at[1:])]
    return dict(caption=caption, shapes=shapes, view=view, cut=None, frame=None,
                marks=marks, at={})


def _middle(solids):
    return tuple(float(sum(pair) / 2) for pair in picture.box_of(solids))


def _caption(number, group, step, made, listed):
    bodies = step["bodies"]
    text = _names(bodies, f"Step {number}", listed)
    if step["puts"]:
        text = f"put in sub-assembly {step['puts']} ({made[step['puts']]}): {text}"
    elif len(bodies) > 1:
        kind = step["what"]
        text = f"{len(bodies)} × {kind}: {text}" if kind else f"together: {text}"
    said = [(f"{number}. {f'{group}: ' if group else ''}{text}", "bold")]
    if len(step["moves"]) > 1:
        said.append((f"in {len(step['moves'])} moves, the last one {round(step['moves'][0][1], 1):g} mm", ""))
    if step["snapped"]:
        said.append(("snaps in", ""))
    if step["held"]:
        said.append((f"held by: {'; '.join(step['held'])}", ""))
    return said


def _names(bodies, of, listed):
    """The names for a caption; when too many, all of them go to the end."""
    if len(bodies) <= _NAMES:
        return ", ".join(bodies)
    listed.append(f"{of}: {', '.join(bodies)}")
    return f"{', '.join(bodies[:_NAMES])} and {len(bodies) - _NAMES} more (all at the end)"


def _save(path, title, prepare, panels, end):
    """The panels and the words of the end on A4 pages of a PDF, what to
    prepare over the first; return the pages."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    pages = _pages("\n".join([title, *prepare]), panels, end)
    pages = [_page("\n".join([f"{title}, page {number} of {len(pages)}",
                              *(prepare if number == 1 else ())]), *page)
             for number, page in enumerate(pages, 1)]
    pages[0].save(path, save_all=True, append_images=pages[1:], resolution=_DPI)
    return len(pages)


def _pages(title, panels, end):
    """[(panels, words under them)]: up to _PER_PAGE a page, fewer where the
    captions are long; the words under the last pictures if the page holds
    both, else on a page of their own."""
    room = (_PAGE[1] - 60) / _SHRINK
    chunks, left = [], panels
    while left:
        count = _PER_PAGE
        while count > 2 and compose.height(title, 2, left[:count], "", _TEXT) > room:
            count -= 2
        chunks.append((left[:count], ""))
        left = left[count:]
    last = chunks[-1][0]
    if compose.height(title, 2, last, end, _TEXT) <= room:
        return [*chunks[:-1], (last, end)]
    return [*chunks, ([], end)]


def _page(title, panels, under):
    sheet = compose.sheet(title, 2, panels, under, _TEXT)[0]
    page = Image.new("RGB", _PAGE, "white")
    sheet.thumbnail((_PAGE[0] - 40, _PAGE[1] - 60))
    page.paste(sheet, ((_PAGE[0] - sheet.width) // 2, 30))
    return page
