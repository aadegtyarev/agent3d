"""What a project says about its picture sheets: SHEETS = {name: Sheet} in
model3d.py, drawn by `agent3d picture --sheet NAME`. Points are in the
coordinates of the model, mm.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import dataclass


@dataclass(frozen=True)
class Label:
    """A text with an arrow to a body (its ID) or to a point."""
    text: str
    at: str | tuple


@dataclass(frozen=True)
class Segment:
    """A line between two points, seen through everything."""
    a: tuple
    b: tuple
    text: str = ""
    color: str = "#222222"


@dataclass(frozen=True)
class Panel:
    """One view. Names and values are those of the command line: view is --from,
    bodies is --body; what is left out is as in `agent3d picture`."""
    caption: str = ""
    model: str = None
    params: dict = None
    state: str = None
    view: str = "iso"
    cut: str = None
    bodies: tuple = ()
    hide: tuple = ()
    marks: tuple = ()
    overlay: tuple = ()
    """several assemblies in one view, each a state name or a dict of params:
    what is the same in all is solid, the rest see-through"""
    frame: tuple = None
    """((x0, x1), (y0, y1), (z0, z1)): the box that fills the panel, to come
    close; None: the drawn bodies"""

    def __post_init__(self):  # one thing without its comma is that thing
        for name, one in (("bodies", str), ("hide", str), ("marks", (Label, Segment)),
                          ("overlay", (str, dict))):
            value = getattr(self, name)
            if isinstance(value, one):
                object.__setattr__(self, name, (value,))


@dataclass(frozen=True)
class Sheet:
    panels: tuple
    title: str = ""
    columns: int = None
    """panels in a row; None: about as many as there are rows"""

    def __post_init__(self):
        if isinstance(self.panels, Panel):
            object.__setattr__(self, "panels", (self.panels,))


def sheets_of(module):
    """SHEETS of the project, checked as far as it needs no model."""
    found = getattr(module, "SHEETS", {})
    if not isinstance(found, dict) or not all(isinstance(name, str) for name in found):
        raise ValueError("SHEETS must be {name: Sheet([Panel(...), ...])}")
    for name, sheet in found.items():
        problem = _problem(sheet)
        if problem:
            raise ValueError(f"SHEETS[{name!r}]: {problem}")
    return found


def _problem(sheet):
    if not isinstance(sheet, Sheet):
        return "not a Sheet([Panel(...), ...])"
    if not (isinstance(sheet.panels, (tuple, list)) and sheet.panels
            and all(isinstance(panel, Panel) for panel in sheet.panels)):
        return 'the panels come first: Sheet([Panel(...), ...], title="...")'
    if not isinstance(sheet.title, str):
        return f"title takes a text, not {sheet.title!r}"
    if sheet.columns is not None and not (type(sheet.columns) is int and sheet.columns > 0):
        return f"columns takes a whole number from 1, not {sheet.columns!r}"
    return None
