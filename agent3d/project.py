"""A project plugs into the tool with one file: model3d.py.

It lies in the project's own repository, next to the model, and has load(),
which returns (scene, states, requests); it may have assemble(params) with
PARAMETERS, and VARIANTS. A project of several models has MODELS = {name:
function} in place of load(). The projects in examples/ show how.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import importlib.util
import math
import re
from dataclasses import replace
from difflib import get_close_matches
import sys
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path
from time import monotonic

from . import fastening, groups, journal, wires
from .answer import BAD_REQUEST, NOT_FOUND, Refusal
from .cachedir import cache_of
from .boxes import AXES, along, is_number, unit, validate_box
from .forking import say
from .operation import is_axis, is_point
from .scene import ACCEPTED, Drop, KINDS, MADE, PAIRS, PROCESSES, Soft

FILE = "model3d.py"
_FORMER = "checks.py"
GUIDE = f"How to write model3d.py and read the answers: {Path(__file__).with_name('project-guide.md')}"
PAGES = Path(__file__).with_name("guide")

SLOW_S = 3.0
"""a model drawn longer than this is worth keeping by build()"""

_NEEDED = {"state", "group", "paths", "limit_mm3"}
_OPTIONAL = {"scene", "every_path", "screw", "apart_in"}

ASSEMBLED = "assembled:"
"""the requests the tool adds itself, one per state: do its bodies overlap?"""


def open_project(path="."):
    """The module of a project, from its folder or from the .py file itself."""
    file = Path(path).resolve()
    if file.is_dir():
        if not (file / FILE).is_file() and (file / _FORMER).is_file():
            raise Refusal(BAD_REQUEST, f"{file / _FORMER}: the file of a project is now "
                                       f"{FILE}; rename it: git mv {file / _FORMER} "
                                       f"{file / FILE}")
        file = file / FILE
    if file.suffix != ".py" or not file.is_file():
        raise Refusal(BAD_REQUEST, f"no project at {path}: expected a folder with {FILE} "
                                   "or a .py file")
    # Python's bytecode cache misses an edit made within the same second.
    sys.dont_write_bytecode = True
    # The project imports the model that lies next to it.
    sys.path.insert(0, str(file.parent))
    name = f"model3d_{sha256(str(file).encode()).hexdigest()[:8]}"
    spec = importlib.util.spec_from_file_location(name, file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        with redirect_stdout(sys.stderr):  # stdout is for the answer
            spec.loader.exec_module(module)
    except Exception as error:
        raise ValueError(f"{file} failed to load: {type(error).__name__}: {error}") from error
    problem = _entry_problem(module)
    if problem:
        raise ValueError(f"{file} {problem}")
    return module


def _entry_problem(module):
    """What is wrong with how the project gives its models, or None."""
    if not hasattr(module, "MODELS"):
        return _skipped(module) if callable(getattr(module, "load", None)) \
            else "has no load() or MODELS"
    if hasattr(module, "load"):
        return "has both load() and MODELS: keep one"
    models = module.MODELS
    if not (isinstance(models, dict) and models and all(
            isinstance(name, str) and name and Path(name).name == name and callable(build)
            for name, build in models.items())):
        return "MODELS must be {name: function}, each name fit to be a file name"
    if len({name.casefold() for name in models}) < len(models):
        return "MODELS has names that differ only by case: their reports would share a file"
    return _twins(models) or _skipped(module)


def _skipped(module):
    """What is wrong with NOT_NEEDED = {command: why the product does not need it}."""
    given, names = getattr(module, "NOT_NEEDED", {}), journal.CHECKS
    if isinstance(given, dict) and all(name in names and isinstance(why, str) and why.strip()
                                       for name, why in given.items()):
        return None
    return f"NOT_NEEDED is {{check: why}}, the checks are {', '.join(names)}"


def _twins(models):
    """Two names of one build would be one model checked under both, silently."""
    known = {}
    for name, build in models.items():
        first = known.setdefault(_identity(build), name)
        if first != name:
            return (f"MODELS: {first!r} and {name!r} are the same function (a lambda in a "
                    "loop takes the last value of its variable); write "
                    "{n: partial(assemble, {\"concept\": n}) for n in CONCEPTS}")
    return None


def _identity(build):
    """What makes two functions the same: the code and the very objects it holds."""
    code = getattr(build, "__code__", None)
    if code is None:
        return id(build)
    held = (*(build.__closure__ or ()), *(build.__defaults__ or ()),
            *(build.__kwdefaults__ or {}).values(),
            *filter(None, [getattr(build, "__self__", None)]))
    return id(code), *map(id, held)


def head(args, scene):
    """What every answer and report says it is about."""
    given = (("model_name", args.model), ("variant", args.variant), ("params", args.params))
    return dict(project=args.project, model=scene.model,
                **{key: value for key, value in given if value})


def _builder(module, params, model):
    """The function that gives the asked model."""
    models = getattr(module, "MODELS", None)
    if models is None:
        if model is not None:
            raise ValueError("--model: this project has one model, it has no MODELS")
        if not params:
            return module.load
        if not hasattr(module, "assemble"):
            raise Refusal(BAD_REQUEST, "this project cannot be assembled with other "
                                       "parameters: it has no assemble()")
        return lambda: _assemble(module, params)
    refuse_params(params)
    if model is None:
        raise Refusal(BAD_REQUEST, "this project has several models: name one with --model",
                      models=sorted(models))
    if model not in models:
        raise Refusal(NOT_FOUND, "no such model of this project", model=model,
                      models=sorted(models))
    return models[model]


def _assemble(module, params):
    """A ValueError is how a project says that the parameters are wrong: the
    reason is the answer, without a traceback."""
    try:
        return module.assemble(params)
    except ValueError as error:
        raise Refusal(BAD_REQUEST, f"--params: ValueError: {error}") from None


def _twice(build):
    """The CAD kernel now and then loses a boolean operation that it does right
    the next time (issue 17): the model is built once more, any other error stands."""
    try:
        return build()
    except Exception as error:
        if "Null TopoDS_Shape" not in str(error):
            raise
        print("agent3d: the CAD kernel lost a shape, building the model again", file=sys.stderr)
        return build()


def built(module, model=None, params=None):
    """(scene, states) as the project draws them, without the checks of read(); the screws and
    wires have their places in the states, as read() gives them."""
    with redirect_stdout(sys.stderr):
        scene, states, _ = _expanded(*_twice(_builder(module, params, model)))
    return scene, states


def _expanded(scene, states, requests):
    """(scene, states, requests) with every screw spelled out and every wire placed in the states."""
    scene, states, requests = fastening.expand(scene, states, requests)
    return (scene, *wires.expand(scene, states, requests))


def refuse_params(params):
    if params:
        raise Refusal(BAD_REQUEST, "a project with MODELS takes no --params: "
                                   "add the build to MODELS and name it with --model")


def read(module, params=None, model=None):
    """(scene, states, requests) of a project, checked: what comes out of here
    is not validated again."""
    build = _builder(module, params, model)
    started = monotonic()
    with redirect_stdout(sys.stderr):
        scene, states, requests = _twice(build)
        _advise_build(monotonic() - started)
        scene, states, requests = _expanded(scene, states, requests)
    own = [r["scene"] for r in requests.values() if "scene" in r]
    for one in (scene, *own):
        _check_scene(one, states)
    _check_pairs(scene, own, states)
    _check_shapes(scene, own, states)
    _check_power(scene, own, states)
    _check_drawn_twice(scene, requests, states)
    found, envelopes = groups.declared(module, model, scene, states)
    scene = replace(scene, groups=found, envelopes=envelopes)
    for name, request in requests.items():
        problem = _problem(scene, states, request) or _apart_in_problem(module, model, request)
        if problem:
            raise ValueError(f"request {name!r}: {problem}")
        if "screw" not in request:  # its way is the tool's own, maybe tilted
            _check_paths(name, request["paths"])
    added = _assembled(scene, states, requests)
    judged = [one["state"] for one in added.values()]
    requests = {**requests, **added, **wires.requests(scene, states, requests, judged),
                **_apart(module, scene, states, requests, judged)}
    journal.seen(module, model, scene, states, requests)
    return scene, states, requests


def _advise_build(seconds):
    """Every command draws the model anew where the project does not keep its parts."""
    if seconds > SLOW_S and "agent3d.build" not in sys.modules:
        say("the model is drawn anew by every command", f", now in {seconds:.0f} s: let "
            f"agent3d.build keep its parts, see {PAGES / 'parts.md'}")


def _check_pairs(scene, own, states):
    """Refuse a Pair that would be silently taken for nothing. A scene of a
    request's own may leave bodies out, so it may name those of the model."""
    ids = {part.id for one in (scene, *own) for part in one.instances}
    for pair in (pair for one in (scene, *own) for pair in one.pairs):
        _allowed(f"kind of {pair.part!r} and {pair.to!r}", pair.kind, PAIRS)
        if not {pair.part, pair.to} <= ids or pair.part == pair.to or not pair.why:
            raise ValueError(f"a Pair names two bodies of the scene and says why: {pair}")
        if (pair.kind == "accepted") != (is_number(pair.gap_mm) and pair.gap_mm >= 0):
            raise ValueError(f"gap_mm, 0 or more, is what an accepted Pair and no other has: {pair}")
        named = pair.params.get("state", ())
        if unknown := set((named,) if isinstance(named, str) else named) - set(states):
            raise ValueError(f"params state of the Pair {pair.part!r}, {pair.to!r} names no state of the "
                             f"project: {sorted(unknown)}; the states: {sorted(fastening.declared(states))}")


