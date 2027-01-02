"""Sheets of `agent3d picture`: SHEETS of a project, and the sheet of views that
a repeated --from asks for. Here a sheet is turned into bodies to draw and
checked against the model; visual/compose.py draws it."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import math
import re
import traceback
from argparse import Namespace
from dataclasses import asdict
from pathlib import Path

from agent3d import cad
from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.boxes import is_number
from agent3d.common import build, select
from agent3d.commands import look
from agent3d.scene import sketches
from agent3d.pictures import Label, Panel, Segment, Sheet, sheets_of
from agent3d.visual import compose, model, picture

_SEE_THROUGH = 0.35
_SAME_MM3 = 0.01
# field of a panel -> (the types it takes, what to write)
_FIELDS = dict(caption=(str, "a text"),
               model=((str, type(None)), "a name of MODELS"),
               params=((dict, type(None)), "a dict, as --params"),
               state=((str, type(None)), "a name of a state"),
               view=(str, 'a string, as --from: view="30,45"'),
               cut=((str, type(None)), 'a string, as --cut: cut="Y=0"'))


def named(module, args):
    """`agent3d picture --sheet`: a file for every sheet asked."""
    for option, flag in (("state", "--state"), ("view", "--from"), ("cut", "--cut"),
                         ("body", "--body"), ("hide", "--hide"), ("problem", "--problem")):
        if getattr(args, option):
            raise Refusal(BAD_REQUEST, f"a panel of SHEETS says that itself: drop {flag}")
    known = sheets_of(module)
    files = _files(args.out, select(list(known), args.sheet, "sheet"))
    builds = {}
    done = [{"sheet": name, **_sheet(module, args, known[name], out, builds, name)}
            for name, out in files.items()]
    return _answer(args, done, sheets=done)


def views(module, args):
    """A repeated --from: the same model, cut and bodies from every side."""
    sheet = Sheet([Panel(view, view=view, state=args.state, cut=args.cut, bodies=args.body,
                         hide=args.hide) for view in args.view])
    done = _sheet(module, args, sheet, args.out, {})
    return _answer(args, [done], **done)


def _files(out, names):
    """{sheet: file}. --out ending in .png names the file of one sheet; else it
    is the folder of the files, named after their sheets."""
    stems = {name: look.safe(name) for name in names}
    if len({stem.casefold() for stem in stems.values()}) < len(names):
        raise Refusal(BAD_REQUEST, "two sheets would be written into one file: rename one",
                      sheets=list(names))
    if out and out.lower().endswith(".png"):
        if len(names) > 1:
            raise Refusal(BAD_REQUEST, f"--out {out} is one file and {len(names)} sheets are "
                                       "asked: give a folder")
        return {names[0]: out}
    return {name: str(Path(out or ".") / f"{stem}.png") for name, stem in stems.items()}


def _answer(args, done, **fields):
    """The answer about the sheets drawn, with a line for what went wrong in one."""
    notes = [f"{one.get('sheet', 'picture')}, panel {number}: {what}: {', '.join(panel[key])}"
             for one in done for number, panel in enumerate(one["panels"], 1)
             for key, what in (("hidden_labels", "the body is hidden, its dot is hollow"),
                               ("crowded_labels", "no room, these texts cover others"))
             if key in panel]
    told = {"variant": args.variant, "notes": notes}
    return {"project": args.project, **{key: value for key, value in told.items() if value},
            **fields, "limitation": look.SEEN}


def _sheet(module, args, sheet, out, builds, name=None):
    drawn, told, at = [], [], {}
    try:
        for number, panel in enumerate(sheet.panels, 1):
            at = dict(panel=number, caption=panel.caption)
            one, record = _panel(module, args, panel, builds)
            drawn.append(dict(one, at=at))
            told.append(record)
        out = out or look.safe(told[0]["model"])
        out = out if Path(out).suffix else f"{out}.png"
        columns = sheet.columns or math.ceil(math.sqrt(len(drawn)))
        at = {}  # the drawing names its panel itself
        found = look.apart(compose.write, out, sheet.title, columns, drawn)
    except Refusal as refusal:
        refusal.record.update({"sheet": name, **at} if name else at)
        raise
    except (TypeError, ValueError, AttributeError) as error:
        if not at:
            raise
        traceback.print_exc()  # it may be a bug of the tool, not of the project
        raise Refusal(BAD_REQUEST, f"{type(error).__name__}: {error}",
                      **({"sheet": name} if name else {}), **at) from error
    return {"file": out, "panels": [dict(record, **notes) for record, notes in zip(told, found)]}


def _panel(module, args, panel, builds):
    """(what to draw, what to say) of one panel."""
    for field, (types, what) in _FIELDS.items():
        if not isinstance(getattr(panel, field), types):
            raise Refusal(BAD_REQUEST, f"{field} takes {what}, not {getattr(panel, field)!r}")
    direction, _ = picture.camera(panel.view)
    cut = None if panel.cut is None else picture.plane(panel.cut)
    frame = None if panel.frame is None else _box(panel.frame)
    assemblies = [_assembly(module, args, panel, one, builds)
                  for one in panel.overlay or (None,)]
    shapes, cut_away = _shapes(assemblies, cut, direction)
    if not shapes:
        raise Refusal(BAD_REQUEST, "nothing is left to draw", cut_away=cut_away)
    bodies = list(dict.fromkeys(key for key, *_ in shapes))
    drawn = dict(caption=panel.caption, shapes=shapes, view=panel.view, cut=cut, frame=frame,
                 marks=[_mark(mark, bodies) for mark in panel.marks])
    record = _record(panel, assemblies, shapes, cut_away)
    if cut:
        record["cut_seen"] = picture.seen(cut, direction)
    return drawn, record


def _shapes(assemblies, cut, direction):
    """([(ID, solid, colour, opacity)] to draw, the IDs the cut took away)."""
    shapes, cut_away = [], []
    for key, solid, colour, opacity in _merged(assemblies):
        kept = solid if cut is None else picture.kept(solid, cut, direction)
        if kept is None or not kept.faces():
            cut_away.append(key)
        else:
            shapes.append((key, kept, colour, opacity))
    return shapes, cut_away


def _record(panel, assemblies, shapes, cut_away):
    poses = [{key: one[key] for key in ("state", "params") if one[key]} for one in assemblies]
    record = dict(caption=panel.caption, model=assemblies[0]["model"],
                  **({"overlay": poses} if panel.overlay else poses[0]),
                  view=panel.view, cut=panel.cut,
                  bodies=list(dict.fromkeys(key for key, *_ in shapes)),
                  cut_away=sorted(set(cut_away)),
                  see_through=sorted({key for key, _, _, alpha in shapes if alpha < 1}))
    return {key: value for key, value in record.items() if value not in (None, [], {})}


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
                bodies={part.id: (model.solid(part), colours[part.id]) for part in parts},
                sketch=set(sketches(scene)))


def _same(a, b):
    """The same solid, however it was made: the version says so at once, but a
    rebuilt fillet may get another one, so then by the common volume."""
    if cad.version(a) == cad.version(b):
        return True
    if any(abs(x - y) > 0.01 for one, other in zip(picture.box_of([a]), picture.box_of([b]))
           for x, y in zip(one, other)):
        return False
    common = a & b
    shared = 0.0 if common is None else common.volume
    return max(a.volume, b.volume) - shared <= _SAME_MM3


def _merged(assemblies):
    """[(ID, solid, colour, opacity)]: a body that is the same in every assembly
    once and opaque, else each of its places see-through."""
    for key in dict.fromkeys(key for one in assemblies for key in one["bodies"]):
        found = [one["bodies"][key] for one in assemblies if key in one["bodies"]]
        places = []
        for solid, colour in found:
            if not any(_same(solid, other) for other, _ in places):
                places.append((solid, colour))
        opaque = len(found) == len(assemblies) and len(places) == 1 and not any(key in one["sketch"] for one in assemblies)
        for solid, colour in places:
            yield key, solid, colour, 1.0 if opaque else _SEE_THROUGH


def _point(value, what):
    if not (isinstance(value, (tuple, list)) and len(value) == 3 and all(map(is_number, value))):
        raise Refusal(BAD_REQUEST, f"{what} takes a point (x, y, z), mm, not {value!r}")
    return tuple(value)


def _box(frame):
    if not (isinstance(frame, (tuple, list)) and len(frame) == 3 and all(
            isinstance(pair, (tuple, list)) and len(pair) == 2 and all(map(is_number, pair))
            and pair[0] < pair[1] for pair in frame)):
        raise Refusal(BAD_REQUEST, f"frame takes ((x0, x1), (y0, y1), (z0, z1)), not {frame!r}")
    return frame


def _mark(mark, bodies):
    if not isinstance(mark, (Label, Segment)):
        raise Refusal(BAD_REQUEST, f"marks are Label or Segment, not {mark!r}")
    if not isinstance(mark.text, str):
        raise Refusal(BAD_REQUEST, f"the text of a mark is a text, not {mark.text!r}")
    if isinstance(mark, Segment):
        _point(mark.a, "Segment.a")
        _point(mark.b, "Segment.b")
        if not re.fullmatch("#[0-9a-fA-F]{6}", str(mark.color)):
            raise Refusal(BAD_REQUEST, f'the color of a segment is not "#rrggbb": {mark.color!r}')
    elif not isinstance(mark.at, str):
        _point(mark.at, "Label.at")
    elif mark.at not in bodies:
        raise Refusal(BAD_REQUEST, "a label points at a body that the panel does not draw",
                      label=mark.text, body=mark.at, bodies=bodies)
    return asdict(mark)
