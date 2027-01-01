"""`agent3d init` and the questions (`overlaps`, `sweep`, `near`, `section`, `holes`, `screws`,
`thin`, `fit`): each also a function of agent3d (the same name and arguments, see ask.py)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
import textwrap
from pathlib import Path

import numpy as np

from agent3d import ask, project, render
from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.operation import is_axis

LINES, WIDTH, CELL = 20, 100, 40
"""the text of an answer is at most LINES lines of WIDTH columns (a line after the table
wraps, up to 3), its cells cut at CELL characters; --json has every row and all of every cell"""
RIDING_MM = 1.0
"""a body met this soon, inside the bounds of the moving bodies, rides in them"""

TEMPLATE = '''"""The model of the product: one body per STEP file. Ask it: agent3d --help"""
from pathlib import Path

from build123d import import_step

from agent3d import Body, Scene, Screw, State, cad

STEP = Path(__file__).parent / {folder}
BODIES = {{
{bodies}}}

# A screw, when there is one, from the holes of the CAD:
# Screw("lid_1", thread_mm=3, length_mm=10, head_mm=(5.5, 3), at=(8, 8, 22), axis="-Z",
#       through={{"lid": 2}}, into="tray", tool_mm=(6, 80), state="all")
SCREWS = ()


def load():
    parts = tuple(cad.solid(name, import_step(STEP / f"{{name}}.step"), body)
                  for name, body in BODIES.items())
    return Scene({model}, parts, screws=SCREWS), {{"all": State("all", tuple(BODIES))}}, {{}}
'''


def init(args):
    """Writes model3d.py into the project folder (--project, default: here), one body per
    .step file of --step (default: bodies/), named by the file; the material and the way of
    making are a guess, marked "# check". It never overwrites a model3d.py. It also puts the rules
    for agents into the project's AGENTS.md (`agent3d rules`).

    Then: agent3d overlaps, agent3d near, or your own script on agent3d.load()."""
    folder = Path(args.project)
    file = folder / project.FILE
    if file.exists():
        raise Refusal(BAD_REQUEST, f"{file} exists: init does not overwrite a model")
    steps = Path(args.step or folder / "bodies")
    names = sorted(one.stem for one in steps.glob("*") if one.suffix.lower() in (".step", ".stp"))
    if not names:
        raise Refusal(BAD_REQUEST, f"no .step file in {steps}: name the folder with --step")
    bodies = "".join(f'    {json.dumps(name)}: Body(material="petg", made="printed"),  # check\n'
                     for name in names)
    relative = os.path.relpath(steps.resolve(), folder.resolve())
    file.write_text(TEMPLATE.format(folder=json.dumps(relative), bodies=bodies,
                                    model=json.dumps(folder.resolve().name)), encoding="utf-8")
    from agent3d.commands import rules
    try:
        wrote = [str(file), str(rules.write(folder))]
    except Refusal as refused:  # the model is written all the same
        wrote = [str(file), f"not the rules: {refused.record['reason']}"]
    return {"wrote": wrote, "bodies": names,
            "next": ["agent3d overlaps", "agent3d near", "agent3d --help"]}


def _load(args):
    """The model of the project asked for (--model, --params, --variant, --state)."""
    return ask.load(args.project, args.model, args.params, args.variant, args.state)


def _model(args):
    """The same without the bodies of --hide."""
    return ask.without(_load(args), [name for one in args.hide for name in one.split(",")])


def _clip(text, width):
    return text[:width - 1] + "…" if len(text) > width else text


def _cut(row):
    return {key: _clip(one, CELL) if isinstance(one, str) else one for key, one in row.items()}


def _answer(args, rows, *lines, table=None, **more):
    """The rows (or TABLE, a part of them) as a table, as many as fit LINES with the lines
    after it; --json has every row and `more`."""
    shown = rows if table is None else table

    def brief(record):
        for count in range(len(shown), -1, -1):
            left = len(shown) - count
            text = "\n".join([*([render.text([_cut(row) for row in shown[:count]], WIDTH, limit=None)]
                                if count else []),
                              *([f"... {left} more, --json shows all"] if left else []),
                              *(part for line in lines for part in
                                textwrap.wrap(line, WIDTH, subsequent_indent="  ", max_lines=3, placeholder=" …"))])
            if len(text.splitlines()) <= LINES:
                return text
    args.brief = brief
    return {"rows": rows, **more}


def _point(text, what):
    """x,y,z as a tuple."""
    try:
        point = tuple(float(one) for one in text.split(","))
        assert len(point) == 3
        return point
    except (ValueError, AssertionError):
        raise Refusal(BAD_REQUEST, f"{what} {text!r}: write x,y,z") from None


def overlaps(args):
    """Answers: which bodies overlap where they stand. BODY... narrows it to the pairs of
    those bodies (names or patterns); left out: all. --hide A[,B]: leave bodies out first.

    One line per pair, the undeclared first, the largest first:
      a, b       the two bodies
      mm3        the volume they share
      depth_mm   how far one has to give
      at         x, y, z of a point inside the overlap
      clears     the smallest shift of the smaller body along an axis that frees it, if
                 there is one up to twice the depth (a fit that holds both sides has none).
                 "move switch -X 0.8 mm (0.9 centres)": the far face of the same body is met
                 further along that move, so the body sits off-centre in an opening of the
                 other, and 0.9 mm along that axis centres it. A body meant to rest on one
                 face takes the freeing move. A press fit, or a part too big for its
                 opening, overlaps on both sides and has none; a snap hook catches one side:
                 declare it with Pair snaps
      declared   the Pair or mated pair that says it is meant (glued, slides, snaps, mated)
    A pair that could not be told (a CAD error, a body in no state) is a line with mm3 none
    and `unknown`: what is not known; take it as not checked, not as clear.
    The same as agent3d.overlaps(agent3d.load(), *names)."""
    rows = ask.overlaps(_model(args), *args.bodies)
    unknown = [f"not known: {row['a'] + ' / ' + row['b'] + ': ' if row['a'] else ''}{row['unknown']}"
               for row in rows if row["mm3"] is None]
    return _answer(args, rows, *unknown[:5], *([f"... {len(unknown) - 5} more not known"]
                                              if len(unknown) > 5 else []),
                   table=[row for row in rows if row["mm3"] is not None])


def _way(text):
    """A signed axis (+X..-Z) or a vector x,y,z."""
    way = tuple(float(one) for one in text.split(",")) if "," in text else text.upper()
    if not is_axis(way):
        raise Refusal(BAD_REQUEST, f"--along {text}: write +X, -Y, ... or a vector x,y,z")
    return way


def sweep(args):
    """Answers: what the bodies meet first when they move together along a way from where
    they stand (a tray pulled out, a battery lifted). BODY[,BODY]: the bodies that move; every
    other body stays (--hide A[,B] leaves bodies out: a cover taken off first). --along: +X,
    -Y ... or a vector x,y,z (write --along=-Y or --along -Y). --mm: how far. --from-mm: start
    that far back against the way, the answer counts from there. A turn is not there yet.

    One line per body met, the nearest first:
      body        the moving body that touches it
      mm          how far it went when the overlap began (to 0.03 mm); 0: the bodies
                  overlap from the start and meet nothing new
      meets       the body it touches
      mm3_1mm_on  the volume they share 1 mm further on: a graze stays small, a wall in
                  the way grows
      mm3_at_end  the volume they share after the full --mm
      at          x, y, z of a point of the contact
    No lines: "free", nothing was touched. The first new contact of any obstacle 0.3 mm
    thick or more is found; an overlap the bodies already have where they stand, and a body
    that slides along it, are no new contact. Bodies met within the first 1 mm that lie inside
    the bounds of the moving body usually ride in it (the contents of a tray): one line names
    them, and the same command with them after the moving body moves them along. --state NAME: the bodies of that state.
    The same as agent3d.sweep(model, names, way, mm, from_mm)."""
    if args.mm is None:
        raise Refusal(BAD_REQUEST, "sweep needs --mm: how far to move")
    names = [name for one in args.sweepers for name in one.split(",")]
    model = _model(args)
    rows = ask.sweep(model, names, _way(args.along), args.mm, args.from_mm)
    return _passage(args, rows, names, args.mm, model)


def _riders(model, rows, names):
    """The bodies met at once that lie in the bounds of the moving bodies: their contents (a
    body around them, a container, is not one)."""
    if not names:
        return []
    bounds = np.array([model.bodies[name].bounds for name in names])
    low, high = bounds[:, ::2].min(0) - RIDING_MM, bounds[:, 1::2].max(0) + RIDING_MM
    return [row["meets"] for row in rows if 0 < row["mm"] <= RIDING_MM
            and (model.bodies[row["meets"]].bounds[::2] >= low).all()
            and (model.bodies[row["meets"]].bounds[1::2] <= high).all()]


def _passage(args, rows, names, mm, model=None):
    """The answer of sweep and fit (fit has no moving body to name)."""
    old = [row for row in rows if names and row["mm"] == 0]
    early = _riders(model, rows, names)
    notes = [f"ride in {','.join(names)}? met within {RIDING_MM:g} mm, inside its bounds: "
             f"{', '.join(early)}. To move them along: sweep {','.join(names)},NAME ..."] if early else []
    free = {} if rows else {"free": f"no contact in {mm} mm"}
    folded = [f"overlap from the start, nothing new: {', '.join(row['meets'] for row in old)} "
              f"({sum(row['mm3_1mm_on'] for row in old):.2g} mm3 in all)"] if old else []
    return _answer(args, rows, *(f"{key}: {text}" for key, text in free.items()), *folded, *notes,
                   table=[row for row in rows if row not in old and row["meets"] not in early], **free, **({"met_at_once": early} if early else {}))


def near(args):
    """Answers: which bodies lie closer than --under mm (default 5). A and B: only that pair,
    at any gap; A alone: the neighbours of A; none: every pair. Bodies that touch or overlap
    are left to overlaps. --hide A[,B]: leave bodies out first.

    One line per pair, the closest first:
      a, b          the two bodies
      gap_mm        the shortest distance between the solids
      a_at, b_at    x, y, z of the nearest point on each
    The same as agent3d.near(model, a, b, under)."""
    return _answer(args, ask.near(_model(args), args.first, args.second, args.under or 5.0))


def section(args):
    """Answers: what the bodies look like cut by a plane, such as Y=75 (x, y or z = a number).
    --bodies A[,B]: only these (patterns also go). --png FILE: draw the cut, seen from the side
    that is kept.

    One line per closed loop of the cut, the widest first:
      body       the body
      loop       outer (material inside) or hole
      w_mm, h_mm the extents of the loop along the two axes, in the order x, y, z
      range      where the loop lies on those two axes
      d_mm       the diameter, when the loop is round
      area_mm2   the area inside the loop
    The same as agent3d.section(model, plane, bodies)."""
    names = [one for one in (args.bodies or "").split(",") if one]
    rows = ask.section(_load(args), args.plane, names)
    if args.png and rows:
        _drawn(args, {row["body"] for row in rows})
    return _answer(args, rows, *([f"drawn: {args.png}"] if args.png and rows else
                                 ["nothing is cut by this plane"] if not rows else []))


def _drawn(args, names):
    """The cut as a PNG: what `picture --cut` draws, of the bodies of the cut."""
    from agent3d.commands.look import apart
    from agent3d.visual import model as seen, picture as draw
    scene = _load(args).scene
    parts = [one for one in scene.instances if one.id in names]
    view = ("right", "front", "top")[draw.plane(args.plane)[0]]
    apart(draw.write, args.png, parts, seen.colours(scene.instances), view=view, cut=args.plane)


def holes(args):
    """Answers: the round holes of a body, from its exact faces; coaxial ones (a counterbore)
    are one. --near X,Y,Z: the holes nearest to a point first. --under-mm D: only holes
    narrower than D.

    One line per hole:
      at         x, y, z of the axis at the open end
      axis       the direction into the hole
      d_mm       the diameter (the narrowest step); wider_mm the widest, if stepped
      depth_mm   how far the hole goes along its axis
      kind       through, blind (one end closed) or closed; the depth counts the air
                 between coaxial faces (a hole across a cavity is one)
      dist_mm    with --near: the distance from the point to the hole's axis
    The same as agent3d.holes(model, body, near, under_mm)."""
    near = _point(args.near, "--near") if args.near else None
    return _answer(args, ask.holes(_load(args), args.the_body, near, args.under_mm))


def screws(args):
    """Answers: how each screw the model declares sits in its hole. Declare it in model3d.py
    (guide/declare.md, "Screws"); options:
      Screw("s1", thread_mm=3, length_mm=6, head_mm=(6, 1.7), at=(10.8, 30, 0), axis="+Z",
            through={"body": 2.8}, into="ins_s1", tool_mm=(6, 60), state="all",
            shape=COUNTERSUNK)
      shape   an own screw, for a countersunk head (z = 0 the top of the head, shank down)
      into    a body with the thread: a plate, or a heat-set insert drawn as a tube body
              of its own (Body(thread=True), put it in the state)

    One line per screw, those with faults first:
      screw       its ID
      into        the body that holds the thread
      engaged_mm  the thread in the hole of that body
      tip_mm      the free depth under the tip; negative: how far the tip is in solid
                  material of any body, past the bottom of the hole (the boss under
                  an insert too); none: no material under it
      wall_mm     the thinnest wall the thread cuts (where the hole is narrower than the
                  screw), over its engaged length; none: 2 mm or more, no such hole. Only
                  bodies that are printed or of unknown making are measured: bought,
                  machined and virtual bodies and inserts drawn as bodies are skipped
      faults      what is wrong, with what was measured: "hole 6 mm deep; the tip goes 3 mm
                  past it", "nearest hole 1.3 mm off, at X, Y, Z", "hole 4.0 mm for M3:
                  clearance or insert; an insert is drawn as the body the screw goes into", "head floats: no seat within 0.2 mm", "hole 1.5 mm,
                  narrow for M3", "wall 0.41 mm beside the thread at X, Y, Z: the screw splits
                  it" (under 0.8 mm), the declared thickness off. No faults: it is fine
    The same as agent3d.screws(model)."""
    model = _load(args)
    none = ["no screw is declared: add Screw(...) to SCREWS in model3d.py "
            "(guide/declare.md, Screws)"] if not model.scene.screws else []
    return _answer(args, ask.screws(model), *none)


def thin(args):
    """Answers: the walls of a body thinner than --under mm (default 0.8), including a wall
    between a hole and a slot. BODY: only that body. A ray goes into the material from points
    over the surface (0.5 mm apart); a place counts where the far face is near and parallel,
    and the thin spot is about 1 mm2 or more; the sharp edge of a chamfer or taper does not.

    One line per region, the thinnest first:
      body       the body
      mm         the thinnest the wall is there
      across     the axes it is thin along at its thinnest point: Z alone is a floor, a
                 roof or the cap over a blind hole; X, Y or XY a side wall; Z with
                 another a sloped wall
      area_mm2   how much surface is that thin (both faces of the wall count)
      size_mm    the extents of the region along x, y, z
      at         x, y, z of the middle of the wall at its thinnest
    The same as agent3d.thin(model, body, under)."""
    return _answer(args, ask.thin(_load(args), args.any_body,
                                  0.8 if args.under is None else args.under))


def fit(args):
    """Answers: does a box of WxHxD mm, centred at --at, go along --along (+X..-Z, an axis) for
    --mm (default 60): what it meets, at which mm, and how much. W and H lie across the way,
    in the order x, y, z (along +Y: W is x, H is z), D lies along it. The box is a body that
    moves (see sweep).

    One line per body met, the nearest first:
      mm          how far it went when the overlap began (to 0.03 mm)
      meets       the body it touches
      mm3_1mm_on  the volume they share 1 mm further on: a graze stays small, a wall in
                  the way grows
      mm3_at_end  the volume they share after the full --mm
      at          x, y, z of a point of the contact
    No lines: "free", it passes. The same as agent3d.fit(model, size, at, way, mm)."""
    try:
        size = tuple(float(one) for one in args.size.lower().split("x"))
        assert len(size) == 3
    except (ValueError, AssertionError):
        raise Refusal(BAD_REQUEST, f"size {args.size!r}: write WxHxD, such as 12.4x6.5x10") from None
    way = _way(args.along)
    if isinstance(way, tuple):
        raise Refusal(BAD_REQUEST, "--along of fit is an axis: +X, -Y ...")
    mm = args.mm or 60.0
    rows = ask.fit(_load(args), size, _point(args.at, "--at"), way, mm)
    return _passage(args, rows, None, mm)