def _check_paths(name, paths):
    """A step that cannot be walked is refused before anything is computed."""
    for path in paths:
        if wrong := path.problem():
            raise Refusal(BAD_REQUEST, f"request {name!r}, path {path.name!r}, "
                                       f"step {wrong[0]}: {wrong[1]}")


def _assembled(scene, states, requests):
    """The added requests. A state that is only used with scenes of requests'
    own is left out: it does not describe the whole model."""
    own = ({r["state"] for r in requests.values() if "scene" in r}
           - {r["state"] for r in requests.values() if "scene" not in r})
    added = {ASSEMBLED + name: {"state": name} for name in states if name not in own}
    taken = sorted(set(added) & set(requests))
    if taken:
        raise ValueError(f"the names of these requests belong to the tool: {taken}")
    ids = {part.id for part in scene.instances}
    for name, state in states.items():
        unknown = {key for pair in state.mated for key in pair} - ids
        if name not in own and unknown:
            raise ValueError(f"state {name!r} names as mated what the scene does not "
                             f"have: {sorted(unknown)}")
    return added


APART = "apart:"
"""the requests that ask whether the bodies of a state come apart"""


def _apart(module, scene, states, requests, judged):
    """One per state that holds most. A state whose answer another one gives on
    the way is not asked: `stands_for` of that one names it."""
    loose = {part.id for part in scene.instances if part.wire}
    held = {name: frozenset(states[name].installed) - set(states[name].excluded) - loose
            for name in states if name in judged}
    names = [name for name in held if len(held[name]) > 1]

    def covers(other, name):
        """Is all that decides the answer about `name` the same in `other`?"""
        bodies = held[name]
        return (bodies <= held[other] and not set(states[name].excluded) & held[other]
                and _decides(states[other], bodies) == _decides(states[name], bodies))

    most = [name for number, name in enumerate(names) if not any(
        other != name and covers(other, name) and (not covers(name, other) or place < number)
        for place, other in enumerate(names))]
    stands, left = {}, [name for name in names if name not in most]
    for name in most:
        stands[name] = [other for other in left if covers(name, other)]
        left = [other for other in left if other not in stands[name]]
    own = [one for one in requests.values() if "group" in one and "scene" not in one]
    groups = sorted({tuple(one["group"]) for one in own})
    # A group is kept whole when every request that moves it says where it comes apart.
    closed = sorted(set(groups) - {tuple(one["group"]) for one in own if "apart_in" not in one})
    elsewhere = {name: one["apart_in"] for name, one in sorted(requests.items())
                 if "scene" not in one and tuple(one.get("group", ())) in closed}
    file = getattr(module, "__file__", None)  # none: nothing is kept
    # A path of a part of a closed group is judged in the other model, not on the whole group.
    paths = tuple(one for one in declared(requests)
                  if not any(set(one[1]) < set(group) for group in closed))
    kept = file and cache_of(Path(file).parent) / re.sub(r"[^\w.-]", "_",
                                                       f"apart.{scene.model}.json")
    return {APART + name: dict(state=name, apart=groups, paths_of=paths, stands_for=stands[name],
                               # A state with bodies taken off is not asked what holds them.
                               whole=not any(held[name] < held[other] for other in names),
                               kept=kept, states=len(most),
                               **({"closed": closed, "elsewhere": elsewhere} if closed else {}))
            for name in most}


