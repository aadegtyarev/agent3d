"""`agent3d ps`: the heavy runs of this machine."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import time

from agent3d import forking
from agent3d.commands.ask import _answer


def _option(words, name, default=""):
    """The value of --NAME in the words of a command line."""
    return next((words[i + 1] for i, word in enumerate(words[:-1]) if word == name), default)


def ps(args):
    """Answers: which heavy runs hold the machine, and from which folder. Read only.

    One line per run that holds the heavy lock (one at a time; a run that waits for it is
    not listed, it says so on its stderr):
      pid        the process
      project    the project folder (--project, else the folder the run was started in)
      model      --model, when given
      command    the agent3d command and its words
      since      when it started
      progress   the last line of its progress, when it has one
      memory_mb  the memory of the run and its workers, shared pages counted once
    Nothing runs: no rows. It stops nothing: `kill PID` does."""
    rows = []
    for one in forking.running():
        words = one["command"].split()
        rows.append(dict(pid=one["pid"], project=_option(words, "--project", one["cwd"]),
                         model=_option(words, "--model"),
                         command=" ".join(word for word in words[1:]),
                         since=time.strftime("%d.%m %H:%M", time.localtime(one["since"])),
                         progress=one["progress"], memory_mb=one["memory_mb"]))
    return _answer(args, rows, *([] if rows else ["no heavy run holds the machine"]))
