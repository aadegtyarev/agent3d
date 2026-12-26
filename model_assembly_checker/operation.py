"""How a group moves: an ordered list of axial steps.

One step is a translation along a signed coordinate axis. Several steps
describe a path, for example a sideways shift followed by a lift. Units: mm.

A step is either a `sweep`, which the check follows along the whole way,
or a `shift`, which only relocates the group: the rule of a service
operation moves a module sideways and lifts it out, and the region it passes
through on the way sideways is not part of the path.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    axis: str
    stroke: float
    mode: str = "sweep"


@dataclass(frozen=True)
class Operation:
    name: str
    steps: tuple