def _decides(state, bodies):
    """(the shapes, the mated pairs) that a state gives these bodies."""
    shapes = {}
    if state.shapes:
        from agent3d import cad
        shapes = {key: cad.version_of(shape) for key, shape in state.shapes.items() if key in bodies}
    return shapes, {frozenset(pair) for pair in state.mated if set(pair) <= bodies}


def declared(requests):
    """(request, group, path) of the paths of several straight moves, or of one
    along no axis: the order of disassembly may take them (checks/paths.py)."""
    return tuple((name, tuple(one["group"]), path)
                 for name, one in sorted(requests.items()) if "scene" not in one
                 for path in one.get("paths", ())
                 if (len(path.steps) > 1 or path.steps[0].axis not in AXES)
                 and all(step.mode == "sweep" and not step.angle_deg for step in path.steps))


def _check_accepted(name, accepted):
    """Refuse an acceptance of a finding that no body alone gives (the nearest kind is named), or
    one without a number and a why."""
    for kind, got in (accepted or {}).items():
        if kind not in ACCEPTED:
            near = get_close_matches(str(kind), ACCEPTED, 1)
            raise ValueError(f"accepted of {name!r}: {kind!r} is no finding of one body"
                             + (f", did you mean {near[0]!r}?" if near else "") + f" kinds: {list(ACCEPTED)}")
        if not (isinstance(got, (tuple, list)) and len(got) == 2 and is_number(got[0])
                and isinstance(got[1], str) and got[1].strip()):
            raise ValueError(f"accepted of {name!r}: {kind!r} is (the worst measure accepted, why), "
                             f"why not empty: {got!r}")


