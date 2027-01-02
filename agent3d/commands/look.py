"""What is in a project and what it looks like: `agent3d list`, `picture`,
`view` and `drawings`."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
from argparse import Namespace
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

from agent3d import cad, fastening, forking, groups, journal, pace, project
from agent3d.answer import BAD_REQUEST, NOT_FOUND, Refusal
from agent3d.checks import runner
from agent3d.checks.engine import what_is_wrong
from agent3d.common import build, command_line, options, select
from agent3d.pictures import sheets_of
from agent3d.commands.moves import state_of
from agent3d.forking import forked, say
from agent3d.scene import SKETCH, in_state, limited, sketches

NOT_FOR_MAKING = ("Sheets to compare a print with: no tolerances, sections or title block, "
                 "and not every size; each sheet and not_dimensioned say what is left out.")
SEEN = ("To look at, not to judge: overlaps and gaps are answered by overlaps and ready. Curved "
        "surfaces are drawn by triangles.")


def listing(args):
    """What the project holds: the names the other commands take."""
    module = project.open_project(args.project)
    declared = dict(sheets=sorted(sheets_of(module)),
                    variants=sorted(getattr(module, "VARIANTS", {})),
                    parameters=getattr(module, "PARAMETERS", {}))
    models = sorted(getattr(module, "MODELS", {}))
    if models and args.model is None:
        project.refuse_params(args.params)
        return {"project": args.project, "models": models, **declared,
                "next": [command_line(args, "list", ("--model", models[0]))]}
    scene, states, requests = build(module, args)
    return {**project.head(args, scene), **({"models": models} if models else {}),
            "states": {name: sorted(state.installed) for name, state in states.items()},
            "bodies": [part.id for part in scene.instances],
            **({"groups": _groups(scene)} if scene.groups else {}),
            "built_in": _built_in(scene, args),
            "requests": sorted(requests), **declared, "cases": _cases(scene)}


def _groups(scene):
    """{group: {members, box_mm: [x, y, z] sizes of its envelope}}: the tree of the product; a
    member is a body, a pattern or a group that is listed too."""
    return {name: {"members": list(group.members), "bodies": len(groups.bodies_of(scene, name)),
                   **({"box_mm": [round(group.box[i + 1] - group.box[i], 3) for i in (0, 2, 4)]} if group.box else {})}
            for name, group in scene.groups.items()}


def _built_in(scene, args):
    """{body: "file:function:line"} of the function that built it, for the bodies built in the
    project's folder; the text form gives only the bodies of --body."""
    root = Path(args.project).resolve()
    root = root if root.is_dir() else root.parent
    ids = [part.id for part in scene.instances]
    named = ids if args.json else select(ids, args.body, "body", commas=True) if args.body else []
    found = {}
    for part in scene.instances:
        file, *rest = cad.MADE_BY.get(id(part.shape), (None, ""))[1].split(":")
        if part.id in named and Path(file).is_relative_to(root):
            found[part.id] = ":".join([str(Path(file).relative_to(root)), *rest])
    return found


def _cases(scene):
    """Every case of loading that has a limit or a load."""
    return [{"case": case,
             "limit_mpa": scene.limits[case][0] if isinstance(scene.limits.get(case), tuple) else None,
             **({"limits_mpa": scene.limits[case]} if isinstance(scene.limits.get(case), dict) else {}),
             "bodies": list(limited(scene.limits[case])) if case in scene.limits else [],
             "loaded": sorted({load.on for load in scene.loads if load.case == case and load.on})}
            for case in sorted({*scene.limits, *(load.case for load in scene.loads)})]


def board(args):
    """What is on a KiCad board; it needs no model3d.py."""
    from agent3d.kicad.listing import brief, describe
    path, here = Path(args.pcb), Path(args.project).resolve()
    if not path.is_file():
        raise Refusal(NOT_FOUND, f"there is no file {path}")
    record = describe(path.resolve(), [Path(one).resolve() for one in args.models],
                      args.library, here.parent if here.is_file() else here)
    return record if args.json else brief(record)


def safe(name):
    """A name fit for a file."""
    return re.sub(r"[^\w.-]+", "_", name).strip("._-") or "model"


