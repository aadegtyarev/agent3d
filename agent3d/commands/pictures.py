"""Sheets of `agent3d picture`: SHEETS of a project, and the sheet of views that
a repeated --from asks for. Here a sheet is turned into bodies to draw and
checked against the model; visual/compose.py draws it."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import math
import re
from argparse import Namespace
from dataclasses import asdict
from pathlib import Path

from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.boxes import is_number
from agent3d.common import build, select
from agent3d.commands import look
from agent3d.pictures import Label, Panel, Segment, Sheet
from agent3d.visual import compose, model, picture

_SEE_THROUGH = 0.35
_SAME_MM3 = 0.01


def sheets_of(module):
    """SHEETS of the project, checked as far as it needs no model."""
    found = getattr(module, "SHEETS", {})
    if not isinstance(found, dict) or not all(
            isinstance(name, str) and isinstance(one, Sheet) and one.panels
            and all(isinstance(panel, Panel) for panel in one.panels)
            for name, one in found.items()):
        raise ValueError("SHEETS must be {name: Sheet(panels=[Panel(...), ...])}")
    return found


def named(module, args):
    """`agent3d picture --sheet`: a file for every sheet asked."""
    for option, flag in (("state", "--state"), ("view", "--from"), ("cut", "--cut"),
                         ("body", "--body"), ("hide", "--hide"), ("problem", "--problem")):
        if getattr(args, option):
            raise Refusal(BAD_REQUEST, f"a panel of SHEETS says that itself: drop {flag}")
    known = sheets_of(module)
    names = select(list(known), args.sheet, "sheet")
    builds, done = {}, []
    for name in names:
        out = args.out or f"{look.safe(name)}.png"
        if args.out and len(names) > 1:  # several sheets: --out is their folder
            out = str(Path(args.out) / f"{look.safe(name)}.png")
        done.append({"sheet": name, **_sheet(module, args, known[name], out, builds, name)})
    return {"project": args.project, "sheets": done, "limitation": look.SEEN}


def views(module, args):
    """A repeated --from: the same model, cut and bodies from every side."""
    sheet = Sheet([Panel(view, view=view, state=args.state, cut=args.cut, bodies=args.body,
                         hide=args.hide) for view in args.view])
    return {"project": args.project, **_sheet(module, args, sheet, args.out, {}),
            "limitation": look.SEEN}


def _sheet(module, args, sheet, out, builds, name=None):
    drawn, told = [], []
    for number, panel in enumerate(sheet.panels, 1):
        try:
            one, record = _panel(module, args, panel, builds)
        except Refusal as refusal:
            if name:
                refusal.record.update(sheet=name, panel=number, caption=panel.caption)
            raise
        drawn.append(one)
        told.append(record)
    out = out or look.safe(told[0]["model"])
    out = out if Path(out).suffix else f"{out}.png"
    columns = sheet.columns or math.ceil(math.sqrt(len(drawn)))
    look.apart(compose.write, out, sheet.title, columns, drawn)
    return {"file": out, "panels": told}


def _panel(module, args, panel, builds):
    """(what to draw, what to say) of one panel."""
    direction, _ = picture.camera(panel.view)
    cut = None if panel.cut is None else picture.plane(panel.cut)
    frame = panel.frame and _box(panel.frame)
    assemblies = [_assembly(module, args, panel, one, builds)
                  for one in panel.overlay or (None,)]
    shapes, cut_away = [], []
    for key, solid, colour, opacity in _merged(assemblies):
        kept = solid if cut is None else picture.kept(solid, cut, direction)
        if kept is None or not kept.faces():
            cut_away.append(key)
        else:
            shapes.append((key, kept, colour, opacity))
    if not shapes:
        raise Refusal(BAD_REQUEST, "nothing is left to draw", cut_away=cut_away)
    bodies = list(dict.fromkeys(key for key, *_ in shapes))
    marks = [_mark(mark, bodies) for mark in panel.marks]
    poses = [{key: one[key] for key in ("state", "params") if one[key]} for one in assemblies]
    record = dict(caption=panel.caption, model=assemblies[0]["model"],
                  **({"overlay": poses} if panel.overlay else poses[0]),
                  view=panel.view, cut=panel.cut,
                  bodies=bodies, cut_away=sorted(set(cut_away)),
                  see_through=sorted({key for key, _, _, alpha in shapes if alpha < 1}))
    drawn = dict(caption=panel.caption, shapes=shapes, view=panel.view, cut=cut, frame=frame,
                 marks=marks)
    return drawn, {key: value for key, value in record.items() if value not in (None, [], {})}


def _assembly(module, args, panel, pose, builds):
    """The bodies of the panel in one pose: a state name or params."""
    own = Namespace(**{**vars(args), "model": panel.model or args.model,
                       "params": args.params if panel.params is None else panel.params,
                       "state": panel.state, "body": list(panel.bodies),
                       "hide": list(panel.hide)})
    if isinstance(pose, str):
        own.state = pose
    elif pose is not None:
        own.params = {**own.params, **pose}
    key = own.model, json.dumps(own.params, sort_keys=True)
    if key not in builds:
        builds[key] = build(module, own)
    scene, states, _ = builds[key]
    state, parts = look.shown(own, "picture", scene, states)
    parts = look.filtered(own, scene, parts)
    colours = model.colours(scene.instances)
    return dict(model=scene.model, params=own.params, state=state,
                bodies={part.id: (model.solid(part), colours[part.id]) for part in parts})


def _same(a, b):
    """The same solid, however it was made."""
    if any(abs(x - y) > 0.01 for x, y in zip(picture.box_of([a]), picture.box_of([b]))
           for x, y in zip(x, y)):
        return False
    common = a & b
    shared = 0.0 if common is None else common.volume
    return max(a.volume, b.volume) - shared <= _SAME_MM3


def _merged(assemblies):
    """[(ID, solid, colour, opacity)]: a body that is the same in every assembly
    once and opaque, else each of its places see-through."""
    for key in dict.fromkeys(key for one in assemblies for key in one["bodies"]):
        places = []
        for solid, colour in (one["bodies"][key] for one in assemblies if key in one["bodies"]):
            if not any(_same(solid, other) for other, _ in places):
                places.append((solid, colour))
        everywhere = all(key in one["bodies"] for one in assemblies)
        for solid, colour in places:
            yield key, solid, colour, 1.0 if everywhere and len(places) == 1 else _SEE_THROUGH


def _point(value, what):
    if not (isinstance(value, (tuple, list)) and len(value) == 3 and all(map(is_number, value))):
        raise Refusal(BAD_REQUEST, f"{what} takes a point (x, y, z), mm, not {value!r}")
    return tuple(value)


def _box(frame):
    if len(frame) != 3 or not all(len(pair) == 2 and all(map(is_number, pair))
                                  and pair[0] < pair[1] for pair in frame):
        raise Refusal(BAD_REQUEST, f"frame takes ((x0, x1), (y0, y1), (z0, z1)), not {frame!r}")
    return frame


def _mark(mark, bodies):
    if isinstance(mark, Label):
        if not isinstance(mark.at, str):
            _point(mark.at, "Label.at")
        elif mark.at not in bodies:
            raise Refusal(BAD_REQUEST, "a label points at a body that the panel does not draw",
                          label=mark.text, body=mark.at)
    elif isinstance(mark, Segment):
        _point(mark.a, "Segment.a")
        _point(mark.b, "Segment.b")
        if not re.fullmatch("#[0-9a-fA-F]{6}", mark.color):
            raise Refusal(BAD_REQUEST, f'the color of a segment is not "#rrggbb": {mark.color!r}')
    else:
        raise Refusal(BAD_REQUEST, f"marks are Label or Segment, not {type(mark).__name__}")
    return asdict(mark)
