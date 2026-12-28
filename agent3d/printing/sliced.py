"""What the adapters of the slicers share: the run of the program and the checks
of the file it made. Exit code 0 proves nothing of the file."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import difflib
import re
import subprocess

from agent3d.answer import BAD_REQUEST, Refusal

TIMEOUT = 1800
"""seconds for one run of a slicer"""
TIP_MM = 1.0
"""how much of the top may be lost: the tip of a corner or a ball is narrower than
a line"""


def run(command, folder):
    """(exit code, all it said)."""
    try:
        done = subprocess.run(command, cwd=folder, capture_output=True, timeout=TIMEOUT,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise Refusal(BAD_REQUEST, f"the slicer did not end in {TIMEOUT} s: {command[0]}") from None
    return done.returncode, (done.stdout + done.stderr).decode(errors="replace").strip()


def last(said):
    return "\n".join(said.splitlines()[-3:])


def unknown(reason, name, fit):
    """The refusal of a name that the program has not, with the nearest ones."""
    near = difflib.get_close_matches(str(name), fit, n=4, cutoff=0.3)
    return Refusal(BAD_REQUEST, f"PRINTER.{reason}; nearest: {near}")


def differences(printer, corners, height, nozzle):
    """Refuse Printer(...) that disagrees with the printer's profile; corners:
    [(x, y)] of its bed. The (x0, y0, x1, y1) of the bed."""
    xs, ys = zip(*corners)
    area = (min(xs), min(ys), max(xs), max(ys))
    theirs = dict(bed_mm=(area[2] - area[0], area[3] - area[1], float(height)),
                  nozzle_mm=float(nozzle))
    ours = dict(bed_mm=tuple(map(float, printer.bed_mm)), nozzle_mm=float(printer.nozzle_mm))
    wrong = [f"{key} is {ours[key]} in PRINTER and {theirs[key]} in the profile"
             for key in ours if ours[key] != theirs[key]]
    if wrong:
        raise Refusal(BAD_REQUEST, f"{printer.profile!r}: " + "; ".join(wrong))
    return area


def settings(gcode):
    """{key: value} of the settings a slicer writes into its G-code."""
    return {key: value.strip().strip('"')
            for key, value in re.findall(r"^; (\w+) = (.*)$", gcode, re.M)}


def _outside(gcode, corners, mark):
    """(x, y) the farthest of what is extruded outside the bed, or None. The
    program's own start and end G-code, marked Custom, may purge there."""
    xs, ys = zip(*corners)
    low, high = (min(xs), min(ys)), (max(xs), max(ys))
    x, y, custom, worst, far = 0.0, 0.0, True, None, 0.0
    for row in gcode.splitlines():
        if row.startswith(mark):
            custom = "Custom" in row
        elif row[:3] in ("G0 ", "G1 ", "G2 ", "G3 "):
            words = {word[0]: word[1:] for word in row.split(";")[0].split()[1:]}
            x, y = float(words.get("X", x)), float(words.get("Y", y))
            if custom or "E" not in words or float(words["E"]) <= 0 or not {"X", "Y"} & set(words):
                continue
            beyond = max(low[0] - x, x - high[0], low[1] - y, y - high[1])
            if beyond > far:
                worst, far = (x, y), beyond
    return worst


def verify(gcode, wanted, found, names, tallest, corners, marks):
    """Refuse a G-code that is not for the declared printer and plastic, lacks a
    body (found, names: {body name: copies}), ends below the tallest one, as
    walls too thin are left out in silence, or extrudes outside the bed.
    marks: the program's marks of the height of a layer and of what follows."""
    top_line, kind_line = marks
    says = settings(gcode)
    wrong = [f"{key} is {says.get(key)!r}, not {value!r}"
             for key, value in wanted.items() if says.get(key) != value]
    name, height = tallest
    top = max(map(float, re.findall(rf"^{top_line}([\d.]+)", gcode, re.M)), default=0.0)
    if height - top > TIP_MM:
        wrong.append(f"it ends at {top:g} mm of the {height:g} mm of {name!r}: what is above is "
                     "left out, most likely walls narrower than a line (agent3d printing)")
    if at := _outside(gcode, corners, kind_line):
        wrong.append(f"it prints outside the bed, at x {at[0]:g} y {at[1]:g}: a brim, skirt, raft "
                     "or support does not fit beside the parts")
    if dict(found) != dict(names):
        wrong.append(f"bodies {dict(found)}, not {names}")
    if wrong:
        raise Refusal(BAD_REQUEST, "the sliced file is not what was asked for: " + "; ".join(wrong))