def _check_scene(scene, states):
    """Refuse what would be silently taken for something else."""
    ids = set()
    for part in scene.instances:
        if not part.id or part.id in ids:
            raise ValueError(f"missing or duplicate instance ID: {part.id!r}")
        ids.add(part.id)
        validate_box(part.bounds)
        if part.body:
            _allowed(f"made of {part.id!r}", part.body.made, (None, *MADE))
            _allowed(f"process of {part.id!r}", part.body.process, PROCESSES,
                     "; a solid part made another way: made=\"machined\" with tol_mm and size_tol_mm")
            for key in ("color", "print_color"):
                value = getattr(part.body, key)
                if value is not None and not re.fullmatch("#[0-9a-fA-F]{6}", value):
                    raise ValueError(f"the {key} of {part.id!r} is not \"#rrggbb\": {value!r}")
            _check_accepted(part.id, part.body.accepted)
        if part.shape is not None:
            _contained(part)
    for joint in scene.joints:
        _allowed(f"kind of a joint of {joint.a!r}", joint.kind, KINDS)
        if joint.axis is not None:
            try:
                unit(joint.axis)
            except (ValueError, ZeroDivisionError, TypeError):
                raise ValueError(f"axis of a joint of {joint.a!r} is a signed axis or a "
                                 f"vector that is not zero: {joint.axis!r}") from None
    cases = {load.case for load in scene.loads} | set(scene.limits)
    for joint in scene.joints:
        if joint.cases is not None and (isinstance(joint.cases, str) or set(joint.cases) - cases):
            raise ValueError(f"cases of a joint of {joint.a!r} is a tuple of cases that have a "
                             f"load or a limit ({sorted(cases)}): {joint.cases!r}")
    for part in scene.instances:
        if unknown := set(part.body and part.body.base_mm or ()) - ids:
            raise ValueError(f"base_mm of {part.id!r} names what the scene does not have: "
                             f"{sorted(unknown)}")
    _check_hinges(scene.hinges, ids)
    _check_named("chain", scene.chains, _chain_problem, ids, states)
    _check_named("sight", scene.sights, _sight_problem, ids, states)
    if scene.drop is not None and (wrong := _drop_problem(scene.drop, ids, states)):
        raise ValueError(f"drop: {wrong}")
    for load in scene.loads:
        _allowed(f"state of a load of the case {load.case!r}", load.state, (None, *states))
        if problem := _load_problem(load):
            raise ValueError(f"load of the case {load.case!r}: {problem}")
    for load in scene.loads:
        if load.free and (bad := [joint for joint in scene.joints
                                  if joint.b is None and (joint.kind == "hinge" or joint.kind == "stop")
                                  and (joint.cases is None or load.case in joint.cases)]):
            raise ValueError(f"free body of the case {load.case!r}: it stands on its supports "
                             f"only (support, or rigid joint to the ground); the {bad[0].kind} of "
                             f"{bad[0].a!r} to the ground is not allowed in it: give it "
                             "`cases` that leave this case out")
    fields = [load.case for load in scene.loads if load.on is None]
    if twice := sorted({case for case in fields if fields.count(case) > 1}):
        raise ValueError(f"two inertial loads in one case: {twice}; add the fields into one")


