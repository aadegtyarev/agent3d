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
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import io
import os
import pickle
import signal
import subprocess
import sys
import tempfile
import threading
from dataclasses import asdict, replace
from importlib.util import find_spec
from pathlib import Path

import numpy as np

from agent3d.answer import NOT_FOUND, Refusal
from agent3d import materials
from agent3d.boxes import box_gap, unit
from agent3d.scene import limit_of, limited
from .nominal import NOMINAL_MM

if find_spec("ngsolve") is None:  # not installed on an unsupported platform
    raise ImportError("No module named 'ngsolve'")

MESH_MM = 2.0
"""the default size of a tetrahedron, mm"""
THREADS = int(os.environ.get("OMP_NUM_THREADS") or min(8, os.cpu_count() or 1))
"""the threads of one calculation"""
DECLARED_MM = 0.05
"""how far a declared gap of a stop may lie from the drawn one"""
_CAD = threading.Lock()  # the kernel writes one solid at a time

WITHIN = "within_limit"
"""the largest principal tensile stress is within the limit"""
AT_RISK = "at_risk"
"""within the limit, but by less than the mesh may be wrong"""
EXCEEDED = "exceeded"
"""the largest principal tensile stress is above the limit"""
NEAR_LIMIT = 0.9
"""the share of the limit above which a peak anywhere is at risk"""
NEAR_SINGULAR = 0.3
"""the same beside a joint, a contact, a load or a sharp edge, where the mesh
usually reads the stress two or three times too low"""
FEW_SMOOTH = 0.85
"""the share of a body away from the singular places below which its nominal is
at risk from SMALL_BODY of the limit: there it read up to 45% low"""
SMALL_BODY = 0.5
BLOCK_STIFFER, BLOCK_POISSON = 10.0, 0.3
"""a bought body with a mass and no elastic data is meshed as a block this many
times stiffer than the stiffest body of its group: stiff enough to carry its
inertia into the joints, soft enough to keep the matrix as well conditioned as
the group's own"""
UNKNOWN = "unknown"
"""the answer is not known: the material, the joints or the limit do not give one"""

LIMITATION = (
    "Linear-elastic solids. The spot of a joint between bodies moves as one rigid "
    "patch: the stress under and right beside a joint is not computed and may be "
    "higher. A stop bears in compression only, wherever its two bodies meet face "
    "to face. The verdict compares the peak "
    "stress, which grows with the mesh, with the limit. Friction, bolt preload, "
    "large displacements, plasticity, creep and fatigue are not modelled.")


