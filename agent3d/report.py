"""The report of a whole run, the same for check and strength: its summary, the
changes against an earlier one and reading it back.

A report has model, results (name -> record) and carried_over (names); the
verdict of a record stands under a key that each command names.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json

from .answer import BAD_REQUEST, Refusal


def read(path, *keys):
    """A report from its file; refused when it lacks one of the keys."""
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        for key in keys:
            report[key]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Refusal(BAD_REQUEST, f"{path} is not a report of a run: {error}")
    return report


def earlier(since, report, *keys):
    """The report of --since, or None; and the run to compare the new one
    with: that report, else the one --report is about to replace."""
    base = read(since, *keys) if since else None
    return base, base or (read(report, *keys) if report and report.exists() else {})


def recalculated(base, current):
    """Why nothing of the report of --since is carried over, when that is so
    for the whole of it: another version of the tool wrote it."""
    if base and (base.get("tool") != current["tool"] or "fingerprints" not in base):
        return dict(recalculated_all="the report of --since was made by another version "
                                     "of agent3d or of the installed packages")
    return {}


def same_model(first, second):
    if first.get("model") != second.get("model"):
        raise ValueError(
            f"the earlier report is of the model {first.get('model')!r} and this one is of "
            f"{second.get('model')!r}: give the model one name in all its revisions, or "
            "start a new report")


def summary(records, verdict):
    """How many records have each verdict."""
    counts = {}
    for record in records.values():
        counts[record[verdict]] = counts.get(record[verdict], 0) + 1
    return counts


def outcome(report, verdict):
    """A report in short: the counts and the verdict of every record."""
    carried = len(report["carried_over"])
    return dict(checked=len(report["results"]) - carried, carried_over=carried,
                summary=report["summary"],
                results={name: record[verdict]
                         for name, record in sorted(report["results"].items())})


def diff(old, new, *, item="request", verdict="result"):
    """What changed between two reports of the same model.

    A record the old report did not have is added; one that only the old
    report has is not_checked: a narrower selection is not a change of
    the model.
    """
    if old:
        same_model(old, new)
    before, after = old.get("results", {}), new["results"]
    rows = [{item: name, "change": "added"} for name in sorted(set(after) - set(before))]
    rows += [{item: name, "change": "not_checked"}
             for name in sorted(set(before) - set(after))]
    for name in sorted(set(before) & set(after)):
        first, second = before[name], after[name]
        fields = sorted(key for key in set(first) | set(second)
                        if first.get(key) != second.get(key))
        if fields:
            rows.append({item: name, "change": "changed", "fields": fields,
                         "before": first[verdict], "after": second[verdict]})
    return dict(count=len(rows), changed=rows)
