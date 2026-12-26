"""Which unmeasured bodies are worth measuring first, from the answers of a
run: nothing is computed again.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from math import inf

from .engine import CLEAR

SIDES = ("moving", "obstacle")


def measure_first(results, instances):
    """(the bodies to measure, the most useful first; the unmeasured bodies
    that hold nothing back)."""
    unmeasured = {part.id for part in instances if part.body and not part.body.measured}
    held, overlaps, named = {}, {}, set()
    for request, record in results.items():
        if record["result"] == CLEAR:  # one free path is enough
            continue
        for path in record.get("paths", (record,)):
            for kind in ("risks", "witnesses", "unresolved"):
                for row in path.get(kind, ()):
                    named.update(_bodies(row))
            for row in path.get("risks", ()):
                for body, spare, towards, both in _held(row):
                    held.setdefault(body, []).append((spare, not both, towards, request))
            for row in path.get("witnesses", ()):
                for body in unmeasured & set(_bodies(row)):
                    overlaps.setdefault(body, set()).add(request)
    rows = [_entry(body, held.get(body, []), overlaps.get(body, set()))
            for body in set(held) | set(overlaps)]
    rows.sort(key=lambda row: (-len({*row["requests"], *row.get("overlap_as_modelled", ())}),
                               row.get("spare_mm", inf), row["body"]))
    return rows, sorted(unmeasured - named)


def _bodies(row):
    """The bodies a row of evidence names."""
    return row["bodies"] if "bodies" in row else (row["moving"], row["obstacle"])


def _held(row):
    """(body, spare mm, the body on the other side, whether the spare is of
    both) for every allowance that keeps the gap of a row from being enough."""
    sides = row.get("clearance")
    if not sides or row["gap_mm"] <= 0:  # contact: measuring does not help
        return []
    sides = {side: sides[side] for side in SIDES}  # the rule name is beside them
    guessed = [side for side in SIDES if sides[side]["model_mm"] > 0]
    ends = dict(zip(SIDES, ((row["moving"], row["obstacle"]), (row["obstacle"], row["moving"]))))
    one = [(ends[side][0], spare, ends[side][1], False) for side in guessed
           if (spare := row["gap_mm"] - _need(sides, side)) >= 0]
    if one or len(guessed) < 2:
        return one
    spare = row["gap_mm"] - _need(sides, *SIDES)
    if spare < 0:
        return []
    return [(body, spare, other, True) for body, other in ends.values()]


def _need(sides, *measured):
    """The clearance of a pair if these sides had no allowance for a guess."""
    return sum(max(0.0, u["form_mm"] + u["position_mm"] + u["warpage_mm"] - u["drawn_margin_mm"])
               if side in measured else u["total_mm"] for side, u in sides.items())


def _entry(body, held, overlaps):
    entry = dict(body=body, requests=sorted({request for *_, request in held}))
    if held:
        spare, alone, towards, _ = min(held)  # of equals, the shared one
        entry.update(spare_mm=round(spare, 3), towards=towards)
        if not alone:
            entry["spare_of_both"] = True
    also = sorted({towards for _, alone, towards, _ in held if not alone})
    if also:
        entry["also_measure"] = also
    if overlaps:
        entry["overlap_as_modelled"] = sorted(overlaps)
    return entry