def check(scene, case, body, size_mm=None, solved=None, threads=None, workers=1,
          keep_field=False):
    """The strength of one body in one case of loading.

    The answer repeats the conditions of the calculation and says what every
    joint does to the body. Bodies joined to each other and somewhere to the
    ground are computed together; solved keeps the groups already computed, for
    the next body, and gets "by_chance" when the same question might be answered
    otherwise. workers calculations share the memory. The scene is one that project.read() has checked.
    """
    scene = in_case(scene, None, case)  # only the joints of this case
    if _instance(scene, body) is None:
        raise Refusal(NOT_FOUND, f"no body {body!r} in the scene, or it is not installed in the "
                                 f"state of the case {case!r}")
    bodies = together(scene, body)
    loads = _case_loads(scene, case, bodies)
    if not loads:
        raise Refusal(NOT_FOUND, f"no load of the case {case!r} on the body {body!r}")
    own, limit = _loads(scene, case, body), _limit(scene, case, body)
    load = own[0] if own else None
    size_mm = MESH_MM if size_mm is None else size_mm
    found = None
    masses = {one: _mass_g(_instance(scene, one)) for one in bodies
              if _inertia(scene, case) and _instance(scene, one)}
    reason = (_not_judged(body) if _block(scene, case, body)
              else _no_limit(scene, case, body) if limit is None
              else _unfit(scene, case, bodies, loads, masses))
    if not reason:
        solved = {} if solved is None else solved
        found, reason, by_chance = _remembered(
            solved, (case, tuple(bodies), size_mm),
            lambda: _solve_group(scene, case, bodies, size_mm, threads or THREADS, workers,
                                 keep_field, masses))
        if by_chance:
            solved["by_chance"] = True
    states = {one.state for one in loads}
    answer = dict(model=scene.model,
                  state=load.state if load else states.pop() if len(states) == 1 else None,
                  case=case, body=body, joint=None, limit_mpa=limit, mesh_mm=None,
                  **_load_conditions(own), status=UNKNOWN,
                  joints=[], note=LIMITATION)
    if inertia := _inertia(scene, case):
        answer["inertia"] = _inertia_conditions(inertia)
        if blocks := [one for one in bodies if _block(scene, case, one)]:
            answer["inertia"]["blocks"] = blocks
        if unreached := _unreached(scene):
            answer["inertia"]["no_joint"] = unreached
    joined = _connected(scene, body)
    if len(bodies) > 1:
        answer["together"] = bodies
    elif len(joined) > 1 and not _grounded(scene, joined):
        answer["alone"] = (f"the bodies {', '.join(joined)} are joined, but none of "
                           "them to the ground: this one is computed alone, its "
                           "neighbours immovable")
    if reason:
        answer["reason"] = reason
        if found:
            answer["at"] = found
        answer["joints"] = [_record(scene, joint, body)
                            for joint in _once(_joints(scene, body))]
        return answer
    if found["free"]:
        answer["free"] = found["free"]
    if found["free_motion"]:
        answer["inertia"].update(found["free_motion"])
    if body in found["turns"]:
        answer["turns"] = (f"the body is held only by hinges on one line, about {found['turns'][body]}: "
                           "it can turn about it, so the answer holds only while the loads "
                           "give no moment about that axis; add a support, a stop or a second "
                           "hinge off the line")
    meshing = []
    if found["setting"]:
        meshing.append(f"the default mesh failed, setting {found['setting'] + 1} was used")
    if found["straight"]:
        meshing.append("curved elements turned inside out, so their edges are straight: "
                       "a round hole or a fillet is a polygon")
    if meshing:
        answer["meshing"] = "; ".join(meshing)
    result = found["results"][body]
    joints = _once(_joints(scene, *bodies))
    records = [(joints[index], _record(scene, joints[index], body, what))
               for index, what in result["joints"].items()]
    kinds = sorted((joint.kind for joint, record in records if record.get("bears", True)),
                   key=lambda kind: kind == "stop")
    nominal = result["nominal_mpa"]
    answer.update(
        joint="+".join(dict.fromkeys(kinds)) or None, mesh_mm=size_mm,
        max_principal_mpa=round(result["max_principal_mpa"], 2), at=result["at"],
        nominal_mpa=None if nominal is None else round(nominal, 2),
        nominal_margin_mm=result["nominal_margin_mm"],
        joints=[record for _, record in records])
    answer.update(_verdict(result, limit))
    if keep_field:
        answer["field"] = result["field"]
    return answer


def _verdict(result, limit):
    """The status, and for at_risk the rule that gave it and what to do.

    The nominal is the largest stress away from the singular places; the peak
    also takes in what is beside them.
    """
    peak, nominal = result["max_principal_mpa"], result["nominal_mpa"]
    beside, share = result["beside_mpa"], result["smooth_share"]
    near = f"within {result['nominal_margin_mm']:g} mm of a joint, a contact, a load or a sharp edge"
    finer = "compute with a finer --mesh-mm, add a fillet or enlarge the spot"
    if (peak if nominal is None else nominal) > limit:
        return dict(status=EXCEEDED)
    if peak > limit:
        rule = (f"the peak {peak:.2f} MPa is above the limit {near}, the nominal "
                f"{nominal:.2f} MPa is below it: a point on such an edge does not decide "
                "by itself")
    elif peak > NEAR_LIMIT * limit:
        rule = f"the peak {peak:.2f} MPa is above {NEAR_LIMIT} of the limit"
    elif beside is not None and beside > NEAR_SINGULAR * limit:
        rule = (f"{beside:.2f} MPa {near} is above {NEAR_SINGULAR} of the limit, and "
                "the mesh may read it too low")
    elif share < FEW_SMOOTH and nominal is not None and nominal > SMALL_BODY * limit:
        rule = (f"only {share:.0%} of the body is away from joints, loads and sharp "
                f"edges, so the nominal {nominal:.2f} MPa, above {SMALL_BODY} of the "
                "limit, may read up to half too low")
    else:
        return dict(status=WITHIN)
    return dict(status=AT_RISK, risk=f"{rule}: {finer}")


