"""The JSON of an answer as text for a person. One renderer for every command:
it knows no key, so what it is given is what it shows."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
import textwrap

LIMIT = 20
"""how many items of a list are shown; the rest is counted"""
COLOURS = {**dict.fromkeys(("clear", "within_limit"), 32),
           **dict.fromkeys(("at_risk", "unknown"), 33),
           **dict.fromkeys(("blocked", "exceeded", "failed"), 31)}
_ANSI = re.compile("\x1b\\[[0-9;]*m")


def scalar(value):
    if value is None or isinstance(value, (list, dict)) and not value:
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return " ".join(str(value).split()) or '""'


def text(record, width=80, colour=False):
    """The record as lines of at most width, unless one word is longer."""
    lines = _mapping(record, width)
    if colour:  # after the layout: the codes take no place on the screen
        lines = [_painted(line) for line in lines]
    return "\n".join(lines)


def _painted(line):
    """Verdict words that stand for a value: after "key:", in a table cell or
    as a key with its count; not those of a sentence."""
    words = "|".join(COLOURS)
    return re.sub(rf"(^\s*|: |  )({words})(?=$|  |: \d)",
                  lambda m: f"{m[1]}\x1b[{COLOURS[m[2]]}m{m[2]}\x1b[0m", line)


def _wrap(first, rest, width):
    return textwrap.wrap(rest, width, initial_indent=first,
                         subsequent_indent=" " * (len(first) - len(first.lstrip()) + 2),
                         break_long_words=False, break_on_hyphens=False) or [first]


def _cut(items):
    """(the items to show, the line that says how many more there are)."""
    more = len(items) - LIMIT
    return items[:LIMIT], [f"... {more} more, --json shows all"] if more > 0 else []


def _plain(value):
    """Fits after "key:" or into a table cell."""
    return not value or not isinstance(value, (dict, list)) or (
        isinstance(value, list) and not any(isinstance(one, (dict, list)) for one in value))


def _inline(value):
    if not value or not isinstance(value, list):
        return scalar(value)
    shown, more = _cut(value)
    return ", ".join(map(scalar, shown)) + "".join(f" ({line})" for line in more)


def _mapping(record, width):
    shown, more = _cut(list(record.items()))
    lines = []
    for key, value in shown:
        if isinstance(value, list) and any(isinstance(one, str) and " " in one for one in value):
            shown_values, rest = _cut(value)  # commands and sentences: a line each
            lines.append(f"{key}:")
            for one in shown_values:
                lines += _wrap("  ", _inline(one), width)
            lines += ["  " + line for line in rest]
        elif _plain(value):
            lines += _wrap(f"{key}: ", _inline(value), width)
        else:
            inner = _sequence if isinstance(value, list) else _mapping
            lines += [f"{key}:", *("  " + line for line in inner(value, width - 2))]
    return lines + more


def _sequence(items, width):
    """A table when the items are records that fit one; else one block each."""
    shown, more = _cut(items)
    table = _table(shown, width)
    if table:
        return table + more
    lines = []
    for item in shown:
        if _plain(item):
            block = _wrap("", _inline(item), width - 2)
        else:
            block = (_sequence if isinstance(item, list) else _mapping)(item, width - 2)
        lines += [("- " if not n else "  ") + line for n, line in enumerate(block)]
    return lines + more


def _table(rows, width):
    if not all(isinstance(row, dict) and row and all(map(_plain, row.values())) for row in rows):
        return None
    keys = list(dict.fromkeys(key for row in rows for key in row))
    cells = [keys] + [[_inline(row[key]) if key in row else "" for key in keys] for row in rows]
    widths = [max(map(len, column)) for column in zip(*cells)]
    if sum(widths) + 2 * (len(keys) - 1) > width:
        return None
    return ["  ".join(cell.ljust(size) for cell, size in zip(row, widths)).rstrip()
            for row in cells]
