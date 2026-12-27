"""What the reports of earlier runs say, placed on the model for a page: the
findings of check and strength as marks, and the paths that check or
disassemble verified as poses of the moving bodies.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import math

import numpy as np
from scipy.spatial.transform import Rotation

from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.boxes import along
from agent3d.checks import runner, turning
from agent3d.checks.engine import bad_pairs, what_is_wrong
from agent3d.report import same_model
from agent3d.scene import in_state

from . import layers, model, picture

OLD = "older than the model"
_STILL = [0, 0, 0, 0, 0, 0, 1]


def read(files, scene, states, requests, drawn):
    """(findings [{text, at}], paths [{title, moves, hide}], notes, layers) of
    the report files."""
    findings, paths, notes, coloured = [], [], [], []
    for file in files:
        try:
            report = json.loads(file.read_text(encoding="utf-8"))
            kind = (_steps if "steps" in report else _check if "geometry" in report
                    else _heat if "temperatures_c" in report else _strength)
            found, ways, said = kind(report, scene, states, requests, drawn)
            if kind is _heat:
                coloured += layers.temperature(report, drawn)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise Refusal(BAD_REQUEST, f"{file} is not a report to show: {error}") from None
        findings += found
        paths += ways
        notes += [f"{file.name}: {one}" for one in said]
    return findings, paths, notes, coloured


def _check(report, scene, states, requests, drawn):
    same_model(report, dict(model=scene.model))
    old = runner.outdated(report, scene, states, requests)
    old |= set(report["results"]) - set(requests)
    findings, paths = [], []
    for name, record in report["results"].items():
        tag = f" ({OLD})" if name in old else ""
        request = requests.get(name)
        if record["result"] != "clear":
            findings += _marks(name, tag, record, scene, states, request)
        if request and "paths" in request and "scene" not in request:
            paths += _ways(name, tag, record, states[request["state"]], request, drawn)
    said = [f"{len(old)} answers of check are {OLD}"] if old else []
    if report.get("stage"):
        said.append(f"a report of check --stage {report['stage']}: not looked at: "
                    f"{'; '.join(report['not_checked'])}")
    said += _excluded(report, states, requests, drawn) + _based(report)
    said += _reshaped({requests[name]["state"] for name in report["results"] if name in requests},
                      states)
    return findings, paths, said


def _based(report):
    """The project's own claims that made a gap enough."""
    return [f"{' and '.join(row['bodies'])}: the needed gap is counted over {row['base_mm']:g} mm, "
            f"declared by the project: {row['why']}" for row in report.get("declared_bases", ())]


def _reshaped(names, states):
    """What the page may draw with another shape than the answers looked at."""
    return [f"state {name} has its own shape of {', '.join(sorted(states[name].shapes))}: "
            "the page draws the shapes of its --state"
            for name in sorted(names) if states[name].shapes]


def _excluded(report, states, requests, drawn):
    """What a path leaves out although it is there: the check did not see it."""
    found = {}
    for name in report["results"]:
        request = requests.get(name)
        if request and "paths" in request and "scene" not in request:
            state = states[request["state"]]
            left = sorted(set(drawn) & set(state.installed) & set(state.excluded))
            if left:
                found.setdefault(", ".join(left), []).append(name)
    return [f"hidden on the paths of {', '.join(names)}, excluded from their check: {left}"
            for left, names in found.items()]


def _marks(name, tag, record, scene, states, request):
    """One finding per bad pair of an answer, at the place the two bodies meet."""
    pairs = bad_pairs(record)
    if not pairs:
        return [dict(text=f"{name}: {record['result']}{tag}", at=None)]
    found = []
    for result, bodies, row in pairs:
        what = ", ".join(f"{key} {value:.3g}" if isinstance(value, float) else str(value)
                         for key, value in what_is_wrong(row).items())
        at = _place(scene, states, request, record, row, bodies) if request else None
        found.append(dict(text=f"{name}: {result}, {' / '.join(bodies)}: {what}{tag}", at=at))
    return found


def _place(scene, states, request, record, row, bodies):
    """Where the pair of a row meets, in the pose of the row; None when the
    model no longer has it."""
    state = states[request["state"]]
    scene = in_state(request.get("scene", scene), state)
    parts = [part for part in scene.instances if part.id in state.installed]
    if len(bodies) != 2 or not set(bodies) <= {part.id for part in parts}:
        return None
    group, operation = picture.way_of(row, dict(record, group=request.get("group", ())),
                                      request)
    posed = picture.posed(parts, dict(row, bodies=list(bodies)), group, operation)
    first, second = (model.solid(next(p for p in posed if p.id == body)) for body in bodies)
    return [round(float(value), 2) for value in picture.meeting(first, second)[0]]