def in_case(scene, states, case):
    """The scene as the case has it: the joints that exist in it, and, as the
    state of its loads has it, the bodies installed there and the joints between
    them; the bodies and joints as drawn when the loads of the case name no one
    state."""
    names = {load.state for load in scene.loads if load.case == case}
    state = (states or {}).get(names.pop()) if len(names) == 1 else None
    joints = tuple(joint for joint in scene.joints if joint.cases is None or case in joint.cases)
    if state is None:
        return scene if len(joints) == len(scene.joints) else replace(scene, joints=joints)
    there = set(state.installed)
    return replace(scene, instances=tuple(one for one in scene.instances if one.id in there),
                   joints=tuple(joint for joint in joints if {joint.a, joint.b} - {None} <= there))


def together(scene, body):
    """The bodies computed together with this one: all joined to it through
    joints, if any of them has a joint to the ground; else the body alone."""
    joined = _connected(scene, body)
    return joined if _grounded(scene, joined) else [body]


def reached(scene):
    """(case, body) for every body with a limit that a load of the case reaches."""
    return {(load.case, body) for load in scene.loads
            for on in loaded(scene, load) for body in together(scene, on)
            if _limit(scene, load.case, body) is not None}


def unjudged(scene, states=None):
    """case -> the bodies computed with a loaded group that no limit of the
    case names and no load of it is on: nothing says whether they hold. Each
    case is looked at as the state of its loads has it."""
    found = {}
    for case in sorted({load.case for load in scene.loads}):
        view = in_case(scene, states, case)
        named = {(load.case, load.on) for load in view.loads if load.on}
        named |= {(c, body) for c, entry in view.limits.items() for body in limited(entry)}
        if case not in view.limits:  # an inertial load without a limit: each body has its pair
            named |= {(case, on) for load in view.loads for on in loaded(view, load)}
        for load in view.loads:
            for body in (b for on in loaded(view, load) for b in together(view, on)):
                if load.case == case and (case, body) not in named and not _block(view, case, body):
                    found.setdefault(case, set()).add(body)
    return {case: sorted(bodies) for case, bodies in found.items()}


