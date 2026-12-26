"""The strength of one body in one case of loading.

The utility reads the scene of a project, takes the loads of the case, the
joints and the limit, computes the body alone or together with the bodies
joined to it, and answers what the largest
principal tensile stress of the body is and whether it stays within the
limit; next to the peak it carries the nominal, the same field read away
from the singular points.

It knows no project: what a body is made of, where it is held and where it
is loaded comes from the scene.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import asdict, replace

import numpy as np

from model_assembly_checker.answer import NOT_FOUND, Refusal
from model_assembly_checker import materials
from model_assembly_checker.boxes import box_gap
from . import contact, fem, group

WITHIN = "within_limit"
"""the largest principal tensile stress is within the limit"""
EXCEEDED = "exceeded"
"""the largest principal tensile stress is above the limit"""
UNKNOWN = "unknown"
"""the answer is not known: the material, the joints or the limit do not give one"""

LIMITATION = (
    "Linear-elastic solids. The spot of a joint between bodies moves as one rigid "
    "patch, so the stress right at a joint is that of a clamped face; a stop bears "
    "in compression only. The verdict compares the peak stress, which grows with "
    "the mesh, with the limit. Friction, bolt preload, large displacements, "
    "plasticity, creep and fatigue are not modelled.")


def check(scene, case, body, size_mm=None, solved=None):
    """The strength of one body in one case of loading.

    The answer repeats the conditions of the calculation and says what every
    joint does to the body. Bodies joined to each other and somewhere to the
    ground are computed together; solved keeps the groups already computed, for
    the next body. The scene is one that project.read() has checked.
    """
    if _instance(scene, body) is None:
        raise Refusal(NOT_FOUND, f"no body {body!r} in the scene")
    bodies = together(scene, body)
    loads = _case_loads(scene, case, bodies)
    if not loads:
        raise Refusal(NOT_FOUND, f"no load of the case {case!r} on the body {body!r}")
    load, limit = _load(scene, case, body), _limit(scene, case, body)
    size_mm = fem.MESH_MM if size_mm is None else size_mm
    reason = (f"the case {case!r} has no limit for the body {body!r}" if limit is None
              else _unfit(scene, bodies))
    if not reason:
        found, reason = _remembered(
            {} if solved is None else solved, (case, tuple(bodies), size_mm),
            lambda: _solve_group(scene, case, bodies, size_mm))
    states = {one.state for one in loads}
    answer = dict(model=scene.model,
                  state=load.state if load else states.pop() if len(states) == 1 else None,
                  case=case, body=body, joint=None, limit_mpa=limit, mesh_mm=None,
                  **(_load_conditions(load) if load else {}), status=UNKNOWN,
                  joints=[], note=LIMITATION)
    joined = _connected(scene, body)
    if len(bodies) > 1:
        answer["together"] = bodies
    elif len(joined) > 1 and not _grounded(scene, joined):
        answer["alone"] = (f"the bodies {', '.join(joined)} are joined, but none of "
                           "them to the ground: this one is computed alone, its "
                           "neighbours immovable")
    if reason:
        answer["reason"] = reason
        answer["joints"] = [_record(scene, joint, body) for joint in _joints(scene, body)]
        return answer
    results, free = found
    if free:
        answer["free"] = free
    result = results[body]
    joints = _joints(scene, *bodies)
    records = [(joints[index], _record(scene, joints[index], body, what))
               for index, what in result["joints"].items()]
    kinds = sorted((joint.kind for joint, record in records if record.get("bears", True)),
                   key=lambda kind: kind == "stop")
    nominal = result["nominal_mpa"]
    answer.update(
        joint="+".join(dict.fromkeys(kinds)) or None, mesh_mm=size_mm,
        solver=result["solver"],
        status=WITHIN if result["max_principal_mpa"] <= limit else EXCEEDED,
        max_principal_mpa=round(result["max_principal_mpa"], 2), at=result["at"],
        nominal_mpa=None if nominal is None else round(nominal, 2),
        nominal_margin_mm=result["nominal_margin_mm"],
        joints=[record for _, record in records])
    return answer


def together(scene, body):
    """The bodies computed together with this one: all joined to it through
    joints, if any of them has a joint to the ground; else the body alone."""
    joined = _connected(scene, body)
    return joined if _grounded(scene, joined) else [body]


def reached(scene):
    """(case, body) for every body with a limit that a load of the case reaches."""
    return {(load.case, body) for load in scene.loads
            for body in together(scene, load.on)
            if _limit(scene, load.case, body) is not None}


def question(scene, case, body):
    """Everything of the scene that the answer of check() depends on: what
    check() reads anew must be added here, or --since keeps a stale answer.

    Raises when it cannot be said: a solid without a version, no such body.
    """
    bodies = together(scene, body)
    joints = _joints(scene, *bodies)
    return dict(bodies=[_body_question(scene, one) for one in bodies],
                joined=_connected(scene, body), limit=_limit(scene, case, body),
                loads=[asdict(load) for load in _case_loads(scene, case, bodies)],
                joints=[asdict(joint) for joint in joints],
                gaps=[_gap_finding(scene, joint) for joint in joints
                      if joint.kind == "stop"])


def _body_question(scene, body):
    """What an answer depends on in one of its bodies."""
    instance = _instance(scene, body)
    if instance.shape is not None and instance.geometry is None:
        raise ValueError(f"the solid of {body!r} has no version")
    return body, instance.geometry, instance.bounds, _elasticity(instance)


def _connected(scene, body):
    """The body and every body joined to it, directly or through others."""
    found, queue = {body}, [body]
    for one in queue:
        for joint in _joints(scene, one):
            for other in {joint.a, joint.b} - found - {None}:
                found.add(other)
                queue.append(other)
    return sorted(found)


def _grounded(scene, bodies):
    return any(joint.b is None and joint.a in bodies for joint in scene.joints)


def _case_loads(scene, case, bodies):
    return [load for load in scene.loads if load.case == case and load.on in bodies]


def _unfit(scene, bodies):
    """Why the bodies cannot be computed, or None."""
    for body in bodies:
        instance = _instance(scene, body)
        if instance is None:
            return f"the body {body!r} of a joint is not in the scene"
        if _elasticity(instance) is None:
            return f"the material of the body {body!r} is not known"
        if not _joints(scene, body):
            return f"the body {body!r} is held by nothing: no joint is declared for it"
    for joint in _joints(scene, *bodies):
        gap = _gap_finding(scene, joint) if joint.kind == "stop" else {}
        if gap.get("status") == "mismatch":
            return (f"the stop of the body {joint.a!r} at {list(joint.at[0])} declares "
                    f"a gap of {gap['declared_gap_mm']} mm, the geometry has "
                    f"{gap['measured_gap_mm']} mm, and the gap decides what carries "
                    "the load: make them agree")
    return None


def _remembered(solved, key, compute):
    """compute() once for a key; a failure is remembered and raised again."""
    if key not in solved:
        try:
            solved[key] = compute()
        except Exception as error:  # gmsh raises a bare Exception
            solved[key] = error
    if isinstance(solved[key], Exception):
        raise solved[key]
    return solved[key]


def _solve_group(scene, case, bodies, size_mm):
    """((the results by body, the free bodies), None), or (None, why not).

    A joint to a body outside the group goes to the ground: the neighbour of
    a body computed alone does not move.
    """
    joints = [joint if {joint.a, joint.b} <= {*bodies, None} else
              replace(joint, a=joint.a if joint.a in bodies else joint.b, b=None)
              for joint in _joints(scene, *bodies)]
    meshes, loads = {}, {}
    for body in bodies:
        instance = _instance(scene, body)
        meshes[body] = *_mesh(instance, size_mm), *_elasticity(instance)
        loads[body] = _load(scene, case, body)
    try:
        return group.solve(meshes, joints, loads), None
    except contact.Unsettled as why:
        return None, str(why)


def _record(scene, joint, body, found=None):
    """A joint of a body, and what it does to it when that is found: the force
    and the moment about its point."""
    other = joint.b if joint.a == body else joint.a
    record = {"with": "ground" if other is None else other, "kind": joint.kind,
              "at": [float(value) for value in joint.at[0]]}
    if joint.kind == "stop":
        record["gap"] = _gap_finding(scene, joint)
    if found:
        force, moment, bears, normal = found
        if force is None:
            record["undetermined"] = (
                "how the load splits between joints that move the same rigid patches "
                "is not determined; the stress does not depend on it")
        else:
            record.update(force_n=_digits(force),
                          moment_n_mm=_digits(moment, float(np.abs(force).max())))
        if joint.kind == "stop":
            record.update(bears=bears, direction=_direction(normal))
    return record


def _digits(vector, floor=0.0):
    """Four significant digits; what is noise beside the largest is zero."""
    noise = 1e-6 * max(floor, *(abs(value) for value in vector))
    return [0.0 if abs(value) <= noise else float(f"{value:.4g}") for value in vector]


def _direction(normal):
    """"+x" for an axis, else the vector."""
    axis = int(np.argmax(np.abs(normal)))
    if abs(normal[axis]) > 0.9999:
        return ("+" if normal[axis] > 0 else "-") + "xyz"[axis]
    return [round(float(value), 3) for value in normal]


def _load_conditions(load):
    """The conditions of the load that are there only when declared."""
    extra = {}
    if load.source:
        extra["source"] = load.source
    if load.moment_n_mm is not None:
        extra["moment_n_mm"] = [float(value) for value in load.moment_n_mm]
    if load.window is not None:
        extra["window"] = {key: list(value) for key, value in load.window.items()}
    return extra


def _gap_finding(scene, stop):
    """The declared gap of a stop next to the gap measured on the geometry.

    A difference beyond the rounding of the reported numbers (0.01 mm) is a
    mismatch.
    """
    finding = {"status": "not_measured", "declared_gap_mm": float(stop.gap_mm)}
    if stop.b is None:
        finding["reason"] = ("the stop is against the ground: there is no second "
                             "body to measure the gap to")
        return finding
    first, second = _instance(scene, stop.a), _instance(scene, stop.b)
    if first is None or second is None:
        missing = stop.a if first is None else stop.b
        finding["reason"] = f"the body {missing!r} of the stop is not in the scene"
        return finding
    measured = _measured_gap(first, second)
    if measured is None:
        finding["reason"] = "the gap of a body with a CAD shape is not measured yet"
        return finding
    measured = round(measured, 2)
    finding["measured_gap_mm"] = measured
    if abs(measured - finding["declared_gap_mm"]) > 0.005:
        finding["status"] = "mismatch"
        finding["difference_mm"] = round(measured - finding["declared_gap_mm"], 2)
    else:
        finding["status"] = "match"
    return finding


def _measured_gap(first, second):
    """The distance between the declared geometry of two bodies, mm.

    Without a CAD shape the box is the solid itself, so the distance of the
    two boxes is the gap; bodies with a CAD shape are not measured here.
    """
    if first.shape is not None or second.shape is not None:
        return None
    return box_gap(first.bounds, second.bounds)


def _instance(scene, body):
    return next((one for one in scene.instances if one.id == body), None)


def _load(scene, case, body):
    loads = [load for load in scene.loads if load.case == case and load.on == body]
    if len(loads) > 1:
        raise ValueError(f"{len(loads)} loads of the case {case!r} on the body {body!r}: "
                         "only one load of a body in a case is computed")
    return loads[0] if loads else None


def _joints(scene, *bodies):
    """The joints that touch any of the bodies."""
    return [joint for joint in scene.joints if joint.a in bodies or joint.b in bodies]


def _limit(scene, case, body):
    """The limit of the case for the body in MPa, or None."""
    entry = scene.limits.get(case)
    if not entry or entry[1] and body not in entry[1]:
        return None
    return float(entry[0])


def _elasticity(instance):
    """The elastic constants of the material of the body."""
    return materials.elasticity(instance.body) if instance.body else None


def _mesh(instance, size_mm):
    """The mesh of the body: of its solid, or of its box.

    A body without a CAD shape is a box, and the box is the solid itself.
    """
    if instance.shape is not None:
        return fem.mesh(shape=instance.shape, size_mm=size_mm)
    bounds = instance.bounds
    x0, x1, y0, y1, z0, z1 = bounds
    return fem.mesh(box=(x0, y0, z0, x1 - x0, y1 - y0, z1 - z0), size_mm=size_mm)
