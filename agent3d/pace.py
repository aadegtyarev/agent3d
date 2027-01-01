"""How long a heavy command takes: what each run records (journal.after) and what
`--estimate` says of the next one without running it."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import time

from agent3d import forking
from agent3d.answer import BAD_REQUEST, Refusal

NOT_COUNTED = ("drop", "heat", "strength")
"""the commands whose jobs are not counted: their estimate is the time of the last run"""


def key(args):
    """What a record stands for: the command and its state."""
    return " ".join(filter(None, (args.command, "--assembly" if getattr(args, "assembly", False) else "",
                                  args.state)))


def recorded(old, args, seconds):
    """The `pace` of the journal with this run in it: the seconds, the jobs computed and kept, the
    stages. A run that computed nothing says nothing of the time of a job: the last one that did stays."""
    computed = sum(stage["jobs"] for stage in forking.STAGES)
    if not computed and args.command not in NOT_COUNTED:
        return old
    return {**old, key(args): dict(at=time.time(), seconds=round(seconds, 1), computed=computed,
                                   kept=sum(forking.KEPT.values()), stages=list(forking.STAGES))}


def said(seconds):
    """`3 min 10 s`."""
    seconds = round(seconds)
    return f"{seconds // 60} min {seconds % 60} s" if seconds >= 60 else f"{seconds} s"


def about(seconds):
    """`about 3 min`, for a button; None: `time not known`."""
    if seconds is None:
        return "time not known"
    if seconds < 10:
        return "a few seconds"
    return f"about {round(seconds / 60)} min" if seconds >= 90 else f"about {round(seconds, -1):g} s"


def said_command(record):
    """`disassemble --state S`: the command of an answer, as it is typed."""
    return " ".join(filter(None, (record["command"], *(("--state", record["state"]) if record["state"] else ()))))


def estimate(args, paced):
    """The answer of `--estimate`: the command is run as far as its first stage that has jobs
    to compute (forking.Estimate) and not further, so nothing is written and the time is that of
    reading what is kept. Its seconds: those of the last run of the command in this state per
    job of that stage, for the jobs not kept now; null with no such run."""
    if any(getattr(args, name, None) for name in ("report", "out", "since")):
        raise Refusal(BAD_REQUEST, "--estimate runs nothing and writes nothing: drop --report, --out and --since")
    last = last_of(paced, args)
    stopped, started = None, time.monotonic()
    if args.command not in NOT_COUNTED:
        forking.ESTIMATING = "build"
        forking.STAGES.clear()
        forking.KEPT.clear()
        try:
            args.run(args)
        except forking.Estimate as found:
            stopped = found
        finally:
            armed, forking.ESTIMATING = forking.ESTIMATING, None
        if stopped is None and armed == "build":
            raise Refusal(BAD_REQUEST, f"--estimate of {args.command}: the model was not built, nothing to count")
    record = answer(args, last, stopped, time.monotonic() - started)
    args.brief = lambda found: f"`{said_command(found)}`: {found['about']} ({found['basis']})"
    return record


def last_of(paced, args):
    """The record of the last run of this command in this state (or in the only state), or None."""
    try:
        record = json.loads(paced[0].read_text(encoding="utf-8"))["pace"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return record.get(key(args)) or record.get(key(_Bare(args.command, None)))


class _Bare:
    """What `key` reads of a command asked without a state or --assembly."""

    def __init__(self, command, state):
        self.command, self.state = command, state


def answer(args, last, stopped, read=0):
    """The record of `--estimate`, also of a command that another one names (`view` names
    `disassemble`); read: the seconds that reading what is kept took."""
    what, jobs = (stopped.what, stopped.jobs) if stopped else (None, None if args.command in NOT_COUNTED else 0)
    total = jobs + forking.KEPT[what] if jobs and forking.KEPT[what] else None
    command = key(args)
    before = "" if last is None else (
        f"last run {time.strftime('%d.%m %H:%M', time.localtime(last['at']))}: {said(last['seconds'])}"
        + (f", {last['computed']} jobs computed" if args.command not in NOT_COUNTED else ""))
    if jobs is None:
        seconds = last and last["seconds"]
        basis = f"{before}; the jobs of {args.command} are not counted" if last else \
            f"no earlier run of `{command}` is recorded: the time is not known"
    elif jobs == 0:
        seconds, basis = read, f"everything is kept: this run only reads the answers, {said(read)} here"
    elif last is None or not last["computed"]:
        seconds, basis = None, f"no earlier run of `{command}` is recorded: {jobs} jobs to compute, the time is not known"
    else:
        there = sum(stage["jobs"] for stage in last["stages"] if stage["what"] == what) or last["computed"]
        seconds = last["seconds"] * jobs / there
        basis = f"{before}; now {jobs}{f' of {total}' if total else ''} not kept"
    seconds = None if seconds is None else round(seconds)
    record = dict(command=args.command, state=args.state, seconds=seconds, about=about(seconds), jobs=jobs, jobs_total=total,
                  stage=what, basis=basis,
                  last_run=last and dict(at=last["at"], seconds=last["seconds"], computed=last["computed"],
                                         kept=last["kept"]))
    return record