def question(scene, case, body):
    """Everything of the scene that the answer of check() depends on: what
    check() reads anew must be added here, or --since keeps a stale answer.

    Raises when it cannot be said: a solid without a version, no such body.
    """
    bodies = together(scene, body)
    joints = _joints(scene, *bodies)
    across = sorted({end for joint in joints if joint.kind == "stop"
                     for end in (joint.a, joint.b) if end and _instance(scene, end)}
                    - set(bodies))  # a neighbour that stands immovable is meshed too
    return dict(bodies=[_body_question(scene, one) for one in bodies]
                + [_body_question(scene, one)[:3] for one in across],
                joined=_connected(scene, body), limit=_limit(scene, case, body),
                loads=[asdict(load) for load in _case_loads(scene, case, bodies)],
                joints=[asdict(joint) for joint in joints],
                masses=[_mass_g(_instance(scene, one)) for one in bodies
                        if _inertia(scene, case)],
                no_joint=_unreached(scene) if _inertia(scene, case) else [],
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


def loaded(scene, load):
    """The bodies a load acts on: the one it names, or every body of an inertial
    load that is computed (joined to the ground, alone or through others); a stiff
    block only carries the load, it is not one of them."""
    if load.on is not None:
        return [load.on]
    return [one for one in _held(scene) if not _block(scene, load.case, one)]


def _case_loads(scene, case, bodies):
    return [load for load in scene.loads if load.case == case
            and (load.on is None or load.on in bodies)]


def _block(scene, case, body):
    """Is the body carried as a stiff block: it has a mass of its own, no elastic
    data, and the case has an inertial load that spreads the mass?"""
    instance = _instance(scene, body)
    return (instance is not None and instance.body is not None
            and instance.body.mass_g is not None and _elasticity(instance) is None
            and _inertia(scene, case) is not None)


def _not_judged(body):
    return (f"the body {body!r} is carried as a stiff block: it has a mass_g and no elastic "
            "data, so its inertia goes into the joints that hold it and it is not judged; "
            "give it material_data with a force section to judge it")


def _held(scene):
    """The bodies joined to the ground, alone or through others."""
    return [one.id for one in scene.instances if _grounded(scene, _connected(scene, one.id))]


def _unreached(scene):
    """The bodies with a mass_g of their own that no joint holds to the ground:
    an inertial load does not reach them."""
    held = _held(scene)
    return [one.id for one in scene.instances
            if one.body and one.body.mass_g is not None and one.id not in held]


def _inertia(scene, case):
    """The inertial load of the case, or None."""
    return next((load for load in scene.loads if load.case == case and load.on is None), None)


def _floating(scene, body, loads):
    """Is the body pressed by nothing: no load, no rigid joint or support, and
    one contact (stops of one pair are one), which bears in compression only
    and so needs a push from the far side?"""
    joints = _once(_joints(scene, body))
    return (not any(load.on in (body, None) for load in loads)
            and all(joint.kind == "stop" for joint in joints) and len(joints) == 1)


def _unfit(scene, case, bodies, loads, masses):
    """Why the bodies cannot be computed, or None."""
    for body in bodies:
        if _floating(scene, body, loads):
            return (f"the body {body!r} is neither fixed nor loaded and touches one body "
                    "through one stop: nothing presses it, the calculation has no solution; "
                    "leave it out of the state of the case, or load or fix it")
        instance = _instance(scene, body)
        if instance is None:
            return f"the body {body!r} of a joint is not in the scene"
        if _elasticity(instance) is None and not _block(scene, case, body):
            return (f"the material of the body {body!r} is not known (a bought body with "
                    "mass_g is a stiff block, in a case with an inertial load)")
        if isinstance(masses.get(body), str):
            return (f"the mass of the body {body!r} is not known, and an inertial load "
                    f"needs it: {masses[body]}")
        if not _joints(scene, body):
            return f"the body {body!r} is held by nothing: no joint is declared for it"
    for joint in _joints(scene, *bodies):
        if joint.at is None and (joint.kind != "stop" or joint.b is None):
            return (f"the {joint.kind} joint of the body {joint.a!r} has no point and "
                    "radius: only a stop between two bodies does without them")
        if joint.kind == "hinge" and (joint.b is not None or not joint.axis
                                      or not any(joint.axis)):
            return (f"the hinge of the body {joint.a!r} holds a body against the ground "
                    "(b is not given) and needs an axis, a vector: a hinge between two "
                    "bodies is not computed")
        if joint.kind != "stop":
            continue
        if joint.b is not None:
            for body in (joint.a, joint.b):
                if _instance(scene, body) is None:
                    return f"the body {body!r} of a stop is not in the scene"
        gap = _gap_finding(scene, joint)
        if gap.get("status") == "mismatch":
            return (f"the stop of the body {joint.a!r} declares a gap of "
                    f"{gap['declared_gap_mm']} mm, the geometry has "
                    f"{gap['measured_gap_mm']} mm: the contact is taken from the "
                    "geometry, so make them agree or remove at and gap_mm")
    return None


def _remembered(solved, key, compute):
    """compute() once for a key; a failure is remembered and raised again."""
    if key not in solved:
        try:
            solved[key] = compute()
        except Exception as error:  # whatever the kernel or the solver raises
            solved[key] = error
    if isinstance(solved[key], Exception):
        raise solved[key]
    return solved[key]


def _solve_group(scene, case, bodies, size_mm, threads, workers, keep_field, masses):
    """(what was found, None) or (where it is, why there is no answer), and whether
    another run might differ.

    A rigid joint to a body outside the group goes to the ground, and the
    neighbour across a stop stands immovable: a body computed alone.
    """
    joints, fixed = [], set()
    for joint in _once(_joints(scene, *bodies)):
        outside = {joint.a, joint.b} - {*bodies, None}
        if outside and joint.kind == "stop":
            fixed |= outside
        elif outside:
            joint = replace(joint, a=joint.a if joint.a in bodies else joint.b, b=None)
        joints.append(replace(joint, axis=joint.axis and unit(joint.axis)))
    loads = {body: _loads(scene, case, body) for body in bodies}
    inertia = _inertia(scene, case)
    found = compute(dict(
        inertia=inertia,
        bodies={body: dict(instance=_instance(scene, body), fixed=body in fixed,
                           mass_t=masses[body] * 1e-6 if inertia and body not in fixed else None,
                           elasticity=_elasticity(_instance(scene, body))
                           or _block_elasticity(scene, case, bodies, body))
                for body in [*bodies, *sorted(fixed)]},
        joints=joints, spots=_spots(joints, loads), loads=loads,
        size=size_mm, margin=NOMINAL_MM, threads=threads, workers=workers, keep=keep_field,
        parent=os.getpid()))
    if "refused" in found:
        raise ValueError(found["refused"])
    by_chance = found["by_chance"]
    if "unknown" in found:
        return found.get("at"), found["unknown"], by_chance
    return found, None, by_chance


def _block_elasticity(scene, case, bodies, body):
    """(E, nu) of a stiff block: BLOCK_STIFFER times the stiffest body of the group;
    of a fixed neighbour with no data: those of the first body."""
    own = [e for one in bodies if (e := _elasticity(_instance(scene, one)))]
    if _block(scene, case, body):
        return BLOCK_STIFFER * max(e[0] for e in own), BLOCK_POISSON
    return own[0]


def _spots(joints, loads):
    """key -> (body, point and radius, window, name) of everything that takes
    faces of a body."""
    spots = {}
    for n, joint in enumerate(joints):
        if joint.kind == "stop" and joint.b is not None:
            continue
        sides = ([("a", joint.a), ("b", joint.b)] if joint.b is not None else
                 [(joint.kind if joint.kind in ("stop", "hinge") else "clamp", joint.a)])
        what = joint.kind if joint.kind in ("support", "hinge") else f"{joint.kind} joint"
        for side, body in sides:
            spots[side, n] = (body, joint.at, None,
                              f"{what} of the body {body!r} at {list(joint.at[0])}")
    for body, own in loads.items():
        for n, load in enumerate(own):
            what = "spot" if load.window is None else "window"
            spots["load", body, n] = (body, load.at, load.window,
                                      f"{what} of the load {n + 1} on the body {body!r}")
    return spots


def compute(job):
    """The job computed by the adapter in a process of its own."""
    with tempfile.TemporaryDirectory() as folder:
        for n, part in enumerate(job["bodies"].values()):
            part["source"] = _source(part.pop("instance"), f"{folder}/{n}.brep")
        path = f"{folder}/job"
        Path(path).write_bytes(pickle.dumps(job))
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [
            str(Path(__file__).resolve().parents[2]), os.environ.get("PYTHONPATH")])))
        env.update(dict.fromkeys(("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"),
                                 str(job["threads"])))
        env["MALLOC_ARENA_MAX"] = "2"  # an arena per thread would eat the memory cap
        done = subprocess.run(  # its stdout carries what it found
            [sys.executable, "-P", "-m", "agent3d.strength.ngsolve_adapter", path],
            env=env, stdout=subprocess.PIPE)
        said = io.BytesIO(done.stdout)  # the size of the mesh, then what was found
        if done.returncode < 0 and done.stdout:  # it died in the solve
            return dict(unknown=f"the solver died with signal {-done.returncode}; "
                        + out_of_memory(pickle.load(said)), by_chance=True)
        if done.returncode == -signal.SIGKILL:  # the system's out-of-memory kill
            return dict(unknown="the calculation process was killed, most likely by the "
                        "system for lack of memory: " + out_of_memory("the bodies"),
                        by_chance=True)
        if done.returncode:
            raise RuntimeError(f"the calculation process ended with code {done.returncode}")
        answer = pickle.load(said)
        return pickle.load(said) if isinstance(answer, str) else answer


