"""The options of the command line: one meaning, one name, defined once."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import argparse
from pathlib import Path

REPEATED = dict(action="append", default=[])

OPTIONS = {
    "format": dict(choices=["3mf", "mujoco", "step"], metavar="FORMAT",
                   help="what to write for: 3mf (printed bodies for a slicer), "
                        "mujoco (MJCF and meshes), step (exact solids for another CAD)"),
    "--pcb": dict(required=True, metavar="FILE",
                  help="a KiCad board (.kicad_pcb), KiCad 6 or newer"),
    "--models": dict(REPEATED, metavar="FOLDER",
                     help="a folder with 3D models of the components, searched by file name; "
                          "may be repeated"),
    "--library": dict(action="store_true",
                      help="download the models of KiCad's own library that are nowhere here "
                           "into kicad-library/ of the project"),
    "--project": dict(default=".", metavar="FOLDER", help="folder with model3d.py, or a .py file "
                                        "(default: the current folder)"),
    "--model": dict(metavar="NAME", help="one model of a project with MODELS"),
    "--params": dict(metavar="JSON", help="another build of the model, for example "
                                          "'{\"RI\": 90}' (needs assemble() in model3d.py)"),
    "--variant": dict(metavar="NAME", help="a what-if question of the project (VARIANTS): the "
                                           "build with its edits"),
    "--state": dict(metavar="NAME", help="a state of the project; left out: the only one. With "
                                         "several, every body is drawn or asked about"),
    "--body": dict(REPEATED, metavar="PATTERN",
                   help="body ID or pattern such as 'lid*'; may be repeated"),
    "--printer": dict(metavar="NAME",
                      help="which of PRINTERS in model3d.py; default: the first"),
    "--hide": dict(REPEATED, metavar="PATTERN",
                   help="body ID or pattern left out (not drawn, not asked about); may be "
                        "repeated, a,b also goes"),
    "--request": dict(REPEATED, metavar="PATTERN",
                      help="request name or pattern such as 'service:*'; may be repeated"),
    "--chain": dict(REPEATED, metavar="PATTERN",
                    help="tolerance chain or pattern; may be repeated"),
    "--sight": dict(REPEATED, metavar="PATTERN",
                    help="field of view or pattern; may be repeated. picture: draw it"),
    "--case": dict(REPEATED, metavar="PATTERN",
                   help="case of loading or pattern; may be repeated"),
    "--out": dict(metavar="PATH", help="where to write (default: a name made of the model, in "
                                       "the current folder)"),
    "--report": dict(type=Path, metavar="FILE",
                     help="write the run to this JSON file. ready: one model, what view --show "
                          "reads; strength: an earlier run in it is compared first, all MODELS: "
                          "a folder, with --model a folder, or a path not ending in .json, is "
                          "FOLDER/NAME.json"),
    "--since": dict(type=Path, metavar="FILE",
                    help="an earlier report: compute only what changed since it "
                         "(all MODELS: its folder; with --model a folder, or a path not ending in .json, is FOLDER/NAME.json)"),
    "--workers": dict(type=int, metavar="N",
                      help="parallel processes (default: up to 8; strength 1, a large body "
                           "takes gigabytes); used by ready, challenge, disassemble, strength"),
    "--timeout": dict(type=float, metavar="SECONDS",
                      help="how long a run may take (default 900); used by ready, challenge, "
                           "disassemble; export: each convex decomposition (default 120)"),
    "--estimate": dict(action="store_true",
                       help="answer at once, without running: about how long this takes now, from the "
                            "last run and what is kept (seconds null when there is no last run)"),
    "--from": dict(REPEATED, dest="view", metavar="VIEW",
                   help='front, back, left, right, top, bottom, iso (default) or '
                        '"elevation,azimuth"; repeated: one picture of all these views'),
    "--fields": dict(type=Path, metavar="FILE",
                     help="the stress fields (.npz): strength writes it, picture and view "
                          "draw it"),
    "--show": dict(REPEATED, type=Path, metavar="FILE",
                   help="view: a report to show on the model: ready --report, strength "
                        "--report, or the output of disassemble or heat --json; may be "
                        "repeated"),
    "--assembly": dict(action="store_true",
                       help="draw the order of assembly to print (.pdf); only of a "
                            "product that ready finds nothing in, and of an order that is kept"),
    "--draft": dict(action="store_true",
                    help="--assembly of a product not good to print: every page says DRAFT"),
    "--sheet": dict(REPEATED, metavar="PATTERN",
                    help="a sheet of SHEETS in model3d.py, or a pattern; may be repeated. "
                         "--out: a .png file for one sheet, else a folder"),
    "--cut": dict(metavar="PLANE", help='a section, for example "Y=0"'),
    "--problem": dict(metavar="REQUEST",
                      help="show the worst pair that the answer of a request names"),
    "--page": dict(choices=["A4", "A3"], help="A4 by default, A3 when the part is too big"),
    "--mesh-mm": dict(type=float, metavar="MM", help="size of a tetrahedron, mm (default 2)"),
    "--end": dict(REPEATED, metavar="BODY@X,Y,Z[,DIR]",
                  help="an end of the wire, given twice: the body, the place on it and the "
                       "way the wire leaves (+X…-Z); X,Y,Z alone: a free end, --end=-3,0,5"),
    "--push": dict(metavar="X,Y,Z,DIR",
                   help="rest: a force on the thing as drawn: its point and way (+X…-Z or "
                        "DX,DY,DZ); --push=-3,0,5,+X when X is negative"),
    "--friction": dict(type=float, metavar="N",
                       help="rest --push: the friction on the floor; left out: only the one "
                            "above which it tips before sliding"),
    "--through": dict(REPEATED, metavar="X,Y,Z",
                      help="a point the wire has to pass; may be repeated, in order"),
    "--diameter-mm": dict(type=float, metavar="MM", help="the wire over its insulation"),
    "--wall-cost": dict(type=float, default=20, metavar="N",
                        help="a mm through a printed wall counts as N mm of free way "
                             "(default 20); 0: no holes"),
    "--bought-mm": dict(type=float, metavar="MM",
                        help="the length of the cable you bought: no way longer is proposed"),
    "--name": dict(default="lead", help="the ID of the new wire (default: lead)"),
    "bodies": dict(nargs="*", metavar="BODY", help="body IDs or patterns; left out: all"),
    "sweepers": dict(nargs="+", metavar="BODY[,BODY]", help="the bodies to move together"),
    "first": dict(nargs="?", metavar="A", help="a body; with B, only that pair is answered"),
    "second": dict(nargs="?", metavar="B", help="the second body of the pair"),
    "--write": dict(action="store_true", help="rules: write them into the project's AGENTS.md"),
    "--step": dict(metavar="FOLDER", help="init: the folder of the STEP files (default: bodies/)"),
    "--along": dict(required=True, metavar="WAY", help="+X, -Y ... or a vector x,y,z; "
                                                       "--along=-Y also goes"),
    "--mm": dict(type=float, metavar="MM", help="how far to move (sweep: required; fit: 60)"),
    "--from-mm": dict(type=float, default=0.0, metavar="MM",
                      help="start this far back against the way (a body pulled out), "
                           "the mm of the answer count from there"),
    "--under": dict(type=float, metavar="MM", help="the gap (near, default 5) or the "
                                                   "thickness (thin, default 0.8) to answer for"),
    "the_body": dict(metavar="BODY", help="a body ID"),
    "any_body": dict(nargs="?", metavar="BODY", help="a body ID; left out: all"),
    "xyz": dict(nargs=3, type=float, metavar=("X", "Y", "Z"),
                help="the point, in the coordinates of the scene (a finding gives it)"),
    "plane": dict(metavar="PLANE", help="the cut, like Y=75"),
    "task": dict(nargs=argparse.REMAINDER, metavar="NAME [ARG]",
                 help="a plugin and its arguments (all that follows is its); left out: list them"),
    "--bodies": dict(metavar="A[,B]", help="only these bodies (patterns also go)"),
    "--png": dict(metavar="FILE", help="also draw the cut into this PNG"),
    "--near": dict(metavar="X,Y,Z", help="a point: the nearest holes first"),
    "--under-mm": dict(type=float, metavar="D", help="only holes narrower than D mm"),
    "size": dict(metavar="WxHxD", help="the box: W and H across the way (in the order x, y, z), "
                                       "D along it, mm"),
    "--at": dict(required=True, metavar="X,Y,Z", help="the centre of the box"),
    "--json": dict(action="store_true", help="print JSON, not text"),
    "--text": dict(action="store_true", help="print text (the default)"),
}
WHICH_BUILD = ("--project", "--model", "--params", "--variant")
RUNNING = ("--workers", "--timeout")
OUTPUT = ("--json", "--text")

GONE = {"--pattern": "write --request PATTERN",
        "--only": "write --body PATTERN",
        "--list": "type: agent3d list"}
"""former options -> what to type now"""
GONE_COMMANDS = {"sheets": "drawings", "check": "ready"}
"""former commands -> their names now"""
WAS_POSITIONAL = {"rest": "--state", "disassemble": "--state", "drawings": "--out",
                  "picture": "--out", "view": "--out"}
"""command -> the option that replaced its argument without a name"""


def add(target, *names):
    for name in names:
        target.add_argument(name, **OPTIONS[name])


def add_common(parser):
    """The options every command takes."""
    add(parser.add_argument_group("which build"), *WHICH_BUILD)
    running = parser.add_argument_group("running and output")
    add(running, *RUNNING)
    add(running.add_mutually_exclusive_group(), *OUTPUT)


def former(command, unknown):
    """What to say about arguments the parser does not know."""
    for word in unknown:
        flag = word.split("=")[0]
        if flag in GONE:
            return f"{flag} is gone: {GONE[flag]}"
    if command in WAS_POSITIONAL and not unknown[0].startswith("-"):
        return (f"{command} takes {unknown[0]!r} only by name: "
                f"write {WAS_POSITIONAL[command]} {unknown[0]}")
    return f"unrecognized arguments: {' '.join(unknown)}"