def _ways(name, tag, record, state, request, drawn):
    """The paths of one request that its answer judged."""
    verdicts = {one["operation"]: one["result"] for one in record.get("paths", ())}
    bodies = [body for body in request["group"] if body in drawn]
    hide = sorted(set(drawn) - set(state.installed) | set(drawn) & set(state.excluded))
    return [dict(title=f"{name}: {operation.name}, {verdicts[operation.name]}{tag}", hide=hide,
                 moves=[dict(bodies=bodies, poses=_poses(operation))])
            for operation in request["paths"] if operation.name in verdicts and bodies]


def _poses(operation):
    """[x, y, z, quaternion] of the group along the whole path: a turning step
    by a degree or less."""
    poses = [_STILL]
    for _, step, motion, _ in turning.motions(operation):
        count = max(20, math.ceil(abs(step.angle_deg)))
        for t in np.linspace(0, 1, count + 1)[1:]:
            pose = motion.at(t)
            poses.append(np.round(np.concatenate(
                [pose[:3, 3], Rotation.from_matrix(pose[:3, :3]).as_quat()]), 5).tolist())
    return poses


def _steps(report, scene, states, requests, drawn):
    """The order of a `disassemble --json` answer, one move after another."""
    same_model(report, dict(model=scene.model))
    title = f"disassemble, {report['state']}: {report['verdict']}"
    said = ["a disassemble answer keeps no version of the model: make it again after an edit"]
    return ([], _order(title, report["steps"], states[report["state"]], drawn),
            said + _based(report) + _reshaped({report["state"]}, states))


def orders(records, states, drawn):
    """(paths, notes) of apart: answers: the order in which each state comes
    apart, and whether it is good to print."""
    paths, notes = [], []
    for record in records:
        name, short = record["state"], len(record["risks"]) + len(record["unresolved"])
        said = "good to print" if record["good_to_print"] else (
            f"NOT good to print: {len(record['stuck'])} bodies held, "
            f"{short} pairs with a short or unknown gap, "
            f"{len(record.get('to_measure', ()))} bodies to measure, "
            f"{len(record.get('left_out', ()))} left out")
        found = _order(f"order, {name}: {said}", record["steps"], states[name], drawn)
        paths += found
        if not found or not record["good_to_print"]:
            notes.append(f"order of {name}: {said} (agent3d check says why)")
    return paths, notes + _reshaped({record["state"] for record in records}, states)


def _order(title, steps, state, drawn):
    """One path of the moves of an order, none when nothing moves."""
    moves = []
    for step in steps:
        poses, start = [], np.zeros(3)
        for axis, mm in step.get("moves", [(step["axis"], step["stroke_mm"])]):
            poses += [[*np.round(start + along(axis, mm * t), 4).tolist(), 0, 0, 0, 1]
                      for t in np.linspace(0, 1, 21)]
            start = start + along(axis, mm)
        moves.append(dict(bodies=[one for one in step["bodies"] if one in drawn], poses=poses))
    hide = sorted(set(drawn) - set(state.installed))
    return [dict(title=title, moves=moves, hide=hide)] if moves else []


def _heat(report, scene, states, requests, drawn):
    """The problems of a `heat --json` answer, in the middle of their bodies."""
    same_model(report, dict(model=scene.model))
    if report.get("state") in states:
        scene = in_state(scene, states[report["state"]])
    middles = {part.id: [round(float(value), 2) for value in
                         np.reshape(part.bounds, (3, 2)).mean(axis=1)]
               for part in scene.instances if part.id in drawn}
    found = [dict(text=f"{one['body']}: {one['status']}, {one['typical_c']} °C typical, "
                       f"{one['peak_c']} peak, max {one['max_c']}",
                  at=middles.get(one["body"]), case="heat") for one in report["problems"]]
    return found, [], ["a heat answer keeps no version of the model: make it again after an edit"]


def _strength(report, scene, states, requests, drawn):
    from agent3d.strength import fields
    same_model(report, dict(model=scene.model))
    findings, old = [], 0
    for name, record in report["results"].items():
        fresh = fields.answers(scene, record, report["fingerprints"].get(name))
        old += not fresh
        if record["status"] == "within_limit":
            continue
        why = record.get("reason") or record.get("risk") or (
            f"{record.get('max_principal_mpa')} of {record.get('limit_mpa')} MPa")
        findings.append(dict(text=f"{name}: {record['status']}, {why}"
                                  + ("" if fresh else f" ({OLD} or not known)"),
                             at=record.get("at"), case=record.get("case")))
    return findings, [], [f"{old} answers of strength are {OLD} or not known"] if old else []