def out_of_memory(size):
    """Why a mesh of this size was not solved."""
    return (f"the calculation of {size} did not fit in the free memory: give a "
            "larger --mesh-mm or fewer --workers")


def _source(instance, path):
    """The BREP file of the solid of a body, or the bounds of its box."""
    if instance.shape is None:
        return instance.bounds
    from build123d import export_brep  # a box needs no CAD kernel
    with _CAD:
        export_brep(instance.shape, path)
    return path


def _mass_g(instance):
    """The mass of a body in grams, or why it is not known."""
    from agent3d import rest  # it loads the CAD kernel
    return rest.mass_of(instance)


def _record(scene, joint, body, found=None):
    """A joint of a body, and what it does to it when that is found: the force
    and the moment about its point. A stop between two bodies has its point
    where they press on each other."""
    other = joint.b if joint.a == body else joint.a
    record = {"with": "ground" if other is None else other, "kind": joint.kind}
    contact = joint.kind == "stop" and joint.b is not None
    if not contact and joint.at is not None:
        record["at"] = [float(value) for value in joint.at[0]]
    if joint.kind == "stop":
        record["gap"] = _gap_finding(scene, joint)
        if contact and (joint.at is not None or joint.gap_mm is not None):
            record["note"] = ("at and gap_mm of this stop are not used: the contact "
                              "is taken from the geometry")
    if found:
        force, moment, bears, normal, centre = found
        record.update(force_n=_digits(force),
                      moment_n_mm=_digits(moment, float(np.abs(force).max())))
        if joint.kind == "rigid":
            record.update(_screw_force(force, joint.axis))
        if centre is not None:
            record["at"] = [round(float(value), 2) + 0.0 for value in centre]  # no -0.0
        if joint.kind == "stop":
            record["bears"] = bool(bears)
            if normal is not None:
                record["direction"] = _direction(normal)
    return record


