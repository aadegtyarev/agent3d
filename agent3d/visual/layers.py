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
from matplotlib.colors import to_hex

OVER = "#d000ff"
GREY = "#b8b8b8"
NOTE = ("Tension only: compression reads 0. The map is averaged; the peak of the answer "
        "may be higher than any colour. At the edges of joints, contacts, loads and "
        "sharp corners it may read 2 to 5 times too low.")
MAP = "viridis"
"""its colours keep apart from OVER for colour-blind people too"""
_MAP = matplotlib.colormaps[MAP]
STOPS = [to_hex(_MAP(t)) for t in np.linspace(0, 1, 17)]


def of_case(entries, case):
    """{body: field entry} of one case."""
    return {entry["body"]: entry for entry in entries.values() if entry["case"] == case}


def peak_text(entry):
    limit = f" of {entry['limit_mpa']:g}" if entry["limit_mpa"] else ""
    return (f"peak {entry['peak_mpa']:.3g}{limit} MPa, {entry['body']}: {entry['status']} "
            f"(mesh {entry['mesh_mm']:g} mm)")


def stress(case, bodies):
    """The layer of one case: top is the largest limit, and a body with a lower limit is
    scaled up so that its own limit lands on top (colours say "near the limit"; with one
    limit the values are MPa). A pair without a limit is left out."""
    bodies = {body: entry for body, entry in bodies.items() if entry["limit_mpa"]}
    top = max((entry["limit_mpa"] for entry in bodies.values()), default=0)
    return dict(
        id=f"stress:{case}", case=case, title=f"stress, {case}", stops=STOPS, over=OVER,
        note=NOTE, unit="MPa, top = limit",
        top=top,
        values={body: np.maximum(entry["mpa"], 0) * top / entry["limit_mpa"]
                for body, entry in bodies.items()},
        marks=[dict(at=entry["at"], text=peak_text(entry)) for entry in bodies.values()
               if entry["at"]])


def displacement(case, bodies):
    return dict(
        id=f"displacement:{case}", case=case, title=f"displacement, {case}", stops=STOPS,
        unit="mm", top=float(max(entry["mm"].max() for entry in bodies.values())),
        values={body: entry["mm"] for body, entry in bodies.items()}, marks=[])


def key(body):
    """The name of a body in the page: "/" separates the levels of its tree."""
    return body.replace("/", "|")


def temperature(report, drawn):
    """A layer per option of a heat answer: the high end at typical load, one
    value per body, on one scale from the coldest room."""
    rows = {row["body"]: row for row in report["temperatures_c"] if row["body"] in drawn}
    options = [one["option"] for one in report["options"]]
    top = max((row[name][1] for row in rows.values() for name in options), default=0)
    return [dict(
        id=f"temperature:{name}", case="heat", title=f"temperature, {name}", unit="°C",
        bottom=report["ambient_c"][0], top=top, stops=STOPS, none="no temperature",
        note="The high end of a range at typical load; one value for the whole body, "
             "not a map inside it.",
        bodies={key(body): dict(v=row[name][1]) for body, row in rows.items()}, marks=[])
        for name in options]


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
            layer["bodies"] = {key(body): dict(surface=f"{case}/{body}", v=_packed(value, "<f4"))
                               for body, value in values.items()}
            if layer["bodies"]:
                layers.append(layer)
    return surfaces, layers