def _load_problem(load):
    """Why a load is neither a force (on, at, force_n) nor a field (accel_g or
    angular_rad_s2, with about for the second), or None."""
    force = {"on": load.on, "at": load.at, "force_n": load.force_n}
    field = {"accel_g": load.accel_g, "angular_rad_s2": load.angular_rad_s2}
    if load.on is None:
        if any(value is not None for value in force.values()) or load.moment_n_mm or load.window:
            return ("a force needs on, at and force_n together; an inertial load "
                    "(accel_g, angular_rad_s2) has none of them, nor moment_n_mm or window")
        if all(value is None for value in field.values()):
            return "give on, at and force_n for a force, accel_g or angular_rad_s2 for a field"
        if load.angular_rad_s2 is not None and load.about is None:
            return "angular_rad_s2 needs about, the point it turns about"
        if load.free and (load.accel_g is None or load.angular_rad_s2 is not None
                          or load.about is not None):
            return ("a free body is accel_g and free=True: the angular acceleration and the "
                    "point it turns about are found, not given")
    elif any(value is None for value in force.values()) or load.free \
            or any(value is not None for value in field.values()):
        return "a force needs on, at and force_n and no field; an inertial load has no on"
    return None


def _check_shapes(scene, own, states):
    """Refuse a shape that no body would take."""
    parts = {part.id: part for one in (*own, scene) for part in one.instances}
    screws_of = {screw.id for screw in scene.screws}
    for name, state in states.items():
        if not isinstance(state.shapes, dict):
            raise ValueError(f"state {name!r}: shapes is {{ID: solid}}, not "
                             f"{type(state.shapes).__name__}")
        for key, shape in state.shapes.items():
            problem = ("the scene does not have it" if key not in parts else
                       "the state does not install it" if key not in state.installed else
                       "a wire and a screw come from their records" if parts[key].wire
                       or key in screws_of else
                       None if getattr(shape, "solids", list)() else
                       f"expected a solid, not {type(shape).__name__}")
            if problem:
                raise ValueError(f"state {name!r}, shapes of {key!r}: {problem}")


def _check_power(scene, own, states):
    """Only `heat` reads power_w: a name that is no body would pass all else."""
    ids = sorted({part.id for one in (scene, *own) for part in one.instances})
    for name, state in states.items():
        for key in state.power_w:
            if key in ids:
                continue
            near = [one for one in ids if one.endswith(f".{key}")] or get_close_matches(key, ids)
            meant = f"; the nearest: {', '.join(near[:3])}" if near else ""
            raise ValueError(f"state {name!r}, power_w of {key!r}: the scene does not have it"
                             + meant)


def _check_drawn_twice(scene, requests, states):
    """A request's own scene and a state's shape cannot both say how a body is."""
    main = {part.id: _form(part) for part in scene.instances}
    for name, request in requests.items():
        state = states.get(request.get("state"))
        if state is None or "scene" not in request:
            continue
        for part in request["scene"].instances:
            if part.id in state.shapes and main.get(part.id, _form(part)) != _form(part):
                raise ValueError(f"request {name!r}: its own scene draws {part.id!r} "
                                 f"differently from the main scene and state {state.name!r} "
                                 "gives it a shape: the shape would replace what the request "
                                 "drew. Give the request a state of its own")


