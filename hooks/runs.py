"""When the person writes, to a session that has used agent3d: the heavy agent3d run of this machine as
one line of context, how long it runs and at what, or that it was killed without a word; nothing when
there is none. It reads the holder note that agent3d keeps in the user's cache (agent3d/forking.py),
no agent3d needed."""
# Copyright (C) 2027 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
import re
import sys
import time
from pathlib import Path

NOTE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "agent3d" / "heavy.holder"
DAY_S = 86400
USED = re.compile(rb'"command":\s*"[^"]*\bagent3d\b|"skill":\s*"agent3d')
"""a command of agent3d run, or its skill loaded: this session works on a model"""


def used(transcript):
    """Whether the session has run agent3d: the person may do other work in the same folder."""
    try:
        with open(transcript, "rb") as file:
            tail = b""
            while chunk := file.read(1 << 20):
                if USED.search(tail + chunk):
                    return True
                tail = chunk[-300:]
    except (OSError, TypeError):
        pass
    return False


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def line(row, now):
    run = f"`{row['command']}` in {row['cwd']}"
    minutes, at = round((now - row["since"]) / 60), row.get("progress") or "the start"
    if _alive(row["pid"]):
        return (f"agent3d runs now: {run}, {minutes} min so far, at: {at}. No item of it runs without a limit "
                "(one past it ends as `status: stuck`). When the person asks how it goes, tell this, not a guess.")
    if now - row["since"] < DAY_S:
        return (f"The last heavy agent3d run, {run}, started {minutes} min ago, was killed without a word "
                f"during: {at}. What it answered is kept; say so if the person asks about it.")
    return ""


if __name__ == "__main__":
    try:
        said = line(json.loads(NOTE.read_text()), time.time()) if used(json.load(sys.stdin).get(
            "transcript_path")) else ""
    except (OSError, ValueError, KeyError, TypeError, AttributeError):  # no run, or not a note of ours
        said = ""
    if said:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": said}}))
