"""Run the requests of a project, all of them or what changed since another run.

Every request is evaluated in a forked child, never in the parent (see
forking.py).
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from hashlib import sha256

from model_assembly_checker.part_key import installed
from model_assembly_checker.forking import WORKERS, forked
from model_assembly_checker.report import same_model, summary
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
    if "paths" not in request:
        return assembled(scene, states[request["state"]])
    scene = request.get("scene", scene)
    tried = []
    for operation in request["paths"]:
        tried.append(evaluate(scene, states[request["state"]], request["group"],
                              operation, limit=request["limit_mm3"]))
        if tried[-1]["result"] == CLEAR and not request.get("every_path"):
            break
    best = min(tried, key=lambda path: _BEST_FIRST.index(path["result"]))
    return dict(best,
                free_paths=[path["operation"] for path in tried if path["result"] == CLEAR],
                paths=[{key: path[key] for key in ("operation", "result", *EVIDENCE)}
                       for path in tried])


def run_requests(scene, states, requests, *, workers=WORKERS, timeout=TIMEOUT):
    """Evaluate the requests; return the answer of each by name."""
    if not requests:
        return {}
    return forked(lambda name: answer(scene, states, requests[name]), sorted(requests),
                  workers=workers, timeout=timeout)


def run(project, scene, states, requests, *, base=None, **options):
    """A report: the answer of every request, the version of every body, and
    what every answer was asked and computed with.

    With a base report only the requests are run that a changed body touches
    or that are asked otherwise; the other answers are carried over and named
    in the report. Another tool, or a base that does not say, runs them all.
    """
    tool = sha256(repr(installed()).encode()).hexdigest()
    prints = {name: _fingerprint(states, request) for name, request in requests.items()}
    names = list(requests)
    if base:
        same_model(base, dict(model=scene.model))
        if base.get("tool") == tool and "fingerprints" in base:
            touched = changed(base["geometry"], versions(scene))
            selected = select(base["results"], touched, scene, states, requests)
            names = [name for name in names
                     if name in selected or prints[name] is None
                     or base["fingerprints"].get(name) != prints[name]]
    results = run_requests(scene, states, {name: requests[name] for name in names}, **options)
    carried = sorted(set(requests) - set(names))
    results.update((name, base["results"][name]) for name in carried)
    return dict(project=project, model=scene.model,
                summary=summary(results, "result"), results=results,
                geometry=versions(scene), carried_over=carried,
                tool=tool, fingerprints=prints)


def _fingerprint(states, request):
    """What a request asks, beside the bodies of the model; None when a scene
    of its own holds a solid without a version."""
    if "paths" not in request:
        return sha256(repr(states[request["state"]]).encode()).hexdigest()[:16]
    own = request.get("scene")
    bodies = {} if own is None else versions(own)
    if None in bodies.values():
        return None
    asked = (states[request["state"]], tuple(request["group"]), request["limit_mm3"],
             bool(request.get("every_path")), tuple(request["paths"]), sorted(bodies.items()))
    return sha256(repr(asked).encode()).hexdigest()[:16]
