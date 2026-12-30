"""The report of a whole run, the same for check and strength: its summary, the
changes against an earlier one and reading it back.

A report has model, results (name -> record) and carried_over (names); the
verdict of a record stands under a key that each command names.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
from copy import copy

from . import journal
from .answer import ANSWERED, BAD_REQUEST, Refusal, trace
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
        other["compared_with_params"] = compared.get("params") or "default build"
    if compared.get("variant") != args.variant:
        other["compared_with_variant"] = compared.get("variant") or "default build"
    return other


def each_model(module, args, run, verdicts, failed_row, why):
    """(the answer about all MODELS, the exit code): one table of problems, one
    of models. --report and --since are folders with NAME.json per model; a
    model that fails is a problem and does not stop the others.

    run gives (answer, number of bodies); a failed model becomes failed_row
    with its reason under why."""
    _prepare_folders(args)
    done = {name: _one_model(module, _of_model(args, name), run) for name in module.MODELS}
    answers = {name: one for name, one in done.items() if "failed" not in one}
    failed = [name for name in done if name not in answers]
    problems = [{"model": name, **failed_row,
                 why: {"reason": done[name]["failed"]} if why == "what" else done[name]["failed"]}
                for name in failed]
    problems += [{"model": name, **row}
                 for name, one in answers.items() for row in one["out"]["problems"]]
    rows = [_model_row(name, one, verdicts) for name, one in done.items()]
    total = {verdict: sum(row[verdict] or 0 for row in rows) for verdict in verdicts}
    total["failed"] = len(failed)
    changed = [{"model": name, **row} for name, one in answers.items()
               for row in one["out"].get("changes", {}).get("changed", ())]
    notes = {name: one["note"] for name, one in done.items() if one["note"]}
    checks = {name: one["out"]["checks"] for name, one in answers.items() if "checks" in one["out"]}
    listed = {key: [{"model": name, **row} for name, one in answers.items()
                    for row in one["out"].get(key, ())] for key in _LISTED}
    record = {"project": args.project,
              **({"report": str(args.report)} if args.report else {}),
              "summary": {verdict: count for verdict, count in total.items() if count},
              "problems": problems, "failed": failed, "models": rows,
              **{key: value for key, value in listed.items() if value},
              **({"changes": changed} if args.since or args.report else {}),
              **({"notes": notes} if notes else {}),
              **({"checks": checks} if checks else {})}
    return record, BAD_REQUEST if failed else ANSWERED


def in_folder(args):
    """--model with a folder of reports (a path that is a folder or does not end
    in .json) is that model's file in it, FOLDER/NAME.json, as a full run writes
    it; a model not in the folder yet is computed whole."""
    if args.model is None:
        return
    for key in ("report", "since"):
        path = getattr(args, key)
        if path and (path.is_dir() or path.suffix != ".json"):
            path = path / f"{args.model}.json"
            setattr(args, key, path if key == "report" or path.exists() else None)


def make_folder(file):
    """The folder of a file of the answer, made before the computing."""
    if not file:
        return
    if file.is_dir():
        raise Refusal(BAD_REQUEST, f"{file} is a folder: give a file")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
    except (FileExistsError, NotADirectoryError):
        raise Refusal(BAD_REQUEST, f"{file}: a part of the path is a file") from None


def _prepare_folders(args):
    refuse_params(args.params)
    if args.since and not args.since.is_dir():
        raise Refusal(BAD_REQUEST, f"{args.since} is not a folder of reports")
    if args.report and args.report.exists() and not args.report.is_dir():
        raise Refusal(BAD_REQUEST, f"{args.report} is a file: --report of all the models "
                                   "is a folder")
    if args.report:
        args.report.mkdir(parents=True, exist_ok=True)


def _one_model(module, args, run):
    """The answer of one model, or why it failed, and what to note about it."""
    try:
        out, bodies = run(module, args)
        journal.note(args, out)
    except (Exception, SystemExit) as error:
        trace(error)
        return dict(failed=f"{type(error).__name__}: {error}", note=_set_aside(args.report))
    note = {key: out[key] for key in _NOTES if key in out}
    if args.no_earlier:
        note["no_earlier_report"] = True
    return dict(out=out, bodies=bodies, note=note)


def _model_row(name, one, verdicts):
    """The counts of one model; none for one that failed."""
    if "failed" in one:
        return dict(model=name, bodies=None, **dict.fromkeys(verdicts))
    return dict(model=name, bodies=one["bodies"],
                **{verdict: one["out"]["summary"].get(verdict, 0) for verdict in verdicts})


_LISTED = ("declared_overlaps", "snapped", "not_held")
"""the rows of a model that the answer about all of them keeps, beside problems"""
_NOTES = ("journal", "stage", "not_checked", "note", "never_installed", "no_source", "declared_bases", "not_judged",
          "recalculated_all",
          "compared_with_params", "compared_with_variant")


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
