"""Move one rigid group and report every pair it meets.

The engine knows nothing about any project: it takes a scene, a state and an
operation, and answers with confirmed overlaps, pairs whose clearance is too
small and undecided pairs. Units: mm, mm³.

A pair is free when the gap in the model is at least the clearance the two
bodies need (see clearance.py); an overlap is always a blocker, whatever the
clearance says.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace
from itertools import combinations
from math import dist, isfinite, prod

import build123d

from agent3d import wires
from agent3d.boxes import AXES, along, box_gap, middle, nearest_axis, opposite, peak_overlap, shifted, swept_box, unit
from agent3d.project import state_problem
from agent3d.scene import in_state, TOUCH
from agent3d.screws import THREAD
from . import clearance, frame, mated
from .knots import units

BLOCKED = "blocked"
UNKNOWN = "unknown"
AT_RISK = "at_risk"
CLEAR = "clear"

# Where the evidence of a pair goes in the answer. A free pair leaves none.
# The last two, like a thread, change no verdict; they are said only when found.
WITNESS, RISK, UNRESOLVED, THREADED, SEATS, MATED = EVIDENCE = (
    "witnesses", "risks", "unresolved", "threaded", "seats", "mated")
FREE = None

THREAD_REASON = ("threaded connection: the margin rule does not apply to it, "
                 "the screw cuts its own thread")

SHOWN_MM = 0.005
"""a gap written as the answer shows it, to two places, is the gap accepted"""


def evaluate(scene, state, group, operation, *, limit, probe=None):
    """Move one group along an operation and report every pair it meets.

    The scene, the state and the group are those project.read() has checked.

    The answer keeps the model, the state, the operation and the limit, so
    that a result can never be read as belonging to another scene. An
    undecided pair is never a clearance, and a confirmed overlap of one pair
    does not hide another. The probe decides the pairs with a real solid; by
    default it is the CAD kernel (probe.py).
    """
    if not isfinite(limit) or limit < 0:
        raise ValueError("expected a nonnegative finite limit")
    state, group, unseen = wires.follow(scene, state, group)
    moving, obstacles = _bodies(scene, state, group)
    if probe is None and any(part.shape is not None for part in moving + obstacles):
        probe = _cad_probe()

    touching = {frozenset((p.part, p.to)): f"{p.kind}: {p.why}"
                for p in scene.pairs if p.kind in TOUCH}
    if operation.turns:
        found, not_judged, gaps = _turning().walk(moving, obstacles, operation, limit, probe)
        risks = found[RISK]  # of bodies that touch by design no clearance is asked
        found[RISK] = [row for row in risks
                       if frozenset((row["moving"], row["obstacle"])) not in touching]
        not_judged += len(risks) - len(found[RISK])
    else:
        mates = _mates(scene, state, group)
        tilted = _tilted(operation)
        if tilted:
            moving, obstacles = (frame.turned(parts, tilted) for parts in (moving, obstacles))
            walked = replace(operation, steps=(replace(operation.steps[0],
                                                       axis=nearest_axis(tilted)),))
        found, not_judged = _walk(moving, obstacles, walked if tilted else operation,
                                  limit, probe, mates, touching, lambda index, one, other:
                                  unscrews(scene, one, other, operation.steps[index - 1].axis))
        if tilted:
            for row in (row for rows in found.values() for row in rows):
                row["axis"] = tilted
                if "at" in row:
                    row["at"] = frame.back(row["at"], tilted)
        gaps = None
    found = {kind: rows for kind, rows in found.items() if rows or kind not in (SEATS, MATED)}
    found[RISK], accepted = accept(scene, found[RISK])
    if accepted:
        found["accepted"] = accepted

    result = (BLOCKED if found[WITNESS] else UNKNOWN if found[UNRESOLVED]
              else AT_RISK if found[RISK] else CLEAR)
    return dict(model=scene.model, state=state.name, group=list(group),
                operation=operation.name,
                steps=[_said(index, step) for index, step in enumerate(operation.steps, start=1)],
                limit_mm3=limit, rule=clearance.RULE, result=result,
                **found, **({} if gaps is None else {"gaps": gaps}),
                **({"wires_not_seen": unseen} if unseen else {}),
                clearance_not_evaluated=not_judged)


def _tilted(operation):
    """The direction of a path of one straight move that is no signed axis, or None."""
    axis = operation.steps[0].axis if len(operation.steps) == 1 else None
    return None if axis in AXES else axis


def accept(scene, rows):
    """(the rows still at risk, those the project takes as they are): a gap of
    an accepted Pair that is no smaller than the one it accepted."""
    limits = {frozenset((p.part, p.to)): p for p in scene.pairs if p.kind == "accepted"}
    left, taken = [], []
    for row in rows:
        pair = limits.get(frozenset((row["moving"], row["obstacle"])))
        if (pair and "gap_mm" in row and row.get("reason") in (None, "no_overlap")
                and row["gap_mm"] >= pair.gap_mm - SHOWN_MM):
            taken.append(dict(row, why=pair.why, accepted_mm=pair.gap_mm))
        else:
            left.append(row)
    return left, taken


def accepted_pairs(records):
    """The gaps the project takes as they are, one row per pair, apart from the
    problems: the smallest gap met and why it is accepted."""
    found = {}
    for name, record in records.items():
        for row in record.get("accepted", ()):
            bodies = tuple(sorted((row["moving"], row["obstacle"])))
            if bodies not in found or row["gap_mm"] < found[bodies]["gap_mm"]:
                found[bodies] = dict(request=name, bodies=list(bodies),
                                     gap_mm=round(row["gap_mm"], 3),
                                     accepted_mm=row["accepted_mm"], why=row["why"])
    return {"accepted": list(found.values())} if found else {}


def _said(index, step):
    """A step as the answer repeats it."""
    said = dict(step=index, axis=step.axis, stroke=step.stroke, mode=step.mode)
    if step.angle_deg:
        said.update(angle_deg=step.angle_deg, about=list(step.about), turn_axis=step.turn_axis)
    return said


def _mates(scene, state, group):
    """{pair: why} of the mated pairs that the move may open. A screw's thread
    holds, unless the screw alone moves."""
    parts = {part.id: part for part in scene.instances}
    records = {frozenset((screw.id, screw.into)): screw.id for screw in scene.screws}
    found = {}
    for pair, why in state.mated.items():
        pair = frozenset(pair)
        threads = ({records[pair]} if pair in records else
                   {key for key in pair if key in parts and parts[key].body
                    and parts[key].body.thread})
        if not threads or threads & set(group) and _one_piece(scene, group, threads):
            found[pair] = why
    return found


def _one_piece(scene, group, threads):
    """Is the group a screw and no more than what is glued to it? Glued to what
    it passes through, it cannot turn."""
    held = {part for screw in scene.screws if screw.id in threads for part in screw.through}
    return len(set(units(list(group), scene.pairs).values())) == 1 and not held & set(group)


def unscrews(scene, one, other, axis):
    """The ID of the screw that moving `one` along axis turns out of its thread
    in `other`, or `other` turning off it; else None."""
    way = unit(axis)
    return next((screw.id for screw in scene.screws
                 for pair, away in (((screw.id, screw.into), opposite(screw.axis)),
                                    ((screw.into, screw.id), screw.axis))
                 if pair == (one, other) and dist(way, unit(away)) < 1e-6), None)


def _walk(moving, obstacles, operation, limit, probe, mates, by_design, turns_out):
    """(evidence, pairs not judged) along a path of straight steps."""
    found = {kind: [] for kind in EVIDENCE}
    not_judged = 0
    for index, step, offset, distance in _sweeps(operation):
        for drawn, part in zip(moving, _placed(moving, offset)):
            for fixed in obstacles:
                pair = frozenset((part.id, fixed.id))
                why, touch = mates.get(pair), by_design.get(pair)
                if why or touch:
                    # mated says an overlap is meant, a Pair that they touch: a
                    # pair that shares nothing is not the one, one that does not
                    # the other.
                    overlaps = "overlap_mm3" in (overlap_at_rest(drawn, fixed, 0.0) or {})
                    why = why if overlaps else touch
                if why:
                    kind, row = _mate(drawn, part, fixed, step, limit, offset, why,
                                      turns_out(index, part.id, fixed.id))
                    not_judged += 1  # no clearance applies to it
                else:
                    kind, row = _judge(part, fixed, step, limit, probe, offset)
                    if kind is RISK and not distance:  # nothing has moved yet
                        kind, row = _leaving(part, fixed, step, limit, probe, row)
                    not_judged += kind is FREE and "required_mm" not in row
                    if kind is RISK:
                        row.update(narrowest(part, fixed, step, offset, row))
                if kind is FREE:
                    continue
                row.update(step=index, axis=step.axis)
                if "offset_mm" in row:
                    # Only a confirmed pose has a place on the path.
                    row["path_mm"] = distance + row["offset_mm"]
                found[kind].append(row)
    return found, not_judged


def narrowest(part, fixed, step, offset, row):
    """{"at": [x, y, z]} of a short gap: the middle of its narrowest place on the
    step; {} when no gap was measured. part has its bounds at the start of the
    step and offset is how far that is from where it is drawn."""
    if "required_mm" not in row or "detail" in row:
        return {}
    travelled = row.get("after_mm", 0.0)  # of a seat: what is left of the step
    way = along(step.axis, travelled)
    part = replace(part, bounds=shifted(part.bounds, way))
    stroke = step.stroke - travelled
    if part.shape is None and fixed.shape is None:
        return dict(at=middle(swept_box(part.bounds, step.axis, stroke), fixed.bounds))
    from .probe import narrow_point
    return dict(at=narrow_point(part, fixed, step.axis, stroke,
                                 tuple(o + w for o, w in zip(offset, way)), row["gap_mm"]))


def _mate(drawn, part, fixed, step, limit, offset, why, turns):
    """A mated pair during one step: no clearance applies to it (mated.py)."""
    pair = _pair(part, fixed, step)
    if pair["gap"] > 0:
        return FREE, _row(part, fixed, pair, pair["gap"])
    kind, said = mated.judge(drawn, fixed, step, offset, limit, turns)
    return kind, dict(moving=part.id, obstacle=fixed.id, gap_mm=0.0, why=why, **said)


def _leaving(part, fixed, step, limit, probe, row):
    """A pair at risk that only touches where it stands is a seat the move may
    leave: it is measured over the rest of the step after 1, 2, 3 and 4 halves
    of the required clearance of travel. No gap may be short (_short) and the
    last one is free. Else the row is the smallest of those that fail.
    """
    need = row.get("required_mm", 0.0)
    if not (0 < 2 * need < step.stroke) or "detail" in row or not _touching(part, fixed):
        return RISK, row
    travels = [halves * need / 2 for halves in (1, 2, 3, 4)]
    after = []
    for travel in travels:
        kind, said = _after(part, fixed, step, limit, probe, travel)
        if kind is WITNESS:
            return kind, said
        after.append((kind, said))
    if any(kind is UNRESOLVED or "detail" in said for kind, said in after):
        return RISK, row
    short = _short(part, fixed, step.axis, need, travels, [said for _, said in after])
    kind, last = after[-1]
    if kind is not FREE:
        short.append(last)
    return (RISK, min(short, key=lambda said: said["gap_mm"])) if short else (SEATS, last)


def _short(part, fixed, axis, need, travels, rows):
    """The rows before the last one whose gap does not grow as off a seat alone.

    Off a seat the gap grows in proportion to the travel, at the rate of its
    first moment: the exact distance after need / 20, where only what is nearer
    than that disturbs it. The four gaps count into the rate too: what is flush
    or nearer holds the first moment back and would leave no rate to compare
    with. Each gap is the required clearance or 0.9 of its part of the travel.
    """
    slack, first = _slack(part, fixed), _distance(part, fixed, axis, need / 20)
    # The measured gap had the slack of the triangles taken off; none is added to a touch.
    gaps = [row["gap_mm"] and row["gap_mm"] + slack for row in rows]
    # From a touch the gap is no more than the travel; a box distance with the slack can be.
    rate = min(1.0, max(first / (need / 20),
                        *(gap / travel for gap, travel in zip(gaps, travels))))
    return [row for row, gap, travel in zip(rows[:-1], gaps, travels)
            if gap < min(need, 0.9 * rate * travel) - 1e-9]


def _distance(part, fixed, axis, travel):
    """The distance of the two, exact, after this travel of the part."""
    if part.shape is None and fixed.shape is None:
        return box_gap(shifted(part.bounds, along(axis, travel)), fixed.bounds)
    from .probe import distance
    return distance(part, fixed, axis, travel)


def _slack(part, fixed):
    """How far the triangles of the two may lie from them."""
    if part.shape is None and fixed.shape is None:
        return 0.0
    from .probe import slack
    return slack(part, fixed)


def _after(part, fixed, step, limit, probe, travel):
    """The pair over the rest of the step, after this travel."""
    way = along(step.axis, travel)
    kind, row = _judge(replace(part, bounds=shifted(part.bounds, way)), fixed,
                       replace(step, stroke=step.stroke - travel), limit, probe, way)
    if "offset_mm" in row:
        row["offset_mm"] += travel
    return kind, dict(row, after_mm=travel)


def _touching(part, fixed):
    """Do the two touch where they are drawn, without sharing any volume (also
    none within limit_mm3)? Not known: no."""
    try:
        if part.shape is None and fixed.shape is None:
            apart = box_gap(part.bounds, fixed.bounds) > 1e-6
        else:
            from .probe import touching
            apart = not touching(part, fixed)
    except Exception:
        return False
    return not apart and overlap_at_rest(part, fixed, 0.0) is None


def assembled(scene, state, *, limit=0.0):
    """Do the bodies of a state overlap where they stand?

    Only an overlap is judged: bodies of an assembly are meant to touch, so
    the margin is not applied. An excluded body is not judged; a mated pair is
    not either, and its overlap is shown.
    """
    why = {frozenset(pair): reason for pair, reason in state.mated.items()}
    declared = {frozenset((p.part, p.to)): p for p in scene.pairs
                if p.kind in ("glued", "slides", "snaps")}
    parts = [part for part in in_state(scene, state).instances
             if part.id in state.installed and part.id not in state.excluded]
    problem = state_problem(scene, state)
    found = {WITNESS: [], UNRESOLVED: [dict(bodies=[], reason=problem)] if problem else [],
             "mated": []}
    for first, second in combinations(parts, 2):
        evidence = overlap_at_rest(first, second, limit)
        if evidence:
            row = dict(bodies=[first.id, second.id], **evidence)
            reason = why.get(frozenset(row["bodies"]))
            pair = declared.get(frozenset(row["bodies"]))
            meant = (pair.kind, pair.why) if pair else (
                ("mated", reason) if reason not in (None, THREAD) else None)
            if meant and "overlap_mm3" in evidence:  # a declaration never hides a depth
                from .probe import rest_depth
                row.update(declared=meant[0], why=meant[1],
                           depth_mm=rest_depth(first, second))
            if reason is not None:
                found["mated"].append(dict(row, why=reason))
            else:
                found[WITNESS if "overlap_mm3" in evidence else UNRESOLVED].append(row)
    result = BLOCKED if found[WITNESS] else UNKNOWN if found[UNRESOLVED] else CLEAR
    return dict(model=scene.model, state=state.name, limit_mm3=limit, result=result,
                bodies=len(parts), **found, excluded=dict(state.excluded))


def overlap_at_rest(first, second, limit):
    """The evidence of an overlap of two bodies at rest, or None."""
    a, b = first.bounds, second.bounds
    sides = [min(a[i + 1], b[i + 1]) - max(a[i], b[i]) for i in (0, 2, 4)]
    if min(sides) < 1e-6:  # they touch; asked first: trimming a wire keeps its bounds
        return None
    first, second = wires.clear_of_ends(first, second)
    if first is None or second is None:  # a wire all inside its connector
        return None
    if first.shape is None and second.shape is None:
        volume = prod(sides)
        return (dict(method="box", overlap_mm3=volume, at=middle(a, b))
                if volume > limit else None)
    try:
        from .probe import overlap
        return overlap(first, second, limit)
    except Exception as error:
        return dict(reason="CAD error", detail=str(error))


CLEARS_MM, CLEARS_STEP_MM = 2.0, 0.1
"""a body that a shift up to the former frees of its partner is only drawn a
little off; the latter is how finely that shift is told"""


def clears(first, second, limit):
    """{axis, mm}: the smallest shift of the first body, along one of the six
    axis directions and by up to CLEARS_MM, after which it overlaps the second
    by no more than the limit; None when none does (a press fit overlaps on both
    sides). The smallest shift is found in steps of CLEARS_STEP_MM."""
    size = lambda part: prod(part.bounds[i + 1] - part.bounds[i] for i in (0, 2, 4))
    flip = size(second) < size(first)  # the smaller body is the cheaper to move: the other way
    if flip:
        first, second = second, first

    def free(axis, n):
        way = along(axis, n * CLEARS_STEP_MM)
        moved = replace(first, bounds=shifted(first.bounds, way), shape=first.shape and
                        first.shape.moved(build123d.Location(way)))
        return overlap_at_rest(moved, second, limit) is None

    def shifts(axis):
        """The shifts, nearest first, that the triangles do not surely overlap in:
        only these are worth the solids."""
        ways = [along(axis, n * CLEARS_STEP_MM) for n in range(1, round(CLEARS_MM / CLEARS_STEP_MM) + 1)]
        from .probe import shared_at
        for n, (volume, _, inexact) in enumerate(shared_at(first, second, ways), start=1):
            if volume - 4 * inexact <= limit:
                yield n
    found = [(n, axis) for axis in AXES if (n := next((n for n in shifts(axis) if free(axis, n)), None))]
    if not found:
        return None
    n, axis = min(found)
    return dict(axis=opposite(axis) if flip else axis, mm=round(n * CLEARS_STEP_MM, 1))


REACH_MM = 5.0
"""obstacles this near to a way are walked by challenge, and may get a fault"""


def bad_pairs(record):
    """(result, bodies, row) of every bad pair of an answer, each by its worst
    evidence, the worst first: overlaps by their volume, then what is unknown,
    then gaps from the smallest. A thread is no problem: it changes no verdict."""
    found = {}
    for kind, result in ((WITNESS, BLOCKED), (UNRESOLVED, UNKNOWN), (RISK, AT_RISK)):
        for row in sorted(record.get(kind) or (), key=lambda row: (
                -row.get("overlap_mm3", 0), row.get("gap_mm", 0))):
            bodies = list(row["bodies"] if "bodies" in row else (row["moving"], row["obstacle"]))
            found.setdefault(tuple(bodies), (result, bodies, row))
    return list(found.values())


def what_is_wrong(row):
    """A row of evidence in short: the overlap, the reason or the two gaps."""
    knot = {"knot": row["knot"]} if "knot" in row else {}
    for keys in (("overlap_mm3", "at"), ("reason", "new_mm3", "at"),
                 ("gap_mm", "required_mm", "after_mm", "at")):
        if keys[0] in row and row[keys[0]] != "no_overlap":
            return {**knot, **{key: row[key] for key in keys if key in row}}
    return knot


def comparable(scene, states, request):
    """Is there a pair near enough for a second calculation to compare: bodies
    whose boxes meet where they stand, or an obstacle within reach of a way."""
    state = states[request["state"]]
    if "wire" in request or "apart" in request:
        return False
    if "paths" not in request:
        parts = [part for part in in_state(scene, state).instances
                 if part.id in state.installed and part.id not in state.excluded]
        mated = set(map(frozenset, state.mated))
        return any(box_gap(one.bounds, other.bounds) <= 0
                   and frozenset((one.id, other.id)) not in mated
                   for one, other in combinations(parts, 2))
    moving, obstacles = _bodies(request.get("scene", scene), state, request["group"])
    return any(box_gap(swept_box(part.bounds, step.axis, step.stroke), fixed.bounds) <= REACH_MM
               for operation in request["paths"] if not operation.turns
               for _, step, offset, _ in _sweeps(operation)
               for part in _placed(moving, offset) for fixed in obstacles)


def within_reach(scene, state, group, operation, touched):
    """True when one of the touched bodies is not free by its box alone.

    A pair whose boxes are far enough apart cannot change an answer, so an
    answer that names no touched body and reaches none still stands.
    """
    moving, obstacles = _bodies(scene, state, group)
    near = [part for part in obstacles if part.id in touched]
    if operation.turns:
        return _turning().within_reach(moving, near, operation)
    return any(not _far(_pair(part, fixed, step))
               for _, step, offset, _ in _sweeps(operation)
               for part in _placed(moving, offset) for fixed in near)


def _bodies(scene, state, group):
    """The moving bodies and the obstacles of a state, boxes first."""
    parts = {part.id: part for part in in_state(scene, state).instances}
    obstacles = [parts[key] for key in state.installed
                 if key not in group and key not in state.excluded]
    obstacles.sort(key=lambda part: part.shape is not None)
    return [parts[key] for key in group], obstacles


def _sweeps(operation):
    """The steps to check: (number, step, where it starts, path so far).

    A shift only relocates the group: the way it passes is not checked.
    """
    wrong = operation.problem()
    if wrong:
        raise ValueError(wrong[1])
    offset, distance = (0.0, 0.0, 0.0), 0.0
    for index, step in enumerate(operation.steps, start=1):
        way = along(step.axis, step.stroke)
        if step.mode == "sweep":
            yield index, step, offset, distance
        offset = tuple(a + b for a, b in zip(offset, way))
        distance += step.stroke


def _placed(moving, offset):
    """The moving bodies with their bounds at the start of a step."""
    return [replace(part, bounds=shifted(part.bounds, offset)) for part in moving]


def _turning():
    from . import turning
    return turning


def _cad_probe():
    from .probe import probe
    return probe


def _pair(part, fixed, step):
    """What the boxes and the materials say about a pair during one step."""
    sweep = swept_box(part.bounds, step.axis, step.stroke)
    return dict(gap=box_gap(sweep, fixed.bounds), **_needs(part, fixed))


def _needs(part, fixed):
    """What the materials say about a pair, however it moves."""
    need, left, right = clearance.required(
        (part.body, part.bounds), (fixed.body, fixed.bounds),
        clearance.declared_base(part.id, part.body, fixed.id, fixed.body))
    return dict(need=need, left=left, right=right,
                missing=clearance.undecided(left, right),
                threaded=clearance.is_threaded(part.body, fixed.body))


def _far(pair):
    """True when the boxes alone say that the pair is free."""
    if pair["gap"] <= 0 or pair["missing"] or pair["threaded"]:
        return False
    return pair["need"] is None or pair["gap"] >= pair["need"]


def _judge(part, fixed, step, limit, probe, offset, pair=None):
    """One pair during one step: (where its evidence goes, the evidence).

    The gap of a row is the distance between the boxes, which is no larger
    than the distance between the bodies; a row of the CAD kernel carries the
    measured gap instead.
    """
    pair = pair or _pair(part, fixed, step)
    row = _row(part, fixed, pair, pair["gap"])
    if _far(pair):
        return FREE, row
    if part.shape is None and fixed.shape is None:
        # Both bodies are exactly their box: the overlap is arithmetic.
        peak, volume = peak_overlap(part.bounds, fixed.bounds, step.axis, step.stroke)
        if volume > limit:
            there = shifted(part.bounds, along(step.axis, peak))
            return WITNESS, dict(row, method="box_peak", offset_mm=peak, overlap_mm3=volume,
                                 at=middle(there, fixed.bounds))
    elif pair["gap"] <= 0 or not (pair["missing"] or pair["threaded"]):
        # Apart, a thread or a pair without a known need asks the kernel nothing.
        try:
            evidence = probe(part, fixed, step.axis, step.stroke, limit, offset)
        except Exception as error:
            row.update(reason="CAD error", detail=str(error))
            return (UNRESOLVED if pair["gap"] <= 0 else RISK), row
        row.update(evidence)
        if "overlap_mm3" in evidence:
            return WITNESS, row
    return _margin(pair, row)


def _row(part, fixed, pair, gap_mm):
    row = dict(moving=part.id, obstacle=fixed.id, gap_mm=gap_mm)
    if pair["need"] is not None:
        row.update(required_mm=pair["need"], clearance=dict(
            rule=clearance.RULE, moving=pair["left"], obstacle=pair["right"]))
    return row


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