def _screw_force(force, axis):
    """What a rigid joint with a point carries: along its axis (the sign is
    the way it pushes this body) and across it; the magnitude when no axis is known."""
    if not axis:
        return {"magnitude_n": float(f"{np.linalg.norm(force):.4g}")}
    way = np.array(unit(axis))
    along = float(force @ way)
    return {"along_n": float(f"{along:.4g}"),
            "across_n": float(f"{np.linalg.norm(force - along * way):.4g}")}


def _digits(vector, floor=0.0):
    """Four significant digits; what is noise beside the largest is zero."""
    noise = 1e-6 * max(floor, *(abs(value) for value in vector))
    return [0.0 if abs(value) <= noise else float(f"{value:.4g}") for value in vector]


def _direction(normal):
    """"+x" for an axis, else the vector."""
    axis = int(np.argmax(np.abs(normal)))
    if abs(normal[axis]) > 0.9999:
        return ("+" if normal[axis] > 0 else "-") + "xyz"[axis]
    return [round(float(value), 3) + 0.0 for value in normal]


def _load_conditions(loads):
    """The conditions of the loads of the body that are there only when declared:
    of one load as fields, of several as `loads`, a record each."""
    def one(load):
        extra = {}
        if load.source:
            extra["source"] = load.source
        if load.moment_n_mm is not None:
            extra["moment_n_mm"] = [float(value) for value in load.moment_n_mm]
        if load.window is not None:
            extra["window"] = {key: list(value) for key, value in load.window.items()}
        return extra

    if len(loads) > 1:
        return {"loads": [dict(at=[float(v) for v in load.at[0]], force_n=list(load.force_n),
                               **one(load)) for load in loads]}
    return one(loads[0]) if loads else {}


