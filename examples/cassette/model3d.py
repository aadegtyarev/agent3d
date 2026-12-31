"""An example project: a synthetic drawer with a protruding tab.

The bodies are boxes and no CAD kernel is needed. Run it from the root of
the repository: agent3d ready --project examples/cassette
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from agent3d import Body, Instance, Operation, Scene, State, Step
from agent3d.scene import Pair

MODEL = "cassette"
STROKE = 12.0
LIMIT = 0.0


# The bodies of this project are made of: the drawer is printed, the stop is
# bought. The project says which material and how much it knows itself. The
# stop is drawn from a catalogue size, so it was never measured: the core
# default of 1 mm applies, this project does not override it.
BODY = Body(material="petg", made="printed", hole=False, measured=True)
STOP = Body(material="pouch_cell", made="bought", measured=False,
            source="made up for this example; yours: a link to the drawing")

# What-if questions: a body that grew or moved.
VARIANTS = {
    "longer_tab": [dict(instance="tab", axis="+X", grow_mm=3.0)],
    "stop_moved": [dict(instance="stop", axis="-Y", move_mm=2.0)],
}

# The parameters of another build of the model.
PARAMETERS = {
    "tab_mm": "how far the tab sticks out of the drawer, mm",
}


def load():
    """The scene, its states and its requests."""
    return assemble()


def assemble(params=None):
    """The scene, its states and its requests, built with other parameters."""
    params = dict(params or {})
    unknown = set(params) - set(PARAMETERS)
    if unknown:
        raise ValueError(f"unknown parameters: {sorted(unknown)}")
    tab = 4 + float(params.get("tab_mm", 2.0))
    body = Instance("body", (0, 1, 0, 4, 0, 4), body=BODY)
    tab_body = Instance("tab", (0, 1, 4, tab, 0, 4), body=BODY)
    stop = Instance("stop", (4, 5, 5, 6, 0, 4), body=STOP)
    scene = Scene(model=MODEL, instances=(body, tab_body, stop), pairs=(
        Pair("tab", "body", "held", "a dovetail on the drawer, which is not drawn"),
        Pair("stop", "body", "held", "screwed to the cabinet, which is not drawn")))
    states = {
        "empty": State(name="empty", installed=("body", "tab"),
                       absent={"stop": "the stop is not installed"}),
        "with_stop": State(name="with_stop", installed=("body", "tab", "stop")),
    }
    return scene, states, _requests()


def _draw(side):
    return Operation(name=f"draw out {side}", steps=(Step(side, STROKE),))


def _requests():
    drawer = dict(group=("body", "tab"), limit_mm3=LIMIT)
    requests = {f"drawer{side}": dict(drawer, state="empty", paths=[_draw(side)])
                for side in ("+X", "-X")}
    requests["drawer+X_stop"] = dict(drawer, state="with_stop", paths=[_draw("+X")])
    # One answer per connector: every way is tried, free_paths names the free ones.
    requests["drawer_any_side"] = dict(drawer, state="with_stop",
                                       paths=[_draw("+X"), _draw("-X")],
                                       every_path=True)
    return requests