def drawings(args):
    module = project.open_project(args.project)
    scene, _, _ = build(module, args)
    ids = [part.id for part in scene.instances]
    named = set(select(ids, args.body, "body", commas=True)) if args.body else {
        part.id for part in scene.instances
        if part.body is not None and part.body.made == "printed"}
    skipped = sorted(named & set(sketches(scene)))
    named -= set(skipped)
    if not named:
        raise Refusal(BAD_REQUEST, SKETCH.format(skipped[0]) if skipped
                      else 'no body is made="printed"; name one with --body')
    from agent3d.drawings import sheet
    folder = args.out or f"{safe(scene.model)}-drawings"
    written = sheet.write([part for part in scene.instances if part.id in named], folder,
                          args.page or "A4")
    return {**project.head(args, scene), "folder": folder, "drawings": written,
            "limitation": NOT_FOR_MAKING}


def shown(args, command, scene, states):
    """(state name, the bodies of --state): by default the only state, or every
    body when there are several."""
    if args.state is None and len(fastening.declared(states)) != 1:
        return None, list(scene.instances)
    state = state_of(args, command, scene, states)
    return state.name, [part for part in in_state(scene, state).instances
                        if part.id in state.installed]


def filtered(args, scene, parts, always=()):
    """The bodies that --body and --hide leave of those shown."""
    ids = [part.id for part in scene.instances]
    try:
        kept = set(select(ids, args.body, "body", commas=True))
        if args.hide:
            kept -= set(select(ids, args.hide, "body", commas=True))
    except Refusal as refusal:
        refusal.record["bodies"] = ids
        raise
    kept.update(always)
    return [part for part in parts if part.id in kept]


def _drawn(args, scene, parts, always=()):
    """(the bodies to draw, the IDs of those left out)."""
    kept = filtered(args, scene, parts, always)
    hidden = sorted({p.id for p in scene.instances} - {p.id for p in kept})
    if not kept:
        raise Refusal(BAD_REQUEST, "nothing is left to draw", hidden=hidden)
    return kept, hidden


def picture(args):
    module = project.open_project(args.project)
    from agent3d.visual import model, picture as draw
    if args.assembly:
        return _assembly(args, module)
    if args.draft:
        raise Refusal(BAD_REQUEST, "--draft is of --assembly: give both")
    if args.fields and (args.sheet or len(args.view) > 1):
        raise Refusal(BAD_REQUEST, "--fields is one view: drop --sheet and give one --from")
    if args.sight and (args.sheet or len(args.view) > 1):
        raise Refusal(BAD_REQUEST, "--sight is one view: drop --sheet and give one --from")
    if args.sheet or len(args.view) > 1:
        from agent3d.commands import pictures  # it needs what is imported above
        if args.sheet:
            return pictures.named(module, args)
        if args.problem:
            raise Refusal(BAD_REQUEST, "--problem is one view: give one --from")
        return pictures.views(module, args)
    view = args.view[0] if args.view else "iso"
    scene, states, requests = build(module, args)
    told, pair, gap = {}, (), None
    if args.case and not args.fields:
        raise Refusal(BAD_REQUEST, "--case of a picture is the case of --fields: give both")
    if args.fields and (args.cut or args.problem):
        raise Refusal(BAD_REQUEST, "--fields draws whole bodies: drop --cut and --problem "
                                   "(view cuts the map)")
    if args.problem:
        if args.state:
            raise Refusal(BAD_REQUEST, "--problem shows the state of its request: drop --state")
        # apart:STATE:BODY picks the pair of that body.
        of = None
        if args.problem not in requests:  # a name may hold colons itself
            for name in requests:
                if name.startswith(project.APART) and args.problem.startswith(f"{name}:"):
                    of, args.problem = args.problem[len(name) + 1:], name
        if args.problem not in requests:
            raise Refusal(NOT_FOUND, "no such request for this project", request=args.problem)
        scene, name, parts, told, gap = _problem(args, scene, states, requests[args.problem], of)
        pair = tuple(told["problem"]["bodies"])
    else:
        name, parts = shown(args, "picture", scene, states)
    parts, hidden = _drawn(args, scene, parts, pair)
    layer = _stress(args, scene, states, parts, told) if args.fields else None
    if layer:
        told.update(_drawn_only(states, name, layer["fields"]))
    names = [one.name for one in scene.sights]
    lit = set(select(names, args.sight, "sight")) if args.sight else set()
    stem = safe(scene.model) + ("-sight" if lit else "")
    stem += f"-{safe(args.problem)}" if args.problem else ""
    stem += f"-{safe(layer['title'])}" if layer else ""
    out = args.out or stem
    out = out if Path(out).suffix else f"{out}.png"
    drawn, cut_away = apart(draw.write, out, parts, model.colours(scene.instances),
                            view=view, cut=args.cut, pair=pair, gap_mm=gap, layer=layer,
                           marks=told.get("problem", {}).get("marked", ()),
                           sights=[one for one in scene.sights if one.name in lit], half=set(sketches(scene)))
    return {**project.head(args, scene), "file": out, **told, "state": name,
            "view": view, "cut": args.cut,
            **({"cut_seen": draw.seen(draw.plane(args.cut), draw.camera(view)[0])} if args.cut else {}),
            "bodies": drawn, "cut_away": cut_away,
            "hidden": hidden, "limitation": SEEN}


