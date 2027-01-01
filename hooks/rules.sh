#!/bin/sh
# In a project with a model3d.py (here or up to two folders down, hidden ones skipped), add one
# line of context for the event named in $1: load the agent3d skill, its rules are mandatory; at the
# start of a session, that the project's agent3d (its uv.lock) is older than this plugin; when the
# person writes, in a session that has used agent3d, how the heavy run of this machine goes (runs.py).
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
input=$(cat)
cwd=$(printf '%s' "$input" | sed -n 's/.*"cwd" *: *"\([^"]*\)".*/\1/p' | head -n 1)
[ -d "$cwd" ] || cwd=$PWD
(cd "$cwd" && find . -maxdepth 3 -name '.?*' -prune -o -name model3d.py -print) 2>/dev/null | grep -q . || exit 0
if [ "$1" = UserPromptSubmit ]; then  # the heavy run of this machine, to a session that used agent3d
  command -v python3 >/dev/null 2>&1 && printf '%s' "$input" | python3 "$(dirname "$0")/runs.py"
  exit 0
fi
old=""
if [ "$1" = SessionStart ]; then  # a sub-agent never updates: only the session that leads the work
  lock=uv.lock  # the project's own, else the first one below
  [ -f "$cwd/$lock" ] || lock=$(cd "$cwd" && find . -maxdepth 3 -name '.?*' -prune -o -name uv.lock -print 2>/dev/null | head -n 1)
  have=$(awk '/^name = "agent3d"$/ { getline; gsub(/^version = "|"$/, ""); print; exit }' "$cwd/$lock" 2>/dev/null)
  plugin=$(sed -n 's/.*"version" *: *"\([^"]*\)".*/\1/p' "$(dirname "$0")/../.claude-plugin/plugin.json" | head -n 1)
  if awk -v a="$have" -v b="$plugin" 'BEGIN { if (a == "" || b == "") exit 1; split(a, x, "."); split(b, y, ".")
      for (i = 1; i <= 3; i++) { if (x[i] + 0 < y[i] + 0) exit 0; if (x[i] + 0 > y[i] + 0) exit 1 } exit 1 }'; then
    old=" The project runs agent3d $have and $plugin is out: before the first edit, update it (uv lock --upgrade-package agent3d && uv sync), then read its sections in guide/updates.md."
  fi
fi
printf '{"hookSpecificOutput":{"hookEventName":"%s","additionalContext":"%s%s"}}\n' "$1" \
  "This project has a model3d.py and uses agent3d: load the agent3d skill before working on the 3D model; its rules are mandatory, and a brief for a sub-agent carries them (uv run agent3d rules)." "$old"
