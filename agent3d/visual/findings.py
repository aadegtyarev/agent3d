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

from agent3d import project
from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.boxes import along, parse_axis
from agent3d.checks import apart, runner, turning
from agent3d.checks.engine import accepted_pairs, bad_pairs, what_is_wrong
from agent3d.report import same_model
from agent3d.scene import in_state

from . import layers, model, picture

OLD = "older than the model"
_STILL = [0, 0, 0, 0, 0, 0, 1]
_WHY = {"overlap": "they overlap", "more overlap than at rest": "they overlap more than as built",
        "no_pose_witness": "could not be judged"}


def read(files, scene, states, requests, drawn):
    """(findings [{text, at, result}], paths [{title, moves, hide}], notes,
    layers) of the report files; a path of an order also has `held`."""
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
    findings, paths, said_of_order = [], [], set()
    for name, record in report["results"].items():
        tag = f" ({OLD})" if name in old else ""
        request = requests.get(name)
        if record["result"] != "clear":
            for one in _marks(name, tag, record, scene, states, request):
                what = one["text"].split(f" ({name}")[0]
                if what not in said_of_order:  # several states are taken apart
                    findings.append(one)
                if name.startswith(project.APART):
                    said_of_order.add(what)
        if request and "paths" in request and "scene" not in request:
            paths += _ways(name, tag, record, states[request["state"]], request, drawn)
    findings += [dict(text=f"{' / '.join(one['bodies'])}: gap {one['gap_mm']:.3g} mm, accepted: "
                           f"{one['why']} ({one['request']}{f', {OLD}' if one['request'] in old else ''})",
                      at=None, result="accepted", bodies=one["bodies"])
                 for one in accepted_pairs(report["results"]).get("accepted", ())]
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
        return [dict(text=f"{name}: {record['result']}{tag}", at=None, result=record["result"])]
    found = []
    for result, bodies, row in pairs:
        at = _place(scene, states, request, record, row, bodies) if request else None
        pair = "" if "knot" in row else f"{' / '.join(bodies)}: "  # a knot names them
        found.append(dict(text=f"{pair}{_words(row, bodies)} ({name}{tag})",
                          at=at, result=result, bodies=bodies))
    return found


def _words(row, bodies):
    """What is wrong with a pair, in words."""
    what = what_is_wrong(row)
    said = [what["knot"]] if "knot" in what else []
    if "overlap_mm3" in what:
        said.append(f"they overlap by {what['overlap_mm3']:.3g} mm³")
    if "reason" in what:
        said.append(_WHY.get(what["reason"], what["reason"]))
    if "gap_mm" in what:
        after = f" after {what['after_mm']:.3g} mm of travel" if "after_mm" in what else ""
        said.append(f"gap {what['gap_mm']:.3g} mm{after}"
                    + (f", {what['required_mm']:.3g} mm wanted" if "required_mm" in what else ""))
    sides = row.get("clearance", {})
    unmeasured = [body for body, side in zip(bodies, ("moving", "obstacle"))
                  if side in sides and sides[side].get("model_why") != "measured"]
    if unmeasured:
        said.append("neither was measured" if len(unmeasured) == 2
                    else f"{unmeasured[0]} was not measured")
    return ", ".join(said)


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
    return ([], _order(title, report, states[report["state"]], drawn),
            said + _based(report) + _reshaped({report["state"]}, states))


def orders(records, states, drawn):
    """(paths, notes) of apart: answers: the order in which each state comes
    apart, and whether it is good to print."""
    paths, notes = [], []
    for record in records:
        name = record["state"]
        said = "good to print" if record["good_to_print"] else f"NOT good to print: {_open(record)}"
        found = _order(f"order, {name}: {said}", record, states[name], drawn)
        paths += found
        if not found:  # else the title of the path says it
            notes.append(f"order of {name}: {said} (agent3d check says why)")
    return paths, notes + _reshaped({record["state"] for record in records}, states)


