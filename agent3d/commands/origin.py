"""`agent3d origin`: which line of the project made the face at a point."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from pathlib import Path

from agent3d import cad, project, recording
from agent3d.checks import variants
from agent3d.common import select
from agent3d.commands.moves import state_of
from agent3d.scene import in_state


def _body(module, args):
    """The instance of the asked body, the model drawn anew (in --state, when given)."""
    scene, states = project.built(module, args.model, args.params)
    if args.variant is not None:
        scene = variants.apply(scene, variants.edits(module, args.variant))
    select([one.id for one in scene.instances], [args.the_body], "body")
    if args.state:
        scene = in_state(scene, state_of(args, "origin", scene, states))
    return next(one for one in scene.instances if one.id == args.the_body)


def _part_function(shape):
    """The function given to `build()` that gave the shape, "file:function:line", or None: a shape
    made by the model itself (or read from STEP) is not built again."""
    from agent3d import build
    where = next((where for held, where in cad.MADE_BY.values() if held == shape), None)
    return where if where in build.PART_FUNCTIONS else None


def _unknown(part, away, end, root):
    if part.shape is None:
        return f"{part.id} is a box of its bounds, it has no shape to ask"
    if away > recording.SNAP_MM:
        return f"the point is {away:.2f} mm from the surface of {part.id}"
    if where := _part_function(end):
        return (f"the part function {where.replace(str(root) + '/', '')} gave this shape; what is "
                "inside it is not followed (a BuildPart builder, or a shape read from STEP)")
    return (f"a {type(end).__name__} that no operation of the project made, as origin sees them: "
            "read from STEP or a mesh, or made by a call it does not follow")


def origin(args):
    """Answers: which line of the project made the face of BODY at the point X Y Z (take it from a
    finding, in the scene's coordinates; --state for a finding of a state that reshapes bodies).
    The part that holds the body is built again with its operations noted, and the operations that
    brought the face under the point are named from the last back to where the face came from. A
    point up to 0.15 mm off the surface is taken to the nearest point of it: `off_mm` says how
    far, `taken` where.

    One line per operation: the file, line and function of the project that called it, the
    operation, the functions that called that (`via`) and the distance of the point from the
    face. When a line is the only one, the face is that of a primitive, or of what the operation
    made itself (a fillet, the edge of an intersection). `unknown` says why there is no answer:
    the point off the body, a body read from STEP or a mesh, a BuildPart builder."""
    from agent3d import build
    root = Path(args.project).resolve()
    root = root if root.is_dir() else root.parent
    args.brief = _text
    made = set(cad.MADE_BY)
    module = project.open_project(args.project)
    try:
        with recording.recording(root):
            part = _body(module, args)
            steps, end, away, taken = _walk(part, tuple(args.xyz))
            while (away <= recording.SNAP_MM and end is not None
                   and (where := _part_function(end)) and where not in build.REBUILD):
                build.REBUILD.add(where)  # the cache holds no record of what is inside it
                part = _body(module, args)
                steps, end, away, taken = _walk(part, tuple(args.xyz))
    finally:
        build.REBUILD.clear()
        for key in set(cad.MADE_BY) - made:
            del cad.MADE_BY[key]
    why = None if steps and end is None else _unknown(part, away, end, root)
    return {"body": args.the_body, "at": list(args.xyz), "off_mm": round(away, 2),
            **({"taken": [round(v, 3) for v in taken]} if taken else {}), "chain": steps, "unknown": why}


def _walk(part, point):
    """(steps, the shape with no record, the distance of the point from the body, the point of the
    surface that was asked about when it is not the given one)."""
    if part.shape is None:
        return [], None, 0.0, None
    away, on = recording.nearest(part.shape, point)
    taken = on if recording.TOLERANCE_MM < away <= recording.SNAP_MM else None
    if away > recording.SNAP_MM:
        return [], part.shape, away, None
    return (*recording.walk(part.shape, taken or point), away, taken)


def _text(record):
    numbers = lambda values: ", ".join(f"{v:g}" for v in values)
    off = (f", {record['off_mm']:g} mm off the surface: the nearest point {numbers(record['taken'])}"
           if record.get("taken") else "")
    lines = [f"{record['body']} at {numbers(record['at'])}{off}"
             + (f": {record['unknown']}" if record["unknown"] and not record["chain"] else "")]
    for step in record["chain"]:
        how = step["op"] if step["distance_mm"] is None else f"{step['op']}: " + (
            f"the face of {step['role']}" if step["role"] else "it made this face itself")
        via = "".join(f" from {one}" for one in step["via"][:1])
        lines.append(f"\u2190 {step['file']}:{step['line']} {step['function']}() ({how}){via}")
    if record["unknown"] and record["chain"]:
        lines.append(f"then unknown: {record['unknown']}")
    return "\n".join(lines)
