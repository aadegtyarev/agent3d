"""Doubt the `clear` and `at_risk` answers of a project before anything is printed.

A second calculation: the exact solids are placed along the free path and
intersected. It has its own obstacles, steps and box arithmetic, so a mistake in
those of the check does not pass unseen; common to both are cad.bounds, cad.box
and the CAD kernel. Then faults are planted: an obstacle is moved into the way,
and the ordinary check must notice the pair. Only overlaps are doubted, not the
gaps, the margin or how a screw sits.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace
from itertools import combinations
from math import ceil

import numpy as np

from nanocct.BRepAlgoAPI import BRepAlgoAPI_Common
from nanocct.BRepGProp import BRepGProp
from nanocct.GProp import GProp_GProps
from nanocct.NCollection import NCollection_List
from nanocct.TopoDS import TopoDS_Shape

from agent3d import cad, wires
from agent3d.forking import forked
from agent3d.scene import in_state
from . import engine, runner

STEP_MM = 0.5
"""the step between two poses of one pair"""
POSES_MAX = 100
"""a longer way of one pair is walked with a longer step"""
REACH_MM = engine.REACH_MM
FAULT_MOVES_MM = (0.2, 1.0, 2.5, 5.0)
"""how far an obstacle is moved into the way, the shortest first"""
FAULTS = 3
"""faults planted on one path, on the nearest obstacles"""
PAD_MM = 0.2
"""added to the box of a face, so that it surely holds the face"""
NOISE_MM3 = 1e-6
"""the volume the kernel may find between bodies that only touch"""
AXES = "+Z", "+Y", "-Y", "+X", "-X", "-Z"

CHALLENGED = (engine.CLEAR, engine.AT_RISK)


def challenge(scene, states, requests, **options):
    """Challenge the requests: what was done for each and what was found. A
    request with nothing to compare is not challenged."""
    done = forked(lambda name: _request(scene, states, requests[name]), sorted(requests),
                  what="requests challenged", **options) if requests else {}
    found = {kind: [dict(request=name, **row) for name, one in done.items()
                    for row in one.pop(kind, ())]
             for kind in ("disagreements", "missed_faults", "not_verified")}
    skipped = {name: _why_not(one) for name, one in done.items()
               if not (one.get("poses") or one.get("faults"))}
    return dict(challenged={name: one for name, one in done.items() if name not in skipped},
                not_challenged=skipped, **found)


def _why_not(one):
    if "poses" not in one:
        return f"the answer is {one['result']}"
    if one.get("turning"):
        return "no pose was compared: a path with a turning step is not challenged"
    return f"no pose was compared: nothing within {REACH_MM:g} mm, or see not_verified"


def never_installed(scene, states):
    """The bodies that no state holds: nothing is ever checked against them."""
    installed = {key for state in states.values() for key in state.installed}
    return sorted({part.id for part in scene.instances} - installed)


def not_checked(scene, states, requests):
    """What no answer of the project covers. None of this is an error."""
    ids = {part.id for part in scene.instances}
    moved = {key for request in requests.values() for key in request.get("group", ())}
    moved |= {request["screw"][0].id for request in requests.values() if "screw" in request}
    shifts = {name: [path.name for path in request["paths"]
                     if any(step.mode == "shift" for step in path.steps)]
              for name, request in requests.items() if "paths" in request}
    turned = {name: [path.name for path in request["paths"] if path.turns]
              for name, request in requests.items() if "paths" in request}
    excluded = (((body, why), name) for name, state in states.items()
                for body, why in state.excluded.items())
    mated = (((tuple(sorted(pair)), why), name) for name, state in states.items()
             for pair, why in state.mated.items())
    return dict(
        never_moved=sorted(ids - moved), never_installed=never_installed(scene, states),
        shifted={name: paths for name, paths in shifts.items() if paths},
        turning={name: paths for name, paths in turned.items() if paths},
        excluded=[dict(body=body, why=why, states=names)
                  for (body, why), names in _grouped(excluded)],
        mated=[dict(bodies=list(pair), why=why, states=names)
               for (pair, why), names in _grouped(mated)])


def _grouped(rows):
    """(key, every value of it) of (key, value) rows."""
    found = {}
    for key, value in rows:
        found.setdefault(key, []).append(value)
    return found.items()


def _request(scene, states, request):
    """In a worker: the ordinary answer first, then the doubt about it."""
    record = runner.answer(scene, states, request)
    if record["result"] not in CHALLENGED:
        return dict(result=record["result"])
    out = dict(result=record["result"], poses=0, step_mm=0.0, faults=0, faults_skipped=[],
               disagreements=[], missed_faults=[], not_verified=[])
    state = states[request["state"]]
    scene = in_state(request.get("scene", scene), state)
    if "paths" not in request:
        _at_rest(scene, state, out)
        return out
    for path, operation in zip(record["paths"], request["paths"]):
        if operation.turns:
            out["turning"] = True
        elif path["result"] in CHALLENGED:
            nearest = _along(scene, state, request, operation, out)
            _plant(scene, state, request, operation, nearest, out)
    return out


def _at_rest(scene, state, out):
    """Every pair of a state whose boxes meet, by the solids alone."""
    mated = set(map(frozenset, state.mated))
    parts = [part for part in scene.instances
             if part.id in state.installed and part.id not in state.excluded]
    for one, other in combinations(parts, 2):
        if frozenset((one.id, other.id)) in mated or _box_gap(one.bounds, other.bounds) > 0:
            continue
        pair = dict(moving=one.id, obstacle=other.id)
        one, other = wires.clear_of_ends(one, other)
        if one is None or other is None:
            continue
        try:
            out["poses"] += 1
            volume = _common(_solid(one), _solid(other))
        except Exception as error:
            out["not_verified"].append(dict(pair, detail=str(error)))
            continue
        if volume > NOISE_MM3:
            out["disagreements"].append(dict(pair, overlap_mm3=volume))


def _bodies(scene, state, group):
    """The moving bodies and the obstacles; not taken from the engine."""
    state, group, _ = wires.follow(scene, state, group)
    return ([part for part in scene.instances if part.id in group],
            [part for part in scene.instances if part.id in state.installed
             and part.id not in group and part.id not in state.excluded])


def _sweeps(operation):
    """(number, step, where it starts) of every step whose way is looked at."""
    at = (0.0, 0.0, 0.0)
    for index, step in enumerate(operation.steps, start=1):
        if step.mode == "sweep":
            yield index, step, at
        at = tuple(np.add(at, _along_axis(step.axis, step.stroke)))


def _along(scene, state, request, operation, out):
    """Walk every near pair of one path; return how near each one comes."""
    moving, obstacles = _bodies(scene, state, request["group"])
    nearest = []
    mated = set(map(frozenset, state.mated))
    for index, step, offset in _sweeps(operation):
        for part in moving:
            for fixed in obstacles:
                if frozenset((part.id, fixed.id)) in mated:
                    continue  # they overlap by design, as at rest
                row = dict(operation=operation.name, step=index,
                           moving=part.id, obstacle=fixed.id)
                try:
                    near = _walk(part, fixed, step, offset, request["limit_mm3"], row, out)
                except Exception as error:
                    out["not_verified"].append(dict(row, detail=str(error)))
                    continue
                # Two boxes are arithmetic: a fault there proves nothing.
                if near and (part.shape is not None or fixed.shape is not None):
                    nearest.append(dict(near, part=part, fixed=fixed, row=row,
                                        limit=request["limit_mm3"]))
    return nearest


def _walk(part, fixed, step, offset, limit, row, out):
    """Place the moving solid along one step against one obstacle. An overlap
    goes to the disagreements; the answer is the nearest pose, or None."""
    start = _shifted(part.bounds, offset)
    swept = _swept_box(start, step.axis, step.stroke)
    if _box_gap(swept, fixed.bounds) > REACH_MM:
        return None
    local = _cut(_solid(fixed), swept)
    if local is None:
        return None
    first, last = _window(start, cad.bounds(local), step)
    count = ceil((last - first) / max(STEP_MM, (last - first) / POSES_MAX))
    out["step_mm"] = round(max(out["step_mm"], (last - first) / max(count, 1)), 3)
    body = _solid(part)
    faces, others = _face_boxes(body), _face_boxes(local)
    best, clear = None, False
    for distance in [first + (last - first) * k / count for k in range(count)] + [last]:
        way = tuple(np.add(offset, _along_axis(step.axis, distance)))
        gap = _gaps(faces + np.repeat(way, 2), others).min()
        out["poses"] += 1
        # While no faces can meet, one is inside the other or not all the way:
        # the kernel is asked once.
        if gap == 0 or not clear:
            volume = (0.0 if _box_gap(_shifted(part.bounds, way), fixed.bounds) > 0
                      else _common(_moved(body, way), local))
            if volume > max(limit, NOISE_MM3):
                out["disagreements"].append(dict(row, offset_mm=distance, overlap_mm3=volume))
                return None
        clear = gap > 0
        # Of equally near poses, the one in the middle of the way is kept.
        key = gap, abs(distance - (first + last) / 2)
        if best is None or key < best["key"]:
            best = dict(key=key, way=way, body=body, local=local)
    return best


def _cut(shape, swept):
    """The part of an obstacle near the way, or None: the same answers, and
    the kernel is many times faster on it."""
    x0, x1, y0, y1, z0, z1 = swept
    region = cad.box(x0 - REACH_MM, x1 + REACH_MM, y0 - REACH_MM, y1 + REACH_MM,
                     z0 - REACH_MM, z1 + REACH_MM)
    solids = [solid for one in shape.solids() for solid in cad.cad.Compound(
        _boolean(one, region).Shape()).solids()]
    return cad.cad.Compound(solids) if solids else None


def _window(start, fixed, step):
    """The distances along the step where the two come within reach; never
    empty for a part cut near the way."""
    if not isinstance(step.axis, str):  # tilted: the whole way is walked
        return 0.0, step.stroke
    index, sign = 2 * "XYZ".index(step.axis[1]), 1 if step.axis[0] == "+" else -1
    low, high = start[index], start[index + 1]
    near, far = fixed[index] - REACH_MM, fixed[index + 1] + REACH_MM
    first, last = (near - high, far - low) if sign > 0 else (low - far, high - near)
    return max(first, 0.0), min(last, step.stroke)


def _face_boxes(shape):
    return np.array([cad.bounds(face) for face in shape.faces()]) + [-PAD_MM, PAD_MM] * 3


def _gaps(first, second):
    """The distance between every two boxes of two lists."""
    a, b = first[:, None, :], second[None, :, :]
    apart = np.maximum(a[..., 0::2] - b[..., 1::2], b[..., 0::2] - a[..., 1::2])
    return np.linalg.norm(np.maximum(apart, 0.0), axis=2)


def _plant(scene, state, request, operation, nearest, out):
    """Move the nearest obstacles into the way; the check must name the pair
    among its witnesses."""
    planted, skipped = set(), set()
    for near in sorted(nearest, key=lambda near: near["key"]):
        fixed, row = near["fixed"], near["row"]
        if len(planted) == FAULTS:
            break
        if fixed.id in planted:
            continue
        try:
            fault = _fault(near)
            if fault is None:
                skipped.add(fixed.id)
                continue
            move, volume = fault
            wrong = replace(fixed, bounds=_shifted(fixed.bounds, move),
                            shape=None if fixed.shape is None else _moved(fixed.shape, move))
            answer = engine.evaluate(
                replace(scene, instances=tuple(wrong if part is fixed else part
                                               for part in scene.instances)),
                # The shapes of the state are in the scene: not to undo the fault.
                replace(state, shapes={}), request["group"], operation, limit=near["limit"])
        except Exception as error:
            out["not_verified"].append(dict(row, detail=str(error)))
            continue
        planted.add(fixed.id)
        out["faults"] += 1
        said = [(kind, one) for kind in engine.EVIDENCE for one in answer.get(kind, ())
                if (one["moving"], one["obstacle"]) == (row["moving"], row["obstacle"])]
        if any(kind == engine.WITNESS for kind, _ in said):
            continue
        why = (said[0][1].get("reason", "gap below the clearance") if said
               else "the pair is called free")
        out["not_verified" if why == "CAD error" else "missed_faults"].append(dict(
            row, move_mm=[round(v, 3) for v in move], overlap_mm3=volume,
            answered=answer["result"], reason=why))
    out["faults_skipped"] = sorted(set(out["faults_skipped"]) | skipped - planted)


def _fault(near):
    """(a move of the obstacle that makes the solids truly overlap, by how
    much), or None: the shortest of the tried moves along an axis."""
    pose = _moved(near["body"], near["way"])
    for mm in FAULT_MOVES_MM:
        for axis in AXES:
            move = _along_axis(axis, mm)
            volume = _common(pose, _moved(near["local"], move))
            if volume > max(near["limit"], NOISE_MM3):
                return move, volume
    return None


def _along_axis(axis, mm):
    if not isinstance(axis, str):
        return tuple(mm * np.array(axis) / np.linalg.norm(axis))
    return tuple((mm if axis[0] == "+" else -mm) if axis[1] == one else 0.0 for one in "XYZ")


def _shifted(bounds, way):
    return tuple(np.add(bounds, np.repeat(way, 2)))


def _swept_box(bounds, axis, stroke):
    ends = np.array([bounds, _shifted(bounds, _along_axis(axis, stroke))])
    return tuple(np.where([True, False] * 3, ends.min(0), ends.max(0)))


def _box_gap(one, other):
    return _gaps(np.array([one]), np.array([other]))[0, 0]


def _solid(part):
    return part.shape if part.shape is not None else cad.box(*part.bounds)


def _moved(shape, way):
    return shape.moved(cad.cad.Location(way))


def _boolean(one, other):
    """What two solids share; a failure of the kernel is an error, never
    nothing."""
    first, second = NCollection_List[TopoDS_Shape](), NCollection_List[TopoDS_Shape]()
    first.Append(one.wrapped)
    second.Append(other.wrapped)
    common = BRepAlgoAPI_Common()
    common.SetArguments(first)
    common.SetTools(second)
    common.SetUseOBB(True)  # many times faster on curved faces, the same result
    common.Build()
    if not common.IsDone() or common.HasErrors():
        raise RuntimeError("the CAD kernel failed to intersect the solids")
    return common


def _common(one, other):
    """The volume two shapes share, solid by solid."""
    total = 0.0
    for first in one.solids():
        for second in other.solids():
            properties = GProp_GProps()
            BRepGProp.VolumeProperties_s(_boolean(first, second).Shape(), properties)
            if not properties.Mass() > -NOISE_MM3:
                raise RuntimeError(f"invalid volume {properties.Mass()}")
            total += max(properties.Mass(), 0.0)
    return total
