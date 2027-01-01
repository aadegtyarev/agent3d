"""`agent3d route`: a proposed way for a wire."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import math

from agent3d import project
from agent3d.answer import BAD_REQUEST, NOT_FOUND, Refusal
from agent3d.boxes import AXES, is_number
from agent3d.common import build, command_line
from agent3d.commands.look import apart, safe
from agent3d.commands.moves import state_of
from agent3d.scene import in_state

LIMITS = ("A proposal, one way of many, not a check: the wire is stiff and does not sag, "
          "connector housings and clips are not in it, gaps on the moves are not looked at. "
          "Put it into the model and run check.")


WRITE = "write BODY@X,Y,Z[,DIR], such as display@31.2,3.8,9,-Z, or X,Y,Z for a free end"


def _point(text):
    try:
        point = tuple(float(value) for value in text.split(","))
    except ValueError:
        point = ()
    if len(point) != 3 or not all(map(is_number, point)):
        raise Refusal(BAD_REQUEST, f"{text!r} is not a point X,Y,Z")
    return point


def _end(text, parts):
    """(body ID or None, point, direction or None) of an --end."""
    body, at, place = text.rpartition("@")
    if body and body not in parts:
        raise Refusal(NOT_FOUND, "no such body of this state", body=body, bodies=sorted(parts))
    values, way = place.split(","), None
    if len(values) == 4:
        way = values.pop()
        if way not in AXES:
            raise Refusal(BAD_REQUEST, f"--end {text}: the direction is one of {', '.join(AXES)}")
    if len(values) != 3:
        raise Refusal(BAD_REQUEST, f"--end {text}: not a place; {WRITE}")
    point = _point(",".join(values))
    if body:
        from agent3d import wires
        gap = wires.gap_mm(parts[body], point)
        if gap > wires.REACH_MM:
            raise Refusal(BAD_REQUEST, f"--end {text}: the point is {gap:.1f} mm from {body}; a "
                                       f"wire ends within {wires.REACH_MM} mm of its body")
    return body if at else None, point, way


def _placed(args, parts, ends, through):
    """Refuse ends at one place, and a place farther off the product than its size."""
    if math.dist(ends[0][1], ends[1][1]) < args.diameter_mm:
        raise Refusal(BAD_REQUEST, "the two ends are one place")
    bounds = [part.bounds for part in parts]
    low = [min(b[i] for b in bounds) for i in (0, 2, 4)]
    high = [max(b[i] for b in bounds) for i in (1, 3, 5)]
    size = max(h - l for l, h in zip(low, high))
    for point in (*(point for _, point, _ in ends), *through):
        if any(not l - size <= v <= h + size for l, v, h in zip(low, point, high)):
            raise Refusal(BAD_REQUEST, f"{point} is farther from the product than its size, "
                                       f"{size:g} mm")


LONG = "the shortest path found"
SHORTEST = 1.1
"""--wall-cost that makes a wall nearly as free as air, for the shortest way; not 1: a cost
of free air would mark every cube as a wall"""


def _within(args, parts, ends, through):
    """(the proposal, why not): one no longer than --bought-mm. A printed wall costs
    the --wall-cost, and a way through it may be shorter: that is tried too."""
    from agent3d import routing
    shortest = None
    costs = [args.wall_cost, *([SHORTEST] if args.bought_mm and args.wall_cost > SHORTEST else [])]
    for cost in dict.fromkeys(costs):
        proposal, why = routing.find(parts, ends, args.diameter_mm, args.name, through, cost)
        if proposal is None:
            break
        length = proposal["wire"].wire.length_mm
        shortest = length if shortest is None else min(shortest, length)
        if not args.bought_mm or length <= args.bought_mm:
            return proposal, []
    if shortest is None:
        return None, why
    return None, [f"{LONG} is {math.ceil(shortest * 10) / 10:g} mm, more than the bought {args.bought_mm:g} mm"]


def route(args):
    module = project.open_project(args.project)
    scene, states, requests = build(module, args)
    state = state_of(args, "route", scene, states)
    parts = {part.id: part for part in in_state(scene, state).instances
             if part.id in state.installed and part.id not in state.excluded}
    if len(args.end) != 2 or args.diameter_mm is None or not 0 < args.diameter_mm < 100 \
            or args.wall_cost < 0 or args.bought_mm is not None and args.bought_mm <= 0:
        raise Refusal(BAD_REQUEST, "give --end twice and --diameter-mm above 0; --wall-cost "
                                   f"is 0 or more; --bought-mm is above 0; an end: {WRITE}")
    if args.name in {part.id for part in scene.instances}:
        raise Refusal(BAD_REQUEST, f"--name {args.name}: the model has a body of that name")
    ends = [_end(text, parts) for text in args.end]
    through = [_point(text) for text in args.through]
    _placed(args, parts.values(), ends, through)
    from agent3d import routing
    sweeps = routing.swept(list(parts.values()), requests, state.name, {b for b, _, _ in ends if b})
    moving = sorted({part.id.removesuffix("~swept") for part in sweeps})
    proposal, why = _within(args, [*parts.values(), *sweeps], ends, through)
    if proposal is None and sweeps and not any(text.startswith(LONG) for text in why):
        if routing.find(list(parts.values()), ends, args.diameter_mm, args.name, through,
                        args.wall_cost)[0]:
            why = [f"a way exists only through the volumes swept by the moves of "
                   f"{', '.join(moving)}: none is proposed"]
    excluded = sorted(set(state.excluded) & set(state.installed))
    head = dict(**project.head(args, scene), state=state.name,
                **({"keeps_out_of_the_swept": moving} if sweeps else {}),
                **({"excluded_not_in_the_way": excluded} if excluded else {}))
    if proposal is None:
        return {**head, "result": "none", "why": why,
                "try": "a point for the wire to pass: --through X,Y,Z", "limitation": LIMITS}
    wire = proposal["wire"]
    holes = routing.described(proposal)
    corners = routing.tight(wire)
    outside = routing.leaves(proposal)
    answer = dict(
        **head, result="too_tight" if corners else "found",
        **({"tight_corners": corners} if corners else {}),
        wire=f"cad.wire({args.name!r}, {list(wire.wire.points)}, {wire.wire.ends!r}, "
             f"diameter_mm={args.diameter_mm:g})",
        length_mm=round(wire.wire.length_mm, 1), room_mm=routing.room_mm(proposal), holes=holes,
        **({"leaves_the_product_at": outside} if outside else {}),
        **({"before_printing": "a hole may weaken the part: run strength"} if holes else {}),
        limitation=LIMITS)
    if args.out:
        answer["file"] = _draw(args.out, scene, proposal)
    answer["next"] = [command_line(args, "check")]
    return answer


def _draw(out, scene, proposal):
    """The wire and, see-through so that it is not hidden, the bodies it ends in
    and the drilled ones."""
    from agent3d import routing
    from agent3d.visual import model, picture
    wire, holes = proposal["wire"], proposal["holes"]
    out = out if out.lower().endswith(".png") else f"{safe(out)}.png"
    half = {hole["body"] for hole in holes}
    parts = [part for part in routing.drilled(proposal["grid"].parts, holes)
             if part.id in half or part.id in wire.wire.ends]
    colours = {**model.colours(scene.instances), wire.id: picture.PAIR[0]}
    apart(picture.write, out, [*parts, wire], colours, half={part.id for part in parts})
    return out
