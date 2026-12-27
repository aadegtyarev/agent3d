"""`agent3d export mujoco`: one state of the model for the simulator."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from pathlib import Path

from agent3d import project
from agent3d.common import build, command_line
from agent3d.commands.look import safe
from agent3d.commands.moves import state_of

LIMITATION = ("Bodies, masses, shapes and hinges only: friction, damping, stiffness, motors, "
              "sensors and control are not set, MuJoCo's defaults stand there until the "
              "project sets them. Nothing is simulated here. Soft bodies are rigid. "
              "MuJoCo does not collide a body with the one that carries it. Collision "
              "shapes depart from the solids as `shapes` says.")


def export(args):
    module = project.open_project(args.project)
    from agent3d import collision, mjcf  # the CAD kernel, VTK and CoACD
    scene, states, _ = build(module, args)
    state = state_of(args, "export mujoco", scene, states)
    folder = args.out or f"{safe(scene.model)}-mujoco"
    return {**project.head(args, scene), "state": state.name,
            **mjcf.write(scene, state, folder, cache=Path(module.__file__).parent / ".cache" / safe(args.model or scene.model),
                         timeout=args.timeout or collision.TIMEOUT),
            "limitation": LIMITATION,
            "next": [command_line(args, "rest", ("--state", state.name))]}