def _form(part):
    """Where and what a body is drawn."""
    unnamed = part.geometry is None and part.shape is not None
    return part.bounds, id(part.shape) if unnamed else part.geometry


def _check_named(kind, records, problem, ids, states):
    """The Chains or Sights of a scene: a tuple, every name once, none wrong."""
    if not isinstance(records, (tuple, list)):
        raise ValueError(f"{kind}s is a tuple: write {kind}s=(…,), with the comma")
    if len({one.name for one in records}) < len(records):
        raise ValueError(f"{kind}s: every name once")
    for one in records:
        if wrong := problem(one, ids, states):
            raise ValueError(f"{kind} {one.name!r}: {wrong}")


def _chain_problem(chain, ids, states):
    if len(chain.loop) < 2 or len(set(chain.loop)) != len(chain.loop):
        return f"loop is two or more different IDs, a housing named once: {chain.loop!r}"
    unknown = set(chain.loop) - ids
    if unknown:
        return f"the scene does not have {sorted(unknown)}"
    if set(chain.measured_mm) - set(chain.loop):
        return f"measured_mm names what is not in the loop: {chain.measured_mm!r}"
    if chain.axis not in AXES:
        return f"axis is a signed axis such as \"+Z\": {chain.axis!r}"
    limits = [v for v in (chain.at_least_mm, chain.at_most_mm) if v is not None]
    if not limits or not all(map(is_number, limits)) or sorted(limits) != limits:
        return "give at_least_mm, at_most_mm or both, the first not above the second"
    if chain.state not in (None, *states):
        return f"no state {chain.state!r}"
    return None


def _drop_problem(drop, ids, states):
    if not isinstance(drop, Drop):
        return f"write drop=Drop(height_mm=…, travel_mm=…): {drop!r}"
    for name in ("height_mm", "travel_mm", "limit_g", "efficiency"):
        value = getattr(drop, name)
        if (value is None and name in ("height_mm", "travel_mm")) or (
                value is not None and not (is_number(value) and value > 0)):
            return f"{name} is a number above 0: {value!r}"
    if (drop.efficiency or 0) > 1:
        return f"efficiency is at most 1: {drop.efficiency!r}"
    if drop.tilt_deg is not None and not (is_number(drop.tilt_deg) and 0 <= drop.tilt_deg <= 90):
        return f"tilt_deg is a number from 0 to 90: {drop.tilt_deg!r}"
    if not is_number(drop.spin_rad_s):
        return f"spin_rad_s is a number: {drop.spin_rad_s!r}"
    if drop.spin_rad_s and drop.tilt_deg is None:
        return "spin_rad_s is of a landing: give tilt_deg (0 for none)"
    if not isinstance(drop.soft, (tuple, list)):
        return "soft is a tuple: write soft=(Soft(…),), with the comma"
    if not all(isinstance(soft, Soft) for soft in drop.soft):
        return f"soft holds Soft(…) records: {drop.soft!r}"
    named = []
    for soft in drop.soft:
        if not isinstance(soft.bodies, (tuple, list)) or not soft.bodies or set(soft.bodies) - ids:
            return f"bodies of a Soft is a tuple of IDs of the scene: {soft.bodies!r}"
        named += soft.bodies
        if wrong := _soft_problem(soft):
            return f"Soft of {', '.join(soft.bodies)}: {wrong}"
    if len(set(named)) < len(named):
        return "a body is named in one Soft only, once"
    if drop.state not in (None, *states):
        return f"no state {drop.state!r}"
    return None


