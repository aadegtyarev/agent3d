"""`agent3d disassemble`, `rest` and `heat`: the commands about one state."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from agent3d import project
from agent3d.answer import BAD_REQUEST, NOT_FOUND, Refusal
from agent3d.checks.disassemble import disassemble as take_apart
from agent3d.common import build, command_line
from agent3d.commands.check import options

AT_REST = ("Slow tipping without a push or momentum: the bodies of the state as one rigid "
           "thing on a flat hard floor, no slipping, wheels locked, motors not counted.")
STRAIGHT = ("Straight moves along the axes only, one body or declared group at a "
            "time; no turning, no tools or hands; flexible parts are not modelled. "
            "The numerical accuracy of the CAD kernel is not established.")


def state_of(args, command, scene, states):
    """The state of --state, else the only one, checked against the scene."""
    name = args.state
    if name is None and len(states) == 1:
        name, = states
    if name is None:
        raise Refusal(BAD_REQUEST, "this project has several states: name one with --state",
                      states=sorted(states),
                      next=[command_line(args, command, ("--state", one))
                            for one in list(states)[:3]])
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
            **lie([part for part in scene.instances if part.id in state.installed]),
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
    return {**project.head(args, scene), "state": state.name, **found,
            "next": [command_line(args, "picture", ("--state", state.name),
                                  *(("--hide", one) for one in scene.heat.bodies))]}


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
    steps, stuck = take_apart(scene, state, groups, **options(args))
    return {**project.head(args, scene), "state": state.name,
            "verdict": _verdict(state, stuck), "stuck": stuck, "steps": steps,
            "limitation": STRAIGHT}
