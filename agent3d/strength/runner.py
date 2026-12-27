"""Every declared pair of case and body of a project, one after another or
several at once.

With an earlier report only the pairs are computed whose question changed;
the other answers are carried over and named in the report.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
import traceback
from hashlib import sha256
from importlib import metadata

from agent3d.answer import Refusal
from agent3d.forking import forked, progress
from agent3d.part_key import tool_hash
from agent3d.report import same_model, summary
from . import core

SOLVING = ("ngsolve", "netgen-mesher", "numpy", "scipy", "manifold3d")
"""the installed packages whose version an answer depends on"""


def pairs(scene):
    """"case/body" -> (case, body): every load, every body that a limit
    names, with or without a load, and every body with a limit that a load
    reaches through joints."""
    declared = {(load.case, load.on) for load in scene.loads}
    declared |= {(case, body) for case, (_, bodies) in scene.limits.items()
                 for body in bodies}
    declared |= core.reached(scene)
    named = {f"{case}/{body}": (case, body) for case, body in sorted(declared)}
    if len(named) < len(declared):
        raise ValueError('two pairs of case and body have one name: "/" in the names')
    return named


def run(scene, size_mm=None, base=None, workers=1, only=None):
    """The report of the whole project, or of the pairs named in only; base is
    an earlier report."""
    if base:
        same_model(base, dict(model=scene.model))
    size_mm = core.MESH_MM if size_mm is None else size_mm
    computed_with = [tool_hash(), size_mm, *map(metadata.version, SOLVING)]
    known = base.get("fingerprints", {}) if base else {}
    declared = pairs(scene)
    if only is not None:
        declared = {name: declared[name] for name in only}
    results, prints, carried, groups = {}, {}, [], {}
    for name, (case, body) in declared.items():
        prints[name] = _fingerprint(scene, case, body, computed_with)
        if prints[name] and known.get(name) == prints[name]:
            results[name] = base["results"][name]
            carried.append(name)
        else:  # the pairs that share a solution are computed by one worker
            key = case, tuple(core.together(scene, body))
            groups.setdefault(key, []).append((name, case, body))
    for name, (answer, repeatable) in _computed(scene, size_mm, list(groups.values()),
                                                workers).items():
        results[name] = answer
        if not repeatable:
            prints[name] = None
    results = {name: results[name] for name in declared}
    return dict(model=scene.model, summary=summary(results, "status"), results=results,
                carried_over=carried, fingerprints=prints, tool=tool_hash())


def _computed(scene, size_mm, groups, workers):
    """{name: (answer, repeatable)} of every pair of the groups. With more than
    one worker the groups are computed in forked processes, and each calculation
    gets its share of the threads."""
    workers = max(1, min(workers, len(groups)))
    threads = max(1, min(core.THREADS, os.cpu_count() // workers))
    if workers == 1:
        done = []
        for group in groups:
            progress(len(done), len(groups), "solutions")
            done.append(_answers(scene, size_mm, group, threads, workers))
        if groups:
            progress(len(done), len(groups), "solutions")
    else:
        done = forked(lambda index: _answers(scene, size_mm, groups[index], threads, workers),
                      range(len(groups)), workers=workers, what="solutions").values()
    return {name: answer for answers in done for name, answer in answers.items()}


def _answers(scene, size_mm, group, threads, workers):
    """The answers of the pairs of one group, computed once for all of them."""
    solved = {}
    return {name: _answer(scene, case, body, size_mm, solved, threads, workers)
            for name, case, body in group}


def _fingerprint(scene, case, body, computed_with):
    """The hash of what the answer of a pair is asked and computed with; None
    when it cannot be said, so the pair is computed."""
    try:
        asked = [computed_with, core.question(scene, case, body)]
        text = json.dumps(asked, sort_keys=True, default=lambda value: value.tolist())
    except Exception:  # whatever is wrong with the pair, the check will say it
        return None
    return sha256(text.encode()).hexdigest()[:16]


def _answer(scene, case, body, size_mm, solved, threads, workers):
    """The answer of one pair, and whether the same question gives it again.

    A pair that cannot be checked is unknown and does not stop the others.
    """
    try:
        answer = core.check(scene, case, body, size_mm, solved, threads, workers)
        return answer, not solved.get("by_chance")
    except Refusal as refusal:  # the scene has no such body or load
        reason, repeatable = str(refusal), True
    except Exception as error:  # whatever the kernel or the solver raises
        traceback.print_exc()
        reason, repeatable = f"{type(error).__name__}: {error}", False
    return dict(model=scene.model, case=case, body=body, status=core.UNKNOWN,
                reason=reason), repeatable
