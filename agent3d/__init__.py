"""The tasks of an agent on a product from its 3D model: checks of its
assembly, the strength of its parts, rest on a floor, sheets with sizes.

What the model3d.py of a project needs to describe its model is imported from
here; the CAD module (cad) and the build cache (build) are imported
on their own, because they are heavier.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from .operation import Operation, Step
from .pictures import Label, Panel, Segment, Sheet
from .scene import Body, Chain, Cooling, Drop, Enclosure, FOR_GOOD, Group, Hinge, Instance, Joint, Load, Pair, PrintSettings, Printer, Scene, Screw, Sight, Soft, State, conduction, series

__all__ = ["Body", "Chain", "Cooling", "Drop", "Enclosure", "FOR_GOOD", "Group", "Hinge", "Instance", "Joint", "Label", "Load", "Operation", "Pair", "Panel", "PrintSettings", "Printer", "Scene", "Screw", "Sight", "Soft",
           "Segment", "Sheet", "State", "Step", "conduction", "series"]


def __getattr__(name):
    """load, the questions (overlaps, sweep, ...), Model and Part: imported when asked for, they
    are heavy."""
    if name in ("Model", "Part", "load", "overlaps", "sweep", "near", "section", "holes",
                "screws", "thin", "fit", "without"):
        from . import ask
        return getattr(ask, name)
    raise AttributeError(f"module 'agent3d' has no attribute {name!r}")
