"""Run the requests of a project, all of them or what changed since another run.

Every request is evaluated in a forked child, never in the parent (see
forking.py).
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace
from hashlib import sha256

from agent3d import screws, wires
from agent3d.part_key import installed
from agent3d.project import state_problem
from agent3d.forking import WORKERS, forked
from agent3d.report import same_model, summary
from agent3d.scene import in_state
from .engine import AT_RISK, BLOCKED, CLEAR, EVIDENCE, UNKNOWN, assembled, evaluate
from .incremental import changed, select, versions

TIMEOUT = 900.0
_BEST_FIRST = (CLEAR, AT_RISK, UNKNOWN, BLOCKED)


def answer(scene, states, request):
    """The answer of one request: whether the bodies of a state overlap, or
    the best of the candidate paths.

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
                  paths=[{key: path[key] for key in ("operation", "result", *EVIDENCE, "gaps")
                          if key in path}
                         for path in tried])
    return _seated(record, scene, *request["screw"]) if "screw" in request else record


def _seated(record, scene, screw, part):
    """The answer about a screw, with what is wrong with how it sits."""
    try:
        kind, verdict = "witnesses", BLOCKED
        found = [dict(bodies=[screw.id, body], reason=why)
                 for body, why in screws.faults(scene, screw, part)]
    except Exception as error:
        kind, verdict = "unresolved", UNKNOWN
        found = [dict(bodies=[screw.id], reason="CAD error", detail=str(error))]
    if not found:
        return record
    result = max(record["result"], verdict, key=_BEST_FIRST.index)
    return dict(record, result=result, **{kind: record[kind] + found})


def run_requests(scene, states, requests, *, workers=WORKERS, timeout=TIMEOUT):
    """Evaluate the requests; return the answer of each by name."""
    if not requests:
        return {}
    return forked(lambda name: answer(scene, states, requests[name]), sorted(requests),
                  workers=workers, timeout=timeout, what="requests")


def run(project, scene, states, requests, *, base=None, **options):
    """A report: the answer of every request, the version of every body, and
    what every answer was asked and computed with.

    With a base report only the requests are run that a changed body touches
    or that are asked otherwise; the other answers are carried over and named
    in the report. Another tool, or a base that does not say, runs them all.
    """
    tool = _tool()
    prints = {name: _fingerprint(scene, states, request) for name, request in requests.items()}
    names = list(requests)
    if base:
        same_model(base, dict(model=scene.model))
        stale = outdated(base, scene, states, requests)
        names = [name for name in names if name in stale]
    results = run_requests(scene, states, {name: requests[name] for name in names}, **options)
    carried = sorted(set(requests) - set(names))
    results.update((name, base["results"][name]) for name in carried)
    return dict(project=project, model=scene.model,
                summary=summary(results, "result"), results=results,
                geometry=versions(scene), carried_over=carried,
                tool=tool, fingerprints=prints)


def _tool():
    return sha256(repr(installed()).encode()).hexdigest()


def outdated(report, scene, states, requests):
    """The names of the requests that a report does not answer for the model as
    it is: a changed body touches them, they are asked otherwise, or another
    tool answered."""
    if report.get("tool") != _tool() or "fingerprints" not in report:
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
    if "paths" not in request:
        state = states[request["state"]]  # a body it forgets makes it unknown
        asked = _said(state), state_problem(scene, state)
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
    return sha256(repr(asked).encode()).hexdigest()[:16]


def _said(state):
    """A state as a fingerprint holds it: its shapes by their versions."""
    if not state.shapes:
        return state
    from agent3d import cad
    return state, sorted((key, cad.version(shape)) for key, shape in state.shapes.items())
