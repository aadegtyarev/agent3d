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
                  os.environ.get("FAKE_TOP", "5") + "\\n" +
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
