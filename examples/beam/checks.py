"""An example project for the strength check: a beam on a support.

The body is a box and no CAD kernel is needed. Run it from the root of the
repository: strength-check --project examples/beam --case steady --body beam
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from model_assembly_checker import Body, Instance, Joint, Load, Scene, State

MODEL = "beam"

LENGTH_MM = 200.0
WIDTH_MM = 10.0
HEIGHT_MM = 10.0

BOX = (0.0, LENGTH_MM, 0.0, WIDTH_MM, 0.0, HEIGHT_MM)

BEAM = Body(material="petg", made="printed", hole=False, measured=True)

SUPPORT = Joint(a="beam", b=None, kind="support",
                at=((0.0, WIDTH_MM / 2, HEIGHT_MM / 2), 8.0),
                note="the beam is clamped at its left end")

LOADS = (
    Load(case="steady", on="beam",
         at=((LENGTH_MM, WIDTH_MM / 2, HEIGHT_MM / 2), 8.0),
         force_n=(0.0, 0.0, -100.0), kind="steady", state="loaded",
         source="by hand: 100 N down on the right end"),
    Load(case="pull", on="beam",
         at=((LENGTH_MM, WIDTH_MM / 2, HEIGHT_MM / 2), 8.0),
         force_n=(100.0, 0.0, 0.0), kind="steady", state="loaded",
         source="by hand: 100 N along the beam"),
)

LIMITS = {
    "steady": (12.0, ("beam",)),
    "pull": (12.0, ("beam",)),
}


def load():
    """The scene, its states and its requests."""
    body = Instance("beam", BOX, body=BEAM)
    scene = Scene(model=MODEL, instances=(body,),
                  joints=(SUPPORT,), loads=LOADS,
                  limits=LIMITS)
    states = {"loaded": State(name="loaded", installed=("beam",))}
    return scene, states, {}
