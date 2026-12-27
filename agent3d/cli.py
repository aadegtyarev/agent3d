"""The command line of agent3d: its commands, their help and the entry point."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import argparse
import json
import sys

from agent3d import project
from agent3d.answer import BAD_REQUEST, Refusal, emit, run_command
from agent3d.commands import check, look, moves
from agent3d.options import add, add_common, former
from agent3d.strength import cli as strength

ABOUT = "agent3d answers questions about a product from its 3D model (model3d.py)."
GROUPS = {"Look": ("list", "picture", "view"),
          "Check": ("check", "disassemble", "rest"),
          "Calculate": ("strength",),
          "Before printing": ("challenge", "sheets")}
EXITS = "Exit codes: 0 answered, 1 no such name in the project, 2 invalid command or project"

# name: (function, what for, the options of its own, an example project, examples)
COMMANDS = {
    "list": (look.listing, "what the project holds: models, states, bodies, requests, cases",
             (), "cassette", ("", "--params '{\"tab_mm\": 8}'")),
    "picture": (look.picture, "draw a PNG of the model, a section or a found problem",
                ("--state", "--body", "--hide", "--out"), "cassette",
                ("", "--cut Y=3 --out cut.png", "--problem drawer+X_stop")),
    "view": (look.view, "write one HTML file that turns, zooms and cuts the model",
             ("--state", "--body", "--hide", "--out"), "rounded",
             ("", "--state service --hide lid --out box.html")),
    "check": (check.check, "can the product be assembled and serviced",
              ("--request", "--report", "--since"), "cassette",
              ("", "--request 'drawer+X*'", "--report checks.json")),
    "disassemble": (moves.disassemble, "how the bodies of a state come apart by straight moves",
                    ("--state",), "cassette",
                    ("--state with_stop", "--state with_stop --json")),
    "rest": (moves.rest, "how the bodies of a state lie on a floor and where they roll to",
             ("--state",), "rounded", ("", "--state service --json")),
    "strength": (strength.command, "do the bodies hold the declared cases of loading",
                 ("--case", "--body", "--report", "--since"), "beam",
                 ("", "--case steady --body beam", "--report strength.json")),
    "challenge": (check.challenge, "doubt the clear and at_risk answers by a second calculation",
                  ("--request",), "rounded", ("", "--request battery")),
    "sheets": (look.sheets, "write a dimensioned SVG sheet of every printed body",
               ("--body", "--out"), "rounded", ("", "--body lid --out drawings")),
}


def _picture_options(parser):
    parser.add_argument("--from", dest="view", default="iso", metavar="VIEW",
                        help='front, back, left, right, top, bottom, iso (default) or '
                             '"elevation,azimuth"')
    parser.add_argument("--cut", metavar="PLANE", help='a section, for example "Y=0"')
    parser.add_argument("--problem", metavar="REQUEST",
                        help="show the pair of bodies that the answer of a request names")


def _sheets_options(parser):
    parser.add_argument("--page", choices=["A4", "A3"],
                        help="A4 by default, A3 when the part is too big")


def _strength_options(parser):
    parser.add_argument("--mesh-mm", type=float, help="size of a tetrahedron, mm (default 2)")


LOCAL = {"picture": _picture_options, "sheets": _sheets_options, "strength": _strength_options}


def start():
    """What `agent3d` alone prints."""
    lines = [ABOUT, "Every answer says what it does not prove.", ""]
    for group, names in GROUPS.items():
        lines.append(f"{group}:")
        lines += [f"  {name:12} {COMMANDS[name][1]}" for name in names]
    lines += ["", "Begin with:", "  agent3d list", "  agent3d picture", "  agent3d check", "",
              "Help of a command: agent3d COMMAND --help", project.GUIDE]
    return "\n".join(lines) + "\n"


class _Parser(argparse.ArgumentParser):
    """A wrong command line is answered like any other refusal."""

    readable = False

    def error(self, message):
        refusal = Refusal(BAD_REQUEST, message, next=[f"{self.prog} --help"])
        emit(refusal.record, readable=self.readable, refused=True)
        self.exit(BAD_REQUEST)


class _Top(_Parser):
    def format_help(self):
        return start()


def _epilog(name):
    _, _, _, example, lines = COMMANDS[name]
    exits = EXITS + (", 3 not confirmed." if name == "challenge" else ".")
    return "\n".join([f"examples (in examples/{example} of the repository):",
                      *(f"  agent3d {name} {line}".rstrip() for line in lines),
                      "", exits, project.GUIDE])


def parser():
    top = _Top(prog="agent3d")
    commands = top.add_subparsers(metavar="command", dest="command", required=True,
                                  parser_class=_Parser)
    for name, (run, about, own, _, _) in COMMANDS.items():
        one = commands.add_parser(name, description=about, epilog=_epilog(name),
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
        one.set_defaults(run=run)
        add(one, *own)
        LOCAL.get(name, lambda _: None)(one)
        add_common(one)
    return top


def _params(text):
    """The parameters of --params; none when the option is not given."""
    if text is None:
        return {}
    params = json.loads(text)
    if not isinstance(params, dict):
        raise ValueError("--params: expected a JSON object")
    return params


def _command(args):
    args.params = _params(args.params)
    return args.run(args)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(start(), end="")
        return 0
    # Before parsing: a wrong command line is answered in the same way.
    _Parser.readable = "--text" in argv or "--json" not in argv and sys.stdout.isatty()
    top = parser()
    args, unknown = top.parse_known_args(argv)
    if unknown:
        _Parser(prog=f"agent3d {args.command}").error(former(args.command, unknown))
    return run_command(_command, args, readable=_Parser.readable)


if __name__ == "__main__":
    sys.exit(main())
