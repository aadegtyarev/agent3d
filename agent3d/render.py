"""The JSON of an answer as text for a person. One renderer for every command:
it knows no key, so what it is given is what it shows."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import textwrap
from itertools import combinations, zip_longest
from typing import NamedTuple

LIMIT = 20
"""how many items of a list are shown; the rest is counted"""
PASSED = ("clear", "within_limit", "enough")
COLOURS = {**dict.fromkeys(PASSED, 32),
           "no_disagreement": 32,
           **dict.fromkeys(("at_risk", "unknown", "nothing_challenged"), 33),
           **dict.fromkeys(("blocked", "short", "exceeded", "failed", "disagreement", "missed_fault",
                            "not_verified", "not_confirmed"), 31)}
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
               if "_" in key and type(value) in (int, float)]
    digits = DIGITS
    while digits < 17 and any(
            unit == other and a != b and scalar(a, digits) == scalar(b, digits)
            for (unit, a), (other, b) in combinations(numbers, 2)):
        digits += 1
    return digits


class Style(NamedTuple):
    paint: bool
    limit: int | None
    """None: nothing is shortened"""


def quiet(value):
    """The answer without what passes: a list of records with a passing `result` or `status` is
    counted in a line, `2 clear (--json lists them)`, the rest stays; `fixed` and `fixed_since`
    (what the last run found and this one does not) are one key, `fixed since HH:MM`."""
    if isinstance(value, list):
        return [quiet(one) for one in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for key, one in value.items():
        passing = [row["result" if "result" in row else "status"] for row in one if isinstance(row, dict)
                   and row.get("result", row.get("status")) in PASSED] if isinstance(one, list) else []
        if passing:
            one = [row for row in one if not (isinstance(row, dict) and row.get("result", row.get("status")) in PASSED)]
            out[f"{key} passing"] = ", ".join(f"{passing.count(word)} {word}" for word in dict.fromkeys(passing)) \
                + " (--json lists them)"
        out[key] = quiet(one)
    if "fixed_since" in out:
        out[f"fixed since {out.pop('fixed_since')}"] = out.pop("fixed")
    return out


def text(record, width=80, colour=False, limit=LIMIT):
    """The record as lines of at most width, unless one word is longer. Empty
    values are left out. A string is already text; a list of records is a table."""
    if isinstance(record, str):
        return record
    lines = _sequence if isinstance(record, list) else _mapping
    return "\n".join(lines(record, width, Style(colour, limit)))


def _painted(word, style):
    """A verdict that stands alone in its place is coloured; nothing else is."""
    if style.paint and word in COLOURS:
        return f"\x1b[{COLOURS[word]}m{word}\x1b[0m"
    return word


def _wrap(first, rest, width):
    return textwrap.wrap(rest, width, initial_indent=first,
                         subsequent_indent=" " * (len(first) - len(first.lstrip()) + 2),
                         break_long_words=False, break_on_hyphens=False) or [first]


def _cut(items, style):
    """(the items to show, the line that says how many more there are). Records
    of something that did not pass are all shown."""
    failed = any(isinstance(one, dict) and str(one.get("result", one.get("status")))
                 in COLOURS.keys() - set(PASSED) for one in items)
    if failed or style.limit is None or len(items) <= style.limit:
        return items, []
    return items[:style.limit], [f"... {len(items) - style.limit} more, --json shows all"]


def _plain(value):
    """Fits after "key:"."""
    return not isinstance(value, (dict, list)) or (
        isinstance(value, list) and not any(isinstance(one, (dict, list)) for one in value))


def _inline(value, style, digits=DIGITS):
    """One line of a scalar, a list of scalars or a record of scalars."""
    if isinstance(value, dict):
        digits = _digits(value)
        return ", ".join(f"{key}: {_inline(one, style, digits)}" for key, one in value.items())
    if not value or not isinstance(value, list):
        return scalar(value, digits)
    shown, more = _cut(value, style)
    return ", ".join(scalar(one, digits) for one in shown) + "".join(f" ({line})" for line in more)


def _verdicts(value):
    """A record name -> verdict: counted, not listed; what did not pass is
    named elsewhere in an answer."""
    return isinstance(value, dict) and len(value) > 1 and all(
        isinstance(one, str) and (one in COLOURS or one.startswith("in apart:"))
        for one in value.values())


def _mapping(record, width, style):
    shown, more = _cut([(key, value) for key, value in record.items() if not _empty(value)],
                       style)
    digits = _digits(dict(shown))
    lines = []
    for key, value in shown:
        if isinstance(value, list) and any(isinstance(one, str) and " " in one for one in value):
            lines.append(f"{key}:")  # commands and sentences: a line each, none left out
            for one in value:
                lines += _wrap("  ", _inline(one, style), width)
        elif _verdicts(value) and style.limit is not None:
            lines.append(f"{key}: {len(value)} entries, --json lists them")
        elif isinstance(value, str) and value in COLOURS:
            lines.append(f"{key}: {_painted(value, style)}")
        elif _plain(value):
            lines += _wrap(f"{key}: ", _inline(value, style, digits), width)
        else:
            inner = _sequence if isinstance(value, list) else _mapping
            lines += [f"{key}:", *("  " + line for line in inner(value, width - 2, style))]
    return lines + more


def _sequence(items, width, style):
    """A table when the items are records that fit one; else one block each."""
    shown, more = _cut(items, style)
    table = _table(shown, width, style)
    if table:
        return table + more
    lines = []
    for item in shown:
        if _plain(item):
            block = _wrap("", _inline(item, style), width - 2)
        else:
            block = (_sequence if isinstance(item, list) else _mapping)(item, width - 2, style)
        lines += [("- " if not n else "  ") + line for n, line in enumerate(block)]
    return lines + more


def _flat(value):
    """Fits a table cell."""
    return _plain(value) or isinstance(value, dict) and all(map(_plain, value.values()))


def _table(rows, width, style):
    """The rows under one header, long cells wrapped; None when they are not
    records of one kind or cannot be made narrow enough. A column that is empty
    in every row is left out."""
    if not all(isinstance(row, dict) and row and all(map(_flat, row.values())) for row in rows):
        return None
    keys = [key for key in dict.fromkeys(key for row in rows for key in row)
            if not all(_empty(row.get(key)) for row in rows)]
    cells = [keys] + [["" if _empty(row.get(key)) else _inline(row[key], style, _digits(row))
                       for key in keys] for row in rows]
    widths = _widths(list(zip(*cells)), width - 2 * (len(keys) - 1))
    if widths is None:
        return None
    header, *data = (_row(row, widths) for row in cells)
    return [*_joined(header, widths, Style(False, None)),
            *(line for row in data for line in _joined(row, widths, style))]


def _row(cells, widths):
    return [textwrap.wrap(cell, size, break_long_words=False, break_on_hyphens=False)
            for cell, size in zip(cells, widths)]


def _joined(parts, widths, style):
    """The lines of one row. A verdict is coloured after it is padded."""
    return ["  ".join(_painted(part, style) + " " * (size - len(part))
                      for part, size in zip(line, widths)).rstrip()
            for line in zip_longest(*parts, fillvalue="")]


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