def _assembly(args, module):
    """`picture --assembly`: the order of taking apart, reversed, as pictures."""
    from agent3d.visual import booklet, model
    for option, flag in (("view", "--from"), ("cut", "--cut"), ("body", "--body"),
                         ("hide", "--hide"), ("problem", "--problem"), ("sheet", "--sheet"),
                         ("fields", "--fields"), ("case", "--case"), ("sight", "--sight")):
        if getattr(args, option):
            raise Refusal(BAD_REQUEST, f"--assembly chooses that itself: drop {flag}")
    scene, states, requests = build(module, args)
    state = state_of(args, "picture --assembly", scene, states)
    head = project.head(args, scene)
    out = args.out or safe(booklet.file_name(head))
    out = out if Path(out).suffix else f"{out}.pdf"
    if Path(out).suffix.lower() != ".pdf":
        raise Refusal(BAD_REQUEST, f"--out {out}: the pictures of --assembly are a .pdf")
    records, missing = _orders(args, scene, states, requests, state.name)
    if missing:
        row, = _not_checked(args, missing)
        raise Refusal(BAD_REQUEST, row["words"], next=[row["command"]], estimate=missing[state.name])
    record = records[state.name]
    open_points = _printable(args, record)
    there, drawn = _assembled_bodies(scene, state)
    sequences = booklet.order(record, there, scene.screws, scene.pairs)
    solids = {part.id: model.solid(part) for part in there}
    say("drawing the pages")
    pages, steps, prepare = apart(
        booklet.write, out, booklet.title(head, state.name, not open_points),
        booklet.glue(scene.pairs, drawn), _wires(scene, state), sequences, solids,
        model.colours(scene.instances), booklet.foot(open_points, record["stuck"], sequences))
    notes = [*prepare, *(f"step {one['step']}: the added body or its place is hardly seen"
                         for one in steps if one.get("hardly_seen"))]
    return {**head, "file": out, "pages": pages, "state": state.name,
            "good_to_print": not open_points, **open_points, "steps": steps,
            **({"notes": notes} if notes else {}),
            "limitation": f"{booklet.UNKNOWN} {SEEN}"}


def _printable(args, record):
    """What is not settled about the product, {} when its instruction may be
    printed: the order itself and the assembly of the last full ready of this version of the
    model. A refusal unless --draft asks for it anyway."""
    from agent3d.visual import findings
    if not record["steps"] and not record["stuck"]:
        raise Refusal(BAD_REQUEST, "nothing to assemble: the state holds one body")
    order, checked = findings.unsettled(record), journal.last_ready(args)
    failed = {} if checked == "passed" else {"ready": [
        "the last full ready of this version of the model is "
        f"{checked if checked in ('missing', 'outdated') else f'not passed: {checked} findings'}"]}
    if (order or failed) and not args.draft:
        raise Refusal(BAD_REQUEST, "not good to print: settle these first", **failed, **order,
                      next=[*([command_line(args, "ready")] if failed else []),
                            *([command_line(args, "disassemble", ("--state", record["state"]))]
                              if order else [])])
    return {**failed, **order}