def _soft_problem(soft):
    travel, force = soft.travel_mm, soft.force
    if travel is not None and not (is_number(travel) and travel > 0):
        return f"travel_mm is above 0: {travel!r}"
    if not (is_number(soft.wall_mm) and soft.wall_mm >= 0):
        return f"wall_mm is 0 or more: {soft.wall_mm!r}"
    if soft.axis is not None and soft.radial is not None:
        return "axis and radial exclude each other"
    if soft.wall_mm and (soft.axis is not None or soft.radial is not None):
        return "wall_mm is of a squashed body, not of one that gives along an axis or across one"
    for name in ("axis", "radial"):
        if getattr(soft, name) is not None and not is_axis(getattr(soft, name)):
            return f"{name} is '+Z' or a vector: {getattr(soft, name)!r}"
    if force is not None:
        if not (isinstance(force, (tuple, list)) and force and all(
                isinstance(p, (tuple, list)) and len(p) == 2
                and all(is_number(v) and v >= 0 for v in p) for p in force)):
            return f"force is ((mm, N), …), nothing negative: {force!r}"
        mm = [p[0] for p in force]
        if any(a >= b for a, b in zip(mm, mm[1:])) or not mm[-1] > 0:
            return f"the mm of force grow from point to point: {force!r}"
        if travel is not None and travel > mm[-1]:
            return f"force ends at {mm[-1]:g} mm, short of travel_mm {travel:g}"
    if travel is None and force is None and not soft.wall_mm:
        return "say how far it gives: give travel_mm or force, or wall_mm of a hollow one"
    return None


def _sight_problem(sight, ids, states):
    if not is_point(sight.at):
        return f"at is a point (x, y, z): {sight.at!r}"
    for name, value in (("axis", sight.axis), ("up", sight.up)):
        if not is_axis(value):
            return f"{name} is '+X' or a vector such as (1, 0, 0.2): {value!r}"
    if not is_number(sight.reach_mm) or sight.reach_mm <= 0:
        return f"reach_mm is more than 0: {sight.reach_mm!r}"
    angle = _angle_problem(sight)
    if angle:
        return angle
    for name, value in (("ignore", sight.ignore), ("wheels", sight.wheels)):
        if not isinstance(value, (tuple, list)) or set(value) - ids:
            return f"{name} is a tuple of IDs of the scene: {value!r}"
    if set(sight.ignore) & set(sight.wheels):
        return "a wheel is not ignored: it can stand in the field"
    if sight.floor_mm is not None and not is_number(sight.floor_mm):
        return f"floor_mm is a height Z: {sight.floor_mm!r}"
    if sight.wheels and (sight.floor_mm is None or not is_axis(sight.forward)
                         or not any(along(sight.forward, 1.0) if isinstance(sight.forward, str)
                                    else sight.forward[:2])):
        return "wheels need floor_mm and forward, a horizontal direction of travel"
    if not (isinstance(sight.edge_deg, (tuple, list))
            and all(is_number(edge) and 0 <= edge < 90 for edge in sight.edge_deg)):
        return f"edge_deg is a tuple of angles from 0 to below 90: {sight.edge_deg!r}"
    if sight.state not in (None, *states):
        return f"no state {sight.state!r}"
    return None


def _angle_problem(sight):
    cone = sight.cone_deg is not None
    angles = (sight.cone_deg,) if cone else sight.fov_deg
    if (cone == (sight.fov_deg is not None) or not isinstance(angles, (tuple, list))
            or len(angles) != (1 if cone else 2)
            or not all(is_number(angle) and angle > 0 for angle in angles)):
        return "give cone_deg or fov_deg=(horizontal, vertical), full angles above 0"
    if sight.lens not in (("flat",) if cone else ("flat", "fisheye")):
        return f"lens is \"flat\" or, with fov_deg, \"fisheye\": {sight.lens!r}"
    if sight.lens == "fisheye":
        if math.hypot(*angles) >= 360:
            return "the corners of a fisheye picture are below 180 off the axis: hypot(h, v) < 360"
    elif max(angles) >= 180:
        return "angles of a cone and of a flat lens are below 180"
    return None


def _check_hinges(hinges, ids):
    """A wrong hinge would give the simulator another robot, silently."""
    for hinge in hinges:
        if not isinstance(hinge.name, str) or not isinstance(hinge.bodies, (tuple, list)):
            raise ValueError(f"hinge {hinge.name!r}: name is a string and bodies a tuple "
                             "of IDs")
    by_name = {hinge.name: hinge for hinge in hinges}
    turning = [key for hinge in hinges for key in hinge.bodies]
    if len(by_name) < len(hinges) or {"", "root", "world"} & set(by_name):
        raise ValueError("hinges: every name once, and not \"root\" or \"world\"")
    if len(set(turning)) < len(turning):
        raise ValueError("hinges: a body is named twice")
    for hinge in hinges:
        problem = _hinge_problem(hinge, ids, by_name)
        if problem:
            raise ValueError(f"hinge {hinge.name!r}: {problem}")


