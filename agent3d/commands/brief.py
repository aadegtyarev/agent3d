"""The problems of the requests as a person reads them in `ready`: one line per fault, not per
request that meets it, the most harmful first."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from agent3d.checks.apart import NOT_SEARCHED
from agent3d.render import scalar

GAPS = 4  # thin gaps are many and do the least harm: the narrowest are named
SAME_MM3 = 0.02  # of an overlap: one this near, of the same pair, is the same fault


def lines(problems):
    """What harms most first: declared ways, screws, what stays held, and thin gaps last."""
    knots = [row for row in problems if "knot" in row["what"]]
    # the order decides which request a fault is listed under
    rows = sorted((row for row in problems if row["request"] and "knot" not in row["what"]), key=lambda row: (
        _rank(row), -row["what"].get("overlap_mm3", 0), row["what"].get("gap_mm", 0),
        row["request"]))
    faults, shown = [], {}
    for row in rows:
        same = next((fault for fault in shown.get(_pair(row), ()) if _same(fault[0], row)), None)
        if not same:
            faults.append(same := [])
            shown.setdefault(_pair(row), []).append(same)
        same.append(row)
    ways, gaps = {}, []
    for fault in faults:
        row, rank = fault[0], _rank(fault[0])
        if rank == 3:
            gaps.append(fault)
        elif rank == 2:  # the screws with one trouble with one body
            screw = row["request"].removeprefix("screw:")
            tool = "in the way of the screwdriver: " * (f"tool:{screw}" in row["bodies"])
            other = " and ".join(sorted(_pair(row) - {screw}))
            ways.setdefault((2, other, tool + _cause(row)), []).append(fault)
        else:
            ways.setdefault((rank, row["request"]), []).append(fault)
    touch = [fault for fault in gaps if fault[0]["what"]["gap_mm"] <= 0]
    short = [fault for fault in gaps if fault[0]["what"]["gap_mm"] > 0]
    return [_line(key, found) for key, found in ways.items()] + _held(knots) + (
        [_touches(touch)] if touch else []) + ([_gaps(short)] if short else [])


def _rank(row):
    """1: on a declared way; 2: of a screw; 3: a thin gap."""
    name, what = row["request"], row["what"]
    if name.startswith("screw:"):
        return 2
    return 3 if "gap_mm" in what and "overlap_mm3" not in what else 1


def _pair(row):
    """The two bodies of a row, the tool of a screw as the screw."""
    return frozenset(body.removeprefix("tool:") for body in row["bodies"]) or row["request"]


def _same(first, row):
    """Is it the fault of the first row again?"""
    one, other = first["what"], row["what"]
    if "overlap_mm3" in one and "overlap_mm3" in other:
        return abs(one["overlap_mm3"] - other["overlap_mm3"]) <= SAME_MM3 * one["overlap_mm3"]
    if "gap_mm" in one and "gap_mm" in other:
        return True
    return "reason" in one and one["reason"] == other.get("reason")


def _cause(row):
    """The size or the reason of a row, and where."""
    what = row["what"]
    said = (f"{scalar(what['overlap_mm3'])} mm3" if "overlap_mm3" in what
            else what.get("reason") or row.get("at") or "not clear")
    return said + (f" at {' '.join(scalar(value, 3) for value in what['at'])}" if what.get("at") else "")


def _source(rows, first):
    """The request to ask about, and how many more meet the same."""
    others = len({row["request"] for row in rows} - {first})
    return f" [{first}{f' +{others}' if others else ''}]"


def _line(key, faults):
    """The line of a declared way or of screws."""
    rank = key[0]
    rows, row = [one for fault in faults for one in fault], faults[0][0]
    name = row["request"]
    start = f"{row['result']} "
    if rank == 2:
        screws = dict.fromkeys(fault[0]["request"].removeprefix("screw:") for fault in faults)
        said = f"screw {', '.join(screws)} / {key[1]}: {key[2]}"
    elif not row["bodies"]:  # a request that says why it is not decided
        said = f"{name}: {_cause(row).removeprefix(f'{name} / ')}"
    else:
        way = f", {row['at']}" if row.get("at") else ""
        said = f"{name}{way}: " + "; ".join(
            f"{' / '.join(one['bodies'])} {_cause(one)}" for one, *_ in faults)
    return start + said + _source(rows, name)


def _held(rows):
    """A line per knot: its bodies, what is in their way with the worst numbers,
    and what blocks the declared path of its body."""
    told = {}
    for row in rows:
        told.setdefault(row["what"]["knot"], []).append(row)
    lines = []
    for knot, found in told.items():
        worst = max(found, key=lambda row: row["what"].get("overlap_mm3", 0))
        held = ", ".join(dict.fromkeys(row["bodies"][0] for row in found))
        blockers = ", ".join(dict.fromkeys(row["bodies"][1] for row in found))
        paths = "".join(f"; its declared path {path.split(f'; {NOT_SEARCHED}')[0]}"
                        for path in knot.split("; its declared path ")[1:])
        lines.append(f"{worst['result']} {held}: no straight way out, in the way: "
                     f"{blockers} {_cause(worst)}{paths}{_source(found, worst['request'])}")
    states = dict.fromkeys(row["request"].removeprefix("apart:") for row in rows
                           if NOT_SEARCHED in row["what"]["knot"])
    lines += [f"unknown: of what does not leave straight, {NOT_SEARCHED} --state {state}"
              for state in states]
    return lines


def _touches(faults):
    """One line: the pairs that touch on the way, the first named, the rest counted. Most touch
    by design, as a drawer on its floor: that is declared `slides`."""
    named = [f"{' / '.join(row['bodies'])} [{row['request']}]" for row, *_ in faults[:GAPS]]
    more = f"; and {len(faults) - GAPS} more: --json" if len(faults) > GAPS else ""
    return (f"at_risk {len(faults)} pairs touch on the way (meant, as a rail or a floor? declare "
            f'Pair(a, b, "slides", why)): {"; ".join(named)}{more}')


def _gaps(faults):
    """One line: the narrowest named, the rest counted, with the other
    neighbours of their moves."""
    faults = sorted(faults, key=lambda fault: fault[0]["what"]["gap_mm"])
    named = [f"{' / '.join(row['bodies'])} {scalar(row['what']['gap_mm'])} of "
             f"{scalar(row['what'].get('required_mm'))}"
             + (f", also {', '.join(row['what']['also'])}" if "also" in row["what"] else "")
             + f" [{row['request']}]" for row, *_ in faults[:GAPS]]
    also = sum(len(fault[0]["what"].get("also", ())) for fault in faults)
    more = f"; and {len(faults) - GAPS} more: --json" if len(faults) > GAPS else ""
    return (f"at_risk {len(faults) + also} pairs short of their clearance (gap of "
            f"required, mm): {'; '.join(named)}{more}")
