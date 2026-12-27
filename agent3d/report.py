"""The report of a whole run, the same for check and strength: its summary, the
changes against an earlier one and reading it back.

A report has model, results (name -> record) and carried_over (names); the
verdict of a record stands under a key that each command names.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import traceback
from copy import copy

from .answer import ANSWERED, BAD_REQUEST, Refusal
from .project import refuse_params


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


def other_build(compared, args):
    """Says that the run compared with was of another --params or --variant."""
    if not compared:
        return {}
    other = {}
    if compared.get("params", {}) != args.params:
        other["compared_with_params"] = compared.get("params", {})
    if compared.get("variant") != args.variant:
        other["compared_with_variant"] = compared.get("variant")
    return other


def each_model(module, args, run, verdicts, failed_row, why):
    """(the answer about all MODELS, the exit code): one table of problems, one
    of models. --report and --since are folders with NAME.json per model; a
    model that fails is a problem and does not stop the others.

    run gives (answer, number of bodies); a failed model becomes failed_row
    with its reason under why."""
    refuse_params(args.params)
    if args.since and not args.since.is_dir():
        raise Refusal(BAD_REQUEST, f"{args.since} is not a folder of reports")
    if args.report and args.report.exists() and not args.report.is_dir():
        raise Refusal(BAD_REQUEST, f"{args.report} is a file: --report of all the models "
                                   "is a folder")
    if args.report:
        args.report.mkdir(parents=True, exist_ok=True)
    failed, problems, rows, changed, notes = [], [], [], [], {}
    for name in module.MODELS:
        one = _of_model(args, name)
        try:
            out, bodies = run(module, one)
        except (Exception, SystemExit) as error:
            traceback.print_exc()
            reason = f"{type(error).__name__}: {error}"
            failed.append(name)
            problems.insert(0, {"model": name, **failed_row, why:
                                {"reason": reason} if why == "what" else reason})
            rows.append(dict(model=name, bodies=None, **dict.fromkeys(verdicts)))
            kept = _set_aside(one.report)
            if kept:
                notes[name] = kept
            continue
        problems += [{"model": name, **row} for row in out["problems"]]
        rows.append(dict(model=name, bodies=bodies,
                         **{verdict: out["summary"].get(verdict, 0) for verdict in verdicts}))
        changed += [{"model": name, **row} for row in out.get("changes", {}).get("changed", ())]
        note = {key: out[key] for key in _NOTES if key in out}
        if one.no_earlier:
            note["no_earlier_report"] = True
        if note:
            notes[name] = note
    total = {verdict: sum(row[verdict] or 0 for row in rows) for verdict in verdicts}
    record = {"project": args.project,
              "summary": {verdict: count for verdict, count in total.items() if count},
              "problems": problems, "failed": failed, "models": rows,
              **({"changes": changed} if args.since or args.report else {}),
              **({"notes": notes} if notes else {})}
    return record, BAD_REQUEST if failed else ANSWERED


_NOTES = ("report", "recalculated_all", "compared_with_params", "compared_with_variant")


def _of_model(args, name):
    """The arguments of one model: its name and its files in the folders."""
    one = copy(args)
    one.model = name
    one.report = args.report / f"{name}.json" if args.report else None
    since = args.since / f"{name}.json" if args.since else None
    one.since = since if since and since.exists() else None
    one.no_earlier = bool(since) and not one.since
    return one


def _set_aside(report):
    """The report of an earlier run of a model that now failed must not pass
    for a fresh one."""
    if not (report and report.is_file()):
        return {}
    old = report.with_name(report.name + ".old")
    report.replace(old)
    return dict(old_report=str(old))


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


def counts(report):
    """How much of a report was computed and how much carried over."""
    carried = len(report["carried_over"])
    return dict(checked=len(report["results"]) - carried, carried_over=carried)


def verdicts(report, verdict):
    """The verdict of every record by name."""
    return {name: record[verdict] for name, record in sorted(report["results"].items())}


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
