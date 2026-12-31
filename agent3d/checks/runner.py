"""Run the requests of a project, all of them or what changed since another run.

Every request is evaluated in a forked child, never in the parent (see
forking.py).
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
from dataclasses import replace
from hashlib import sha256

from agent3d import fastening, wires
from agent3d.part_key import checks_hash
from agent3d.project import state_problem
from agent3d.forking import WORKERS, forked, say
from agent3d.report import summary
from agent3d.scene import in_state
from . import apart, memo
from .engine import AT_RISK, BLOCKED, CLEAR, EVIDENCE, UNKNOWN, assembled, evaluate
from .incremental import changed, select, versions
from .pairs import Kept

TIMEOUT = 900.0
_BEST_FIRST = (CLEAR, AT_RISK, UNKNOWN, BLOCKED)


def answer(scene, states, request):
    """The answer of one request: whether the bodies of a state overlap or come
    apart, or the best of the candidate paths.

    One free path is enough, so the search stops there, unless the request
    asks for every path: then free_paths lists all the ways that are free.
    """
    state = states[request["state"]]
    drawn = request.get("scene", scene)
    scene = in_state(drawn, state)
    if "wire" in request:
        return wires.answer(scene, request, [(name, in_state(drawn, states[name]))
                                             for name in request["also"]])
    if "paths" not in request:
        return assembled(scene, state)
    tried = []
    for operation in request["paths"]:
        tried.append(evaluate(scene, state, request["group"],
                              operation, limit=request["limit_mm3"]))
        if tried[-1]["result"] == CLEAR and not request.get("every_path"):
            break
    best = min(tried, key=lambda path: _BEST_FIRST.index(path["result"]))
    record = dict(best,
                  free_paths=[path["operation"] for path in tried if path["result"] == CLEAR],
                  paths=[{key: path[key] for key in ("operation", "result", *EVIDENCE, "unmeasured", "gaps")
                          if key in path}
                         for path in tried])
    return _seated(record, scene, *request["screw"]) if "screw" in request else record


def _seated(record, scene, screw, part):
    """The answer about a screw, with what is wrong with how it sits."""
    try:
        kind, verdict = "witnesses", BLOCKED
        found = [dict(bodies=[screw.id, body], reason=why)
                 for body, why in fastening.faults(scene, screw, part)]
    except Exception as error:
        kind, verdict = "unresolved", UNKNOWN
        found = [dict(bodies=[screw.id], reason="CAD error", detail=str(error))]
    if not found:
        return record
    result = max(record["result"], verdict, key=_BEST_FIRST.index)
    return dict(record, result=result, **{kind: record[kind] + found})


def run_requests(scene, states, requests, *, workers=WORKERS, timeout=TIMEOUT):
    """Evaluate the requests; return the answer of each by name."""
    plain = sorted(name for name, request in requests.items() if "apart" not in request)
    found = forked(lambda name: answer(scene, states, requests[name]), plain,
                   workers=workers, timeout=timeout, what="requests") if plain else {}
    # Such a question shares its own work out, so it is asked from here.
    files, asked = {}, sorted(set(requests) - set(plain))
    for name in asked:
        request = requests[name]
        state = states[request["state"]]
        if request["kept"] not in files:
            files[request["kept"]] = Kept(request["kept"])
        found[name] = apart.answer(in_state(scene, state), state, request["apart"],
                                   requested=request["paths_of"], kept=files[request["kept"]],
                                   whole=request["whole"], search=request.get("search", False),
                                   closed=request.get("closed", ()),
                                   workers=workers, timeout=timeout)
        if request.get("stands_for"):
            found[name]["stands_for"] = request["stands_for"]
        if request.get("elsewhere"):
            found[name]["apart_in"] = request["elsewhere"]
    # Only when every state of the model was asked is the rest of a file stale.
    if asked and len(asked) == requests[asked[0]].get("states"):
        for kept in files.values():
            kept.save(prune=True)
    return {name: found[name] for name in sorted(requests)}


def run(project, scene, states, requests, *, store=None, last=None, **options):
    """A report: the answer of every request, the version of every body, and
    what every answer was asked and computed with. store: the file of
    memo.py, where what bodies meet is kept between runs. last: the file of the
    last report; the answers that no change touches are taken from it, whole
    as a full run gives them, and the report is written there again."""
    tool = checks_hash()
    prints = {name: _fingerprint(scene, states, request) for name, request in requests.items()}
    old = _read(last)
    stale = outdated(old, scene, states, requests) if old else set(requests)
    say("requests", f": {len(requests)}, {len(requests) - len(stale)} unchanged")
    with memo.store(store):
        found = run_requests(scene, states, {name: requests[name] for name in sorted(stale)}, **options)
    # as it reads back: a full run and a reuse give the same bytes
    results = json.loads(json.dumps({name: found[name] if name in found else old["results"][name]
                                     for name in sorted(requests)}))
    report = dict(project=project, model=scene.model,
                  summary=summary(results, "result"), results=results,
                  geometry=versions(scene),
                  tool=tool, fingerprints=prints)
    _write(last, report)
    return report


def _read(file):
    try:
        return json.loads(file.read_text(encoding="utf-8")) if file else None
    except (OSError, ValueError):
        return None


def _write(file, report):
    """Whole or not at all; a folder that cannot be written keeps nothing."""
    if file:
        part = file.with_name(f"{file.name}.{os.getpid()}")
        try:
            file.parent.mkdir(parents=True, exist_ok=True)
            part.write_text(json.dumps(report), encoding="utf-8")
            part.replace(file)
        except OSError:
            pass


def outdated(report, scene, states, requests):
    """The names of the requests that a report does not answer for the model as
    it is: a changed body touches them, they are asked otherwise, or another
    tool answered."""
    if report.get("tool") != checks_hash() or "fingerprints" not in report:
        return set(requests)
    touched = changed(report["geometry"], versions(scene))
    selected = set(select(report["results"], touched, scene, states, requests))
    prints = {name: _fingerprint(scene, states, request) for name, request in requests.items()}
    return {name for name in requests if name in selected or prints[name] is None
            or report["fingerprints"].get(name) != prints[name]}


def _fingerprint(scene, states, request):
    """What a request asks, beside the bodies of the model; None when a scene
    of its own holds a solid without a version."""
    if "wire" in request:
        bodies = versions(scene)
        ends = next(p.wire.ends for p in scene.instances if p.id == request["wire"])
        asked = (_said(states[request["state"]]), request["moves"], request["held"],
                 [bodies.get(key) for key in (request["wire"], *ends)])
        asked += tuple(_said(states[name]) for name in request["also"])
        return sha256(repr(asked).encode()).hexdigest()[:16]
    pairs = (scene.pairs,) if scene.pairs else ()
    if "paths" not in request:
        state = states[request["state"]]  # a body it forgets makes it unknown
        asked = _said(state), state_problem(scene, state)
        if "apart" in request:
            # What the question reads beside its bodies and the Pairs.
            asked += (request["apart"], request["paths_of"], request["stands_for"],
                      request.get("whole"), request.get("closed"), request.get("elsewhere"),
                      tuple(replace(screw, shape=None) for screw in scene.screws),
                      tuple((part.id, part.wire) for part in scene.instances if part.wire))
        asked += pairs
        return sha256(repr(asked).encode()).hexdigest()[:16]
    own = request.get("scene")
    bodies = {} if own is None else versions(own)
    if None in bodies.values():
        return None
    asked = (_said(states[request["state"]]), tuple(request["group"]), request["limit_mm3"],
             bool(request.get("every_path")), tuple(request["paths"]), sorted(bodies.items()))
    if "screw" in request:
        screw, part = request["screw"]
        asked += (replace(screw, shape=None), part.geometry)
    asked += pairs
    return sha256(repr(asked).encode()).hexdigest()[:16]


def _said(state):
    """A state as a fingerprint holds it: its shapes by their versions."""
    if not state.shapes:
        return state
    from agent3d import cad
    return state, sorted((key, cad.version_of(shape)) for key, shape in state.shapes.items())
