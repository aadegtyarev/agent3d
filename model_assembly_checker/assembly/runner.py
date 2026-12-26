"""Run the requests of a project and say what changed since another run.

Every request is evaluated in a forked child, never in the parent: a child
that inherits a parent which has already done CAD operations hangs on the
parent's CAD state. The CAD thread pool is set to one thread while the
children are forked, so that a child never inherits running CAD threads.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import multiprocessing as mp
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256

from model_assembly_checker.part_key import tool_hash
from model_assembly_checker.forking import single_threaded_cad
from .engine import AT_RISK, BLOCKED, CLEAR, EVIDENCE, UNKNOWN, evaluate
from .incremental import changed, select, versions

TIMEOUT = 900.0
_BEST_FIRST = (CLEAR, AT_RISK, UNKNOWN, BLOCKED)
_CONTEXT = ()


def answer(scene, states, request):
    """The answer of one request: the best of its candidate paths.

    One free path is enough, so the search stops there, unless the request
    asks for every path: then free_paths lists all the ways that are free.
    """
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


def _worker(name):
    scene, states, requests = _CONTEXT
    return answer(scene, states, requests[name])


def run_requests(scene, states, requests, *, workers=1, timeout=TIMEOUT):
    """Evaluate the requests; return the answer of each by name."""
    global _CONTEXT
    if not requests:
        return {}
    _CONTEXT = (scene, states, requests)
    names = sorted(requests)
    with single_threaded_cad():
        pool = ProcessPoolExecutor(max(1, min(workers, len(names))),
                                   mp_context=mp.get_context("fork"))
        try:
            answers = list(pool.map(_worker, names, timeout=timeout))
        except TimeoutError:
            for child in mp.active_children():
                child.kill()
            raise TimeoutError(f"the run did not finish in {timeout} s") from None
        finally:
            pool.shutdown(cancel_futures=True)
    return dict(zip(names, answers))


def run(project, scene, states, requests, *, base=None, **options):
    """A report: the answer of every request, the version of every body, and
    what every answer was asked and computed with.

    With a base report only the requests are run that a changed body touches
    or that are asked otherwise; the other answers are carried over and named
    in the report. Another tool, or a base that does not say, runs them all.
    """
    tool = tool_hash()
    prints = {name: _fingerprint(states, request) for name, request in requests.items()}
    names = list(requests)
    if base:
        _same_model(base, dict(model=scene.model))
        if base.get("tool") == tool and "fingerprints" in base:
            touched = changed(base["geometry"], versions(scene))
            selected = select(base["results"], touched, scene, states, requests)
            names = [name for name in names
                     if name in selected or prints[name] is None
                     or base["fingerprints"].get(name) != prints[name]]
    results = run_requests(scene, states, {name: requests[name] for name in names}, **options)
    carried = sorted(set(requests) - set(names))
    results.update((name, base["results"][name]) for name in carried)
    summary = {}
    for record in results.values():
        summary[record["result"]] = summary.get(record["result"], 0) + 1
    return dict(project=project, model=scene.model, summary=summary, results=results,
                geometry=versions(scene), carried_over=carried,
                tool=tool, fingerprints=prints)


def _fingerprint(states, request):
    """What a request asks, beside the bodies of the model; None when a scene
    of its own holds a solid without a version."""
    own = request.get("scene")
    bodies = {} if own is None else versions(own)
    if None in bodies.values():
        return None
    asked = (states[request["state"]], tuple(request["group"]), request["limit_mm3"],
             bool(request.get("every_path")), tuple(request["paths"]), sorted(bodies.items()))
    return sha256(repr(asked).encode()).hexdigest()[:16]


def diff(old, new):
    """What changed between two reports of the same model.

    A request the old report did not answer is added; one that only the old
    report answered is not_checked: a narrower selection is not a change of
    the model.
    """
    if old:
        _same_model(old, new)
    before, after = old.get("results", {}), new["results"]
    rows = [dict(request=name, change="added") for name in sorted(set(after) - set(before))]
    rows += [dict(request=name, change="not_checked")
             for name in sorted(set(before) - set(after))]
    for name in sorted(set(before) & set(after)):
        first, second = before[name], after[name]
        fields = sorted(key for key in set(first) | set(second)
                        if first.get(key) != second.get(key))
        if fields:
            rows.append(dict(request=name, change="changed", fields=fields,
                             before=first["result"], after=second["result"]))
    return dict(count=len(rows), changed=rows)


def _same_model(first, second):
    if first.get("model") != second.get("model"):
        raise ValueError("the two reports belong to different models")
