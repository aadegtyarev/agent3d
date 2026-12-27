"""How a group moves: an ordered list of steps. Units: mm, degrees.

A step is a translation along a signed coordinate axis. Several steps
describe a path, for example a sideways shift followed by a lift.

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

from .boxes import AXES, is_number


@dataclass(frozen=True)
class Step:
    axis: str = None
    stroke: float = 0.0
    mode: str = "sweep"
    angle_deg: float = 0.0
    about: tuple = None
    turn_axis: str | tuple = None

    def __post_init__(self):
        for name, value in list(vars(self).items()):
            if hasattr(value, "tolist"):  # numpy
                value = value.tolist()
            if isinstance(value, list):
                value = tuple(value)
            object.__setattr__(self, name, value)

    def __repr__(self):
        # A straight step reads as it always did: --since compares these words.
        turn = (f", angle_deg={self.angle_deg!r}, about={self.about!r}, "
                f"turn_axis={self.turn_axis!r}" if self.angle_deg else "")
        return f"Step(axis={self.axis!r}, stroke={self.stroke!r}, mode={self.mode!r}{turn})"

    def problem(self):
        """What is wrong with the step and what to write, or None."""
        if self.mode not in ("sweep", "shift"):
            return "expected a sweep or a shift: write mode='sweep' or mode='shift'"
        if not is_number(self.angle_deg):
            return "expected a finite angle_deg"
        return self._turn_problem() if self.angle_deg else self._straight_problem()

    def _straight_problem(self):
        if self.about is not None or self.turn_axis is not None:
            return "about and turn_axis belong to a turn: add angle_deg, or leave them out"
        if self.axis not in AXES:
            return (f"invalid axis: {self.axis!r}; write one of {', '.join(AXES)} "
                    "(a vector needs angle_deg)")
        if not is_number(self.stroke) or self.stroke <= 0:
            return "expected a positive finite stroke"
        return None

    def _turn_problem(self):
        if not _is_point(self.about):
            return "a turning step takes about=(x, y, z), a point of its axis"
        if not _is_axis(self.turn_axis):
            return (f"invalid turn_axis: {self.turn_axis!r}; write '+Y' or a vector such as "
                    "(0, 1, 0)")
        if not is_number(self.stroke) or self.stroke < 0:
            return "expected a nonnegative finite stroke"
        if self.stroke and not _is_axis(self.axis):
            return (f"invalid axis: {self.axis!r}; a stroke goes along '-X' or a vector such "
                    "as (-1, 0, 0.2)")
        return None


def _is_point(value):
    return isinstance(value, tuple) and len(value) == 3 and all(map(is_number, value))


def _is_axis(value):
    return value in AXES if isinstance(value, str) else _is_point(value) and any(value)


@dataclass(frozen=True)
class Operation:
    name: str
    steps: tuple

    @property
    def turns(self):
        return any(step.angle_deg for step in self.steps)

    def problem(self):
        """(number of the step, what is wrong with it) or None."""
        if not self.steps:
            return 0, "expected an operation with at least one step"
        for number, step in enumerate(self.steps, start=1):
            why = step.problem()
            if why:
                return number, why
        if self.steps[-1].mode == "shift":
            return len(self.steps), (f"operation {self.name!r} ends with a shift: nothing "
                                     "would be checked at its end; add a sweep")
        return None
