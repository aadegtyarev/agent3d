"""How a group moves: an ordered list of steps.

One step is a translation along a signed coordinate axis. Several steps
describe a path, for example a sideways shift followed by a lift. Units: mm.

A step is either a `sweep`, which the check follows along the whole way,
or a `shift`, which only relocates the group: the rule of a service
operation moves a module sideways and lifts it out, and the region it passes
through on the way sideways is not part of the path.

A step with angle_deg also turns the group, evenly with its shift: by the
right-hand rule about the axis through `about` along `turn_axis`, which
travels with the shift. `about` is in the coordinates of the model, where the
axis is when the step begins. turn_axis, and the axis of such a step, is a
signed axis or any vector.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    axis: str = None
    stroke: float = 0.0
    mode: str = "sweep"
    angle_deg: float = 0.0
    about: tuple = None
    turn_axis: str | tuple = None

    def __repr__(self):
        # A straight step reads as it always did: --since compares these words.
        turn = (f", angle_deg={self.angle_deg!r}, about={self.about!r}, "
                f"turn_axis={self.turn_axis!r}" if self.angle_deg else "")
        return f"Step(axis={self.axis!r}, stroke={self.stroke!r}, mode={self.mode!r}{turn})"


@dataclass(frozen=True)
class Operation:
    name: str
    steps: tuple

    @property
    def turns(self):
        return any(step.angle_deg for step in self.steps)
