"""`agent3d init`, `overlaps`, `sweep` and `near`: short questions, each also a function of
agent3d (the same name and arguments, see ask.py)."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
from pathlib import Path

from agent3d import ask, project
from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.operation import is_axis

ROWS = 14
"""rows of the text: the answer is at most 20 lines; --json has every row"""

TEMPLATE = '''"""The model of the product: one body per STEP file. Ask it: agent3d --help"""
from pathlib import Path

from build123d import import_step

from agent3d import Body, Scene, State, cad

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
    making are a guess, marked "# check". It never overwrites a model3d.py.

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
    return {"wrote": str(file), "bodies": names,
            "next": ["agent3d overlaps", "agent3d near", "agent3d --help"]}


def _short(record):
    """The text of a list: a few rows and how many more."""
    rows = record["rows"]
    more = {"more": f"{len(rows) - ROWS} more, --json shows all"} if len(rows) > ROWS else {}
    return {**record, "rows": rows[:ROWS], **more}


def _answer(args, record):
    args.brief = _short
    return record


def overlaps(args):
    """Answers: which bodies overlap where they stand. BODY... narrows it to the pairs of
    those bodies (names or patterns); left out: all.

    One line per pair, the undeclared first, the largest first:
      a, b       the two bodies
      mm3        the volume they share
      depth_mm   how far one has to give
      at         x, y, z of a point inside the overlap
      clears     the smallest shift of the smaller body along an axis that frees it, if
                 there is one up to twice the depth (a fit that holds both sides has none)
      declared   the Pair or mated pair that says it is meant (glued, slides, snaps, mated)
    The same as agent3d.overlaps(agent3d.load(), *names)."""
    model = ask.load(args.project, args.model)
    return _answer(args, {"rows": ask.overlaps(model, *args.bodies)})


def _way(text):
    """A signed axis (+X..-Z) or a vector x,y,z."""
    way = tuple(float(one) for one in text.split(",")) if "," in text else text.upper()
    if not is_axis(way):
        raise Refusal(BAD_REQUEST, f"--along {text}: write +X, -Y, ... or a vector x,y,z")
    return way


def sweep(args):
    """Answers: what the bodies meet first when they move together along a way from where
    they stand (a tray pulled out, a battery lifted). BODY[,BODY]: the bodies that move; every
    other body stays. --along: +X, -Y ... or a vector x,y,z (write --along=-Y or --along -Y).
    --mm: how far. --from-mm: start that far back against the way, the answer counts from
    there. A turn (--turn) is not there yet.

    One line per body met, the nearest first:
      body        the moving body that touches it
      mm          how far it went when the overlap began (to 0.25 mm)
      meets       the body it touches
      mm3         the volume they share at that mm
      mm3_at_end  the volume they share after the full --mm
      at          x, y, z of a point of the contact
    No lines: "free", nothing was touched. Overlap the bodies already have where they stand
    is not counted. The same as agent3d.sweep(model, names, way, mm, from_mm)."""
    model = ask.load(args.project, args.model)
    names = [name for one in args.sweepers for name in one.split(",")]
    rows = ask.sweep(model, names, _way(args.along), args.mm, args.from_mm)
    return _answer(args, {"rows": rows, "free": None if rows else f"no contact in {args.mm} mm"})


def near(args):
    """Answers: which bodies lie closer than --under mm (default 5). A and B: only that pair,
    at any gap; A alone: the neighbours of A; none: every pair. Bodies that touch or overlap
    are left to overlaps.

    One line per pair, the closest first:
      a, b          the two bodies
      gap_mm        the shortest distance between the solids
      a_at, b_at    x, y, z of the nearest point on each
    The same as agent3d.near(model, a, b, under)."""
    model = ask.load(args.project, args.model)
    return _answer(args, {"rows": ask.near(model, args.first, args.second, args.under)})