def _assembled_bodies(scene, state):
    """(the bodies the sheets draw, their IDs): wires are laid by hand."""
    from agent3d.checks import apart as question
    shaped = in_state(scene, state)
    drawn = set(question.held(shaped, state))
    return [part for part in shaped.instances if part.id in drawn], drawn


def _wires(scene, state):
    """{ID: (the IDs its ends go into, its box)} of the wires to lay."""
    return {part.id: (part.wire.ends, part.bounds) for part in scene.instances
            if part.wire and part.id in state.installed and part.id not in state.excluded}


def _fields(args, scene, states):
    """(the fields of --fields that answer for the model, chosen by --case; the
    pairs older than it)."""
    from agent3d.strength import fields
    fresh, stale = fields.current(args.fields, scene, states)
    cases = select(dict.fromkeys(entry["case"] for entry in [*fresh.values(), *stale.values()]),
                   args.case, "case")
    fresh = {name: entry for name, entry in fresh.items() if entry["case"] in cases}
    stale = [name for name, entry in stale.items() if entry["case"] in cases]
    if not fresh:
        raise Refusal(BAD_REQUEST, "no stress field answers for the model as it is",
                      older_than_the_model=stale,
                      next=[command_line(args, "strength", ("--fields", str(args.fields)))])
    return fresh, stale


def _stress(args, scene, states, parts, told):
    """The stress layer of the picture of one case; told gets what it shows."""
    from agent3d.visual import layers
    fresh, stale = _fields(args, scene, states)
    cases = sorted({entry["case"] for entry in fresh.values()})
    if len(cases) > 1:
        raise Refusal(BAD_REQUEST, "a picture shows one case: name it with --case", cases=cases)
    drawn = {part.id for part in parts}
    fields = {key: entry for key, entry in layers.of_case(fresh, cases[0]).items()
              if key in drawn}
    layer = dict(layers.stress(cases[0], fields), fields=fields)
    if not layer["values"]:
        raise Refusal(BAD_REQUEST, "no drawn body has a stress field and a limit")
    told.update(case=cases[0], peaks=[mark["text"] for mark in layer["marks"]],
                note=layers.NOTE, **({"older_than_the_model": stale} if stale else {}))
    return layer


def apart(function, *args, **options):
    """Draw in a child process: without its libraries VTK dies, it does not raise."""
    try:
        return forked(lambda _: function(*args, **options), ["picture"], workers=1)["picture"]
    except BrokenProcessPool:
        raise Refusal(BAD_REQUEST, "the drawing process died: to draw without a screen VTK "
                                   "needs libEGL.so.1 (package libegl1) or libOSMesa "
                                   "(libosmesa6)") from None


def _problem(args, scene, states, request, of):
    """(scene, state name, the bodies posed, what to say, the gap to label) of
    the worst pair of a request, or of the one that moves the body `of`."""
    from agent3d.visual import picture as draw
    record = runner.run_requests(scene, states, {args.problem: request},
                                 **options(args))[args.problem]
    row, others = draw.problem(record, of)
    name = request["state"]
    scene = in_state(request.get("scene", scene), states[name])
    parts = [p for p in scene.instances
             if p.id in states[name].installed or p.id == request.get("wire")]
    parts = draw.posed(parts, row, *draw.way_of(row, record, request))
    told = dict(request=args.problem, result=row["result"], bodies=row["bodies"],
                at=row.get("operation", record.get("operation")), what=what_is_wrong(row), other_pairs=others,
                # the points of a wire; the one point of an overlap is not marked
                **({"marked": row["at"]} if isinstance(row.get("at", [0])[0], list) else {}))
    return scene, name, parts, dict(problem=told), row.get("gap_mm")


def _drawn_only(states, name, fields):
    """Says which stress fields are of the drawn body, not of its shape in the state."""
    shaped = sorted(set(fields) & set(states[name].shapes)) if name else []
    return {"shapes_not_used": shaped} if shaped else {}


