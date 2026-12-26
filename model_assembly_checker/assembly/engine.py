"""Move one rigid group and report every pair it meets.

The engine knows nothing about any project: it takes a scene, a state and an
operation, and answers with confirmed overlaps, pairs whose clearance is too
small and undecided pairs. Units: mm, mm³.

A pair is free when the gap in the model is at least the clearance the two
bodies need (see clearance.py); an overlap is always a blocker, whatever the
clearance says.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace
from math import isfinite

from model_assembly_checker.boxes import along, box_gap, peak_overlap, shifted, swept_box, validate_box
from . import clearance

BLOCKED = "blocked"
UNKNOWN = "unknown"
AT_RISK = "at_risk"
CLEAR = "clear"

# Where the evidence of a pair goes in the answer. A free pair leaves none.
WITNESS, RISK, UNRESOLVED, THREADED = EVIDENCE = (
    "witnesses", "risks", "unresolved", "threaded")
FREE = None

THREAD_REASON = ("threaded connection: the margin rule does not apply to it, "
                 "the screw cuts its own thread")


def evaluate(scene, state, group, operation, *, limit, probe=None):
    """Move one group along an operation and report every pair it meets.

    The answer keeps the model, the state, the operation and the limit, so
    that a result can never be read as belonging to another scene. An
    undecided pair is never a clearance, and a confirmed overlap of one pair
    does not hide another. The probe decides the pairs with a real solid; by
    default it is the CAD kernel (assembly.cad).
    """
    if not isfinite(limit) or limit < 0:
        raise ValueError("expected a nonnegative finite limit")
    moving, obstacles = _bodies(scene, state, group)
    if probe is None and any(part.shape is not None for part in moving + obstacles):
        probe = _cad_probe()

    found = {kind: [] for kind in EVIDENCE}
    not_judged = 0
    for index, step, offset, distance in _sweeps(operation):
        for part in _placed(moving, offset):
            for fixed in obstacles:
                kind, row = _judge(part, fixed, step, limit, probe, offset)
                if kind is FREE:
                    not_judged += "required_mm" not in row
                    continue
                row.update(step=index, axis=step.axis)
                if "offset_mm" in row:
                    # Only a confirmed pose has a place on the path.
                    row["path_mm"] = distance + row["offset_mm"]
                found[kind].append(row)

    result = (BLOCKED if found[WITNESS] else UNKNOWN if found[UNRESOLVED]
              else AT_RISK if found[RISK] else CLEAR)
    return dict(model=scene.model, state=state.name, group=list(group),
                operation=operation.name,
                steps=[dict(step=index, axis=step.axis, stroke=step.stroke, mode=step.mode)
                       for index, step in enumerate(operation.steps, start=1)],
                limit_mm3=limit, rule=clearance.RULE, result=result,
                **found, clearance_not_evaluated=not_judged)


def within_reach(scene, state, group, operation, touched):
    """True when one of the touched bodies is not free by its box alone.

    A pair whose boxes are far enough apart cannot change an answer, so an
    answer that names no touched body and reaches none still stands.
    """
    moving, obstacles = _bodies(scene, state, group)
    near = [part for part in obstacles if part.id in touched]
    return any(not _far(_pair(part, fixed, step))
               for _, step, offset, _ in _sweeps(operation)
               for part in _placed(moving, offset) for fixed in near)


def _bodies(scene, state, group):
    """The moving bodies and the obstacles of a state, boxes first."""
    parts = {}
    for part in scene.instances:
        if not part.id or part.id in parts:
            raise ValueError(f"missing or duplicate instance ID: {part.id!r}")
        validate_box(part.bounds)
        parts[part.id] = part
    unknown = [key for key in state.installed if key not in parts]
    if unknown:
        raise ValueError(f"state installs instances that the scene does not have: {unknown}")
    if len(set(state.installed)) != len(state.installed):
        raise ValueError("state installs an instance twice")
    _accounted(parts, state)
    if not group or len(set(group)) != len(group):
        raise ValueError(f"empty or ambiguous moving group: {group!r}")
    missing = [key for key in group if key not in state.installed]
    if missing:
        raise ValueError(f"moving group is not installed in this state: {missing}")
    obstacles = [parts[key] for key in state.installed
                 if key not in group and key not in state.excluded]
    obstacles.sort(key=lambda part: part.shape is not None)
    return [parts[key] for key in group], obstacles


def _accounted(parts, state):
    """Every body of the scene is in the state: installed, or absent with a reason.

    A body that is forgotten would otherwise be no obstacle at all.
    """
    for problem, keys in (
            ("neither installs nor names absent", parts.keys() - set(state.installed) - set(state.absent)),
            ("both installs and names absent", set(state.installed) & set(state.absent))):
        if keys:
            raise ValueError(f"state {state.name!r} {problem}: {sorted(keys)}")


def _sweeps(operation):
    """The steps to check: (number, step, where it starts, path so far).

    A shift only relocates the group: the way it passes is not checked.
    """
    if not operation.steps:
        raise ValueError("expected an operation with at least one step")
    if operation.steps[-1].mode == "shift":
        raise ValueError(f"operation {operation.name!r} ends with a shift: "
                         "nothing would be checked at its end")
    offset, distance = (0.0, 0.0, 0.0), 0.0
    for index, step in enumerate(operation.steps, start=1):
        if step.mode not in ("sweep", "shift"):
            raise ValueError("expected a sweep or a shift")
        if not isfinite(step.stroke) or step.stroke <= 0:
            raise ValueError("expected a positive finite stroke")
        way = along(step.axis, step.stroke)
        if step.mode == "sweep":
            yield index, step, offset, distance
        offset = tuple(a + b for a, b in zip(offset, way))
        distance += step.stroke


def _placed(moving, offset):
    """The moving bodies with their bounds at the start of a step."""
    return [replace(part, bounds=shifted(part.bounds, offset)) for part in moving]


def _cad_probe():
    try:
        from .cad import probe
    except ImportError as error:
        raise ValueError(f"a body with a CAD shape needs the extra [cad]: {error}")
    return probe


def _pair(part, fixed, step):
    """What the boxes and the materials say about a pair during one step."""
    sweep = swept_box(part.bounds, step.axis, step.stroke)
    gap = box_gap(sweep, fixed.bounds)[0]
    need, left, right = clearance.required((part.body, part.bounds),
                                           (fixed.body, fixed.bounds))
    return dict(gap=gap, need=need, left=left, right=right,
                missing=clearance.undecided(left, right),
                threaded=clearance.is_threaded(part.body, fixed.body))


def _far(pair):
    """True when the boxes alone say that the pair is free."""
    if pair["gap"] <= 0 or pair["missing"] or pair["threaded"]:
        return False
    return pair["need"] is None or pair["gap"] >= pair["need"]


def _judge(part, fixed, step, limit, probe, offset):
    """One pair during one step: (where its evidence goes, the evidence).

    The gap of a row is the distance between the boxes, which is no larger
    than the distance between the bodies; a row of the CAD kernel carries the
    measured gap instead.
    """
    pair = _pair(part, fixed, step)
    row = dict(moving=part.id, obstacle=fixed.id, gap_mm=pair["gap"])
    if pair["need"] is not None:
        row.update(required_mm=pair["need"], clearance=dict(
            rule=clearance.RULE, moving=pair["left"], obstacle=pair["right"]))
    if _far(pair):
        return FREE, row
    if part.shape is None and fixed.shape is None:
        # Both bodies are exactly their box: the overlap is arithmetic.
        peak, volume = peak_overlap(part.bounds, fixed.bounds, step.axis, step.stroke)
        if volume > limit:
            return WITNESS, dict(row, method="box_peak", offset_mm=peak, overlap_mm3=volume)
    elif pair["gap"] <= 0 or not (pair["missing"] or pair["threaded"]):
        # Apart, a thread or a pair without a known need asks the kernel nothing.
        try:
            evidence = probe(part, fixed, step.axis, step.stroke, limit, offset)
        except Exception as error:
            row.update(reason="CAD error", detail=str(error))
            return (UNRESOLVED if pair["gap"] <= 0 else RISK), row
        row.update(evidence)
        if "overlap_mm3" in evidence and "offset_mm" in evidence:
            return WITNESS, row
        if "reason" not in evidence:
            raise ValueError("a probe must return a reason or a witness")
        if "gap_mm" not in evidence and not pair["threaded"]:
            return UNRESOLVED, row
    return _margin(pair, row)


def _margin(pair, row):
    """A pair without a confirmed overlap: is its gap enough?"""
    if row.get("reason") == "no_pose_witness":
        # The passed space overlaps the obstacle and no pose tells: never free.
        return UNRESOLVED, row
    if pair["threaded"]:
        return THREADED, dict(row, reason=THREAD_REASON)
    if pair["missing"]:
        return UNRESOLVED, dict(row, reason=pair["missing"])
    if pair["need"] is None:
        # The model says nothing about these bodies: the geometry answered.
        return FREE, row
    return (FREE if row["gap_mm"] >= pair["need"] and row["gap_mm"] > 0 else RISK), row
