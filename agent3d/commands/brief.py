"""The answer of `check` as a person reads it: one line per fault, not per
request that meets it, the most harmful first. --json keeps every row."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
from collections import Counter

from agent3d.checks.apart import NOT_SEARCHED
from agent3d.render import scalar

GAPS = 4
"""thin gaps are many and do the least harm: the narrowest are named, the rest counted"""
SAME_MM3 = 0.02
"""of an overlap met on a way, to be the one that is there at rest: the part of it"""


def brief(record):
    """The record with `problems` and the declared overlaps as lines."""
    out = dict(record)
    if record.get("problems"):
        out["problems"] = _lines(record["problems"])
    if record.get("measure_first"):
        out["measure_first"] = [_measure(record["measure_first"])]
    if record.get("not_held"):
        parts = ", ".join("+".join(row["bodies"]) for row in record["not_held"])
        out["not_held"] = [f"{len(record['not_held'])} with a free way and nothing declared "
                           f"holding them: {parts}"]
    declared = _declared(out.pop("declared_overlaps", []), out.pop("snapped", []))
    if declared:  # before the faults: it reads as innocent, and may be one of them
        out = {**{key: out[key] for key in ("project", "model", "summary") if key in out},
               "declared_overlaps": declared, **out}
    return out


def _measure(rows):
    """The bodies to measure, the most useful first, in one line."""
    said = ", ".join(row["body"] + (f" ({scalar(row['gap_mm'])} to {row['towards_body']})"
                                    if "gap_mm" in row else "") for row in rows)
    return f"{len(rows)} bodies, the most useful first: {said}. --json says what each helps"


def _declared(standing, parted):
    """A line per declaration: the pairs, how deep, and the question."""
    seen = [set(row["bodies"]) for row in standing]
    lines = {}
    for row, where in [*((row, "where they stand") for row in standing),
                       *((row, "parted by hand on the way out") for row in parted
                         if set(row["bodies"]) not in seen)]:
        mm = "" if row.get("depth_mm") is None else f"{scalar(row['depth_mm'])} mm deep "
        volume = f"{scalar(row['overlap_mm3'])} mm3 " if "overlap_mm3" in row else ""
        ask = f": {row['ask']}" if row.get("ask") else ""
        said = (f"{mm}{volume}{where}, declared {row.get('declared', 'snaps')} "
                f"({row['why']}){ask}")
        lines.setdefault(said, []).append(row["bodies"])
    return [f"{_names(pairs)}: {said}" for said, pairs in lines.items()]


def _names(pairs):
    """The two sides of several pairs, the shared body last."""
    often = Counter(body for pair in pairs for body in pair)
    sides = [sorted(pair, key=often.get) for pair in pairs]
    return " / ".join(", ".join(dict.fromkeys(side)) for side in zip(*sides))


def _lines(problems):
    """What harms most first: overlaps at rest, ways, screws, what stays held,
    and thin gaps last."""
    knots, rows = [], []
    for row in problems:
        (knots if "knot" in row["what"] else rows).append(row)
    standing = _faults(row for row in rows if row["request"].startswith("assembled:")
                       and "overlap_mm3" in row["what"])
    rest = {key: fault[0]["what"]["overlap_mm3"] for key, fault in standing.items()}
    ways, screws, gaps = [], [], []
    for row in rows:
        volume, at_rest = row["what"].get("overlap_mm3"), rest.get(_pair(row))
        if at_rest is not None and volume is not None and abs(volume - at_rest) <= SAME_MM3 * at_rest:
            if not row["request"].startswith("assembled:"):
                standing[_pair(row)].append(row)
        elif row["request"].startswith("screw:"):
            screws.append(row)
        else:
            (gaps if volume is None and "gap_mm" in row["what"] else ways).append(row)
    ways, gaps = _faults(ways), _faults(gaps)
    known = {*standing, *ways, *map(_pair, screws), *gaps}
    return [*_standing(standing), *_ways(ways), *_screws(screws), *_held(knots, known),
            *_gaps(gaps)]


def _pair(row):
    """The model and the two bodies of a row, the tool of a screw as the screw."""
    bodies = frozenset(body.removeprefix("tool:") for body in row["bodies"])
    return row.get("model"), bodies or frozenset([row["request"]])


def _faults(rows):
    """{pair: its rows, the worst first}, the pairs from the worst."""
    found = {}
    for row in sorted(rows, key=lambda row: (-row["what"].get("overlap_mm3", 0),
                                             row["what"].get("gap_mm", 0))):
        found.setdefault(_pair(row), []).append(row)
    return found


def _start(row, result=None):
    return f"{result or row['result']} " + (f"{row['model']} " if row.get("model") else "")


def _source(rows, request=None):
    """The request to ask about, and how many more meet the same."""
    names = list(dict.fromkeys(row["request"] for row in rows))
    first = request or names[0]
    others = len([name for name in names if name != first])
    return f"[{first}{f' +{others}' if others else ''}]"


def _point(what):
    return f" at {' '.join(scalar(value, 3) for value in what['at'])}" if "at" in what else ""


def _cause(row):
    what = row["what"]
    if "overlap_mm3" in what:
        return f"{scalar(what['overlap_mm3'])} mm3"
    return what.get("reason") or row.get("at") or "not clear"


def _standing(faults):
    """Pairs that differ in one last digit and overlap alike are one line."""
    lines = {}
    for rows in faults.values():
        row = rows[0]
        family = tuple(sorted(re.sub(r"(?<!\d)\d$", "#", body) for body in row["bodies"]))
        lines.setdefault((row.get("model"), family, _cause(row)), []).append(rows)
    for (_, _, cause), group in lines.items():
        rows = [row for one in group for row in one]
        names = _names([one[0]["bodies"] for one in group]) if rows[0]["bodies"] else rows[0]["request"]
        yield f"{_start(rows[0])}{names}: at rest {cause}{_point(rows[0]['what'])} {_source(rows)}"


def _ways(faults):
    """A line per request, that of the most pairs first: what is in its way."""
    left = dict(faults)
    while left:
        counts = Counter((row["model"] if "model" in row else None, row["request"])
                         for rows in left.values() for row in {r["request"]: r for r in rows}.values())
        model, request = min(counts, key=lambda key: (-counts[key], key[1].startswith("apart:"), key[1]))
        here = {pair: rows for pair, rows in left.items() if pair[0] == model
                and any(row["request"] == request for row in rows)}
        for pair in here:
            del left[pair]
        rows = [row for one in here.values() for row in one]
        often = Counter(body for one in here.values() for body in one[0]["bodies"])
        hubs = {}
        for one in here.values():
            *others, hub = sorted(one[0]["bodies"], key=often.get) or [request]
            hubs.setdefault(hub, []).append(" ".join([*others, _cause(one[0]).removesuffix(" mm3")]))
        said = "; ".join(f"{hub} / {', '.join(items)}" for hub, items in hubs.items())
        worst = next(iter(here.values()))[0]
        where = f", {worst['at']}{_point(worst['what'])}" if worst.get("at") else ""
        unit = " (mm3)" if "overlap_mm3" in worst["what"] else ""
        yield f"{_start(worst)}{request}{unit}: {said}{where} {_source(rows, request)}"


def _screws(rows):
    """A line per what is wrong and with what: the screws it is wrong with."""
    lines = {}
    for row in rows:
        screw = row["request"].removeprefix("screw:")
        others = [body for body in row["bodies"] if body not in (screw, f"tool:{screw}")]
        in_tool = f"tool:{screw}" in row["bodies"]
        said = "in the way of the screwdriver" if in_tool else row["what"].get("reason", "in the way")
        key = row.get("model"), " and ".join(others), said
        lines.setdefault(key, []).append((screw, row))
    for (_, other, said), found in lines.items():
        worst = max((row for _, row in found), key=lambda row: row["what"].get("overlap_mm3", 0))
        volume = f" {_cause(worst)}{_point(worst['what'])}" if "overlap_mm3" in worst["what"] else ""
        names = ", ".join(dict.fromkeys(screw for screw, _ in found))
        yield (f"{_start(worst)}screw {names} / {other}: {said}{volume} "
               f"{_source([row for _, row in found], worst['request'])}")


def _held(rows, known):
    """A line per knot that says more than the faults above."""
    knots, followed = {}, []
    for row in rows:
        knots.setdefault((row.get("model"), row["what"]["knot"]), []).append(row)
    searched = not any(NOT_SEARCHED in text for _, text in knots)
    for (_, text), found in knots.items():
        new = [row for row in found if _pair(row) not in known]
        if not new:
            followed.append(found[0])
            continue
        names = text.partition(":")[0].split(" and ")
        if len(names) > 4:
            names = [*names[:3], f"{len(names) - 3} more"]
        worst = max(new, key=lambda row: row["what"].get("overlap_mm3", 0))
        blockers = ", ".join(dict.fromkeys(row["bodies"][1] for row in new))
        yield (f"{_start(worst)}{' and '.join(names)}: no straight way out, in the way: "
               f"{blockers} {_cause(worst)}{_point(worst['what'])} {_source(new)}")
    if followed:
        yield (f"{_start(followed[0])}{len(followed)} more knots do not leave straight, only "
               f"what is listed above is in their way {_source(followed)}")
    if knots and not searched:
        yield f"unknown: of what does not leave straight, {NOT_SEARCHED}"


def _gaps(faults):
    """One line: the narrowest named, the rest counted."""
    if not faults:
        return
    named = []
    for rows in list(faults.values())[:GAPS]:
        what = rows[0]["what"]
        named.append(f"{' / '.join(rows[0]['bodies'])} {scalar(what['gap_mm'])} of "
                     f"{scalar(what.get('required_mm'))} [{rows[0]['request']}]")
    rows = [row for one in faults.values() for row in one]
    more = f"; and {len(faults) - GAPS} more: --json" if len(faults) > GAPS else ""
    yield (f"{_start(rows[0], 'at_risk')}{len(faults)} pairs short of their clearance (gap of "
           f"required, mm): {'; '.join(named)}{more}")