def _over(args, scene, states, requests, drawn, name):
    """(what the page lays over the model, what the answer says of it)."""
    from agent3d.visual import findings, layers
    data, stale, unused = {}, [], None
    if args.fields:
        fresh, stale = _fields(args, scene, states)
        data["surfaces"], data["layers"] = layers.for_page(fresh, drawn)
        shaped = _drawn_only(states, name, [entry["body"] for entry in fresh.values()])
        unused = shaped.get("shapes_not_used")
    elif args.case:
        raise Refusal(BAD_REQUEST, "--case of view is a case of --fields: give both")
    data["findings"], data["paths"], data["notes"], shown_layers = findings.read(
        args.show, scene, states, requests, drawn)
    data["layers"] = data.get("layers", []) + shown_layers
    records, missing = _orders(args, scene, states, requests, name)
    paths, notes = findings.orders(records.values(), states, drawn)
    data["paths"] += paths
    data["notes"] += notes
    data["unchecked"] = _not_checked(args, missing)
    if stale:
        data["notes"].append(f"stress not shown, older than the model: {', '.join(stale)}")
    if unused:
        data["notes"].append("stress is of the drawn shape, not of the state's: "
                             + ", ".join(unused))
    told = dict(layers=[layer["title"] for layer in data.get("layers", ())],
                findings=len(data["findings"]), paths=[path["title"] for path in data["paths"]],
                notes=data["notes"], order_not_checked=[one["words"] for one in data["unchecked"]])
    return data, {key: value for key, value in told.items() if value}


def _orders(args, scene, states, requests, name):
    """({state: the apart: answer} of the state shown, or of the states that `ready` asks
    about, as far as it is kept; {state: the record of `--estimate` of `disassemble`} of the
    states whose order is not kept). Nothing is searched here: a look never starts a heavy run."""
    asked = {key: one for key, one in requests.items() if key.startswith(project.APART)}
    if name and project.APART + name not in asked:  # a state that holds less
        first = next(iter(asked.values()), {})
        asked = {project.APART + name: dict(
            state=name, apart=first.get("apart", []), kept=first.get("kept"), whole=False,
            paths_of=first.get("paths_of", project.declared(requests)),
            **({"closed": first["closed"]} if "closed" in first else {}))}
    elif name:
        asked = {project.APART + name: asked[project.APART + name]}
    # What is drawn is the whole order, so what `ready` leaves out is searched there.
    kept, missing = {}, {}
    for key, one in asked.items():
        try:
            forking.ESTIMATING = "count"  # the first job that is not kept ends it
            forking.KEPT.clear()
            kept[one["state"]] = runner.run_requests(scene, states, {key: dict(one, search=True)},
                                                     **options(args))[key]
        except forking.Estimate as found:
            missing[one["state"]] = _estimated(args, one["state"], found)
        finally:
            forking.ESTIMATING = None
    return kept, missing


def _estimated(args, state, stopped):
    """The record of `--estimate` of the command that checks the order of a state."""
    asked = Namespace(**{**vars(args), "command": "disassemble", "state": state})
    return pace.answer(asked, pace.last_of(journal.paced_file(asked), asked), stopped)


def _not_checked(args, missing):
    """[{state, command, about, seconds, jobs, words}] of the orders that are not kept: the
    command that checks one and its time, which the page and the answer both say."""
    rows = []
    for state, one in missing.items():
        command = command_line(args, "disassemble", ("--state", state))
        how_long = one["about"] if one["seconds"] is not None else f"{one['jobs']} jobs, time not known"
        rows.append(dict(state=state, command=command, about=how_long, seconds=one["seconds"],
                         jobs=one["jobs"],
                         words=f"the order of {state} is not checked: `{command}`, {how_long}"))
    return rows


def view(args):
    module = project.open_project(args.project)
    from agent3d.visual import model, page
    scene, states, requests = build(module, args)
    say("the page")
    name, parts = shown(args, "view", scene, states)
    parts, hidden = _drawn(args, scene, parts)
    colours = model.colours(scene.instances)
    data, told = _over(args, scene, states, requests, {p.id for p in parts}, name)
    out = args.out or f"{safe(scene.model)}.html"
    size = page.write(out, scene.model, parts, colours, data)
    return {**project.head(args, scene), "file": out, "state": name, "bytes": size, **told,
            "bodies": {p.id: colours[p.id] for p in parts}, "hidden": hidden,
            "limitation": SEEN}
