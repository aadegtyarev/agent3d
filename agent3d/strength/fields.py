"""The stress fields of a run: the surface of every solved body with its
stress and displacement, in one .npz that picture and view draw. Every entry
keeps the fingerprint of its question, so an old map is refused.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
from pathlib import Path

import numpy as np

from agent3d.answer import BAD_REQUEST, Refusal
from . import core, runner

ARRAYS = ("xyz", "tri", "mpa", "mm")
"""vertices and triangles of the surface; MPa and displacement, mm, at the vertices"""


def write(path, entries):
    """{pair: entry} into the file."""
    meta = {name: {key: value for key, value in entry.items() if key not in ARRAYS}
            for name, entry in entries.items()}
    arrays = {f"{number}.{key}": entry[key]
              for number, entry in enumerate(entries.values()) for key in ARRAYS}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as file:  # a file object: savez would add ".npz"
        np.savez_compressed(file, meta=np.array(json.dumps(meta)), **arrays)


def read(path):
    """{pair: entry} of a file of fields."""
    try:
        with np.load(path, allow_pickle=False) as stored:
            meta = json.loads(str(stored["meta"]))
            return {name: dict(entry, **{key: stored[f"{number}.{key}"] for key in ARRAYS})
                    for number, (name, entry) in enumerate(meta.items())}
    except Exception:  # numpy and zipfile say it in many ways
        raise Refusal(BAD_REQUEST, f"{path} is not a file of stress fields: write it with "
                                   "agent3d strength --fields FILE") from None


def current(path, scene, states):
    """(the entries that answer for the scene as it is, those that are older
    than the model)."""
    fresh, stale = {}, {}
    for name, entry in read(path).items():
        (fresh if answers(scene, states, entry, entry.get("fingerprint")) else stale)[name] = entry
    return fresh, stale


def answers(scene, states, record, asked):
    """Whether what was asked with this fingerprint is what the pair of the
    record would be asked now. No fingerprint is never an answer."""
    return bool(asked) and asked_now(scene, states, record) == asked


def asked_now(scene, states, record):
    """The fingerprint the pair of a stored record would have now; None when it
    is not a pair of this scene any more."""
    case, body = record.get("case"), record.get("body")
    if (case, body) not in runner.pairs(scene, states).values():
        return None
    size = record.get("mesh_mm") or core.MESH_MM
    return runner.fingerprint(scene, states, case, body, runner.computed_with(size))
