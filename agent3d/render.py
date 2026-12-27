"""The JSON of an answer as text for a person. One renderer for every command:
it knows no key, so what it is given is what it shows."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
import textwrap
from itertools import combinations, zip_longest

LIMIT = 20
"""how many items of a list are shown; the rest is counted"""
PASSED = ("clear", "within_limit")
COLOURS = {**dict.fromkeys(PASSED, 32),
           **dict.fromkeys(("at_risk", "unknown"), 33),
           **dict.fromkeys(("blocked", "exceeded", "failed", "disagreement", "missed_fault",
                            "not_verified"), 31)}
DIGITS = 4
"""significant digits of a number, more when two of one unit would look equal"""


def scalar(value, digits=DIGITS):
    if _empty(value):
        return "none"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        short = float(f"{value:.{digits}g}") + 0.0
        return str(int(short)) if short.is_integer() else str(short)
    return " ".join(str(value).split()) or '""'


def _empty(value):
    return value is None or isinstance(value, (list, dict)) and not value


def _digits(record):
    """Digits enough to tell apart the numbers of one unit that differ, so that
    a gap never looks as large as the one it falls short of."""
    numbers = [(key.rsplit("_", 1)[-1], value) for key, value in record.items()
               if "_" in key and isinstance(value, float)]
    digits = DIGITS
    while digits < 17 and any(
            unit == other and a != b and scalar(a, digits) == scalar(b, digits)
            for (unit, a), (other, b) in combinations(numbers, 2)):
        digits += 1
    return digits


def text(record, width=80, colour=False):
    """The record as lines of at most width, unless one word is longer. Empty
    values are left out."""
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
    """(the items to show, the line that says how many more there are). Records
    of something that did not pass are all shown."""
    failed = any(isinstance(one, dict) and str(one.get("result", one.get("status")))
                 in COLOURS.keys() - set(PASSED) for one in items)
    more = len(items) - LIMIT
    if failed or more <= 0:
        return items, []
    return items[:LIMIT], [f"... {more} more, --json shows all"]


def _plain(value):
    """Fits after "key:"."""
    return not isinstance(value, (dict, list)) or (
        isinstance(value, list) and not any(isinstance(one, (dict, list)) for one in value))


def _inline(value, digits=DIGITS):
    """One line of a scalar, a list of scalars or a record of scalars."""
    if isinstance(value, dict):
        digits = _digits(value)
        return ", ".join(f"{key}: {_inline(one, digits)}" for key, one in value.items())
    if not value or not isinstance(value, list):
        return scalar(value, digits)
    shown, more = _cut(value)
    return ", ".join(scalar(one, digits) for one in shown) + "".join(f" ({line})" for line in more)


def _verdicts(value):
    """A record name -> verdict: counted, not listed; what did not pass is
    named elsewhere in an answer."""
    return isinstance(value, dict) and len(value) > 1 and all(
        isinstance(one, str) and one in COLOURS for one in value.values())


def _mapping(record, width):
    shown, more = _cut([(key, value) for key, value in record.items() if not _empty(value)])
    digits = _digits(dict(shown))
    lines = []
    for key, value in shown:
        if isinstance(value, list) and any(isinstance(one, str) and " " in one for one in value):
            shown_values, rest = _cut(value)  # commands and sentences: a line each
            lines.append(f"{key}:")
            for one in shown_values:
                lines += _wrap("  ", _inline(one), width)
            lines += ["  " + line for line in rest]
        elif _verdicts(value):
            lines.append(f"{key}: {len(value)} entries, --json lists them")
        elif _plain(value):
            lines += _wrap(f"{key}: ", _inline(value, digits), width)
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


def _flat(value):
    """Fits a table cell."""
    return _plain(value) or isinstance(value, dict) and all(map(_plain, value.values()))


def _table(rows, width):
    """The rows under one header, long cells wrapped; None when they are not
    records of one kind or cannot be made narrow enough. A column that is empty
    in every row is left out."""
    if not all(isinstance(row, dict) and row and all(map(_flat, row.values())) for row in rows):
        return None
    keys = [key for key in dict.fromkeys(key for row in rows for key in row)
            if not all(_empty(row.get(key)) for row in rows)]
    cells = [keys] + [["" if _empty(row.get(key)) else _inline(row[key], _digits(row))
                       for key in keys] for row in rows]
    widths = _widths(list(zip(*cells)), width - 2 * (len(keys) - 1))
    if widths is None:
        return None
    lines = []
    for row in cells:
        parts = [textwrap.wrap(cell, size, break_long_words=False, break_on_hyphens=False)
                 for cell, size in zip(row, widths)]
        lines += ["  ".join(part.ljust(size) for part, size in zip(line, widths)).rstrip()
                  for line in zip_longest(*parts, fillvalue="")]
    return lines


def _widths(columns, room):
    """The widths of the columns: the widest gives way, down to its longest word."""
    widths = [max(map(len, column)) for column in columns]
    least = [max(len(word) for cell in column for word in cell.split() or [""])
             for column in columns]
    while sum(widths) > room:
        spare, widest = max((size - low, n) for n, (size, low) in enumerate(zip(widths, least)))
        if not spare:
            return None
        widths[widest] -= 1
    return widths
