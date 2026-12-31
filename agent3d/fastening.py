"""A screw is one record; here it becomes what the rest of the tool knows:
a body, its place in the states, the thread as a mated pair, a request about
the access of the screwdriver and how the screw sits, and, when there are
loads, joints.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math
from dataclasses import replace

from .boxes import along, is_number, opposite, said, unit
from .operation import Operation, Step, is_axis
from .scene import Body, Joint

SCREW = "screw:"
"""the request (and its state) that asks whether a screw can be driven"""
TOOL = "tool:"
"""the body of such a request: the space the screwdriver needs"""
THREAD = "thread"
BOUGHT = Body(material="bought_generic", made="bought", thread=True)
SLAB_MM = 0.2
"""how far the screw is pushed, and how thin a slab is, to feel for a body"""
HOLDS_MM = 0.1
"""how near the shank must come to the body that holds it"""
CORE = 0.75
"""the part of the thread diameter that needs a hole"""
DRAWN_MM = 0.05
"""how much an own shape may stick out of the declared sizes"""
NOISE_MM3 = 1e-3
NO_HOLE = "no hole for the screw"
NO_THREAD = "the thread does not reach it or holds nothing"


def expand(scene, states, requests):
    """(scene, states, requests) with every screw of the scene spelled out."""
    for name, request in requests.items():
        if "screw" in request:  # the key of the tool's own requests
            raise ValueError(f"request {name!r}: unknown keys ['screw']")
        own = request["scene"].screws if "scene" in request else ()
        if own and own != scene.screws:
            raise ValueError(f"request {name!r}: screws are declared once, in the main scene; "
                             "its own scene has other ones")
    if not scene.screws:
        return scene, states, requests
    cad = _cad()
    for screw in scene.screws:
        problem = _problem(screw, {part.id for part in scene.instances}, states, requests)
        if problem:
            raise ValueError(f"screw {screw.id!r}: {problem}")
    parts = tuple(screw_part(cad, screw) for screw in scene.screws)
    states = {name: _with(state, scene.screws) for name, state in states.items()}
    # A scene of a request's own gets the screws too: its state names them.
    requests = {name: dict(request, scene=replace(_added(request["scene"], parts),
                                                  screws=scene.screws))
                if "scene" in request else request for name, request in requests.items()}
    full = replace(_added(scene, parts), joints=scene.joints + _joints(scene))
    for screw, part in zip(scene.screws, parts):
        name = SCREW + screw.id
        states[name], requests[name] = _access(cad, screw, part, full, states[screw.state])
    return full, states, requests


def declared(states):
    """The states the project declares: without those that ask about a screw."""
    return {name: state for name, state in states.items() if not name.startswith(SCREW)}


def _cad():
    from . import cad
    return cad


def _problem(screw, ids, states, requests):
    name = SCREW + screw.id
    if not screw.id or screw.id in ids or TOOL + screw.id in ids \
            or name in states or name in requests:
        return "its name is empty or taken"
    unknown = {*screw.through, screw.into} - ids
    if unknown:
        return f"no such body: {sorted(unknown)}"
    if screw.into in screw.through:
        return "it cannot both pass and hold in one body"
    if not is_axis(screw.axis):
        return f"invalid axis: {screw.axis!r}; write '-Z' or a vector, computed and not rounded, such as (0, sin(t), -cos(t))"
    if len(screw.at) != 3 or not all(map(is_number, screw.at)):
        return f"expected a point of three numbers: {screw.at!r}"
    sizes = (screw.thread_mm, screw.length_mm, *screw.head_mm, *screw.tool_mm,
             *screw.through.values())
    if len(screw.head_mm) != 2 or len(screw.tool_mm) != 2 \
            or not all(is_number(value) and value > 0 for value in sizes):
        return "expected positive sizes; head_mm and tool_mm are (diameter, length)"
    if sum(screw.through.values()) >= screw.length_mm:
        return f"it is too short to reach {screw.into!r}"
    if screw.state not in states:
        return f"no state {screw.state!r}"
    return None


def screw_part(cad, screw):
    shape = screw.shape
    if shape is None:
        diameter, height = screw.head_mm
        shape = (cad.cylinder(diameter, 0, height)
                 + cad.cylinder(screw.thread_mm, -screw.length_mm, 0))
    else:
        larger = _larger(cad, screw)
        if larger:
            raise ValueError(f"screw {screw.id!r}: its shape is {larger}")
    return cad.solid(screw.id, cad.placed(shape, screw.at, screw.axis), screw.body or BOUGHT)


def _larger(cad, screw):
    """What of an own shape sticks out of the declared sizes, or None."""
    (diameter, height), length = screw.head_mm, screw.length_mm
    x0, x1, y0, y1, z0, z1 = cad.bounds(screw.shape)
    if max(-x0, x1, -y0, y1) > diameter / 2 + DRAWN_MM or z1 > height + DRAWN_MM:
        return "wider or higher than head_mm"
    if z0 < -length - DRAWN_MM:
        return "longer than length_mm"
    if height < length:
        below = screw.shape & cad.box(-diameter, diameter, -diameter, diameter,
                                      -length - 1, -height)
        thread = cad.cylinder(screw.thread_mm + 2 * DRAWN_MM, -length - 1, 0)
        if cad.volume(below - thread) > NOISE_MM3:
            return "thicker than thread_mm below the head"
    return None


def _added(scene, parts):
    return replace(scene, instances=scene.instances + parts)


def _with(state, screws):
    """The state with the screws: one it does not mention is installed with
    the bodies it holds together."""
    installed, absent, mated = list(state.installed), dict(state.absent), dict(state.mated)
    for screw in screws:
        if screw.id not in installed and screw.id not in absent:
            missing = [key for key in (*screw.through, screw.into) if key not in installed]
            if missing:
                absent[screw.id] = f"a screw: not without {', '.join(missing)}"
            else:
                installed.insert(0, screw.id)  # a disassembly tries it first
        pair = screw.id, screw.into
        if screw.id in installed and pair not in mated and pair[::-1] not in mated:
            mated[pair] = THREAD
    return replace(state, installed=tuple(installed), absent=absent, mated=mated)


def _access(cad, screw, part, scene, state):
    """(state, request): the head, as wide as the tool, leaves along the axis
    as far as the tool is long, and no less than the screw is."""
    if screw.id not in state.installed:
        raise ValueError(f"screw {screw.id!r}: it is not installed in its state {state.name!r}")
    name, tool = SCREW + screw.id, TOOL + screw.id
    width = max(screw.head_mm[0], screw.tool_mm[0])
    # No Body: the declared size holds its margin, and the seat may be touched.
    head = cad.solid(tool, cad.placed(cad.cylinder(width, 0, screw.head_mm[1]),
                                      screw.at, screw.axis))
    others = tuple(other for other in scene.instances if other.id != screw.id)
    state = replace(state, name=name, installed=(
        *(key for key in state.installed if key != screw.id), tool))
    away = opposite(screw.axis)
    if not isinstance(away, str):  # tidy in the answers
        away = tuple(round(value, 6) for value in unit(away))
    stroke = max(screw.tool_mm[1], screw.length_mm)
    path = Operation(f"out {said(away)}", (Step(away, stroke),))
    return state, dict(state=name, group=(tool,), limit_mm3=0.0, paths=[path],
                       scene=replace(scene, instances=(*others, head)), screw=(screw, part))


def faults(scene, screw, part):
    """What is wrong with how a screw sits: [(body, why)]."""
    from . import cad
    names = (*screw.through, screw.into)
    solids = {one.id: one.shape if one.shape is not None else cad.box(*one.bounds)
              for one in scene.instances if one.id in names}
    length, thread = screw.length_mm, screw.thread_mm

    def common(shape, body):
        return cad.volume(shape & solids[body])

    def disc(diameter, z0, z1):
        return cad.placed(cad.cylinder(diameter, z0, z1), screw.at, screw.axis)

    found = []
    if screw.through:  # the real head, so that a countersunk one is felt too
        pushed = part.shape.moved(cad.cad.Location(along(screw.axis, SLAB_MM)))
        if common(pushed, names[0]) <= common(part.shape, names[0]) + NOISE_MM3:
            found.append((names[0], f"the head does not rest on it within {SLAB_MM} mm"))
    depth = 0.0
    for one, other in zip(names, names[1:]):
        depth += screw.through[one]
        for body, low in ((one, -depth), (other, -depth - SLAB_MM)):
            if common(disc(screw.head_mm[0], low, low + SLAB_MM), body) <= NOISE_MM3:
                found.append((body, f"not there {depth:g} mm under the seat: "
                                    "the declared thickness does not fit"))
    shank = disc(thread, -length, -depth)
    if common(shank, screw.into) <= NOISE_MM3 \
            and shank.distance_to(solids[screw.into]) > HOLDS_MM:
        found.append((screw.into, NO_THREAD))
    core = disc(CORE * thread, -length, 0)
    found += [(body, NO_HOLE) for body in names
              if common(core, body) > NOISE_MM3]
    return found


def _joints(scene):
    """A rigid joint between every two neighbours along a screw; only strength
    reads them, and it needs loads."""
    found = []
    for screw in scene.screws if scene.loads else ():
        way, depth = along(screw.axis, 1.0), 0.0
        names = (*screw.through, screw.into)
        for one, other in zip(names, names[1:]):
            depth += screw.through[one]
            point = tuple(p + depth * w for p, w in zip(screw.at, way))
            radius = screw.head_mm[0] / 2
            cases = _left(scene, {one, other}, point, radius)
            if cases != ():
                found.append(Joint(one, other, at=(point, radius), axis=way, cases=cases))
    return tuple(found)


def _left(scene, pair, point, radius):
    """The cases the automatic joint is for: None, all of them, when the project has
    not joined the two here itself; (), none, when its joint is in every case; else
    the cases that its joints leave out."""
    own = [joint.cases for joint in scene.joints if {joint.a, joint.b} == pair
           and (joint.kind != "stop" if joint.at is None
                else math.dist(joint.at[0], point) <= radius)]
    if not own:
        return None
    if None in own:
        return ()
    return tuple(sorted(({load.case for load in scene.loads} | set(scene.limits))
                        - set().union(*own)))
