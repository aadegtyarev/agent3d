"""Every declared pair of case and body of a project, one after another.

With an earlier report only the pairs are computed whose question changed;
the other answers are carried over and named in the report.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import traceback
from hashlib import sha256
from importlib import metadata

from model_assembly_checker.answer import Refusal
from model_assembly_checker.part_key import tool_hash
from model_assembly_checker.report import same_model, summary
from . import core, fem

SOLVING = ("gmsh", "scikit-fem", "numpy", "scipy", "pyamg")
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


def run(scene, size_mm=None, base=None):
    """The report of the whole project; base is an earlier report."""
    if base:
        same_model(base, dict(model=scene.model))
    size_mm = fem.MESH_MM if size_mm is None else size_mm
    computed_with = [tool_hash(), size_mm, *map(metadata.version, SOLVING)]
    known = base.get("fingerprints", {}) if base else {}
    results, prints, carried, solved = {}, {}, [], {}
    for name, (case, body) in pairs(scene).items():
        prints[name] = _fingerprint(scene, case, body, computed_with)
        if prints[name] and known.get(name) == prints[name]:
            results[name] = base["results"][name]
            carried.append(name)
            continue
        results[name], repeatable = _answer(scene, case, body, size_mm, solved)
        if not repeatable:
            prints[name] = None
    return dict(model=scene.model, summary=summary(results, "status"), results=results,
                carried_over=carried, fingerprints=prints)


def _fingerprint(scene, case, body, computed_with):
    """The hash of what the answer of a pair is asked and computed with; None
    when it cannot be said, so the pair is computed."""
    try:
        asked = [computed_with, core.question(scene, case, body)]
        text = json.dumps(asked, sort_keys=True, default=lambda value: value.tolist())
    except Exception:  # whatever is wrong with the pair, the check will say it
        return None
    return sha256(text.encode()).hexdigest()[:16]


def _answer(scene, case, body, size_mm, solved):
    """The answer of one pair, and whether the same question gives it again.

    A pair that cannot be checked is unknown and does not stop the others.
    """
    try:
        return core.check(scene, case, body, size_mm, solved), True
    except Refusal as refusal:  # the scene has no such body or load
        reason, repeatable = str(refusal), True
    except Exception as error:  # gmsh raises a bare Exception
        traceback.print_exc()
        reason, repeatable = f"{type(error).__name__}: {error}", False
    return dict(model=scene.model, case=case, body=body, status=core.UNKNOWN,
                reason=reason), repeatable
