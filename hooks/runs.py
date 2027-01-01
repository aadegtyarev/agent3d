"""When the person writes: a reminder of the plan a task starts with (rule 9 of agent3d/rules.md),
and the heavy agent3d run of this machine, how long it runs and at what, or that it was killed
without a word. It reads the holder note that agent3d keeps in the user's cache
(agent3d/forking.py), no agent3d needed."""
# Copyright (C) 2027 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
import time
from pathlib import Path

NOTE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "agent3d" / "heavy.holder"
DAY_S = 86400
PLAN = ("agent3d rule 9: if this message gives a task on the model, answer first with a short plan: the steps, "
        "the check each ends with, the heavy runs and plugins (strength, simulations) it needs with the time "
        "`--estimate` says, and what you will show.")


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
        return (f"agent3d runs now: {run}, {minutes} min so far, at: {at}. No item of it runs past 10 min "
                "(it would end as `status: stuck`). When the person asks how it goes, tell this, not a guess.")
    if now - row["since"] < DAY_S:
        return (f"The last heavy agent3d run, {run}, started {minutes} min ago, was killed without a word "
                f"during: {at}. What it answered is kept; say so if the person asks about it.")
    return ""


if __name__ == "__main__":
    try:
        said = line(json.loads(NOTE.read_text()), time.time())
    except (OSError, ValueError, KeyError, TypeError):  # no run, or not a note of ours
        said = ""
    context = " ".join(filter(None, (PLAN, said)))
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}}))
