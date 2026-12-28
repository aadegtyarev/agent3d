"""Slicing plates with the command line of PrusaSlicer. No name of a printer or
a profile is here: the project gives them or an exported .ini, the installed
program its vendors' profiles. It reaches no network and no printer."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import configparser
import json
import os
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path

from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.printing import sliced

NAME, KEY, ENV = "PrusaSlicer", "prusaslicer", "AGENT3D_PRUSA_SLICER"
_PROFILES = ("usr/share/PrusaSlicer/profiles", "../share/PrusaSlicer/profiles",
             "resources/profiles", "../resources/profiles")
"""the vendors' profiles, from the folder of the program"""


def find():
    """The program to run."""
    found = shutil.which(os.environ.get(ENV) or "prusa-slicer")
    if not found:
        raise Refusal(BAD_REQUEST, "PrusaSlicer is not found: install it and put `prusa-slicer` "
                                   f"on PATH, or set {ENV} to the program")
    return Path(found).resolve()


def _vendors():
    """{name of a printer profile: its vendor's .ini file}."""
    program = find()
    return {name: file for folder in _PROFILES
            for file in program.parent.joinpath(folder).glob("*.ini")
            for name in re.findall(r"^\[printer:([^*\]]+)\]", file.read_text(encoding="utf-8"),
                                   re.M)}


def printers():
    return list(_vendors())


def _ini(text):
    parsed = configparser.RawConfigParser(strict=False, delimiters=("=",))
    parsed.optionxform = str
    parsed.read_string(text)
    return parsed


def _whole(vendor, section):
    """A section of a vendor's file with all it inherits."""
    own, out = dict(vendor[section]), {}
    for base in filter(None, map(str.strip, own.get("inherits", "").split(";"))):
        out.update(_whole(vendor, f"{section.split(':')[0]}:{base}"))
    return {**out, **own}


def _exported(home, name):
    """The settings of an .ini that the person exported, relative to the project."""
    path = home / name
    if not path.is_file():
        raise Refusal(BAD_REQUEST, f"no file {path}: export the configuration from PrusaSlicer "
                                   "(File, Export, Export config)")
    return path, dict(_ini("[all]\n" + path.read_text(encoding="utf-8"))["all"])


def _from_files(printer, materials, home):
    """(the printer's settings, {material: (arguments, the names the file
    of G-code must say)}) of an exported .ini. A filament is the name the
    .ini has, or an .ini of its own, loaded over it."""
    path, machine = _exported(home, printer.profile)
    if printer.process and printer.process != machine.get("print_settings_id"):
        raise sliced.unknown(f"process: {path.name} has not the process {printer.process!r}",
                             printer.process, [machine.get("print_settings_id")])
    uses = {}
    for material in materials:
        said, arguments = printer.filaments[material], ["--load", path]
        given = machine
        if said.endswith(".ini"):
            over, given = _exported(home, said)
            arguments += ["--load", over]
        names = {key: given.get(key, "").strip('"') for key in ("filament_settings_id",)}
        if not said.endswith(".ini") and said != names["filament_settings_id"]:
            raise sliced.unknown(f"filaments[{material!r}]: {path.name} has not the filament "
                                 f"{said!r}", said, [names["filament_settings_id"]])
        names.update({key: machine.get(key) for key in ("printer_settings_id",
                                                        "print_settings_id")})
        uses[material] = arguments, {k: v for k, v in names.items() if v}
    return machine, uses


def _datadir(folder, vendor):
    """A configuration folder of our own, with every model of the vendor as
    installed: the program then finds its profiles by name."""
    (folder / "vendor").mkdir(parents=True)
    shutil.copy(vendor, folder / "vendor")
    models = [f"model:{section.split(':', 1)[1]} = {data['variants'].replace(' ', '')}"
              for section, data in _ini(vendor.read_text(encoding="utf-8")).items()
              if section.startswith("printer_model:")]
    (folder / "PrusaSlicer.ini").write_text("\n".join([f"[vendor:{vendor.stem}]", *models]),
                                           encoding="utf-8")
    return ["--datadir", folder]


