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

from .answer import BAD_REQUEST, Refusal, emit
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


def other_params(compared, params):
    """Says that the run compared with was of another build."""
    before = compared.get("params", {}) if compared else params
    return {} if before == params else dict(compared_with_params=before)


def each_model(module, args, run, brief, open_names):
    """--run-all over all MODELS, --report and --since being folders with
    NAME.json per model; a model that fails is named and does not stop the
    others. The models with something under open_names are listed."""
    refuse_params(args.params)
    if args.since and not args.since.is_dir():
        raise Refusal(BAD_REQUEST, f"{args.since} is not a folder of reports")
    if args.report and args.report.exists() and not args.report.is_dir():
        raise Refusal(BAD_REQUEST, f"{args.report} is a file: --report of all the models "
                                   "is a folder")
    if args.report:
        args.report.mkdir(parents=True, exist_ok=True)
    models = {name: _one_model(module, _of_model(args, name), run, brief)
              for name in module.MODELS}
    failed = [name for name, entry in models.items() if entry.get("status") == "failed"]
    emit({"project": args.project, "failed": failed,
          open_names: [name for name, entry in models.items() if entry.get(open_names)],
          "models": models})
    return BAD_REQUEST if failed else None


def _of_model(args, name):
    """The arguments of one model: its name and its files in the folders."""
    one = copy(args)
    one.model = name
    one.report = args.report / f"{name}.json" if args.report else None
    since = args.since / f"{name}.json" if args.since else None
    one.since = since if since and since.exists() else None
    one.no_earlier = bool(since) and not one.since
    return one


def _one_model(module, args, run, brief):
    """The entry of one model in the answer about all of them."""
    keys = ["model", "model_name", "checked", "carried_over", "summary", "report",
            "recalculated_all", "compared_with_params"]
    if args.since or args.report and args.report.exists():  # else all is "added"
        keys.append("changes")
    try:
        out = run(module, args)
    except (Exception, SystemExit) as error:
        traceback.print_exc()
        return dict(status="failed", reason=f"{type(error).__name__}: {error}",
                    **_set_aside(args.report))
    new = dict(no_earlier_report=True) if args.no_earlier else {}
    return dict(brief(out), **{key: out[key] for key in keys if key in out}, **new)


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
