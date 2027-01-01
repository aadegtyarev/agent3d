"""The command line of agent3d: its commands, their help and the entry point."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import argparse
import inspect
import json
import sys

from agent3d import journal, pace, project
from agent3d.answer import BAD_REQUEST, PLATFORM, Refusal, emit, run_command
from agent3d.commands import ask, challenge, export, look, moves, origin, printing, ps, quick, ready, route, rules, slicing
from agent3d.options import GONE_COMMANDS, add, add_common, former
from agent3d.strength import cli as strength

ABOUT = "agent3d answers questions about a product from its 3D model (model3d.py)."
GROUPS = {"Quick, seconds (ask after each edit)": ("quick", "overlaps", "thin", "fit", "screws", "sweep",
                                                   "near", "section", "holes", "origin", "list", "printing"),
          "Heavy, minutes to an hour on a large model (once all the edits are done; also `export mujoco`; "
          "`--estimate` says the time at once, without running)": (
              "ready", "challenge", "disassemble", "strength", "drop", "heat"),
          "Look, seconds (the order of taking apart only from kept answers: not kept, `disassemble` "
          "checks it first)": ("picture", "view", "board"),
          "Other": ("init", "sight", "stack", "rest", "run", "route", "drawings", "parts", "slice", "export", "ps", "rules")}
ESTIMATED = GROUPS[next(group for group in GROUPS if group.startswith("Heavy"))]
"""the commands that take --estimate: the heavy ones"""
EXITS = "Exit codes: 0 answered, 1 no such name in the project, 2 invalid command or project"
STOPPED = " 130, 143, 129: stopped by Ctrl-C, SIGTERM, SIGHUP; the answer says during what."

# name: (function, what for, the options of its own, an example project, examples)
COMMANDS = {
    "init": (ask.init, "write model3d.py for a folder of STEP files, one body each",
             ("--step",), "cassette", ("", "--step cad/step")),
    "quick": (quick.quick, "the quick questions of what changed since the last ready: overlaps, thin, "
                           "screws, printing, wires, ways; says what it leaves for ready",
              ("--state",), "cassette", ("", "--state with_stop")),
    "rules": (rules.rules, "the rules for every agent working on the model; --write puts them into the "
                           "project's AGENTS.md", ("--write",), "cassette", ("",)),
    "ps": (ps.ps, "the heavy runs on this machine: pid, project, model, command, since, progress, memory",
           (), "cassette", ("",)),
    "overlaps": (ask.overlaps, "which bodies overlap where they stand, and what fixes it",
                 ("bodies", "--state", "--hide"), "cassette",
                 ("--state with_stop", "body --state with_stop", "--hide tab --state with_stop",
                  "--state with_stop --json")),
    "sweep": (ask.sweep, "what bodies pushed along a way meet first",
              ("sweepers", "--along", "--mm", "--from-mm", "--state", "--hide"), "cassette",
              ("tab --along +X --mm 10 --state with_stop",
               "tab,body --along +Z --mm 10 --state with_stop",
               "tab --along=-X --mm 10 --from-mm 5 --state with_stop")),
    "near": (ask.near, "which bodies lie closer than a gap, with the nearest points",
             ("first", "second", "--under", "--state", "--hide"), "cassette",
             ("--state with_stop", "tab stop --state with_stop", "--under 3 --state with_stop")),
    "section": (ask.section, "the closed loops of the bodies cut by a plane, with sizes",
                ("plane", "--bodies", "--png", "--state"), "cassette",
                ("Y=3 --state with_stop", "Z=2 --bodies body,tab --state with_stop",
                 "Y=3 --png cut.png --state with_stop")),
    "holes": (ask.holes, "the round holes of a body: axis, diameter, depth, through or blind",
              ("the_body", "--near", "--under-mm", "--state"), "cassette",
              ("body --state with_stop", "body --near 10,5,3 --state with_stop",
               "body --under-mm 4 --state with_stop")),
    "origin": (origin.origin, "which line of the project made the face at a point of a body (a finding gives the point)",
               ("the_body", "xyz", "--state"), "rounded", ("battery 20 10 10", "battery 20 0 5 --json", "battery 20 0.5 0.5")),
    "screws": (ask.screws, "each declared screw: thread in the hole, the tip, what is wrong",
               ("--state",), "cassette", ("--state with_stop", "--state with_stop --json")),
    "thin": (ask.thin, "the walls thinner than a limit, round holes too",
             ("any_body", "--under", "--state"), "cassette",
             ("--state with_stop", "body --under 1.2 --state with_stop")),
    "fit": (ask.fit, "does a box (a plug, a card) pass along a way from a point",
            ("size", "--at", "--along", "--mm", "--state"), "cassette",
            ("4x4x4 --at 10,5,3 --along +X --mm 30 --state with_stop",)),
    "ready": (ready.ready, "the gate before printing, once all the changes are done: only what is found, and what was not checked",
              ("--state", "--report"), "cassette", ("", "--json", "--report ready.json")),
    "run": (ready.run, "one body, nothing to declare: stress (a cut), fem (stress, strain), skin_heat (a closed case); the project's plugins/*.py",
            ("task", "--state"), "cassette",
            ("--state with_stop", "--state with_stop narrow --help", "--state with_stop narrow 2")),
    "list": (look.listing, "what the project holds: models, states, bodies, requests, cases",
             ("--body",), "cassette", ("", "--params '{\"tab_mm\": 8}'", "--body tab")),
    "picture": (look.picture, "draw a PNG of the model, a section or a found problem",
                ("--state", "--body", "--hide", "--out", "--from", "--cut", "--problem", "--sheet",
                 "--fields", "--case", "--sight", "--assembly", "--draft"),
                "cassette", ("", "--cut Y=3 --out cut.png", "--from front --from top",
                             "--problem drawer+X_stop", "--assembly --state with_stop --draft")),
    "view": (look.view, "write one HTML file that turns, zooms and cuts the model (the order of taking apart only if kept)",
             ("--state", "--body", "--hide", "--out", "--fields", "--case", "--show"), "rounded",
             ("", "--state service --hide lid --out box.html")),
    "board": (look.board, "what is on a KiCad board: components, fields, nets, heights",
              ("--pcb", "--models", "--library"), "kicad-board",
              ("--pcb board.kicad_pcb", "--pcb board.kicad_pcb --json")),
    "sight": (moves.sight, "is a field of view free, and where does its spot lie on the floor",
              ("--sight", "--state"), "rounded", ("", "--sight eye --json")),
    "stack": (moves.stack, "do the deviations of the parts add up to a jam or a rattle",
              ("--chain", "--state"), "warm-box", ("", "--chain 'cell*' --json")),
    "disassemble": (moves.disassemble, "how the bodies of a state come apart by straight moves (the search that ready does: heavy; --body: only the named, and what comes off before them)",
                    ("--state", "--body"), "cassette",
                    ("--state with_stop", "--state with_stop --body tab", "--state with_stop --json")),
    "rest": (moves.rest, "how the bodies of a state lie on a floor and where they roll to",
             ("--state", "--push", "--friction"), "rounded",
             ("", "--state service --json", "--push 20,10,13,+X --friction 0.4")),
    "drop": (moves.drop, "is there enough soft travel before anything hard, whichever way it falls",
             ("--state",), "rounded", ("", "--json")),
    "strength": (strength.command, "an assembly: do the bodies hold the cases of loading declared in model3d.py (one body: run fem)",
                 ("--case", "--body", "--report", "--since", "--mesh-mm", "--fields"),
                 "beam",
                 ("", "--case steady --body beam", "--report strength.json")),
    "heat": (moves.heat, "an assembly: how warm the air and the hot bodies get, from the powers in model3d.py (one closed case: run skin_heat)",
             ("--state",), "warm-box", ("", "--json")),
    "route": (route.route, "propose a way for a wire, with the holes through printed walls",
              ("--end", "--through", "--diameter-mm", "--wall-cost", "--bought-mm", "--name",
               "--state", "--out"), "warm-box",
              ("--end board@80,35,11,+X --end battery@90,35,11,-X --diameter-mm 2",
               "--end board@80,35,11,+X --end=130,40,20 --diameter-mm 2 --out way.png")),
    "challenge": (challenge.challenge, "doubt the clear and at_risk answers by a second calculation",
                  ("--request",), "rounded", ("", "--request battery")),
    "drawings": (look.drawings, "write a dimensioned SVG drawing of every printed body",
               ("--body", "--out", "--page"), "rounded", ("", "--body lid --out lid")),
    "printing": (printing.printing, "which side goes on the bed, and what will not print (--body: seconds)",
                 ("--state", "--body", "--printer"), "rounded", ("", "--body lid --json")),
    "parts": (printing.parts_list, "what to print and what to buy, also as a CSV table",
              ("--state", "--out"), "cassette", ("", "--out parts.csv")),
    "slice": (slicing.slice_plates, "slice the plates into files for the printer",
              ("--state", "--body", "--printer", "--out"), "printer-test", ("", "--out sliced")),
    "export": (export.export, "write a file for another program: a slicer, a CAD or a simulator",
               ("format", "--state", "--body", "--printer", "--out"), "rounded",
               ("3mf", "3mf --out plate.3mf", "step", "mujoco",
                                                                "mujoco --state service --out rounded-sim")),
}


def start():
    """What `agent3d` alone prints."""
    lines = [ABOUT, "Every answer says what it does not prove.",
             f"Supported: {PLATFORM}.", ""]
    for group, names in GROUPS.items():
        lines.append(f"{group}:")
        lines += [f"  {name:12} {COMMANDS[name][1]}" for name in names]
    lines += ["", "Work order:", "  agent3d init (a new project) or agent3d list, then agent3d picture",
              "  after each edit: agent3d quick (seconds); a fix is checked by the question of its line",
              "  once all the edits are done: agent3d ready (heavy: minutes to an hour)",
              "  its lines: fix, check each with its question (not ready); ready once more, then the owner", "",
              "Help of a command: agent3d COMMAND --help; the version: agent3d --version", project.GUIDE]
    return "\n".join(lines) + "\n"


class _Parser(argparse.ArgumentParser):
    """A wrong command line is answered like any other refusal."""

    readable = False

    def __init__(self, **kwargs):
        # A shortened option is a typo, not a choice: it is refused.
        super().__init__(allow_abbrev=False, **kwargs)

    def error(self, message):
        refusal = Refusal(BAD_REQUEST, message, next=[f"{self.prog} --help"])
        emit(refusal.record, readable=self.readable, refused=True)
        self.exit(BAD_REQUEST)


class _Top(_Parser):
    def format_help(self):
        return start()


PAGES = {"board": "kicad", "list": "model3d", "view": "picture", "parts": "printing", "export": "printing",
         "slice": "printing"}
"""command -> its page of the guide, where the two names differ"""


def _epilog(name):
    _, _, _, example, lines = COMMANDS[name]
    exits = EXITS + {"challenge": ", 3 not confirmed.", "ready": ", 3 something found.",
                     "run": ", 3 something found, 4 the plugin failed."}.get(name, ".") + STOPPED
    page = project.PAGES / (PAGES.get(name, name) + ".md")
    return "\n".join([f"examples (in examples/{example} of the repository):",
                      *(f"  agent3d {name} {line}".rstrip() for line in lines),
                      "", exits,
                      *([f"Page of this command: {page}"] if page.exists() else []),
                      project.GUIDE])


def version():
    """`agent3d 0.3.0`, and the commit when it was installed from git."""
    from importlib import metadata
    try:
        dist = metadata.distribution("agent3d")
    except metadata.PackageNotFoundError:  # run from the sources, not installed
        return "agent3d (not installed)"
    try:
        commit = json.loads(dist.read_text("direct_url.json") or "{}").get("vcs_info", {})["commit_id"]
    except KeyError:
        commit = None
    return f"agent3d {dist.version}" + (f" (commit {commit[:7]})" if commit else "")


def parser():
    top = _Top(prog="agent3d")
    top.add_argument("--version", action="version", version=version())
    commands = top.add_subparsers(metavar="command", dest="command", required=True,
                                  parser_class=_Parser)
    for name, (run, about, own, _, _) in COMMANDS.items():
        doc = inspect.getdoc(run) or ""
        one = commands.add_parser(name, description=f"{about}\n\n{doc}" if "\n" in doc else about,
                                  epilog=_epilog(name),
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
        one.set_defaults(run=run, full=name in ("list", "board"))
        add(one, *own)
        add_common(one)
        if name in ESTIMATED:
            add(one, "--estimate")
    return top


def _params(text):
    """The parameters of --params; none when the option is not given."""
    if text is None:
        return {}
    try:
        params = json.loads(text)
    except ValueError as error:
        raise Refusal(BAD_REQUEST, f"--params is not JSON: {error}") from None
    if not isinstance(params, dict):
        raise Refusal(BAD_REQUEST, "--params: expected a JSON object")
    return params


def _command(args):
    args.params = _params(args.params)
    if getattr(args, "estimate", False):
        if not (paced := journal.paced_file(args)):
            raise Refusal(BAD_REQUEST, f"--estimate of {args.command}: only `export mujoco` is heavy")
        return pace.estimate(args, paced)
    started = journal.before(args)
    out = args.run(args)
    journal.note(args, out[0] if isinstance(out, tuple) else out)
    journal.after(args, started)
    return out


def _attached(argv):
    """`--along -Y`: a value that begins with a dash is attached to its option."""
    out = []
    for word in argv:
        out.append(f"{out.pop()}={word}" if out and out[-1] == "--along" else word)
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(start(), end="")
        return 0
    # Before parsing: a wrong command line is answered in the same way.
    argv = _attached(argv)
    _Parser.readable = "--json" not in argv
    if argv[0] in GONE_COMMANDS:
        _Parser(prog="agent3d").error(f"{argv[0]} is gone: run agent3d {GONE_COMMANDS[argv[0]]}; "
                                      "what changed is in the guide, updates.md")
    top = parser()
    args, unknown = top.parse_known_args(argv)
    if unknown:
        _Parser(prog=f"agent3d {args.command}").error(former(args.command, unknown))
    # after the NAME of `run`, --json is the plugin's: not the output's
    return run_command(_command, args, readable=not args.json)


if __name__ == "__main__":
    sys.exit(main())
