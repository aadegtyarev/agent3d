"""Which unmeasured bodies are worth measuring first, from the answers of a
run: nothing is computed again.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from math import inf

from .engine import CLEAR

SIDES = ("moving", "obstacle")


def no_source(instances):
    """The bought bodies whose sizes come from nowhere named. A thread is known
    by its name, a wire by its diameter."""
    return sorted(part.id for part in instances if part.body and part.body.made == "bought"
                  and not (part.body.thread or part.wire or part.body.source))


def measure_first(results, instances):
    """The bodies to measure, the most useful first."""
    unmeasured = {part.id for part in instances if part.body and not part.body.measured}
    held, overlaps = {}, {}
    for request, record in results.items():
        # One free path is enough, unless gaps of it wait for a measurement.
        if record["result"] == CLEAR and not record.get("unmeasured"):
            continue
        for path in record.get("paths", (record,)):
            for row in path.get("risks", ()):
                for body, spare, towards, both in _held(row):
                    held.setdefault(body, []).append((spare, not both, towards, request))
            for row in path.get("witnesses", ()):
                for body in unmeasured & set(_bodies(row)):
                    overlaps.setdefault(body, set()).add(request)
    waiting = _waiting(results, held)
    rows = [_entry(body, held.get(body, []), overlaps.get(body, set()), waiting.get(body))
            for body in set(held) | set(overlaps) | set(waiting)]
    rows.sort(key=lambda row: (
        -len({*row["helps_requests"], *row.get("already_overlaps_in", ())}),
        row.get("may_grow_mm", inf), row["body"]))
    return rows


def waits_for_a_size(row):
    """Is a short gap, one above contact, short only for the guess of a body never measured:
    with no allowance for the guess the pair is clear?"""
    return (bool(row.get("clearance")) and row["gap_mm"] > 0 and bool(guessed([row]))
            and row["gap_mm"] >= _need({side: row["clearance"][side] for side in SIDES}, *SIDES))


def guessed(rows):
    """The bodies of these gaps whose size is still a guess."""
    return sorted({row[side] for row in rows for side in SIDES
                   if row["clearance"][side]["model_mm"] > 0})


def _waiting(results, held):
    """{body: (its smallest gap on a way out that waits for its size, with whom,
    mm asked of the two once measured, the requests)}. Adds to held what a
    measurement alone would settle."""
    found = {}
    for request, record in results.items():
        for row in record.get("unmeasured", ()):
            for body, spare, towards, both in _held(row):
                held.setdefault(body, []).append((spare, not both, towards, request))
            sides = {side: row["clearance"][side] for side in SIDES}
            for side, other in zip(SIDES, SIDES[::-1]):
                if sides[side]["model_mm"] > 0:
                    body = row[side]
                    gap, towards, asks, requests = found.get(body, (inf, None, 0.0, set()))
                    if row["gap_mm"] < gap:
                        gap, towards, asks = row["gap_mm"], row[other], _need(sides, *SIDES)
                    found[body] = gap, towards, asks, requests | {request}
    return found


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


def _entry(body, held, overlaps, waiting):
    entry = dict(body=body, helps_requests=sorted({request for *_, request in held}))
    if waiting:
        gap, towards, asks, requests = waiting
        entry.update(helps_requests=sorted({*entry["helps_requests"], *requests}),
                     gap_mm=round(gap, 3), towards_body=towards)
        if asks > gap:  # the default tolerance is not enough
            entry["also_write_tol_mm"] = f"measured with the default it still asks {asks:.2g} mm"
        held = [one for one in held if one[2] == towards]
    if held:
        spare, alone, towards, _ = min(held)  # of equals, the shared one
        entry.update(may_grow_mm=round(spare, 3), towards_body=towards)
        if not alone:
            entry["shared_with_other"] = True
    also = sorted({towards for _, alone, towards, _ in held if not alone})
    if also:
        entry["also_measure"] = also
    if overlaps:
        entry["already_overlaps_in"] = sorted(overlaps)
    return entry
