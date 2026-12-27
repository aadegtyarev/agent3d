"""What every command returns, and the one place that prints it: exit codes,
refusals, JSON for a program and text for a person.

A command returns the record of its answer, or (record, exit code).
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
import platform
import shlex
import shutil
import sys
import traceback
from functools import partial

from . import render

ANSWERED = 0
"""the request was answered"""
NOT_FOUND = 1
"""there is no such request or variant"""
BAD_REQUEST = 2
"""the request or the run is wrong"""
DOUBTED = 3
"""a second check did not confirm the answers (agent3d challenge)"""

_STATUS = {NOT_FOUND: "not_found", BAD_REQUEST: "invalid_request"}


class Refusal(Exception):
    """A request the command does not answer, with the reason and, as next,
    what to type instead."""

    def __init__(self, code, reason, next=(), **fields):
        super().__init__(reason)
        self.code = code
        self.record = dict(status=_STATUS[code], reason=reason, **fields,
                           **({"next": list(next)} if next else {}))

    def __reduce__(self):  # it comes back from a child process as itself
        fields = {key: value for key, value in self.record.items()
                  if key not in ("status", "reason")}
        return partial(Refusal, **fields), (self.code, self.record["reason"])


SOURCE = "git+https://github.com/aadegtyarev/agent3d"
PLATFORM = "Linux on x86-64 with Python 3.12 or newer; ARM is not supported"
"""the platform the tool supports"""


def extra(what, name, error):
    """The refusal of what needs libraries that do not import."""
    here = platform.system(), platform.machine()
    reason = f"{what} needs the extra [{name}]: {error}"
    if here != ("Linux", "x86_64"):
        return Refusal(BAD_REQUEST, f"{reason}. This platform ({' '.join(here)}) is not "
                                    f"supported: {PLATFORM}")
    return Refusal(BAD_REQUEST, reason, next=[shlex.join(
        ["uv", "add", "--dev", f"agent3d[{name}] @ {SOURCE}"])])


def emit(record, *, readable, refused=False, full=False):
    """JSON on stdout, or text: an answer on stdout, a refusal on stderr."""
    stream = sys.stderr if refused and readable else sys.stdout
    if readable:
        colour = stream.isatty() and "NO_COLOR" not in os.environ
        width = shutil.get_terminal_size((80, 24)).columns
        shown = json.loads(json.dumps(record))  # the very JSON that --json prints
        print(render.text(shown, width, colour, None if full else render.LIMIT), file=stream)
        return
    print(json.dumps(record, ensure_ascii=False, indent=2), file=stream)
    if refused and sys.stderr.isatty():  # stdout goes elsewhere, a person watches
        print(f"error: {record['reason']}", file=sys.stderr)


def run_command(command, args, *, readable):
    """The exit code of a command. Whatever goes wrong, there is an answer:
    a failure says so, its traceback goes to stderr."""
    try:
        out = command(args)
    except Refusal as refusal:
        emit(refusal.record, readable=readable, refused=True)
        return refusal.code
    except (Exception, SystemExit) as error:
        traceback.print_exc()
        emit(dict(status=_STATUS[BAD_REQUEST], reason=f"{type(error).__name__}: {error}"),
             readable=readable, refused=True)
        return BAD_REQUEST
    record, code = out if isinstance(out, tuple) else (out, ANSWERED)
    emit(record, readable=readable, full=getattr(args, "full", False))
    return code
