"""The requests of the project that `ready` runs: ways, screws, wires, the order of taking apart."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
from hashlib import sha256
from pathlib import Path

from agent3d import fastening, project
from agent3d.cachedir import cache_of
from agent3d.checks import apart, runner
from agent3d.checks.challenge import never_installed
from agent3d.checks.clearance import declared_bases
from agent3d.checks.engine import AT_RISK, BLOCKED, CLEAR, SHOWN_MM, UNKNOWN, bad_pairs, what_is_wrong
from agent3d.checks.clearance import measured_need
from agent3d.checks.measure import measure_first, no_source
from agent3d.boxes import opposite
from agent3d.common import options
from agent3d.render import scalar

ORDER = (BLOCKED, UNKNOWN, AT_RISK, CLEAR)


def kept(module, model):
    """The folder of what `ready` keeps of a model, beside model3d.py, and the file of its last
    report; (None, None) when the project is no file."""
    file = getattr(module, "__file__", None)  # none: nothing is kept
    return kept_in(file and Path(file).parent, model)


def kept_in(folder, model):
    """The same for the folder of model3d.py."""
    cache = folder and cache_of(folder)
    return cache, cache and cache / re.sub(r"[^\w.-]", "_", f"ready.{model}.json")


def baseline(last):
    """The file of the last `ready` that asked every state and finished: what `quick` compares with.
    A partial or a failed run leaves it as it was, which the report of `last` does not."""
    return last and last.with_suffix(".done.json")


def seen(module, scene, states):
    """What `quick` compares beside the versions of the bodies: how each body is printed
    (the printers are the project's) and what each state says."""
    digest = lambda what: sha256(repr(what).encode()).hexdigest()[:16]
    printers = (getattr(module, "PRINTERS", None), getattr(module, "PRINTER", None))
    return dict(printing={part.id: digest((part.body and (part.body.print_down, part.body.print_settings), printers))
                          for part in scene.instances},
                states={name: digest(runner.said(state)) for name, state in fastening.declared(states).items()})


def run(args, module, scene, states, requests):
    """The report of every request but `assembled:` (`overlaps` answers it), with what `ready`
    says of it: requests (the bad pairs), not_held, snapped, measure_first, no_source, never_installed,
    declared_bases, wires, unjudged (bodies left out of the question of taking apart)."""
    chosen = {name: one for name, one in requests.items() if not name.startswith(project.ASSEMBLED)}
    cache, last = kept(module, scene.model)
    current = runner.run(args.project, scene, states, chosen, store=cache and cache / "meets.sqlite",
                         last=last, **options(args))
    current.update(project.head(args, scene), params=args.params, seen=seen(module, scene, states),
                   measure_first=measure_first(current["results"], scene.instances),
                   no_source=no_source(scene.instances),
                   declared_bases=declared_bases(scene, *(one["scene"] for one in chosen.values()
                                                          if "scene" in one)))
    results = current["results"]
    held = {key for record in results.values() for key in apart.unjudged(record)}
    waiting = [dict(request=name, bodies=[row["moving"], row["obstacle"]], gap_mm=row["gap_mm"],
                    required_mm=row["required_mm"], measured_need_mm=round(measured_need(row), 3))
               for name, record in sorted(results.items()) for row in record.get("unmeasured", ())]
    return dict(requests=_problems(results), **_not_held(results), snapped=_snapped(results),
                unjudged=sorted(held), waiting=waiting, measure_first=current["measure_first"],
                no_source=current["no_source"], never_installed=never_installed(scene, states),
                declared_bases=current["declared_bases"], wires_declared=any(name.startswith("wire:") for name in chosen),
                ways_declared=any(
                    not name.startswith((project.APART, "screw:", "wire:")) for name in chosen),
                wires=[record["wire"] for _, record in sorted(results.items()) if "wire" in record],
                report=current)


def _snapped(records):
    """The snaps that the order takes by hand, one row per pair, of the request where it is
    deepest: how far one of the two must give is for the developer to judge."""
    found = {}
    for name, record in records.items():
        for step in record.get("steps", ()):
            for row in step.get("snapped", ()):
                pair = tuple(sorted(row["bodies"]))
                if pair not in found or (row.get("depth_mm") or 0) > (found[pair]["depth_mm"] or 0):
                    found[pair] = dict(request=name, **row)
    return list(found.values())


def _not_held(records):
    """The parts that nothing holds, each said once over the states."""
    found = {}
    for name, record in sorted(records.items()):
        for row in record.get("not_held", ()):
            found.setdefault(tuple(row["bodies"]), dict(request=name, **row))
    return {"not_held": list(found.values())} if found else {}


def _problems(records):
    """One row per bad pair of every request that is not clear, the worst first.
    Of states that are each taken apart, the same row is said once."""
    said = _said(records)
    rows = [row for name, record in sorted(records.items()) if record["result"] != CLEAR
            for row in _rows(name, record, said if name.startswith(project.APART) else ())]
    once = {}
    for number, row in enumerate(rows):
        what = tuple(sorted((key, value) for key, value in row["what"].items() if key not in ("also", "at")))
        same = (row["result"], tuple(row["bodies"]), what)
        once.setdefault(same if row["request"].startswith(project.APART) else number, row)
    return sorted(once.values(), key=lambda row: ORDER.index(row["result"]))


def _said(records):
    """{(moving, obstacle, axis): the smallest gap} of the bad pairs of a
    straight way of the project's own requests, seen from either body."""
    found = {}
    for name, record in records.items():
        if name.startswith(project.APART):
            continue
        for _, bodies, row in bad_pairs(record):
            axis = row.get("axis")
            if len(bodies) == 2 and isinstance(axis, str) and "angle_deg" not in row:
                (one, other), gap = bodies, _gap_of(row)
                for key in ((one, other, axis), (other, one, opposite(axis))):
                    if gap is not None:
                        found[key] = min(gap, found.get(key, gap))
    return found


def _gap_of(row):
    """The gap of a row, below any for an overlap; None when it tells neither."""
    return -1.0 if "overlap_mm3" in row else row.get("gap_mm")


def _named(said, bodies, row):
    """Does a request of the project already say it, with a gap no larger?"""
    axis = row.get("axis")  # a tilted one is a vector, never one of said
    gap, named = _gap_of(row), said and said.get((*bodies, axis if isinstance(axis, str) else None))
    return gap is not None and isinstance(named, float) and gap >= named - SHOWN_MM


def _rows(name, record, said):
    """A gap that a request of the project names on the same way, as small or
    smaller, is not said twice. Of the order of disassembly, one row per move: its worst gap,
    the other neighbours by name (the report keeps every pair)."""
    found = bad_pairs(record)
    kept = [one for one in found
            if "knot" in one[2] or not _named(said, *one[1:])]
    others = {}
    if name.startswith(project.APART):
        moves = {}
        for one in kept:
            key = tuple(one[2]["group"]) if "knot" not in one[2] else id(one[2])
            moves.setdefault(key, []).append(one)
        kept = []
        for pairs in moves.values():
            pairs.sort(key=lambda one: (ORDER.index(one[0]), one[2].get("gap_mm", 0.0)))
            kept.append(pairs[0])
            also = dict.fromkeys(one[1][1] for one in pairs[1:])
            also.pop(pairs[0][1][1], None)
            if also:
                others[id(pairs[0][2])] = list(also)
    rows = [dict(request=name, result=result, bodies=bodies, at=_at(record, row),
                 what=dict(what_is_wrong(row),
                           **({"also": others[id(row)]} if id(row) in others else {}),
                           **({"measured_need_mm": round(need, 3)} if result == AT_RISK
                              and (need := measured_need(row)) is not None else {})))
            for result, bodies, row in kept]
    return rows if found else [dict(request=name, result=record["result"], bodies=[],
                                    at=record.get("operation"), what={})]


def _at(record, row):
    """The path of a problem and how far along it, when that is known."""
    if "angle_deg" in row:
        shift = f", {scalar(row['offset_mm'])} mm" if row["offset_mm"] else ""
        return (f"{record.get('operation')} step {row['step']} at "
                f"{scalar(row['angle_deg'])} deg{shift}")
    operation = row.get("operation", record.get("operation"))
    if "path_mm" not in row:
        return operation
    return f"{operation} at {scalar(row['path_mm'])} mm"
