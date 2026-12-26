"""The strength of one body in one case of loading.

The utility reads the scene of a project, takes the load of the case, the
support of the body and the limit of the case, and answers what the largest
principal tensile stress of the body is and whether it stays within the
limit; next to the peak it carries the nominal, the same field read away
from the singular points.

It knows no project: what a body is made of, where it is held and where it
is loaded comes from the scene.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from model_assembly_checker.answer import NOT_FOUND, Refusal
from model_assembly_checker import materials
from model_assembly_checker.boxes import box_gap
from model_assembly_checker.project import read
from . import fem

WITHIN = "within_limit"
"""the largest principal tensile stress is within the limit"""
EXCEEDED = "exceeded"
"""the largest principal tensile stress is above the limit"""
UNKNOWN = "unknown"
"""the answer is not known: the material, the support or the limit is missing"""

LIMITATION = ("The stress is computed for one body in one case of loading, as a "
              "linear-elastic solid with quadratic elements. The peak of the field "
              "grows with the mesh, and the numerical accuracy of the solver is not "
              "established; the verdict compares the peak with the limit, and the "
              "nominal stands next to it without changing the verdict. The nominal "
              "is the same field read no closer than its margin to the singular "
              "points found on the mesh: the held boundary, the spot of the load "
              "and a re-entrant edge or corner, sampled at a finite step — a "
              "smooth boundary, like the wall of a hole, is not excluded, and its "
              "concentration stays in the nominal. The nominal is mesh-stable only "
              "where the margin clears the singular neighbourhood, about a section "
              "height on a thin body; a comparison against another calculation must "
              "use the same margin. Contact is modelled only as a "
              "declared one-sided stop that bears in compression; friction, full "
              "contact mechanics, plasticity, creep and fatigue are not modelled.")

SOLVERS = {"direct": "Solved directly.",
           "cg+amg": "Solved by CG with an algebraic multigrid preconditioner at "
                     "rtol 1e-6, verified against the direct solver with a peak "
                     "difference below 2%."}


def check(project, case, body, state=None, size_mm=fem.MESH_MM):
    """The strength of one body in one case of loading.

    The answer repeats the conditions of the calculation: the model, the
    state, the case, the body, the kinds of the supports that hold the body,
    the limit, the step of the mesh and the threshold the stress is compared
    with. A stop is one-sided: the answer says whether it bears in this
    case, and its declared gap stands next to the gap measured on the
    declared geometry, as a finding of its own that never changes the
    verdict of the stress.
    """
    scene, states, _ = read(project)
    if state is not None and state not in states:
        raise Refusal(NOT_FOUND, f"no state {state!r} in the project")
    instance = _instance(scene, body)
    if instance is None:
        raise Refusal(NOT_FOUND, f"no body {body!r} in the scene")
    load = _load(scene, case, body)
    if load is None:
        raise Refusal(NOT_FOUND, f"no load of the case {case!r} on the body {body!r}")
    joints = _joints(scene, body)
    limit = _limit(scene, case, body)
    asked = dict(model=scene.model,
                 state=state or load.state or _default_state(states),
                 case=case, body=body)
    stops = [joint for joint in joints if joint.kind == "stop"]
    stop = stops[0] if stops else None
    gap = _gap_finding(scene, stop, instance)
    if len(stops) > 1:
        reason = ("the body has several stops: only one stop of a body is "
                  "resolved")
        return _attach(_unknown(asked, load, limit, reason), None, gap)
    bearing = _bearing(instance, load, stop)
    held = [joint for joint in joints
            if joint.kind != "stop" or bearing["engaged"]]
    reason = _missing(instance, joints, held, limit, case)
    if reason:
        answer = _unknown(asked, load, limit, reason)
    else:
        answer = _computed(asked, instance, load, held, limit[0], size_mm)
    return _attach(answer, bearing, gap)


def _missing(instance, joints, held, limit, case):
    """Why the calculation cannot be made, or None when it can."""
    if not joints:
        return "the body is held by nothing: no joint is declared for it"
    if not held:
        return ("nothing holds the body in this case: the stop bears in "
                "compression only, and the load does not press the body into it")
    if limit is None:
        return f"the case {case!r} has no limit for the body {instance.id!r}"
    if _elasticity(instance) is None:
        return "the material of the body is not known"
    return None


def _computed(asked, instance, load, held, limit, size_mm):
    """The answer of the calculation: the stress against the limit."""
    youngs, poisson = _elasticity(instance)
    points, tets = _mesh(instance, size_mm)
    result = fem.stress(points, tets, youngs=youngs, poisson=poisson,
                        load=load.at + (load.force_n,),
                        fixed=tuple(joint.at for joint in held),
                        moment_n_mm=load.moment_n_mm, window=load.window)
    # The stop is named after the supports.
    kinds = sorted((joint.kind for joint in held), key=lambda kind: kind == "stop")
    nominal = result["nominal_mpa"]
    return dict(asked, joint="+".join(dict.fromkeys(kinds)), limit_mpa=limit,
                mesh_mm=size_mm, threshold=limit, solver=result["solver"],
                **_load_conditions(load),
                status=WITHIN if result["max_principal_mpa"] <= limit else EXCEEDED,
                max_principal_mpa=round(result["max_principal_mpa"], 2),
                at=result["at"],
                nominal_mpa=None if nominal is None else round(nominal, 2),
                nominal_margin_mm=result["nominal_margin_mm"],
                nominal_region=result["nominal_region"],
                note=f"{LIMITATION} {SOLVERS[result['solver']]}")


def _unknown(asked, load, limit, reason):
    """The answer when the calculation cannot be made."""
    value = None if limit is None else limit[0]
    return dict(asked, joint=None, limit_mpa=value, mesh_mm=None, threshold=value,
                **_load_conditions(load), status=UNKNOWN, reason=reason,
                note=LIMITATION)


def _load_conditions(load):
    """The conditions of the load that exist only when declared: the moment
    about the spot, and the faces of the window. An answer without them is a
    load of the old shape: a bare force over the faces of the spot."""
    extra = {}
    if load.moment_n_mm is not None:
        extra["moment_n_mm"] = [float(value) for value in load.moment_n_mm]
    if load.window is not None:
        extra["window"] = {key: list(value) for key, value in load.window.items()}
    return extra


def _attach(answer, bearing, gap):
    """The findings of a stop: whether it bears, and the gap it declares."""
    if bearing is not None:
        answer["stop"] = bearing
    if gap is not None:
        answer["gap"] = gap
    return answer


def _bearing(instance, load, stop):
    """Whether the stop of the body bears in this case, and where it faces.

    The stop faces along the face of the body's bounds nearest to the stop
    point; it bears where the load presses the body into it, and never
    pulls: one-sided contact, compression only.
    """
    if stop is None:
        return None
    direction, label = _stop_direction(instance, stop.at[0])
    press = sum(force * way for force, way in zip(load.force_n, direction))
    return {"direction": label, "engaged": press > 0.0}


def _stop_direction(instance, point):
    """Where a stop faces: the outward direction of the face of the body's
    bounds nearest to the stop point, and its name like "+x".

    For a body without a CAD shape the bounds are the solid itself, so the
    face is exact; a shape only lies within its bounds, and the answer shows
    which face was taken.
    """
    x0, x1, y0, y1, z0, z1 = instance.bounds
    px, py, pz = point
    faces = ((px - x0, 0, -1), (x1 - px, 0, 1),
             (py - y0, 1, -1), (y1 - py, 1, 1),
             (pz - z0, 2, -1), (z1 - pz, 2, 1))
    _, axis, sign = min(faces)
    direction = [0.0, 0.0, 0.0]
    direction[axis] = float(sign)
    return tuple(direction), ("+" if sign > 0 else "-") + "xyz"[axis]


def _gap_finding(scene, stop, instance):
    """The declared gap of a stop next to the gap measured on the geometry.

    A difference beyond the rounding of the reported numbers (0.01 mm) is a
    finding of its own: it never changes the verdict of the stress.
    """
    if stop is None:
        return None
    finding = {"status": "not_measured", "declared_gap_mm": float(stop.gap_mm)}
    if stop.b is None:
        finding["reason"] = "the stop is against the ground: there is no second body to measure the gap to"
        return finding
    other = _instance(scene, stop.b)
    if other is None:
        finding["reason"] = f"the body {stop.b!r} of the stop is not in the scene"
        return finding
    measured = _measured_gap(instance, other)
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
    return box_gap(first.bounds, second.bounds)[0]


def _instance(scene, body):
    for instance in scene.instances:
        if instance.id == body:
            return instance
    return None


def _load(scene, case, body):
    loads = [load for load in scene.loads if load.case == case and load.on == body]
    if len(loads) > 1:
        raise ValueError(f"{len(loads)} loads of the case {case!r} on the body {body!r}: "
                         "only one load of a body in a case is computed")
    return loads[0] if loads else None


def _joints(scene, body):
    return [joint for joint in scene.joints if joint.a == body or joint.b == body]


def _limit(scene, case, body):
    """The limit of the case for the body: (the limit in MPa, the bodies)."""
    entry = scene.limits.get(case)
    if not entry:
        return None
    limit, bodies = entry[0], entry[1]
    if bodies and body not in bodies:
        return None
    return float(limit), tuple(bodies)


def _default_state(states):
    """The state of the scene when the load does not name one."""
    return next(iter(states), None) or "unknown"


def _elasticity(instance):
    """The elastic constants of the material of the body."""
    body = instance.body
    if body is None or body.material_data:
        data = (body.material_data if body else None) or {}
        youngs, poisson = data.get("youngs_mpa"), data.get("poisson")
        if youngs is not None and poisson is not None:
            return float(youngs), float(poisson)
    if body is None:
        return None
    return materials.elasticity(body.material)


def _mesh(instance, size_mm):
    """The mesh of the body: of its solid, or of its box.

    A body without a CAD shape is a box, and the box is the solid itself.
    """
    if instance.shape is not None:
        return fem.mesh(shape=instance.shape, size_mm=size_mm)
    bounds = instance.bounds
    x0, x1, y0, y1, z0, z1 = bounds
    return fem.mesh(box=(x0, y0, z0, x1 - x0, y1 - y0, z1 - z0), size_mm=size_mm)
