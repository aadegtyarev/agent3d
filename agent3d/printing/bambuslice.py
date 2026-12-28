"""Slicing plates with the command line of Bambu Studio. No name of a printer or
a profile is here: the project gives the names, the installed program the
profiles. It reaches no network and no printer."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
import re
import shutil
import tempfile
import zipfile
from collections import Counter
from functools import cache
from pathlib import Path

from agent3d.answer import BAD_REQUEST, Refusal
from agent3d.forking import say
from agent3d.printing import sliced
from agent3d.printing.threemf import PLATE_MARK

NAME, KEY, ENV = "Bambu Studio", "bambu-studio", "AGENT3D_BAMBU_STUDIO"


def find():
    """(the program to run, the folder of its profiles)."""
    found = shutil.which(os.environ.get(ENV) or "bambu-studio")
    if not found:
        raise Refusal(BAD_REQUEST, "Bambu Studio is not found: install it and put `bambu-studio` "
                                   f"on PATH, or set {ENV} to the program")
    program = Path(found).resolve()
    with program.open("rb") as head:
        if head.read(11)[8:] == b"AI\x02":
            program = _unpacked(program)
    for root in (program.parent, program.parent.parent):
        if (root / "resources/profiles/BBL").is_dir():
            return program, root / "resources/profiles/BBL"
    raise Refusal(BAD_REQUEST, f"no resources/profiles/BBL beside {program}: set {ENV} to the "
                               "program inside its installation")


def _unpacked(image):
    """An AppImage unpacked once into the cache: it then needs no FUSE, and its
    profiles can be read."""
    cached = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "agent3d"
    folder = cached / f"bambu-studio-{image.stat().st_size}-{image.stat().st_mtime_ns}"
    if not folder.exists():
        say("unpacking Bambu Studio, once", f": into {folder}")
        cached.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cached) as new:
            code, said = sliced.run([image, "--appimage-extract"], new)
            if code or not Path(new, "squashfs-root").is_dir():
                raise Refusal(BAD_REQUEST, f"{image} cannot be unpacked (exit {code}): {sliced.last(said)}")
            try:
                os.replace(Path(new, "squashfs-root"), folder)
            except OSError:
                if not folder.exists():  # else another run was faster
                    raise
        _forget_older(folder)
    return folder / "AppRun"


def _forget_older(folder):
    """Remove the unpacked other versions: half a gigabyte each."""
    for other in folder.parent.glob("bambu-studio-*-*"):
        if other != folder and other.name.replace("-", "").removeprefix("bambustudio").isdigit():
            shutil.rmtree(other, ignore_errors=True)


@cache
def _index(folder):
    found = (json.loads(file.read_bytes()) for file in folder.rglob("*.json"))
    return {data.get("name"): data for data in found}


def _whole(files, name):
    """A profile with all it inherits and includes. The command line does not do
    this: a file as it lies slices for another printer, with exit code 0."""
    own, out = files[name], {}
    for base in [own.get("inherits"), *own.get("include", [])]:
        if base:
            out.update(_whole(files, base))
    out.update(own)
    out.pop("include", None)
    return out


def profile(root, kind, name, said, printer=None):
    """The whole profile of this name, one that the printer takes; else a
    refusal with the nearest names. said: what of PRINTER gave the name."""
    files = _index(root / kind)
    fit = [n for n, data in files.items() if data.get("instantiation") == "true"
           and (printer is None or printer in _whole(files, n).get("compatible_printers", ()))]
    if name in fit:
        return _whole(files, name)
    of = f" for {printer!r}" if printer else ""
    raise sliced.unknown(f"{said}: the installed Bambu Studio has no {kind} profile {name!r}{of}",
                         name, fit)


def machine_model(root, machine):
    """What the program says of the printer's model: its id and its build plate."""
    return _index(root / "machine").get(machine.get("printer_model"), {})


def excluded(machine):
    """mm along X from the left that the profile keeps off the bed."""
    corners = [tuple(map(float, one.split("x"))) for one in machine.get("bed_exclude_area", ())]
    return max((x for x, _ in corners), default=0.0)


def printers():
    return [name for name, data in _index(find()[1] / "machine").items()
            if data.get("instantiation") == "true"]


