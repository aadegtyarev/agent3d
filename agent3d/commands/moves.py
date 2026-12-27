"""`agent3d disassemble`, `rest`, `drop`, `heat`, `stack` and `sight`: the commands about one state."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from collections import Counter
from dataclasses import replace

from agent3d import project, screws, wires
from agent3d.answer import BAD_REQUEST, NOT_FOUND, Refusal
from agent3d.checks.clearance import declared_bases
from agent3d.checks.apart import disassemble as take_apart
from agent3d.common import build, command_line, select
from agent3d.commands.check import options
from agent3d.scene import in_state

AT_REST = ("Slow tipping without a push or momentum: the bodies of the state as one rigid "
           "thing on a flat hard floor, no slipping, wheels locked, motors not counted.")
STRAIGHT = ("Straight moves along the axes only, one body or declared group at a "
            "time; no turning, no tools or hands; flexible parts are not modelled. "
            "The numerical accuracy of the CAD kernel is not established.")


def state_of(args, command, scene, states, own=None):
    """The state a record names itself (own), else that of --state, else the only
    one; checked against the scene."""
    if own and args.state not in (None, own):
        raise Refusal(BAD_REQUEST, f"--state {args.state}: what is asked names the state "
                                   f"{own!r} itself; leave --state out")
    name = own or args.state
    own_states = screws.declared(states)
    if name is None and len(own_states) == 1:
        name, = own_states
    if name is None:
        raise Refusal(BAD_REQUEST, "this project has several states: name one with --state",
                      states=sorted(own_states),
                      next=[command_line(args, command, ("--state", one))
                            for one in list(own_states)[:3]])
    if name not in states:
        raise Refusal(NOT_FOUND, "no such state of this project", state=name,
                      states=sorted(states))
    problem = project.state_problem(scene, states[name])
    if problem:
        raise Refusal(BAD_REQUEST, problem)
    return states[name]


def rest(args):
    module = project.open_project(args.project)
    from agent3d.rest import rest as lie
    scene, states, _ = build(module, args)
    state = state_of(args, "rest", scene, states)
    return {**project.head(args, scene), "state": state.name,
            **lie([part for part in in_state(scene, state).instances
                   if part.id in state.installed]),
            "limitation": AT_REST}


NO_ENCLOSURE = ('this model declares no enclosure. In model3d.py: '
                'Scene(…, heat=Enclosure(bodies=("box", "lid"))) and, on each body that '
                'gives off heat, Body(…, power_w=2.5, max_c=70); see '
                f"{project.PAGES / 'heat.md'}")


def heat(args):
    module = project.open_project(args.project)
    from agent3d import thermal
    scene, states, _ = build(module, args)
    if scene.heat is None:
        raise Refusal(BAD_REQUEST, NO_ENCLOSURE)
    state = state_of(args, "heat", scene, states)
    found = thermal.answer(scene, state)
    loose = sorted(part.id for part in wires.installed(scene, state))
    return {**project.head(args, scene), "state": state.name, **found,
            **({"wires_left_out": loose} if loose else {}),
            "next": [command_line(args, "picture", ("--state", state.name),
                                  *(("--hide", one) for one in scene.heat.bodies))]}


UNSEEN = ("Only the loop as declared, sizes along the axis between flat faces: not a "
          "body the loop does not name, tilt, flatness, bent walls, elephant foot, a "
          "sideways position or a fit of diameters. The drawn sizes themselves are not "
          "judged. Assumed tolerances are not your printer's: measure, then set "
          "measured_mm. RSS takes the deviations as independent, centred and normal, "
          "each ± three sigma; copies of one print share their errors, which only the "
          "worst case covers.")
NO_CHAINS = ('this model declares no tolerance chain. In model3d.py: Scene(…, chains=('
             'Chain("lid closes", ("battery", "box", "lid"), axis="+Z", at_least_mm=0.2),)); '
             f"see {project.PAGES / 'stack.md'}")


def stack(args):
    module = project.open_project(args.project)
    from agent3d import stack as chains
    scene, states, _ = build(module, args)
    if not scene.chains:
        raise Refusal(BAD_REQUEST, NO_CHAINS)
    wanted = select([chain.name for chain in scene.chains], args.chain, "chain")
    found = [(chain, *_chain(args, chains, scene, states, chain))
             for chain in scene.chains if chain.name in wanted]
    records = [record for _, record, _ in found]
    problems = [{key: record.get(key) for key in ("chain", "result", "why", "assumed")}
                for record in records if record["result"] != "within_limit"]
    cuts = [command_line(args, "picture", ("--cut", _cut(chain.axis, point)))
            for chain, record, point in found if point and record["result"] != "within_limit"]
    return {**project.head(args, scene),
            "summary": dict(Counter(record["result"] for record in records)),
            "problems": problems, "chains": records, "limitation": UNSEEN,
            **({"next": cuts[:1]} if cuts else {})}


def _chain(args, chains, scene, states, chain):
    state = state_of(args, "stack", scene, states, chain.state)
    out = set(state.excluded) | {screw.id for screw in scene.screws}
    out |= {part.id for part in scene.instances if part.wire}
    parts = {part.id: part for part in in_state(scene, state).instances
             if part.id in state.installed and part.id not in out}
    record, point = chains.answer(parts, chain)
    return {**record, "state": state.name}, point


def _cut(axis, point):
    """A section along the axis of a chain, through its gap."""
    across = "Y" if axis[1] == "X" else "X"
    return f"{across}={point['XYZ'.index(across)]:.4g}"


UNLIT = ("Rays on a grid of step_deg: a body thinner than missed_below_mm at reach_mm may "
         "pass between them, and a thin wire right across the whole field can be missed; "
         "curved surfaces are triangles up to curved_mm off. Only the bodies drawn, "
         "in the pose drawn, all opaque: not glare, crosstalk, a window's own "
         "reflections or lens distortion. edge_deg: the outline of the spot over a straight "
         "edge; not how much of it the sensor needs, its delay or the braking distance.")
NO_SIGHTS = ('this model declares no field of view. In model3d.py: Scene(…, sights=('
             'Sight("camera", at=(40, 0, 20), axis="+X", fov_deg=(96, 72), reach_mm=300, '
             f'ignore=("camera",)),)); see {project.PAGES / "sight.md"}')


def sight(args):
    module = project.open_project(args.project)
    from agent3d import sight as fields
    scene, states, _ = build(module, args)
    if not scene.sights:
        raise Refusal(BAD_REQUEST, NO_SIGHTS)
    wanted = select([one.name for one in scene.sights], args.sight, "sight")
    records = [_sight(args, fields, scene, states, one)
               for one in scene.sights if one.name in wanted]
    problems = [{key: record[key] for key in ("sight", "result", "why") if key in record}
                | {"bodies": [row["body"] for row in record.get("bodies", ())] or record.get("inside", [])}
                for record in records if record["result"] != "clear"]
    drawn = [command_line(args, "picture", ("--sight", row["sight"]), ("--state", row["state"]))
             for row in records if row["result"] == "blocked"]
    return {**project.head(args, scene),
            "summary": dict(Counter(record["result"] for record in records)),
            "problems": problems, "sights": records, "limitation": UNLIT,
            **({"next": drawn[:1]} if drawn else {})}


def _sight(args, fields, scene, states, one):
    state = state_of(args, "sight", scene, states, one.state)
    parts = {part.id: part for part in in_state(scene, state).instances
             if part.id in state.installed}
    if gone := [name for name in (*one.ignore, *one.wheels) if name not in parts]:
        raise Refusal(BAD_REQUEST, f"sight {one.name!r} names bodies that are absent in the "
                                   f"state {state.name!r}: {', '.join(gone)}")
    return {**fields.answer(parts, one), "state": state.name}


FELL = ("A flat hard floor without rotation: not a table edge, a step or a pebble, which "
        "reach deeper; not a second hit or the strength of parts. Soft bodies squash without "
        "spreading or pushing back what is behind them, sprung ones give without friction; "
        "a soft body's own thickness counts as travel unless its travel_mm or wall_mm says "
        "otherwise. The g is of one mass that stops at once: no rate effects of the material; "
        "with force curves it is taken in the directions of the hull faces, the axes, the "
        "rests and a 1.5° grid, not in all.")
NO_DROP = ('this model declares no fall. In model3d.py: Scene(…, drop=Drop(height_mm=700, '
           'travel_mm=7, soft=(Soft(("tyre_l", "tyre_r"), travel_mm=9),))); '
           f"see {project.PAGES / 'drop.md'}")


def drop(args):
    module = project.open_project(args.project)
    from agent3d import drop as fall
    scene, states, _ = build(module, args)
    if scene.drop is None:
        raise Refusal(BAD_REQUEST, NO_DROP)
    state = state_of(args, "drop", scene, states, scene.drop.state)
    parts = [part for part in in_state(scene, state).instances if part.id in state.installed
             and not (part.body and part.body.made == "virtual")]
    return {**project.head(args, scene), "state": state.name,
            **fall.answer(parts, scene.drop), "limitation": FELL}


def _verdict(state, stuck):
    if stuck:
        return f"stuck: {', '.join(stuck)}"
    if len(set(state.installed) - set(state.excluded)) < 2:
        return "one body: nothing to take apart"
    return "everything comes apart"


def disassemble(args):
    module = project.open_project(args.project)
    scene, states, requests = build(module, args)
    state = state_of(args, "disassemble", scene, states)
    groups = {tuple(r["group"]) for r in requests.values()
              if "group" in r and "scene" not in r}
    loose = sorted(part.id for part in wires.installed(scene, state))
    state = replace(state, excluded={**state.excluded, **dict.fromkeys(loose, "a wire")})
    steps, stuck, knots = take_apart(scene, state, groups,
                                     requested=project.declared(requests), **options(args))
    return {**project.head(args, scene), "state": state.name,
            "verdict": _verdict(state, stuck), "stuck": stuck, "steps": steps,
            **({"knots": knots} if knots else {}),
            **({"wires_ignored": loose} if loose else {}),
            **({"declared_bases": bases} if (bases := declared_bases(scene)) else {}),
            "limitation": STRAIGHT}
