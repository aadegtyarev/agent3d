"""Slicing plates with the command line of PrusaSlicer. No name of a printer or
a profile is here: the project gives them or an exported .ini, the installed
program its vendors' profiles. It reaches no network and no printer."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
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
_FILAMENT = re.compile(
    r"filament_|(first_layer_)?(bed_)?temperature$|(min|max|bridge)_fan_speed$|"
    r"(start|end)_filament_gcode$|overhang_fan_speed|chamber_(minimal_)?temperature$|"
    r"(cooling|cooling_slowdown_logic|cooling_perimeter_transition_distance|fan_always_on|"
    r"fan_below_layer_time|slowdown_below_layer_time|min_print_speed|disable_fan_first_layers|"
    r"full_fan_speed_layer|extrusion_multiplier|enable_dynamic_fan_speeds|idle_temperature)$")
"""the settings of a filament; all others are of the printer and the process"""
_CHECKED = ("printer_settings_id", "print_settings_id", "filament_settings_id", "bed_shape",
            "max_print_height", "nozzle_diameter", "gcode_flavor", "start_gcode", "end_gcode",
            "complete_objects")
_EXPORT = "export one configuration from PrusaSlicer (File, Export, Export Config)"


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


def _read(path):
    """{key: value} of one configuration, as PrusaSlicer writes it."""
    if not path.is_file():
        raise Refusal(BAD_REQUEST, f"no file {path}: {_EXPORT}")
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    if re.search(r"^\[", text, re.M):
        raise Refusal(BAD_REQUEST, f"{path.name} is a config bundle: {_EXPORT}")
    config = dict(re.findall(r"^(\w+) =[ \t]*(.*?)[ \t\r]*$", text, re.M))
    if config.get("post_process"):
        raise Refusal(BAD_REQUEST, f"{path.name} runs a script of its own after slicing "
                                   f"(post_process = {config['post_process']}): agent3d never runs "
                                   "one; clear it and export again")
    return config


def _from_files(printer, materials, home):
    """{material: the configuration} of exported .ini files: all of the
    printer's, and of a filament's own file the filament's settings only, as
    that file carries a whole printer too."""
    base = _read(home / printer.profile)
    missing = [key for key in ("bed_shape", "max_print_height", "nozzle_diameter")
               if not base.get(key)]
    if missing:
        raise Refusal(BAD_REQUEST, f"{printer.profile} has no {missing}: {_EXPORT}")
    if printer.process and printer.process != base.get("print_settings_id"):
        raise sliced.unknown(f"process: {printer.profile} has not the process {printer.process!r}",
                             printer.process, [base.get("print_settings_id")])
    out, own = {}, base.get("filament_settings_id", "").strip('"')
    for material in materials:
        said = printer.filaments[material]
        if said.endswith(".ini"):
            over = _read(home / said)
            out[material] = {**base, **{k: v for k, v in over.items() if _FILAMENT.match(k)}}
        elif said == own:
            out[material] = base
        else:
            raise sliced.unknown(f"filaments[{material!r}]: {printer.profile} has not the "
                                 f"filament {said!r}", said, [own])
    return out


def _datadir(folder, vendor):
    """A configuration folder of our own, with every model of the vendor as
    installed: the program then finds its profiles by name."""
    (folder / "vendor").mkdir(parents=True)
    shutil.copy(vendor, folder / "vendor")
    found = re.findall(r"^\[printer_model:([^\]]+)\](?:\n(?!\[).*)*?\nvariants *=(.*)",
                       vendor.read_text(encoding="utf-8"), re.M)
    models = [f"model:{model} = {variants.replace(' ', '')}" for model, variants in found]
    (folder / "PrusaSlicer.ini").write_text("\n".join([f"[vendor:{vendor.stem}]", *models]),
                                           encoding="utf-8")
    return ["--datadir", folder]


def _from_vendor(printer, materials, program):
    """{material: the configuration} of profiles by name, resolved by
    PrusaSlicer itself."""
    vendors = _vendors()
    if printer.profile not in vendors:
        raise sliced.unknown(f"profile: PrusaSlicer has no printer profile {printer.profile!r}",
                             printer.profile, list(vendors))
    with tempfile.TemporaryDirectory() as folder:
        base = [program, *_datadir(Path(folder, "data"), vendors[printer.profile]),
                "--printer-profile", printer.profile]

        def written(name, *arguments):
            # It may end with exit code 1 on success: the file tells.
            _, said = sliced.run([*base, *arguments, Path(folder, name)], folder)
            if not Path(folder, name).is_file():
                raise Refusal(BAD_REQUEST, f"PrusaSlicer did not write the profiles of "
                                           f"{printer.profile!r}: {sliced.last(said)}")
            return Path(folder, name)

        listed = written("list.json", "--query-print-filament-profiles", "-o")
        fit = {one["name"]: one["filament_profiles"]
               for one in json.loads(listed.read_text(encoding="utf-8"))["print_profiles"]}

        def saved(process, filament):
            return _read(written("all.ini", "--print-profile", process, "--material-profile",
                                 filament, "--save"))

        process = printer.process
        if not process:  # the printer's own default: any saved set names it
            any_one = next(iter(fit))
            process = saved(any_one, fit[any_one][0]).get("default_print_profile", "").strip('"')
        if process not in fit:
            raise sliced.unknown(f"process: {process!r} is no process for {printer.profile!r}",
                                 process, list(fit))
        out = {}
        for material in materials:
            filament = printer.filaments[material]
            if filament not in fit[process]:
                raise sliced.unknown(f"filaments[{material!r}]: {filament!r} is no filament for "
                                     f"{process!r}", filament, fit[process])
            out[material] = saved(process, filament)
            (Path(folder) / "all.ini").unlink()
    return out


SUPPORTS_MM = 8
"""room round a plate with a body that has `supports`: PrusaSlicer's organic supports spread up to
6.8 mm past the outline (a 20 mm overhang at 30, 40, 80 and 120 mm high; measured on the extrusions
of the G-code) and the skirt goes round them. No profile key bounds it. Bambu Studio's tree
supports stay within the brim room: none needed."""


def prepare(printer, materials, home):
    """As `bambuslice.prepare`, and note: what of the profile was not taken."""
    program = find()
    configs = (_from_files(printer, materials, home) if printer.profile.endswith(".ini")
               else _from_vendor(printer, materials, program))
    machine = next(iter(configs.values()))
    corners = [tuple(map(float, one.split("x"))) for one in machine["bed_shape"].split(",")]
    x0, y0, x1, y1 = sliced.differences(printer, corners, machine["max_print_height"],
                                        machine["nozzle_diameter"].split(",")[0])
    if len(set(corners)) != 4:
        raise Refusal(BAD_REQUEST, f"{printer.profile!r}: only a rectangular bed is packed")
    note = None
    if any(one.get("complete_objects") == "1" for one in configs.values()):
        note = ("complete_objects of the profile is off: parts a few mm apart, printed one by one, "
                "are hit by the head")
    # A brim and a skirt go around the parts: room for them beyond the gap of a plate.
    round_it = float(machine.get("brim_width") or 0) + (
        float(machine.get("skirt_distance") or 0) if int(machine.get("skirts") or 0) else 0)
    binary = machine.get("binary_gcode") == "1"

    def cut(plate, material, names, out, tallest):
        return slice_one(program, {**configs[material], "complete_objects": "0"}, corners, binary,
                         plate, names, out, tallest)
    return dict(area=(x0 + round_it, y0 + round_it, x1 - round_it, y1 - round_it), note=note,
                ext=".bgcode" if binary else ".gcode", slice=cut)


def slice_one(program, config, corners, binary, plate, names, out, tallest):
    """Slice one plate file into out, check what was made and give what
    `bambuslice.slice_one` gives."""
    with tempfile.TemporaryDirectory() as folder:
        whole = Path(folder, "all.ini")
        whole.write_text("".join(f"{key} = {value}\n" for key, value in config.items()),
                         encoding="utf-8")
        command = [program, "--datadir", folder, "--load", whole, "--dont-arrange",
                   "--gcode-label-objects=octoprint", "--export-gcode", "-o"]
        wanted = {key: config[key].strip().strip('"') for key in _CHECKED if config.get(key)}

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
        sliced.verify(gcode, wanted, Counter(name for name, _, _ in labels), names, tallest,
                      corners, (";Z:", ";TYPE:"))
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