def _inertia_conditions(load):
    """The conditions of an inertial load."""
    return {"accel_g": list(load.accel_g or (0, 0, 0)),
            "angular_rad_s2": list(load.angular_rad_s2 or (0, 0, 0)),
            "about": list(load.about) if load.about else None, "state": load.state,
            **({"free": True} if load.free else {}),
            **({"source": load.source} if load.source else {})}


def _gap_finding(scene, stop):
    """The distance between the two bodies of a stop, and next to it the gap
    that an older record declares: beyond DECLARED_MM it is a mismatch."""
    declared = float(stop.gap_mm or 0.0)
    if stop.b is None:
        return {"status": "not_measured", "declared_gap_mm": declared,
                "reason": "the stop is against the ground: there is no second "
                          "body to measure the gap to"}
    first, second = _instance(scene, stop.a), _instance(scene, stop.b)
    if first is None or second is None:
        missing = stop.a if first is None else stop.b
        return {"status": "not_measured",
                "reason": f"the body {missing!r} of the stop is not in the scene"}
    finding = {"status": "measured",
               "measured_gap_mm": round(_measured_gap(first, second), 2)}
    if stop.at is not None or stop.gap_mm is not None:
        difference = round(finding["measured_gap_mm"] - declared, 2)
        finding.update(declared_gap_mm=declared,
                       status="match" if abs(difference) <= DECLARED_MM else "mismatch")
        if finding["status"] == "mismatch":
            finding["difference_mm"] = difference
    return finding


def _measured_gap(first, second):
    """The distance between the declared geometry of two bodies, mm: without a
    CAD shape the box is the solid itself."""
    if first.shape is None and second.shape is None:
        return box_gap(first.bounds, second.bounds)
    from agent3d import cad
    one, other = (body.shape if body.shape is not None else cad.box(*body.bounds)
                  for body in (first, second))
    with _CAD:
        return one.distance_to(other)


def _instance(scene, body):
    return next((one for one in scene.instances if one.id == body), None)


def _loads(scene, case, body):
    """The loads of the body in the case; they add up."""
    return [load for load in scene.loads if load.case == case and load.on == body]


def _joints(scene, *bodies):
    """The joints that touch any of the bodies."""
    return [joint for joint in scene.joints if joint.a in bodies or joint.b in bodies]


def _once(joints):
    """One stop between two bodies: the contact is found over all their faces."""
    pairs, kept = set(), []
    for joint in joints:
        pair = frozenset((joint.a, joint.b))
        if joint.kind == "stop" and joint.b is not None:
            if pair in pairs:
                continue
            pairs.add(pair)
        kept.append(joint)
    return kept


def _limit(scene, case, body):
    """The limit of the case for the body in MPa, or None."""
    entry = scene.limits.get(case)
    return limit_of(entry, body) if entry else None


def _no_limit(scene, case, body):
    """Why the body has no limit in the case, and what to write."""
    named = limited(scene.limits[case]) if scene.limits.get(case) else ()
    if not named:
        return (f"the case {case!r} has no limit for the body {body!r}: add "
                f"limits={{{case!r}: (limit_mpa, ({body!r},))}}")
    return (f"no limit of the case {case!r} names the body {body!r} (it names "
            f"{', '.join(map(repr, named))}), but the body is loaded or joined to a loaded one: "
            f"add {body!r} to the bodies of the limit, or write the limits of the case as "
            f"{{{body!r}: limit_mpa, ...}} with a limit for each body")


def _elasticity(instance):
    """The elastic constants of the material of the body."""
    return materials.elasticity(instance.body) if instance.body else None
