"""Does the product come apart? The question `ready` asks by itself, of the
states that hold most, and the order that `view` shows.

The same naming as `disassemble` (knots.py) over the pairs of pairs.py. A knot
is a problem of the answer, and so is a gap that is short or undecided on a way
that is taken: the order is good to print only without any of them.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from dataclasses import replace

from agent3d import wires
from agent3d.boxes import AXES, said
from agent3d.forking import WORKERS
from agent3d.operation import Step
from agent3d.scene import in_state
from . import knots
from .disassemble import UNTOLD, _candidates, giving, of_groups
from .clearance import guessed, waits_for_a_size
from .engine import AT_RISK, BLOCKED, CLEAR, UNKNOWN, _needs, accept
from .engine import _row as _terms, narrowest
from .pairs import STILL, Kept, Pairs
from .paths import Paths

NO_WAY = "no straight way out along the axes found"
NOT_SEARCHED = ("a way of two moves, or a straight one along a tilted axis, is not searched here: "
                "agent3d disassemble")
HOLDS = ("snaps", "held")
"""the Pairs that keep a part on; what is glued moves as one with it"""
WIRE_LEFT = "a wire"


def unjudged(record):
    """{body: why} of what is left out and keeps the order from being good to
    print: all but wires, which are laid by hand in nearly every product."""
    return {key: why for key, why in record.get("left_out", {}).items() if why != WIRE_LEFT}


def held(scene, state):
    """The bodies of a state that take part: in place, not excluded, no wire."""
    loose = {part.id for part in wires.installed(scene, state)}
    return [key for key in state.installed if key not in state.excluded and key not in loose]


def answer(scene, state, groups, *, requested=(), kept=None, whole=True, workers=WORKERS,
           timeout=None, search=False, closed=()):
    """The record of one state: steps, stuck and knots, and the bad pairs as
    rows of evidence; of a whole product also what nothing holds. scene is the
    one in the state."""
    order, steps, stuck, found, pairs, paths = _taken(
        scene, state, groups, requested, kept, search, closed, workers=workers, timeout=timeout)
    loose = _not_held(scene, state, order, groups, pairs, paths, closed) if whole else []
    left_out = _left_out(scene, state, order)
    gaps, accepted = _gap_rows(scene, order, steps, pairs, paths)
    # A gap that only a measurement settles is not a problem of the design.
    unmeasured = [row for result, row in gaps if result == AT_RISK and waits_for_a_size(row)]
    rows = [*_knot_rows(found, search), *(one for one in gaps if one[1] not in unmeasured)]
    by_kind = {kind: [row for result, row in rows if result == wanted] for kind, wanted in
               (("witnesses", BLOCKED), ("unresolved", UNKNOWN), ("risks", AT_RISK))}
    result = next((result for kind, result in (("witnesses", BLOCKED), ("unresolved", UNKNOWN),
                                               ("risks", AT_RISK)) if by_kind[kind]), CLEAR)
    record = dict(model=scene.model, state=state.name, result=result, **by_kind,
                  steps=steps, stuck=stuck, knots=found,
                  **({"not_held": loose} if loose else {}),
                  **({"left_out": left_out} if left_out else {}),
                  **({"unmeasured": unmeasured, "to_measure": guessed(unmeasured)}
                     if unmeasured else {}),
                  clearance_not_evaluated=0, **({"accepted": accepted} if accepted else {}))
    record["good_to_print"] = result == CLEAR and not (stuck or found or unmeasured or loose
                                                      or unjudged(record))
    return record


def disassemble(scene, state, groups, *, requested=(), closed=(), workers=WORKERS, timeout=None,
                whole=False, kept=None, only=()):
    """(the steps in order, what blocks the bodies that are left, the knots); whole: a fourth,
    what nothing holds, judged as `ready` does (straight moves, no search). requested is
    (name, group, operation) of the paths of the project; a group of `closed` is one body.
    kept is the file of what bodies meet, that of `ready` for this state: both passes share it
    and the pairs they judge. only: the bodies that alone are asked for: the steps they wait for
    and theirs, the rest stands where it stands (see knots.reach); steps of the same bodies as
    in a run of all, nothing of what the others hold."""
    scene = in_state(scene, state)
    kept = kept or Kept(None)
    named = only
    running = dict(workers=workers, timeout=timeout)
    order, steps, stuck, found, pairs, _ = _taken(scene, state, groups, requested, kept, True,
                                                  closed, only=only, **running)
    if only:
        steps, stuck, found = _named(steps, stuck, found, set(named))
        if stuck:
            # `reach` never moves the biggest body, which the full order does when nothing else
            # is free: a body stuck without it may come out with it. Ask the whole, on the kept
            # answers, and say of the named bodies what it says.
            order, steps, stuck, found, pairs, _ = _taken(scene, state, groups, requested, kept,
                                                          True, closed, **running)
            steps, stuck, found = _named(steps, stuck, found, set(named))
    if not whole:
        return steps, stuck, found
    order, _, _, _, pairs, paths = _taken(scene, state, groups, requested, kept, False, closed,
                                          pairs=pairs, only=named, **running)
    return steps, stuck, found, _not_held(scene, state, order, groups, pairs, paths, closed, named)


def _named(steps, stuck, found, wanted):
    """What of a run that asked for some bodies is theirs: their steps and those that each waits for (what is in its
    way or the group it leaves), their stuck verdicts, the knots that hold them."""
    needed = set()
    for i in reversed(range(len(steps))):
        step = steps[i]
        if i in needed or wanted & set(step["bodies"]):
            needed.add(i)
            within = set(step.get("within", ()))
            needed.update(k for k in range(i) if set(steps[k]["bodies"]) & set(step["after"])
                          or within and within <= set(steps[k]["bodies"]))
    mine = {key: why for key, why in stuck.items() if key in wanted}
    held = wanted | {other for why in mine.values() for way in why.values() for other in way}
    return ([steps[i] for i in sorted(needed)], mine,
            [knot for knot in found if held & set(knot["bodies"])])


def _taken(scene, state, groups, requested, kept, search, closed=(), *, pairs=None, only=(),
           **running):
    """(the bodies asked about, steps, stuck, knots, their pairs, their paths). A group of
    `closed` is one body here: it is judged in another model how it comes apart."""
    order = held(scene, state)
    state = replace(state, excluded={**state.excluded, **dict.fromkeys(
        set(state.installed) - set(order) - set(state.excluded), "a wire")})
    unit = knots.units(order, scene.pairs, closed)
    groups, marked = of_groups(scene, order, groups, unit)
    candidates = _candidates(order, groups, unit)
    kept = kept or Kept(None)
    pairs = pairs or Pairs(scene, state, order, kept=kept, closed=closed, eager=not only, **running)
    paths = Paths(scene, state, order, requested, unit, prints=pairs.prints, kept=kept,
                  search=search, **running)
    if only:
        candidates = knots.reach(order, candidates, pairs.computed, unit, paths, only)
    taken = lambda: knots.solve(order, candidates, pairs.computed, giving(scene), unit, paths, only, marked)
    try:
        steps, stuck, found = taken()
        pairs.judge_gaps(_free_ways(order, steps, stuck, pairs))
        # Again: of the ways that are free, one without a short gap is taken first.
        steps, stuck, found = taken()
    finally:  # a run that ends in an error keeps what it has found
        kept.save()
    return order, steps, stuck, found, pairs, paths


def _not_held(scene, state, order, groups, pairs, paths, closed=(), only=()):
    """[{bodies, leaves}] of the units and groups that leave the complete state,
    with nothing taken off, and that nothing declared holds: a Pair of HOLDS or a
    mated one (a thread, an interference fit) with a body outside. The biggest
    unit is what the others are held to: it is not asked, nor is a group around
    one that is already named or around the biggest."""
    unit = knots.units(order, scene.pairs, closed)
    groups = of_groups(scene, order, groups, unit)[0]  # the groups of GROUPS are asked too
    biggest = lambda bodies: set(max((unit[key] for key in bodies), key=paths.size, default=()))
    base = biggest(order)
    ties = [{p.part, p.to} for p in scene.pairs if p.kind in HOLDS] + list(map(set, state.mated))
    ties = [tie for tie in ties if tie <= set(order)]
    found, named = [], set()
    asked = [group for group in _candidates(order, groups, unit) if not only or set(only) & set(group)]
    ways_of = pairs.computed(asked)
    more = {**paths.requested(), **paths.slanted(asked)}  # at once, side by side
    for group in asked:
        bodies = set(group)
        if bodies & base or biggest(group) <= named or any(len(tie & bodies) == 1 for tie in ties):
            continue
        ways = {axis: way for (of, axis), way in ways_of.items() if of == group}
        ways.update((said(name), way) for (of, name), way in more.items() if of == group)
        if leaves := [name for name, way in ways.items() if not way["blocked"]]:
            found.append(dict(bodies=list(group), leaves=leaves))
            named |= bodies
    return found


def _left_out(scene, state, order):
    """{body: why} of what of the state the answer says nothing, or not all of."""
    parts = {part.id: part for part in scene.instances}
    loose = {part.id for part in wires.installed(scene, state)}
    return {**{key: f"excluded: {why}" for key, why in state.excluded.items()
               if key in state.installed},
            **dict.fromkeys(sorted(loose - set(state.excluded)), WIRE_LEFT),
            **{key: "no Body: no clearance is known" for key in order if parts[key].body is None}}


def _free_ways(order, steps, stuck, pairs):
    """Every (moving, obstacle, axis) that any order of these steps may meet."""
    left = set(stuck)
    for step in steps:
        group = tuple(step["bodies"])
        ways = pairs.computed([group])
        for axis in AXES:
            if not any(other in left for _, other in ways[group, axis]["blocked"]):
                yield from ((one, other, axis) for one in group for other in order
                            if other not in group)


def _row(moving, obstacle, way, group, step=1, **evidence):
    """A row of evidence, with what picture needs to pose it."""
    moves = way.get("moves")
    axis, stroke = moves[step - 1] if moves else (way["axis"], way["stroke_mm"])
    offset = evidence.get("offset_mm")
    name = " then ".join(said(one) for one, _ in moves) if moves else said(axis)
    return dict(moving=moving, obstacle=obstacle, step=step, axis=axis,
                stroke_mm=stroke, group=list(group), operation=f"take out {name}",
                **({"moves": moves} if moves else {}),
                **evidence, **({} if offset is None else {"path_mm": offset}))


def _knot_rows(found, search):
    """A knot of a search that tried no way of two moves is not decided: unknown."""
    for knot in found:
        names = " and ".join(knot["bodies"])
        others = ", ".join(sorted({row["obstacle"] for row in knot["pairs"]}))
        if knot.get("together"):
            text = f"{names} and {others} hold each other: {NO_WAY} to part them"
        else:
            text = f"{names}: {NO_WAY}; the least in the way is along {said(knot['axis'])}: {others}"
        text += "".join(f"; its declared path {name} is blocked by {', '.join(blockers)}"
                        for name, blockers in knot.get("paths", {}).items())
        if not search:
            text += f"; {NOT_SEARCHED}"
        for pair in knot["pairs"]:
            why = pair["why"]
            untold = why.startswith("CAD error") or why == "no_pose_witness"
            yield (UNKNOWN if untold or not search else BLOCKED), _row(
                pair["moving"], pair["obstacle"], knot, knot["bodies"], knot=text,
                **({"reason": why} if why != "overlap" else {}),
                **{key: pair[key] for key in ("overlap_mm3", "offset_mm", "at")
                   if key in pair})


def _gap_rows(scene, order, steps, pairs, paths):
    """(one (result, row) per pair that a step meets with too little or an
    unknown gap, the rows of the gaps the project accepted). Not
    of a Pair of the scene, nor of a screw and what it passes: that
    hole is the screw's own (fastening.py)."""
    declared = {frozenset((p.part, p.to)) for p in scene.pairs
                if p.kind not in ("accepted", "held")}
    declared |= {frozenset((screw.id, part)) for screw in scene.screws for part in screw.through}
    parts = {part.id: part for part in scene.instances}
    found, taken, standing = [], [], {}
    for step in steps:
        within = tuple(step.get("within", ()))  # a group that is out stands by itself
        left = standing.setdefault(within, set(within or order))
        left -= set(step["bodies"])
        for one in step["bodies"]:
            for other in sorted(left):
                short = (_on_path(paths, step, one, other) if "moves" in step
                         else pairs.gap(one, other, step["axis"]))
                if short and frozenset((one, other)) not in declared:
                    evidence = {key: value for key, value in short.items() if key != "result"}
                    if "required_mm" in short:  # the terms, for measure_first
                        # a body's size, of a tilted move, in the frame of the move
                        of = paths.tilted.parts_of.get(tuple(map(tuple, step.get("moves", ()))), parts)
                        terms = _terms(of[one], of[other], _needs(of[one], of[other]),
                                       short["gap_mm"])
                        evidence.update(required_mm=terms["required_mm"],
                                        clearance=terms["clearance"])
                    row = _row(one, other, step, step["bodies"], **evidence)
                    still, accepted = accept(scene, [row]) if short["result"] == AT_RISK else (
                        [row], [])
                    taken += accepted
                    if short["result"] == AT_RISK and "moves" not in step:  # a path says it
                        for row in still:
                            row.update(narrowest(parts[one], parts[other],
                                                 Step(row["axis"], row["stroke_mm"]), STILL, row))
                    found += [(short["result"], row) for row in still]

    return found, taken


def _on_path(paths, step, one, other):
    """The evidence of a pair at risk on a path, as pairs.gap gives it."""
    moves = tuple(map(tuple, step["moves"]))
    row = paths.short.get(moves, {}).get((one, other))
    if not row:
        return None
    reason = row.get("reason")
    return dict(result=UNKNOWN if reason in UNTOLD else AT_RISK, **row)
