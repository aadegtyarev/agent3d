"""What to print and what to buy: identical bodies counted together."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import csv

from build123d import Location

from agent3d import cad, fastening, rest, wires
from agent3d.printing import fill

NOT_RECOGNISED = ("Identical means the same solid moved, or turned by a move of the CAD "
                  "model. Copies built apart in another turn, and mirrored parts, are "
                  "counted on their own lines.")


def _own(part):
    """The solid in its own frame, its lowest corner at zero."""
    if part.shape is None:
        low, high = part.bounds[::2], part.bounds[1::2]
        return cad.box(*(v for a, b in zip(low, high) for v in (0, b - a)))
    local = part.shape.located(Location())
    return local.moved(Location(tuple(-v for v in cad.bounds(local)[::2])))


def same(instances):
    """[[bodies that are one part]], in the order of the model."""
    found = {}
    for part in instances:
        body = part.body
        made = (body.made, body.material, body.plastic, body.mass_g, body.fill,
                body.print_settings) if body else None
        found.setdefault((cad.version(_own(part)), made), []).append(part)
    return list(found.values())


def counted(group, states):
    """(the copies to make, the state that gave their number or None): copies of
    a part that no state holds together are one part drawn in several places, so
    the number is the most that one state holds; a copy that no state holds
    counts too."""
    held = {name: [p for p in group if p.id in state.installed]
            for name, state in fastening.declared(states).items()}
    anywhere = {p.id for copies in held.values() for p in copies}
    name, most = max(held.items(), key=lambda one: len(one[1]), default=(None, []))
    made = [p for p in group if p in most or p.id not in anywhere]
    return made, name if len(made) < len(group) else None


def _glued(group, glue):
    """What the bodies of a line are glued to, else None: "glued to B: why" when
    all are glued for one reason, else each body by itself."""
    said = {part.id: glue.get(part.id, []) for part in group}  # [(to, why)]
    reasons = {why for found in said.values() for _, why in found}
    if not reasons:
        return None
    if all(said.values()) and len(reasons) == 1:
        to = dict.fromkeys(to for found in said.values() for to, _ in found)
        return f"glued to {', '.join(to)}: {reasons.pop()}"
    return "; ".join(f"{key} glued to " + ", ".join(f"{to} ({why})" for to, why in found)
                     if found else f"{key} not glued" for key, found in said.items())


def _row(group, state, glue):
    """One line of the list."""
    first = group[0]
    body = first.body
    masses = [rest.mass_of(part) for part in group]
    known = not any(isinstance(mass, str) for mass in masses)
    edges = cad.bounds(_own(first))
    settings = body.print_settings if body else None
    return dict(name=first.id, count=len(group), material=body.material if body else None,
                mass_g=round(float(sum(masses)) / len(group), 1) if known else None,
                total_g=round(float(sum(masses)), 1) if known else None,
                size_mm=[round(edges[i], 1) for i in (1, 3, 5)],
                bodies=[part.id for part in group], counted_in=state,
                **({"print_settings": _told(settings)} if settings else {}),
                **({"glued": text} if (text := _glued(group, glue)) else {}))


def _told(s):
    """PrintSettings in one line, as a list to print from says them."""
    return (f"walls {s.walls}, top {s.top}, bottom {s.bottom}, infill {s.infill:.0%} "
            f"{s.pattern}, layer {s.layer_mm:g}, line {s.line_mm:g}"
            + (f", {s.supports} supports" if s.supports else ""))


def mass_note(scene, state=None, states=None):
    """What the lists say of the masses that come from print_settings."""
    there = set(states[state].installed) if state else None
    return fill.note([p for p in scene.instances if there is None or p.id in there])


def _screws(screws):
    """Screws of one size are one line, wherever they are."""
    found = {}
    for one in screws:
        found.setdefault((one.thread_mm, one.length_mm, *one.head_mm), []).append(one.id)
    return [dict(name=f"screw {thread:g}x{length:g}, head {head:g}x{height:g}", count=len(ids),
                 thread_mm=thread, length_mm=length, bodies=ids)
            for (thread, length, head, height), ids in found.items()]


def _wires(parts, states):
    """Wires of one section and length are one line: the length to buy, or to
    cut with the slack and the reserve."""
    found = {}
    for part in parts:
        one = part.wire
        length = wires.buy_mm(one)
        found.setdefault((one.kind, one.size_mm, length), []).append(part)
    rows = []
    for (kind, size, length), group in found.items():
        made, state = counted(group, states) if states else (group, None)
        section = "x".join(f"{v:g}" for v in size)
        rows.append(dict(name=f"wire {section} mm, {length:g} mm long", count=len(made),
                         material=kind, length_mm=length,
                         bodies=[part.id for part in group], counted_in=state))
    return rows


def lists(scene, states, state=None):
    """{"print": rows, "buy": rows, "other": rows}, of one state or of all."""
    screwed = {one.id for one in scene.screws}
    there = set(states[state].installed) if state else None
    made = lambda part: part.body.made if part.body else None
    present = [part for part in scene.instances
               if made(part) != "virtual" and (there is None or part.id in there)]
    kept = [part for part in present if part.id not in screwed and not part.wire]
    glue = {}
    for pair in scene.pairs:
        if pair.kind == "glued":
            glue.setdefault(pair.part, []).append((pair.to, pair.why))

    def of(*kinds):
        groups = same([p for p in kept if made(p) in kinds])
        return [_row(*((group, None) if state else counted(group, states)), glue) for group in groups]

    screws_of = [one for one in scene.screws if there is None or one.id in there]
    laid = _wires([part for part in present if part.wire], None if state else states)
    return {"print": of("printed"), "buy": _screws(screws_of) + of("bought") + laid,
            "other": [{**row, "made": made_of} for made_of in ("machined", None)
                      for row in of(made_of)]}


COLUMNS = ("list", "name", "count", "material", "made", "mass_g", "total_g", "size_mm",
           "thread_mm", "length_mm", "bodies", "counted_in")


def write_csv(path, found):
    """One table of all the lists, for a spreadsheet."""
    # utf-8-sig: a spreadsheet then reads the letters as they are.
    with open(path, "w", newline="", encoding="utf-8-sig") as file:
        more = tuple(key for key in ("print_settings", "glued")
                     if any(key in row for rows in found.values() for row in rows))
        table = csv.DictWriter(file, COLUMNS + more)
        table.writeheader()
        for name, rows in found.items():
            for row in rows:
                joined = {key: " x ".join(map(str, row[key])) if key == "size_mm" else
                          "; ".join(row[key]) if key == "bodies" else row[key] for key in row}
                table.writerow(dict(joined, list=name))
