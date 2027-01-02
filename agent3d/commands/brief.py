"""The problems of the requests as a person reads them in `ready`: one line per fault, not per
request that meets it, the most harmful first."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from agent3d.checks.apart import NOT_SEARCHED
from agent3d.checks.engine import BLOCKED
from agent3d.render import scalar

class Line(str):
    """A line of the text that knows what it says: `keys`, one fingerprint per fault (what a
    later run finds again), `kind`, what the design must fix, none for a risk, and `bodies`,
    those that a check of the line asks about (`disassemble --body`), and `origin`, the command
    that names the line of code which made the face at the point the line gives."""
    origin = None
    keys = ()
    kind = None
    bodies = ()


def said(text, keys, kind=None, bodies=()):
    line = Line(text)
    line.keys, line.kind, line.bodies = tuple(dict.fromkeys(keys)), kind, tuple(dict.fromkeys(bodies))
    return line


def _key(fault):
    """The fingerprint of a fault: its request and the bodies, never a number."""
    row = fault[0] if isinstance(fault, list) else fault
    return f"{row['request']} {' / '.join(sorted(_pair(row)))}"


def _kind(rows):
    """What of a blocked kind the rows say, none for a risk: a knot, a wire, a way or screw that is blocked."""
    if any("knot" in row["what"] for row in rows):
        return "knots"
    blocked = [row for row in rows if row["result"] == BLOCKED]
    return blocked and ("wires" if blocked[0]["request"].startswith("wire:") else "ways blocked") or None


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
    touch, short = [], []
    for fault in gaps:
        (touch if fault[0]["what"]["gap_mm"] <= 0 else short).append(fault)
    return [_line(key, found) for key, found in ways.items()] + _held(knots) + (
        [_touches(touch)] if touch else []) + ([_gaps(short)] if short else [])


def _rank(row):
    """1: on a declared way, or a gap that cannot be told (with its reason); 2: of a screw; 3: a thin gap."""
    name, what = row["request"], row["what"]
    if name.startswith("screw:"):
        return 2
    return 3 if "gap_mm" in what and "overlap_mm3" not in what and row["result"] != "unknown" else 1


def _said(text, faults, kind=None):
    """The line of faults, a list of rows each."""
    return said(text, map(_key, faults), kind or _kind([one for fault in faults for one in fault]),
                [row["bodies"][0] for fault in faults for row in fault if row["bodies"]])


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
    return _said(start + said + _source(rows, name), faults)


def _held(rows):
    """A line per knot: its bodies, what is in their way with the worst numbers,
    and what blocks the declared path of its body."""
    told = {}
    for row in rows:
        told.setdefault(row["what"]["knot"], []).append(row)
    lines = []
    for knot, found in told.items():
        worst = max(found, key=lambda row: row["what"].get("overlap_mm3", 0))
        names = list(dict.fromkeys(row["bodies"][0] for row in found))
        held = ", ".join(names)
        blockers = ", ".join(dict.fromkeys(row["bodies"][1] for row in found))
        paths = "".join(f"; its declared path {path.split(f'; {NOT_SEARCHED}')[0]}"
                        for path in knot.split("; its declared path ")[1:])
        lines.append(said(f"{worst['result']} {held}: no straight way out, in the way: "
                          f"{blockers} {_cause(worst)}{paths}{_source(found, worst['request'])}",
                          [f"{worst['request']} {held}"], "knots", names))
    states = dict.fromkeys(row["request"].removeprefix("apart:") for row in rows
                           if NOT_SEARCHED in row["what"]["knot"])
    lines += [said(f"unknown: of what does not leave straight, {NOT_SEARCHED} --state {state}",
                   [f"not searched {state}"]) for state in states]
    return lines


def _pairs(faults, one):
    """The narrowest named by `one(row)`, the rest counted, with the other neighbours of their
    moves: (the text of the named, how many pairs are meant, the pointer to --json)."""
    named = [one(row) + (f", also {', '.join(row['what']['also'])}" if "also" in row["what"] else "")
             + f" [{row['request']}]" for row, *_ in faults[:GAPS]]
    count = len(faults) + sum(len(fault[0]["what"].get("also", ())) for fault in faults)
    more = f"; and {len(faults) - GAPS} more: --json" if len(faults) > GAPS else ""
    return count, "; ".join(named) + more


def _touches(faults):
    """One line of the pairs that touch on the way (gap 0 or less), a blocker: many touch by design,
    as a drawer on its floor, and that is declared `slides`."""
    count, text = _pairs(faults, lambda row: " / ".join(row["bodies"]))
    return _said(f"blocked {count} pairs touch on the way (meant, as a rail or a floor? declare "
                 f'Pair(a, b, "slides", why)): {text}', faults, "touches on the way")


def _gaps(faults):
    """One line, a blocker: a part that passes another closer than the clearance may not go in as
    printed (a trim by hand is not the design); the narrowest named, with what a measured body
    would ask."""
    def one(row):
        what = row["what"]
        once = (f" ({scalar(what['measured_need_mm'])} once measured)"
                if "measured_need_mm" in what else "")
        return (f"{' / '.join(row['bodies'])} {scalar(what['gap_mm'])} of "
                f"{scalar(what.get('required_mm'))}{once}")
    count, text = _pairs(sorted(faults, key=lambda fault: fault[0]["what"]["gap_mm"]), one)
    return _said(f"blocked {count} pairs short of their clearance on the way (gap of required, mm; "
                 f'change the design or the owner accepts it, Pair(a, b, "accepted", why, gap_mm=...)): {text}',
                 faults, "gaps short")