def _from_vendor(printer, materials, program):
    """The same of profiles by name, and the vendor's file."""
    vendors = _vendors()
    if printer.profile not in vendors:
        raise sliced.unknown(f"profile: PrusaSlicer has no printer profile {printer.profile!r}",
                             printer.profile, list(vendors))
    vendor = vendors[printer.profile]
    machine = _whole(_ini(vendor.read_text(encoding="utf-8")), f"printer:{printer.profile}")
    with tempfile.TemporaryDirectory() as folder:
        listed = Path(folder, "list.json")
        # It ends with exit code 1 on success too: the file tells.
        _, said = sliced.run([program, *_datadir(Path(folder, "data"), vendor),
                              "--printer-profile", printer.profile,
                              "--query-print-filament-profiles", "-o", listed], folder)
        if not listed.is_file():
            raise Refusal(BAD_REQUEST, f"PrusaSlicer did not list its profiles: {sliced.last(said)}")
        profiles = json.loads(listed.read_text(encoding="utf-8"))["print_profiles"]
    fit = {one["name"]: one["filament_profiles"] for one in profiles}
    process = printer.process or machine.get("default_print_profile", "").strip('"')
    if process not in fit:
        raise sliced.unknown(f"process: {process!r} is no process for {printer.profile!r}",
                             process, list(fit))
    uses = {}
    for material in materials:
        filament = printer.filaments[material]
        if filament not in fit[process]:
            raise sliced.unknown(f"filaments[{material!r}]: {filament!r} is no filament for "
                                 f"{process!r}", filament, fit[process])
        uses[material] = (["--printer-profile", printer.profile, "--print-profile", process,
                           "--material-profile", filament],
                          dict(printer_settings_id=printer.profile, print_settings_id=process,
                               filament_settings_id=filament))
    return machine, uses, vendor


def prepare(printer, materials, home):
    """As `bambuslice.prepare`."""
    program = find()
    if printer.profile.endswith(".ini"):
        (machine, uses), vendor = _from_files(printer, materials, home), None
    else:
        machine, uses, vendor = _from_vendor(printer, materials, program)
    corners = [tuple(map(float, one.split("x"))) for one in machine["bed_shape"].split(",")]
    area = sliced.differences(printer, corners, machine["max_print_height"],
                              machine["nozzle_diameter"].split(",")[0])
    if len(set(corners)) != 4:
        raise Refusal(BAD_REQUEST, f"{printer.profile!r}: only a rectangular bed is packed")
    binary = machine.get("binary_gcode") == "1"
    wanted = dict(bed_shape=machine["bed_shape"], max_print_height=machine["max_print_height"])

    def cut(plate, material, names, out, tallest):
        arguments, ids = uses[material]
        return slice_one(program, vendor, arguments, {**wanted, **ids}, binary, plate, names,
                         out, tallest)
    return dict(area=area, ext=".bgcode" if binary else ".gcode", slice=cut)


def slice_one(program, vendor, arguments, wanted, binary, plate, names, out, tallest):
    """Slice one plate file into out, check what was made and give what
    `bambuslice.slice_one` gives."""
    with tempfile.TemporaryDirectory() as folder:
        data = _datadir(Path(folder, "data"), vendor) if vendor else ["--datadir", folder]
        command = [program, *data, *arguments, "--dont-arrange",
                   "--gcode-label-objects=octoprint", "--export-gcode", "-o"]

        def export(name, *extra):
            made = Path(folder, name)
            code, said = sliced.run([*command, made, *extra, Path(plate).resolve()], folder)
            if code or not made.is_file():
                raise Refusal(BAD_REQUEST, f"{Path(plate).name}: PrusaSlicer did not slice it "
                                           f"(exit {code}): {sliced.last(said)}")
            return made, said

        # A binary file cannot be read here: the same is sliced as text first.
        made, said = export("text.gcode", "--binary-gcode=0")
        gcode = made.read_text(encoding="utf-8", errors="replace")
        labels = set(re.findall(r"^; printing object (.*) id:(\d+) copy (\d+)", gcode, re.M))
        sliced.verify(gcode, wanted, Counter(name for name, _, _ in labels), names, ";Z:", tallest)
        if binary:
            made, _ = export("binary.bgcode")
        part = Path(f"{out}.part")  # a whole file or none
        shutil.copyfile(made, part)
        os.replace(part, out)
    return _said(said, gcode, names)


def _said(said, gcode, names):
    """{time_min, grams, layers, warning, warned} of a run and its G-code."""
    time = re.search(r"^; estimated printing time \(normal mode\) = (.*)$", gcode, re.M)[1]
    seconds = sum(int(number) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit]
                  for number, unit in re.findall(r"(\d+)([dhms])", time))
    grams = re.search(r"^; total filament used \[g\] = ([\d.]+)", gcode, re.M)
    # From "print warning:" up to the next line of progress, "90 => ...".
    found = re.findall(r"^print warning: (.*?)(?=^\d+ =>|^Slicing result|\Z)", said, re.M | re.S)
    warning = " ".join(dict.fromkeys(" ".join(one.split("\n")).strip() for one in found)) or None
    lines = {word.strip() for one in found for word in re.split(r"[\n,]", one)}
    return dict(time_min=round(seconds / 60, 1), grams=round(float(grams[1]), 1),
                layers=len(re.findall(r"^;LAYER_CHANGE", gcode, re.M)), warning=warning,
                warned=[name for name in names if name in lines])
