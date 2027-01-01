"""Which checks a change of the scene touches.

A run leaves behind the version of every body and the evidence of every
check. A check has to run again when a changed body is named by its evidence
or moves with its group, and when a changed body now stands within reach of
its path. Any other pair was free and still is, so the answer stands.

A change of what a request asks, or of the tool, is seen by the runner.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace
from hashlib import sha256

from agent3d.scene import Pair

from .engine import EVIDENCE, within_reach


def versions(scene):
    """The version of every body: its geometry and how it is made.

    A box is its own geometry. A solid whose version the project does not
    give has no version and always counts as changed. What the model declares of a body (its
    Pairs, the Screws that go into or through it) is part of its version: `quick` finds the
    bodies that a change of a Pair or a Screw touches.
    """
    declared = {}
    for one in (*scene.pairs, *(replace(screw, shape=None) for screw in scene.screws)):
        for name in {one.part, one.to} if isinstance(one, Pair) else {one.id, one.into, *one.through}:
            declared.setdefault(name, []).append(one)
    return {part.id: None if part.shape is not None and part.geometry is None
            else sha256(repr((part.geometry, part.bounds, part.body, declared.get(part.id))).encode()).hexdigest()[:16]
            for part in scene.instances}


def changed(previous, current):
    """The bodies that differ, appeared or disappeared."""
    return {key for key in set(previous) | set(current)
            if current.get(key) is None or previous.get(key) != current[key]}


def dependencies(record):
    """The bodies an answer names: its group and the evidence of every path."""
    bodies = set(record.get("group") or ())
    for path in (record, *record.get("paths", ())):
        for kind in (*EVIDENCE, "gaps"):
            for row in path.get(kind) or ():
                bodies.update(row["bodies"] if "bodies" in row else (row["moving"], row["obstacle"]))
    return bodies


def select(results, touched, scene, states, requests):
    """The names of the requests to run again."""
    return [name for name in sorted(requests)
            if name not in results
            or dependencies(results[name]) & touched
            or _reached(requests[name], touched, scene, states)]


def _reached(request, touched, scene, states):
    if "paths" not in request:
        return not touched.isdisjoint(states[request["state"]].installed)
    return any(within_reach(request.get("scene", scene), states[request["state"]],
                            request["group"], path, touched)
               for path in request["paths"])
