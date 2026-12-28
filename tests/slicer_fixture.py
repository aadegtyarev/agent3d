"""A stand-in for Bambu Studio: invented profiles and a program that writes what
the real one writes, from the profiles it is given."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import sys
from pathlib import Path

AREA = ["0x0", "100x0", "100x100", "0x100"]
TOY = dict(instantiation="true", compatible_printers=["Toy 0.4"])
PROFILES = {
    "machine": [
        dict(name="base", printable_area=AREA, printable_height="100", nozzle_diameter=["0.4"]),
        dict(name="Toy 0.4", inherits="base", instantiation="true", printer_model="Toy",
             default_print_profile="fine"),
        dict(name="Toy", type="machine_model", model_id="T1", default_bed_type="Textured")],
    "process": [dict(TOY, name="fine")],
    "filament": [dict(TOY, name="PETG toy"),
                 dict(TOY, name="PETG far", compatible_printers=["Other"])]}

PROGRAM = """#!{python}
import json, os, sys, zipfile
from pathlib import Path
args = sys.argv[1:]
given = lambda name: args[args.index(name) + 1]
machine, process = [json.loads(Path(p).read_text()) for p in given("--load-settings").split(";")]
filament = json.loads(Path(given("--load-filaments")).read_text())
said = dict(printer_settings_id=machine["name"], print_settings_id=process["name"],
            filament_settings_id='"%s"' % filament["name"],
            printable_area=",".join(machine["printable_area"]),
            printable_height=machine["printable_height"])
said.update(json.loads(os.environ.get("FAKE_SAYS", "{{}}")))
with zipfile.ZipFile(args[-1]) as plate:
    model = plate.read("3D/3dmodel.model").decode()
names = [part.split('name="')[1].split('"')[0] for part in model.split("<object ")[1:]]
names = names[int(os.environ.get("FAKE_DROPS", "0")):]
out = Path(given("--outputdir"))
with zipfile.ZipFile(out / "out.gcode.3mf", "w") as made:
    made.writestr("Metadata/plate_1.gcode", "; total layer number: 7\\n; Z_HEIGHT: " +
                  os.environ.get("FAKE_TOP", "5") + "\\n; FEATURE: Outer wall\\nG1 X" +
                  os.environ.get("FAKE_AT", "10 Y10") + " E1\\n" +
                  "".join("; %s = %s\\n" % one for one in said.items()))
    made.writestr("Metadata/plate_1.json", json.dumps(
        {{"bbox_objects": [{{"name": name}} for name in names]}}))
    made.writestr("Metadata/slice_info.config", '<m key="printer_model_id" value=""/>')
warning = os.environ.get("FAKE_WARNS", "").replace("NAME", names[0])
(out / "result.json").write_text(json.dumps({{"error_string": "Success.", "sliced_plates": [
    {{"total_predication": 600, "filaments": [{{"total_used_g": 4.2}}],
      "warning_message": warning}}]}}))
"""


def install(folder):
    """The program inside its installation; its path."""
    for kind, profiles in PROFILES.items():
        into = Path(folder, "resources/profiles/BBL", kind)
        into.mkdir(parents=True)
        for number, profile in enumerate(profiles):
            Path(into, f"{number}.json").write_text(json.dumps(profile))
    program = Path(folder, "bin", "bambu-studio")
    program.parent.mkdir()
    program.write_text(PROGRAM.format(python=sys.executable), encoding="utf-8")
    program.chmod(0o755)
    return program


MODEL = """
from agent3d import Body, PrintSettings, Printer, Scene, State, cad

PRINTER = Printer(bed_mm=(100, 100, 100), profile="Toy 0.4", filaments={{"petg": "PETG toy"}})


def load():
    body = Body("petg", "printed", print_down="-Z", print_settings=PrintSettings())
    parts = [cad.solid(name, cad.box(i * 30, i * 30 + 20, 0, 20, 0, 5), body)
             for i, name in enumerate(("крышка", "base"))]
    return Scene("toy", tuple(parts)), {{"all": State("all", installed=("крышка", "base"))}}, {{}}
"""


VENDOR = """[vendor]
name = Toy

[printer_model:TOY]
variants = 0.4

[printer:*base*]
bed_shape = 3x3,103x3,103x103,3x103
max_print_height = 100
nozzle_diameter = 0.4
binary_gcode = 0

[printer:Toy Prusa]
inherits = *base*
default_print_profile = fine

[printer:Toy Binary]
inherits = Toy Prusa
binary_gcode = 1
"""

PRUSA = """#!{python}
import json, os, sys, zipfile
from pathlib import Path
args = sys.argv[1:]
given = lambda name: args[args.index(name) + 1]
if "--query-print-filament-profiles" in args:
    Path(given("-o")).write_text(json.dumps({{"print_profiles": [
        {{"name": "fine", "filament_profiles": ["PETG toy"]}}]}}))
    sys.exit(1)
if "--load" in args:
    said = dict(line.split(" = ", 1) for line in Path(given("--load")).read_text().splitlines())
else:
    said = dict(printer_settings_id=given("--printer-profile"),
                print_settings_id=given("--print-profile"),
                filament_settings_id='"%s"' % given("--material-profile"),
                default_print_profile="fine", bed_shape="3x3,103x3,103x103,3x103",
                max_print_height="100", nozzle_diameter="0.4", gcode_flavor="marlin",
                start_gcode="G28", end_gcode="M84",
                binary_gcode=str(int("Binary" in given("--printer-profile"))))
    said.update(json.loads(os.environ.get("FAKE_PROFILE", "{{}}")))
if "--save" in args:
    Path(given("--save")).write_text("".join("%s = %s\\n" % one for one in said.items()))
    sys.exit(0)
said.update(json.loads(os.environ.get("FAKE_SAYS", "{{}}")))
if said.get("binary_gcode") == "1" and "--binary-gcode=0" not in args:
    Path(given("-o")).write_bytes(b"GCDE")
else:
    with zipfile.ZipFile(args[-1]) as plate:
        model = plate.read("3D/3dmodel.model").decode()
    names = [part.split('name="')[1].split('"')[0] for part in model.split("<object ")[1:]]
    names = names[int(os.environ.get("FAKE_DROPS", "0")):]
    Path(given("-o")).write_text("".join(
        [";TYPE:Custom\\nG1 X-5 Y-5 E5\\n",
         ";LAYER_CHANGE\\n;Z:%s\\n;TYPE:Perimeter\\n" % os.environ.get("FAKE_TOP", "5"),
         "G1 X%s E1\\n" % os.environ.get("FAKE_AT", "10 Y10")] +
        ["; printing object %s id:%d copy 0\\n" % (name, at) for at, name in enumerate(names)] +
        ["; total filament used [g] = 4.20\\n",
         "; estimated printing time (normal mode) = 1h 0m 30s\\n"] +
        ["; %s = %s\\n" % one for one in said.items()]), encoding="utf-8")
if warned := os.environ.get("FAKE_WARNS"):
    print("print warning: Detected print stability issues:\\n\\n" + warned.replace("NAME", names[0])
          + "\\nLoose extrusions\\n90 => Exporting")
"""


def install_prusa(folder):
    """The same of PrusaSlicer."""
    profiles = Path(folder, "share/PrusaSlicer/profiles")
    profiles.mkdir(parents=True)
    Path(profiles, "Toy.ini").write_text(VENDOR, encoding="utf-8")
    program = Path(folder, "bin", "prusa-slicer")
    program.parent.mkdir()
    program.write_text(PRUSA.format(python=sys.executable), encoding="utf-8")
    program.chmod(0o755)
    return program