def _open(record):
    """How much of each keeps an order from being good to print, in words."""
    count = {"bodies stuck": record["stuck"],
             "pairs with a short or unknown gap": [*record["risks"], *record["unresolved"]],
             "bodies to measure": record.get("to_measure", ()),
             "left out": apart.unjudged(record), "not held": record.get("not_held", ())}
    return ", ".join(f"{len(found)} {what}" for what, found in count.items() if found)


def moves_of(step):
    """[(axis, mm)] of a step of taking apart."""
    return step.get("moves", [(step["axis"], step["stroke_mm"])])


def unsettled(record):
    """What keeps an apart: answer from being good to print, in names; a few of
    each."""
    gaps = [row for row in (*record["risks"], *record["unresolved"]) if "knot" not in row]
    found = dict(
        knots=[" and ".join(knot["bodies"]) for knot in record["knots"]],
        short_gaps=[f"{' / '.join(pair)}: {_words(row, pair)}"
                    for row in gaps for pair in [[row["moving"], row["obstacle"]]]],
        to_measure=record.get("to_measure", []),
        not_held=[" + ".join(row["bodies"]) for row in record.get("not_held", ())],
        left_out=[f"{key}: {why}" for key, why in apart.unjudged(record).items()])
    return {key: [*all_of[:5], *([f"and {len(all_of) - 5} more"] if len(all_of) > 5 else [])]
            for key, all_of in found.items() if all_of}


def _order(title, answer, state, drawn):
    """One path of the moves of an order and what is held, none when nothing
    moves and nothing is held."""
    moves = []
    for step in answer["steps"]:
        poses, start = [], np.zeros(3)
        for axis, mm in moves_of(step):
            poses += [[*np.round(start + along(axis, mm * t), 4).tolist(), 0, 0, 0, 1]
                      for t in np.linspace(0, 1, 21)]
            start = start + along(axis, mm)
        moves.append(dict(bodies=step["bodies"], poses=poses, after=step["after"],
                          within=step.get("within", []), snapped="snapped" in step))
    held = _held(answer)
    hide = sorted(set(drawn) - set(state.installed))
    left_out = answer.get("left_out")  # a disassemble answer names its wires only
    if left_out is None:
        left_out = {**state.excluded, **dict.fromkeys(answer.get("wires_ignored", ()), "a wire")}
    return ([dict(title=title, moves=moves, hide=hide, held=held, left_out=left_out,
                  to_measure=answer.get("to_measure", []))] if moves or held else [])


def _held(answer):
    """{body: what is in its way} of the bodies that do not come off: the
    obstacles of their knot, else of the direction with the fewest of them."""
    found = {}
    for body, ways in answer["stuck"].items():
        knot = next((one for one in answer["knots"] if body in one["bodies"]), None)
        found[body] = (sorted({row["obstacle"] for row in knot["pairs"]}) if knot
                       else list(min(filter(None, ways.values()), key=len, default={})))
    return found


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
                  at=middles.get(one["body"]), case="heat", result=one["status"])
             for one in report["problems"]]
    return found, [], ["a heat answer keeps no version of the model: make it again after an edit"]


def _strength(report, scene, states, requests, drawn):
    from agent3d.strength import fields
    same_model(report, dict(model=scene.model))
    findings, old = [], 0
    for name, record in report["results"].items():
        fresh = fields.answers(scene, states, record, report["fingerprints"].get(name))
        old += not fresh
        if record["status"] == "within_limit":
            continue
        why = record.get("reason") or record.get("risk") or (
            f"{record.get('max_principal_mpa')} of {record.get('limit_mpa')} MPa")
        findings.append(dict(text=f"{name}: {record['status']}, {why}"
                                  + ("" if fresh else f" ({OLD} or not known)"),
                             at=record.get("at"), case=record.get("case"),
                             result=record["status"]))
    return findings, [], [f"{old} answers of strength are {OLD} or not known"] if old else []
