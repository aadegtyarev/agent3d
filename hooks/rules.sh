#!/bin/sh
# In a project with a model3d.py (here or up to three folders down, hidden ones skipped), add one
# line of context for the event named in $1: load the agent3d skill, its rules are mandatory;
# when the person writes, the plan a task starts with and how the heavy agent3d run of this machine
# goes (runs.py).
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
cwd=$(sed -n 's/.*"cwd" *: *"\([^"]*\)".*/\1/p' | head -n 1)
[ -d "$cwd" ] || cwd=$PWD
(cd "$cwd" && find . -maxdepth 4 -name '.?*' -prune -o -name model3d.py -print) 2>/dev/null | grep -q . || exit 0
if [ "$1" = UserPromptSubmit ]; then  # the plan; the heavy run of this machine, if any
  command -v python3 >/dev/null 2>&1 && exec python3 "$(dirname "$0")/runs.py"
  exit 0
fi
printf '{"hookSpecificOutput":{"hookEventName":"%s","additionalContext":"%s"}}\n' "$1" \
  "This project has a model3d.py and uses agent3d: load the agent3d skill before working on the 3D model; its rules are mandatory, and a brief for a sub-agent carries them (uv run agent3d rules)."
