"""An example project with CAD solids: a battery taken out past a rib.

The template for a project drawn with build123d: the bodies are the solids of
the model, so a rounded edge is a rounded edge for the check. Run it from the
root of the repository: agent3d check --project examples/rounded
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import build123d

from agent3d import Body, Drop, Operation, Scene, Sight, State, Step
from agent3d import cad
from agent3d.build import build
from agent3d.scene import Pair

MODEL = "rounded"
RADIUS = 4.0
SOURCE = "made up for this example; yours: a link to the drawing"


def _battery():
    """A pouch cell 40 x 20 x 10 mm with rounded long edges."""
    cell = cad.box(0, 40, 0, 20, 0, 10)
    return build123d.fillet(cell.edges().filter_by(build123d.Axis.X), radius=RADIUS)


def _rib():
    """A rib of the housing that reaches into the corner of the battery's way."""
    return cad.box(50, 55, 19.5, 25, 9.5, 15)


def _lid():
    return cad.box(0, 40, -2, 22, 11, 13)


# The parts of the model, each built by its own function.
PARTS = {"battery": _battery, "rib": _rib, "lid": _lid}
MADE = {
    "battery": Body(material="pouch_cell", made="bought", source=SOURCE, mass_g=15),
    "rib": Body(material="petg", made="printed", hole=False, fill=0.5),
    "lid": Body(material="petg", made="printed", hole=False, fill=0.5),
}


def load():
    """The scene, its states and its requests."""
    # Only the parts that changed are built; the others come from .cache/.
    scene = Scene(model=MODEL, instances=tuple(
        cad.solid(name, shape, MADE[name]) for name, shape in build(PARTS).items()),
        # A sensor beside the box, looking down and in: see agent3d sight.
        sights=(Sight("eye", at=(70, 10, 30), axis=(-1, 0, -1), cone_deg=30, reach_mm=80,
                      floor_mm=0.0, state="service"),),
        # A fall with nothing soft: agent3d drop answers short.
        drop=Drop(height_mm=500, travel_mm=3),
        pairs=(Pair("rib", "battery", "held", "part of the housing, which is not drawn"),))
    states = {"service": State("service", installed=("battery", "rib"),
                               absent={"lid": "taken off before the battery"})}
    requests = {"battery": dict(state="service", group=("battery",), limit_mm3=0.0,
                                paths=[Operation("out +X", (Step("+X", 60.0),))])}
    return scene, states, requests
