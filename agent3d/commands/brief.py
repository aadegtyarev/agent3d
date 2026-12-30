"""The answer of `check` as a person reads it: one line per fault, not per
request that meets it, the most harmful first. --json keeps every row."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from agent3d.checks.apart import NOT_SEARCHED
from agent3d.render import scalar

GAPS = 4  # thin gaps are many and do the least harm: the narrowest are named
SAME_MM3 = 0.02  # of an overlap: one this near, of the same pair, is the same fault


def brief(record):
    """The record with its long lists as lines."""
    out = dict(record)
    if "details" in out:  # asked for with --request: the rows above tell it, --json has it whole
        out["details"] = "left out of the text, --json has the whole evidence"
    if out.get("problems"):
        out["problems"] = lines(out["problems"])
    if rows := out.get("measure_first"):  # the most useful first
        said = ", ".join(row["body"] + (f" ({scalar(row['gap_mm'])} to {row['towards_body']})"
                                        if "gap_mm" in row else "") for row in rows)
        out["measure_first"] = [f"{len(rows)} bodies: {said}. --json says what each helps"]
    if rows := out.get("not_held"):
        parts = ", ".join(_model(row) + "+".join(row["bodies"]) for row in rows)
        out["not_held"] = [f"{len(rows)} with a free way and nothing declared holding "
                           f"them: {parts}"]
    if declared := _declared(out.pop("declared_overlaps", []), out.pop("snapped", [])):
        head = ("project", "model", "model_name", "summary")  # before the faults
        out = {**{key: out[key] for key in head if key in out},
               "declared_overlaps": declared, **out}
    return out


def _model(row):
    return f"{row['model']} " if row.get("model") else ""


def _declared(standing, parted):
    """A line per declaration: the pairs, how deep, and the question. A snap is
    said again only when the way out takes it deeper than it stands."""
    pair = lambda row: (_model(row), frozenset(row["bodies"]))
    stands = {pair(row): row.get("depth_mm") or 0 for row in standing}
    parted = [dict(row, declared="snaps") for row in parted
              if (row.get("depth_mm") or 0) > stands.get(pair(row), -1)]
    lines = {}
    for row in [*standing, *parted]:
        mm = "" if row.get("depth_mm") is None else f"{scalar(row['depth_mm'])} mm deep "
        where = (f"{scalar(row['overlap_mm3'])} mm3 where they stand" if "overlap_mm3" in row
                 else "parted by hand on the way out")
        said = (f"{mm}{where}, declared {row['declared']} ({row['why']})"
                + _clears(row) + (f": {row['ask']}" if row.get("ask") else ""))
        lines.setdefault(said, []).append(_model(row) + " / ".join(row["bodies"]))
    return [f"{', '.join(pairs)}: {said}" for said, pairs in lines.items()]


def _clears(row):
    """What a small shift would do to an overlap at rest, if it frees it."""
    way = row.get("clears")
    return f" (clears if {way['body']} moves {scalar(way['mm'])} mm along {way['axis']})" if way else ""


def lines(problems):
    """What harms most first: overlaps at rest, declared ways, screws, what
    stays held, and thin gaps last."""
    failed = [f"failed {_model(row)}{row['what']['reason']}" for row in problems
              if row["request"] is None]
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
    ways, gaps = {}, {}
    for fault in faults:
        row, rank = fault[0], _rank(fault[0])
        if rank == 3:
            gaps.setdefault(_model(row), []).append(fault)
        elif rank == 2:  # the screws with one trouble with one body
            screw = row["request"].removeprefix("screw:")
            tool = "in the way of the screwdriver: " * (f"tool:{screw}" in row["bodies"])
            other = " and ".join(sorted(_pair(row)[1] - {screw}))
            ways.setdefault((2, _model(row), other, tool + _cause(row)), []).append(fault)
        else:
            ways.setdefault((rank, _model(row), row["request"] if rank else id(fault)),
                            []).append(fault)
    return (failed + [_line(key, found) for key, found in ways.items()]
            + _held(knots) + [_gaps(model, found) for model, found in gaps.items()])


def _rank(row):
    """0: at rest; 1: on a declared way; 2: of a screw; 3: a thin gap."""
    name, what = row["request"], row["what"]
    if name.startswith("assembled:"):
        return 0
    if name.startswith("screw:"):
        return 2
    return 3 if "gap_mm" in what and "overlap_mm3" not in what else 1


def _pair(row):
    """The model and the two bodies of a row, the tool of a screw as the screw."""
    return _model(row), frozenset(body.removeprefix("tool:") for body in row["bodies"]) or row["request"]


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
    """The line of what stands at rest, of a declared way or of screws."""
    rank, model = key[:2]
    rows, row = [one for fault in faults for one in fault], faults[0][0]
    name = row["request"]
    start = f"{row['result']} {model}"
    if rank == 2:
        screws = dict.fromkeys(fault[0]["request"].removeprefix("screw:") for fault in faults)
        said = f"screw {', '.join(screws)} / {key[2]}: {key[3]}"
    elif not row["bodies"]:  # a request that says why it is not decided
        said = f"{name}: {_cause(row).removeprefix(f'{name} / ')}"
    elif rank == 0:
        said = f"{' / '.join(row['bodies'])}: at rest {_cause(row)}{_clears(row['what'])}"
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
        told.setdefault((_model(row), row["what"]["knot"]), []).append(row)
    lines = []
    for (model, knot), found in told.items():
        worst = max(found, key=lambda row: row["what"].get("overlap_mm3", 0))
        held = ", ".join(dict.fromkeys(row["bodies"][0] for row in found))
        blockers = ", ".join(dict.fromkeys(row["bodies"][1] for row in found))
        paths = "".join(f"; its declared path {path.split(f'; {NOT_SEARCHED}')[0]}"
                        for path in knot.split("; its declared path ")[1:])
        lines.append(f"{worst['result']} {model}{held}: no straight way out, in the way: "
                     f"{blockers} {_cause(worst)}{paths}{_source(found, worst['request'])}")
    if any(NOT_SEARCHED in row["what"]["knot"] for row in rows):
        lines.append(f"unknown: of what does not leave straight, {NOT_SEARCHED}")
    return lines


def _gaps(model, faults):
    """One line: the narrowest named, the rest counted, with the other
    neighbours of their moves."""
    faults = sorted(faults, key=lambda fault: fault[0]["what"]["gap_mm"])
    named = [f"{' / '.join(row['bodies'])} {scalar(row['what']['gap_mm'])} of "
             f"{scalar(row['what'].get('required_mm'))}"
             + (f", also {', '.join(row['what']['also'])}" if "also" in row["what"] else "")
             + f" [{row['request']}]" for row, *_ in faults[:GAPS]]
    also = sum(len(fault[0]["what"].get("also", ())) for fault in faults)
    more = f"; and {len(faults) - GAPS} more: --json" if len(faults) > GAPS else ""
    return (f"at_risk {model}{len(faults) + also} pairs short of their clearance (gap of "
            f"required, mm): {'; '.join(named)}{more}")
