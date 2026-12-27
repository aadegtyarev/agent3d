"""Layers of a property over the bodies, for a page and a picture: finished
answers only, nothing is computed here but their colours.

A layer is {id, title, unit, top, stops, over, bodies: {ID: {surface, v} or
{v}}, marks: [{at, text}]}: v is one value per vertex of its surface, or one
number for the whole body (a temperature of a part would be that). A surface
is {xyz, tri}; arrays go into a page as base64 of 32-bit numbers.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from base64 import b64encode

import matplotlib
import numpy as np
from matplotlib.colors import to_hex, to_rgb

OVER = "#d000ff"
GREY = "#b8b8b8"
NOTE = ("At the edges of joints, contacts, loads and sharp corners the map may read "
        "2 to 5 times too low.")
_MAP = matplotlib.colormaps["turbo"]
STOPS = [to_hex(_MAP(t)) for t in np.linspace(0, 1, 17)]


def colours(values, top):
    """(n, 3) sRGB of values on a scale 0..top; what is above it is OVER."""
    share = np.clip(np.asarray(values) / (top or 1), 0, None)
    rgb = _MAP(np.minimum(share, 1.0))[:, :3]
    rgb[share > 1] = to_rgb(OVER)
    return rgb


def of_case(entries, case):
    """{body: field entry} of one case."""
    return {entry["body"]: entry for entry in entries.values() if entry["case"] == case}


def peak_text(entry):
    limit = f" of {entry['limit_mpa']:g}" if entry["limit_mpa"] else ""
    return f"peak {entry['peak_mpa']:.3g}{limit} MPa, {entry['body']}: {entry['status']}"


def stress(case, bodies):
    """The layer of one case: MPa when the bodies have one limit, else percent
    of the limit of each. A pair without a limit is left out."""
    bodies = {body: entry for body, entry in bodies.items() if entry["limit_mpa"]}
    limits = {entry["limit_mpa"] for entry in bodies.values()}
    one = len(limits) == 1
    return dict(
        id=f"stress:{case}", title=f"stress, {case}", stops=STOPS, over=OVER, note=NOTE,
        unit="MPa, top = limit" if one else "% of the limit",
        top=limits.pop() if one else 100.0,
        values={body: np.maximum(entry["mpa"], 0) * (1 if one else 100 / entry["limit_mpa"])
                for body, entry in bodies.items()},
        marks=[dict(at=entry["at"], text=peak_text(entry)) for entry in bodies.values()
               if entry["at"]])


def displacement(case, bodies):
    return dict(
        id=f"displacement:{case}", title=f"displacement, {case}", stops=STOPS, unit="mm",
        top=float(max(entry["mm"].max() for entry in bodies.values())),
        values={body: entry["mm"] for body, entry in bodies.items()}, marks=[])


def _packed(array, kind):
    return b64encode(np.ascontiguousarray(array, kind).tobytes()).decode()


def for_page(entries, drawn):
    """(surfaces, layers) of the drawn bodies, ready for JSON."""
    surfaces, layers = {}, []
    for case in sorted({entry["case"] for entry in entries.values()}):
        bodies = {key: entry for key, entry in of_case(entries, case).items() if key in drawn}
        if not bodies:
            continue
        for body, entry in bodies.items():
            surfaces[f"{case}/{body}"] = dict(xyz=_packed(entry["xyz"], "<f4"),
                                              tri=_packed(entry["tri"], "<u4"))
        for layer in (stress(case, bodies), displacement(case, bodies)):
            values = layer.pop("values")
            layer["bodies"] = {body: dict(surface=f"{case}/{body}", v=_packed(value, "<f4"))
                               for body, value in values.items()}
            if layer["bodies"]:
                layers.append(layer)
    return surfaces, layers
