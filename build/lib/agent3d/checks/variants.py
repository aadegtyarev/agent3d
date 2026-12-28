"""A what-if question: a scene with some bodies changed.

An edit names an instance, a signed axis and what happens to the body: it
grows (grow_mm) or moves (move_mm). A box is changed by arithmetic, a solid
by the CAD kernel; a solid that is not a box can only be moved.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace

from agent3d.answer import NOT_FOUND, Refusal
from agent3d.boxes import along, grown_box, is_number, shifted


def edits(module, name):
    """The edits of a variant of a project."""
    known = getattr(module, "VARIANTS", {})
    if name not in known:
        raise Refusal(NOT_FOUND, "no such variant of this project", variant=name,
                      variants=sorted(known))
    return known[name]


def apply(scene, edits):
    """A new scene with the edits applied."""
    by_id = {edit["instance"]: edit for edit in edits}
    if len(by_id) != len(edits):
        raise ValueError("two edits name the same body")
    unknown = set(by_id) - {part.id for part in scene.instances}
    if unknown:
        raise ValueError(f"no such instance in the scene: {sorted(unknown)}")
    screwed = set(by_id) & {screw.id for screw in scene.screws}
    if screwed:  # its access would stay where the record says
        raise ValueError(f"a variant cannot edit a screw: {sorted(screwed)}")
    return replace(scene, instances=tuple(
        change(part, by_id[part.id]) if part.id in by_id else part
        for part in scene.instances))


def apply_to_states(states, edits):
    """The states, with the edits applied to their own shapes of the bodies."""
    by_id = {edit["instance"]: edit for edit in edits}
    return {name: replace(state, shapes={key: _shape(key, shape, by_id[key]) if key in by_id
                                         else shape for key, shape in state.shapes.items()})
            for name, state in states.items()}


def _shape(key, shape, edit):
    from agent3d import cad
    return change(cad.solid(key, shape), edit).shape


def apply_to_requests(requests, edits):
    """The requests, with the edits applied to the scenes of their own.

    A scene of its own may hold only a part of the model: an edit of a body
    that is not in it does not concern it.
    """
    return {name: _edited(request, edits) for name, request in requests.items()}


def _edited(request, edits):
    if "scene" not in request:
        return request
    held = {part.id for part in request["scene"].instances}
    return dict(request, scene=apply(request["scene"],
                                     [e for e in edits if e["instance"] in held]))


def change(part, edit):
    """One body after its edit."""
    if ("grow_mm" in edit) == ("move_mm" in edit):
        raise ValueError("an edit must either grow a body or move it")
    axis = edit["axis"]
    grow = "grow_mm" in edit
    mm = edit["grow_mm" if grow else "move_mm"]
    if not is_number(mm):
        raise ValueError(f"invalid distance: {mm!r}")
    if part.shape is not None:
        from agent3d import cad
        return (cad.grown if grow else cad.moved)(part, axis, mm)
    return replace(part, bounds=grown_box(part.bounds, axis, mm) if grow
                   else shifted(part.bounds, along(axis, mm)))