def prepare(printer, materials, home):
    """What slicing needs, every name checked: {area: (x0, y0, x1, y1) to print
    on, ext, slice(plate, names, out, tallest)}. names: {body name: copies} of
    the plate; tallest: (name, height) of its tallest body."""
    program, root = find()
    machine = profile(root, "machine", printer.profile, "profile")
    corners = [tuple(map(float, one.split("x"))) for one in machine["printable_area"]]
    area = sliced.differences(printer, corners, machine["printable_height"],
                              machine["nozzle_diameter"][0])
    process = profile(root, "process", printer.process or machine.get("default_print_profile"),
                      "process", printer.profile)
    profiles = {material: dict(machine=machine, process=process, filament=profile(
        root, "filament", printer.filaments[material], f"filaments[{material!r}]", printer.profile))
        for material in materials}
    model = machine_model(root, machine)

    def cut(plate, material, names, out, tallest):
        return slice_one(program, profiles[material], model.get("default_bed_type"),
                         model.get("model_id"), plate, names, out, tallest)
    return dict(area=(excluded(machine), *area[1:]), note=None, ext=".gcode.3mf", slice=cut)


def slice_one(program, profiles, bed_type, model_id, plate, names, out, tallest):
    """Slice one plate file into out, check what was made and give
    {time_min, grams, layers, warning, warned: [body names]}."""
    with tempfile.TemporaryDirectory() as folder:
        for kind, data in profiles.items():
            Path(folder, f"{kind}.json").write_text(json.dumps(data), encoding="utf-8")
        command = [program, "--load-settings", "machine.json;process.json",
                   "--load-filaments", "filament.json",
                   *(["--curr-bed-type", bed_type] if bed_type else []), "--arrange", "0",
                   "--slice", "0", "--export-3mf", "out.gcode.3mf", "--outputdir", folder,
                   Path(plate).resolve()]
        code, said = sliced.run(command, folder)
        made = Path(folder, "out.gcode.3mf")
        result = _result(Path(folder, "result.json"))
        if code or not made.exists():
            raise Refusal(BAD_REQUEST, f"{Path(plate).name}: Bambu Studio did not slice it (exit "
                                       f"{code}): {result.get('error_string') or sliced.last(said)}")
        layers = _checked(made, profiles, names, tallest)
        _finished(made, out, model_id)
    one = result["sliced_plates"][0]
    warning = one.get("warning_message") or None
    return dict(time_min=round(one["total_predication"] / 60, 1),
                grams=round(sum(f["total_used_g"] for f in one["filaments"]), 1),
                layers=layers, warning=warning,
                warned=[name for name in names if f"object {name} has" in (warning or "")])


def _result(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _checked(made, profiles, names, tallest):
    """The number of layers of a file that passes `sliced.verify`."""
    with zipfile.ZipFile(made) as packed:
        gcode = packed.read("Metadata/plate_1.gcode").decode(errors="replace")
        objects = json.loads(packed.read("Metadata/plate_1.json"))["bbox_objects"]
    machine = profiles["machine"]
    wanted = dict(printer_settings_id=machine["name"],
                  print_settings_id=profiles["process"]["name"],
                  filament_settings_id=profiles["filament"]["name"],
                  printable_area=",".join(machine["printable_area"]),
                  printable_height=machine["printable_height"])
    corners = [tuple(map(float, one.split("x"))) for one in machine["printable_area"]]
    sliced.verify(gcode, wanted, Counter(one["name"] for one in objects), names, tallest, corners,
                  ("; Z_HEIGHT: ", "; FEATURE: "))
    return int(re.search(r"total layer number: (\d+)", gcode)[1])


def _finished(made, out, model_id):
    """The sliced file at its place. The command line leaves printer_model_id
    empty, the window writes the model's id there; our mark says that a later
    run may remove the file."""
    empty = b'key="printer_model_id" value=""'
    part = Path(out).with_suffix(".part")  # a whole file or none
    with zipfile.ZipFile(made) as old, zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as new:
        for one in old.namelist():
            data = old.read(one)
            if one == "Metadata/slice_info.config" and model_id:
                data = data.replace(empty, empty[:-1] + model_id.encode() + b'"')
            new.writestr(one, data)
        new.writestr(PLATE_MARK[1:], b"Sliced by agent3d slice.")
    os.replace(part, out)
