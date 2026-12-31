"""Every declared pair of case and body of a project, one after another or
several at once.

With an earlier report only the pairs are computed whose question changed;
the other answers are carried over and named in the report.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
import sys
import time
import traceback
from hashlib import sha256
from concurrent.futures.process import BrokenProcessPool
from importlib import metadata

from agent3d.answer import Refusal
from agent3d.forking import forked, progress
from agent3d.part_key import tool_hash
from agent3d.scene import limited
from agent3d.report import same_model, summary
from . import core

SOLVING = ("ngsolve", "netgen-mesher", "numpy", "scipy", "manifold3d")
"""the installed packages whose version an answer depends on"""


def pairs(scene, states=None):
    """"case/body" -> (case, body): every load, every body that a limit
    names, with or without a load, and every body with a limit that a load
    reaches through joints; each case as the state of its loads has it."""
    declared = set()
    for case in {load.case for load in scene.loads} | set(scene.limits):
        view = core.in_case(scene, states, case)
        # a field loads every body, but only the bodies of a limit are judged; with no limit
        # at all each gets its pair (unknown, no limit), as a force on a body does
        declared |= {(case, on) for load in view.loads if load.case == case
                     for on in core.loaded(view, load) if load.on or case not in view.limits}
        declared |= {(case, body) for body in limited(view.limits.get(case, (0, ())))}
        declared |= {pair for pair in core.reached(view) if pair[0] == case}
        declared -= {pair for pair in declared  # a stiff block is carried, not judged
                     if pair[0] == case and core.block(view, case, pair[1])}
    named = {f"{case}/{body}": (case, body) for case, body in sorted(declared)}
    if len(named) < len(declared):
        raise ValueError('two pairs of case and body have one name: "/" in the names')
    return named


def run(scene, size_mm=None, base=None, workers=1, only=None, fields=None, states=None):
    """The report of the whole project, or of the pairs named in only; base is
    an earlier report. fields is {pair: entry} of the stress fields to keep up
    to date: it is changed in place, and a pair without its field is computed.
    states is {name: State}: a case is computed with the bodies installed in
    the state of its loads only."""
    if base:
        same_model(base, dict(model=scene.model))
    size_mm = core.MESH_MM if size_mm is None else size_mm
    asked_with = computed_with(size_mm)
    known = base.get("fingerprints", {}) if base else {}
    declared = pairs(scene, states)
    scenes = {case: core.in_case(scene, states, case) for case, _ in declared.values()}
    if only is not None:
        declared = {name: declared[name] for name in only}
    results, prints, carried, groups = {}, {}, [], {}
    for name, (case, body) in declared.items():
        prints[name] = fingerprint(scene, states, case, body, asked_with)
        if prints[name] and known.get(name) == prints[name] and (
                fields is None or fields.get(name, {}).get("fingerprint") == prints[name]):
            results[name] = base["results"][name]
            carried.append(name)
        else:  # the pairs that share a solution are computed by one worker
            key = case, tuple(core.together(scenes[case], body))
            groups.setdefault(key, []).append((name, case, body))
    for name, (answer, repeatable) in _computed(scenes, size_mm, list(groups.values()),
                                                workers, fields is not None).items():
        results[name] = answer
        if fields is not None:
            _keep(fields, name, answer, prints[name], size_mm)
        if not repeatable:
            prints[name] = None
    results = {name: results[name] for name in declared}
    return dict(model=scene.model, summary=summary(results, "status"), results=results,
                carried_over=carried, fingerprints=prints, tool=tool_hash())


def computed_with(size_mm):
    """What an answer depends on besides the scene."""
    return [tool_hash(), size_mm, *map(metadata.version, SOLVING)]


def _keep(fields, name, answer, asked, size_mm):
    """Put the field of a computed pair, if it has one, in place of the old."""
    fields.pop(name, None)
    field = answer.pop("field", None)
    if field:
        fields[name] = dict(
            field, fingerprint=asked, mesh_mm=size_mm,
            **{key: answer.get(key) for key in ("case", "body", "status", "limit_mpa", "at")},
            peak_mpa=answer.get("max_principal_mpa"),
            displacement_mm=answer.get("displacement_mm"))


def _computed(scenes, size_mm, groups, workers, keep):
    """{name: (answer, repeatable)} of every pair of the groups. With more than
    one worker the groups are computed in forked processes, and each calculation
    gets its share of the threads and of the memory; a group that has an unknown
    answer for lack of memory or time, which another run might not, is computed
    again alone, with all of them, once the others are done."""
    workers = max(1, min(workers, len(groups)))
    threads = max(1, min(core.THREADS, os.cpu_count() // workers))
    if workers == 1:
        done, started = [], time.monotonic()
        for group in groups:
            progress(len(done), len(groups), "solutions", 1, started)
            done.append(_answers(scenes, size_mm, group, threads, workers, keep)[0])
        if groups:
            progress(len(done), len(groups), "solutions", 1, started)
    else:
        try:
            run = forked(lambda index: _answers(scenes, size_mm, groups[index], threads,
                                                workers, keep),
                         range(len(groups)), workers=workers, what="solutions")
        except BrokenProcessPool as error:  # a worker was killed: the rest is computed alone
            run = error.done
        done = []
        for index, group in enumerate(groups):
            answers, again = run.get(index, (None, True))
            if again:
                why = ("lacked memory or time among the others" if index in run
                       else "was not finished: a worker was killed")
                print(f"agent3d: {group[0][0]} again alone: it {why}", file=sys.stderr, flush=True)
                answers = _answers(scenes, size_mm, group, core.THREADS, 1, keep)[0]
            done.append(answers)
    return {name: answer for answers in done for name, answer in answers.items()}


def _answers(scenes, size_mm, group, threads, workers, keep):
    """(the answers of the pairs of one group, computed once for all of them;
    whether one is unknown because of the machine, so that another run might
    answer)."""
    solved = {}
    answers = {name: _answer(scenes[case], case, body, size_mm, solved, threads, workers, keep)
               for name, case, body in group}
    return answers, any(answers[name][0]["status"] == core.UNKNOWN
                        and body in solved.get("chance", ()) for name, _, body in group)


def fingerprint(scene, states, case, body, computed_with):
    """The hash of what the answer of a pair is asked and computed with, in the
    scene as the state of its case has it; None when it cannot be said, so the
    pair is computed."""
    try:
        asked = [computed_with, core.question(core.in_case(scene, states, case), case, body)]
        text = json.dumps(asked, sort_keys=True, default=lambda value: value.tolist())
    except Exception:  # whatever is wrong with the pair, the check will say it
        return None
    return sha256(text.encode()).hexdigest()[:16]


def _answer(scene, case, body, size_mm, solved, threads, workers, keep):
    """The answer of one pair, and whether the same question gives it again.

    A pair that cannot be checked is unknown and does not stop the others.
    """
    try:
        answer = core.check(scene, case, body, size_mm, solved, threads, workers, keep)
        return answer, body not in solved.get("chance", ())
    except Refusal as refusal:  # the scene has no such body or load
        reason, repeatable = str(refusal), True
    except Exception as error:  # whatever the kernel or the solver raises
        traceback.print_exc()
        reason, repeatable = f"{type(error).__name__}: {error}", False
    return dict(model=scene.model, case=case, body=body, status=core.UNKNOWN,
                reason=reason), repeatable
