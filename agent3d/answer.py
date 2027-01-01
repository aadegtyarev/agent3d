"""What every command returns, and the one place that prints it: exit codes,
refusals, JSON for a program and text for a person.

A command returns the record of its answer, or (record, exit code).
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import faulthandler
import json
import os
import platform
import shutil
import signal
import sys
import traceback
from concurrent.futures.process import BrokenProcessPool
from contextlib import suppress
from functools import partial
from pathlib import Path

from . import forking, render
from .forking import Stuck

_PACKAGE = str(Path(__file__).parent) + os.sep
_NOT_OF_PROJECT = (_PACKAGE, sys.prefix, sys.base_prefix, "<frozen")

ANSWERED = 0
"""the request was answered"""
NOT_FOUND = 1
"""there is no such request or variant"""
BAD_REQUEST = 2
"""the request or the run is wrong"""
DOUBTED = 3
"""a second check did not confirm the answers (agent3d challenge)"""

_STATUS = {NOT_FOUND: "not_found", BAD_REQUEST: "invalid_request"}
STOPPING = (signal.SIGTERM, signal.SIGHUP)
"""signals that end a run with an answer (Ctrl-C is SIGINT, a KeyboardInterrupt)"""


class Stopped(BaseException):
    """A signal to stop the run: it answers what it was doing."""


def _stop(number, frame, *, main):
    if os.getpid() != main:  # a forked worker: as by default
        os._exit(128 + number)
    raise Stopped(signal.Signals(number).name)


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


PLATFORM = "Linux on x86-64 with Python 3.12 or newer; ARM is not supported"
"""the platform the tool supports"""


def unloadable(error):
    """The refusal when a library of the package does not load."""
    reason = f"a library does not load: {error}"
    here = platform.system(), platform.machine()
    if here != ("Linux", "x86_64"):
        reason += f". This platform ({' '.join(here)}) is not supported: {PLATFORM}"
    return Refusal(BAD_REQUEST, reason)


def emit(record, *, readable, refused=False, full=False, brief=None):
    """JSON on stdout, or text: an answer on stdout, a refusal on stderr."""
    stream = sys.stderr if refused and readable else sys.stdout
    if readable:
        colour = stream.isatty() and "NO_COLOR" not in os.environ
        width = shutil.get_terminal_size((80, 24)).columns
        shown = json.loads(json.dumps(record))  # the very JSON that --json prints
        shown = brief(shown) if brief else shown  # a command may say it shorter
        print(render.text(shown, width, colour, None if full else render.LIMIT), file=stream)
        return
    print(json.dumps(record, ensure_ascii=False, indent=2), file=stream)
    if refused and sys.stderr.isatty():  # stdout goes elsewhere, a person watches
        print(f"error: {record['reason']}", file=sys.stderr)


def trace(error):
    """To stderr, what the reason does not say: the lines of the project that led to
    the error. A refusal by agent3d itself says it all; anything else is shown whole."""
    shown = link = traceback.TracebackException.from_exception(error)
    links = []
    while link:
        links.append(link)
        link = link.__cause__ or (None if link.__suppress_context__ else link.__context__)
    own = [[frame for frame in link.stack if not frame.filename.startswith(_NOT_OF_PROJECT)]
           for link in links]
    if any(own) or issubclass(links[-1].exc_type, SyntaxError):  # it names its file itself
        for link, frames in zip(links, own):
            link.stack = traceback.StackSummary.from_list(frames)
    elif _refused(links[-1].stack):
        return
    print("".join(shown.format()), end="", file=sys.stderr)
    if not any(own) and _slip(links[-1]):
        print("no line of the project led here: likely a bug of agent3d, see guide/feedback.md", file=sys.stderr)


_OF_THE_MACHINE = (SyntaxError, OSError, MemoryError, TimeoutError, SystemExit, BrokenProcessPool)


def _slip(link):
    """Whether an error arose in agent3d's own code, not from the machine (memory, files, a dead worker)."""
    return not issubclass(link.exc_type, _OF_THE_MACHINE) and bool(link.stack) \
        and link.stack[-1].filename.startswith(_PACKAGE)


def _refused(stack):
    """Whether agent3d raised it on purpose, not a slip in its own code."""
    return bool(stack) and stack[-1].filename.startswith(_PACKAGE) \
        and stack[-1].line.startswith("raise ")


def _stopped(name, readable):
    """The answer of a run stopped by a signal, and its exit code 128 + the signal."""
    from . import forking
    for number in (*STOPPING, signal.SIGINT):  # a second signal does not break the answer
        signal.signal(number, signal.SIG_IGN)
    emit(dict(status="stopped", reason=f"stopped by {name} during: {forking.STAGE or 'the start'}; "
              "what was done is kept for the next run"), readable=readable, refused=True)
    return 128 + signal.Signals[name].value


def run_command(command, args, *, readable):
    """The exit code of a command. Whatever goes wrong, there is an answer:
    a failure says so, and stderr says where; a run stopped by a signal says what it was doing."""
    handlers = {number: signal.getsignal(number) for number in (*STOPPING, signal.SIGINT)}
    for number in STOPPING:
        signal.signal(number, partial(_stop, main=os.getpid()))
    with suppress(ValueError, OSError, AttributeError):  # kill -USR1 PID: where a long run is now
        faulthandler.register(signal.SIGUSR1, file=sys.__stderr__)
    forking.watch(True)
    try:
        return _answered(command, args, readable)
    finally:
        forking.watch(False)
        for number, handler in handlers.items():
            signal.signal(number, handler)


def _answered(command, args, readable):
    try:
        out = command(args)
    except (KeyboardInterrupt, Stopped) as stop:
        return _stopped(str(stop) or "SIGINT", readable)
    except Refusal as refusal:
        emit(refusal.record, readable=readable, refused=True)
        return refusal.code
    except Stuck as error:  # what it could not do, not where in agent3d it waited
        emit(dict(status="stuck", reason=str(error)), readable=readable, refused=True)
        return BAD_REQUEST
    except ImportError as error:
        trace(error)
        emit(unloadable(error).record, readable=readable, refused=True)
        return BAD_REQUEST
    except (Exception, SystemExit) as error:
        trace(error)
        emit(dict(status=_STATUS[BAD_REQUEST], reason=f"{type(error).__name__}: {error}"),
             readable=readable, refused=True)
        return BAD_REQUEST
    record, code = out if isinstance(out, tuple) else (out, ANSWERED)
    emit(record, readable=readable, full=getattr(args, "full", False),
         brief=getattr(args, "brief", None))
    return code
