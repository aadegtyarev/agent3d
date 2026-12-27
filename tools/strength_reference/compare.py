"""The solver against CalculiX: `python -m tools.strength_reference.compare [case ...]`.

The numbers of CalculiX are kept in reference.json (C3D10, *RIGID BODY joints,
surface-to-surface contact, a mesh of about 1 mm); they were computed once, so
CalculiX is not needed here. Prints a Markdown table: the difference of the
tool from CalculiX in percent.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import argparse
import json
import math
import time
from pathlib import Path

from agent3d.strength import core

from .cases import CASES

REFERENCE = json.loads(Path(__file__).with_name("reference.json").read_text())["cases"]


def computed(name, size_mm):
    """(body -> what the calculation found, "a+b[/x,y]" -> force on a)."""
    scene, found, forces = CASES[name](), {}, {}
    real = core.compute

    def keep(job):
        out = real(job)
        found.update(out.get("results", {}))
        return out

    core.compute, solved = keep, {}
    try:
        for body in [one.id for one in scene.instances]:
            if body in found or not core.together(scene, body):
                continue
            answer = core.check(scene, "c", body, size_mm, solved)
            if answer["status"] == core.UNKNOWN and "limit" not in answer["reason"]:
                if not any(load.on == body for load in scene.loads):
                    continue
                raise ValueError(answer["reason"])
    finally:
        core.compute = real
    for body, result in found.items():
        joints = core._once(core._joints(scene, *found))
        for index, (force, *_) in result["joints"].items():
            joint = joints[index]
            if joint.a != body or joint.b is None:
                continue
            label = f"{joint.a}+{joint.b}"
            if name in ("c_one", "c_two"):
                label += f"/{joint.at[0][0]:g}"
            if name == "d_lid":
                label += f"/{joint.at[0][0]:g},{joint.at[0][1]:g}"
            forces[label] = [float(value) for value in force]
    return found, forces


def percent(ours, theirs):
    return f"{100 * (ours - theirs) / theirs:+.1f}" if abs(theirs) > 1e-3 else "-"


def rows(name, size_mm):
    started = time.time()
    found, forces = computed(name, size_mm)
    seconds = time.time() - started
    reference = REFERENCE[name]
    for label, theirs in reference["forces"].items():
        ours = forces.get(label)
        if ours is None:  # the pair is named from the other side
            a, b = label.split("+")
            ours = [-value for value in forces[f"{b}+{a}"]]
        # the difference of the vectors beside the length of the reference one
        off = 100 * math.dist(ours, theirs) / math.hypot(*theirs)
        yield (name, label, "force, N", " ".join(f"{v:.3g}" for v in ours),
               " ".join(f"{v:.3g}" for v in theirs), f"{off:.1f}", seconds)
    for body, theirs in reference["bodies"].items():
        ours = found.get(body)
        if ours is None:
            continue
        for key, mine, what in (("umax", "displacement_mm", "displacement, mm"),
                                ("nominal", "nominal_mpa", "nominal, MPa"),
                                ("peak", "max_principal_mpa", "peak, MPa")):
            yield (name, body, what, f"{ours[mine]:.4g}", f"{theirs[key]:.4g}",
                   percent(ours[mine], theirs[key]), seconds)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("case", nargs="*", default=list(CASES))
    parser.add_argument("--mesh-mm", type=float, default=core.MESH_MM)
    args = parser.parse_args()
    print("| case | body or joint | value | tool | CalculiX | off, % | s |")
    print("|---|---|---|---|---|---|---|")
    for name in args.case:
        try:
            for row in rows(name, args.mesh_mm):
                print("| " + " | ".join([*row[:-1], f"{row[-1]:.0f}"]) + " |", flush=True)
        except (ValueError, RuntimeError, KeyError) as why:
            print(f"| {name} | - | unknown: {why} | | | | |", flush=True)


if __name__ == "__main__":
    main()