def _hinge_problem(hinge, ids, by_name):
    if not hinge.bodies or set(hinge.bodies) - ids:
        return f"bodies is a tuple of IDs of the scene: {hinge.bodies!r}"
    if not is_point(hinge.about):
        return f"about is a point (x, y, z) of the axis: {hinge.about!r}"
    if not is_axis(hinge.turn_axis):
        return f"turn_axis is '+Y' or a vector such as (0, 1, 0): {hinge.turn_axis!r}"
    span = hinge.range_deg
    if span is not None and not (isinstance(span, (tuple, list)) and len(span) == 2
                                 and all(map(is_number, span))
                                 and span[0] <= 0 <= span[1] and span[0] < span[1]):
        return ("range_deg is (lowest, highest) around 0, the pose as drawn, or None: "
                f"{span!r}")
    seen, on = {hinge.name}, hinge.on
    while on not in (None, "root"):
        if not isinstance(on, str) or on not in by_name or on in seen:
            return f"on names another hinge, without a loop: {hinge.on!r}"
        seen.add(on)
        on = by_name[on].on
    return None


def _allowed(what, value, allowed, hint=""):
    if value not in allowed:
        raise ValueError(f"unknown {what}: {value!r}; allowed: {list(allowed)}{hint}")


def _contained(part):
    """The bounds of a solid must hold it: pairs are first judged by them."""
    from . import cad
    real = cad.bounds_of(part.shape)
    if any(part.bounds[i] > real[i] + 1e-4 or part.bounds[i + 1] < real[i + 1] - 1e-4
           for i in (0, 2, 4)):
        raise ValueError(f"the bounds of {part.id!r} do not contain its shape, "
                         f"which spans {[round(v, 3) for v in real]}")


def _problem(scene, states, request):
    unknown, missing = set(request) - _NEEDED - _OPTIONAL, _NEEDED - set(request)
    if unknown or missing:
        return f"unknown keys {sorted(unknown)}, missing keys {sorted(missing)}"
    if request["state"] not in states:
        return f"no state {request['state']!r}; the states are {sorted(states)}"
    if not request["paths"]:
        return "no paths to try"
    state = states[request["state"]]
    return (state_problem(request.get("scene", scene), state)
            or _group_problem(state, request["group"]))


def _apart_in_problem(module, model, request):
    """`apart_in` names another model of the project."""
    if "apart_in" not in request:
        return None
    if "scene" in request:
        return "apart_in goes with a request of the model's own scene, not one with a scene of its own"
    models = [one for one in getattr(module, "MODELS", {}) if one != model]
    name = request["apart_in"]
    if name in models:
        return None
    if name == model:
        return f"apart_in {name!r} is this model itself: name another one"
    if not models:
        return f"apart_in {name!r}: this project has no other model"
    near = get_close_matches(str(name), models, 1)
    return (f"apart_in {name!r} is not another model of this project"
            + (f"; the nearest is {near[0]!r}" if near else f"; the others are {models}"))


def state_problem(scene, state):
    """Every body of the scene is in the state, installed or absent with a
    reason: a forgotten one would be no obstacle at all."""
    ids = {part.id for part in scene.instances}
    installed, absent = set(state.installed), set(state.absent)
    for problem, keys in (
            ("installs instances that the scene does not have", installed - ids),
            ("neither installs nor names absent", ids - installed - absent),
            ("both installs and names absent", installed & absent)):
        if keys:
            return f"state {state.name!r} {problem}: {sorted(keys)}"
    if len(installed) != len(state.installed):
        return f"state {state.name!r} installs an instance twice"
    return None


def _group_problem(state, group):
    if not group or len(set(group)) != len(group):
        return f"empty or ambiguous moving group: {group!r}"
    absent = [key for key in group if key not in state.installed]
    if absent:
        return f"the group is not installed in its state: {absent}"
    return None
