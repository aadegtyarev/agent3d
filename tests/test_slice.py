"""`agent3d slice` against a stand-in program; with Bambu Studio where it is."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from agent3d.answer import Refusal
from agent3d.printing import bambuslice, prusaslice, sliced
from tests.slicer_fixture import MODEL, VENDOR, install, install_prusa

ROOT = Path(__file__).resolve().parents[1]


class Sliced(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.program = install(self.folder / "studio")
        self.prusa = install_prusa(self.folder / "prusa")
        self.model(MODEL.format())

    def model(self, text):
        (self.folder / "model3d.py").write_text(text, encoding="utf-8")

    def run_slice(self, *options, **env):
        run = subprocess.run(
            [sys.executable, "-m", "agent3d.cli", "slice", "--project", str(self.folder),
             "--out", str(self.folder / "out"), *options], capture_output=True, encoding="utf-8",
            cwd=ROOT, env={**os.environ, bambuslice.ENV: str(self.program),
                           prusaslice.ENV: str(self.prusa), **env})
        return run.returncode, json.loads(run.stdout)

    def test_a_file_per_plate_that_a_later_run_replaces(self):
        for _ in range(2):
            code, out = self.run_slice(FAKE_WARNS="It seems object NAME has floating regions.")
            self.assertEqual(code, 0, out)
        self.assertEqual(out["summary"], {"at_risk": 1})
        self.assertEqual(out["problems"][0]["bodies"], ["крышка"])
        row, = out["files"]
        self.assertEqual((row["time_min"], row["grams"], row["layers"]), (10.0, 4.2, 7))
        self.assertGreater(row["estimated_g"], 0)
        with zipfile.ZipFile(row["file"]) as made:
            self.assertIn(b'value="T1"', made.read("Metadata/slice_info.config"))
        self.assertEqual(sorted(p.name for p in (self.folder / "out").iterdir()),
                         ["agent3d-sliced.txt", "petg-1.gcode.3mf", "plates"])

    def test_a_warned_body_gets_the_places_printing_finds_for_it(self):
        warns = "It seems object NAME has floating regions."
        _, out = self.run_slice(FAKE_WARNS=warns)
        self.assertIn("printing finds no unsupported place", out["problems"][0]["places"]["крышка"])
        self.model(MODEL.format().replace(
            "cad.box(i * 30, i * 30 + 20, 0, 20, 0, 5)",
            "cad.box(i * 30, i * 30 + 10, 0, 20, 0, 5) + cad.box(i * 30, i * 30 + 20, 0, 20, 3, 5)"))
        _, out = self.run_slice(FAKE_WARNS=warns)
        found = subprocess.run(
            [sys.executable, "-m", "agent3d.cli", "printing", "--project", str(self.folder), "--json"],
            capture_output=True, encoding="utf-8", cwd=ROOT)
        rows = [r for r in json.loads(found.stdout)["problems"]
                if r["body"] == "крышка" and r["kind"] == "overhang"]
        self.assertTrue(rows)
        said = out["problems"][0]["places"]["крышка"]
        self.assertIn(f"overhang {rows[0]['value_mm']:g} mm at "
                      f"{', '.join(f'{v:g}' for v in rows[0]['at'])}", said)

    def test_what_is_wrong_is_refused_by_name(self):
        text = MODEL.format()
        for old, new, said in (
                ('profile="Toy 0.4"', 'profile="Toy 04"', "nearest: ['Toy 0.4'"),
                ('"PETG toy"', '"PETG far"', "for 'Toy 0.4'; nearest: ['PETG toy']"),
                ('{"petg":', '{"pla":', "no filament for material ['petg']"),
                ("(100, 100, 100)", "(90, 100, 100)", "bed_mm is (90.0, 100.0, 100.0)"),
                (', filaments={"petg": "PETG toy"}', "", "declare the printer")):
            with self.subTest(new):
                self.model(text.replace(old, new))
                code, out = self.run_slice()
                self.assertEqual(code, 2, out)
                self.assertIn(said, out["reason"])
        self.model(text)
        self.assertIn("is not found", self.run_slice(**{bambuslice.ENV: "nothing"})[1]["reason"])

    def test_the_excluded_corner_stays_empty(self):
        machine = self.folder / "studio/resources/profiles/BBL/machine/1.json"
        data = json.loads(machine.read_text())
        machine.write_text(json.dumps(dict(data, bed_exclude_area=["0x0", "18x0", "18x28"])))
        code, out = self.run_slice()
        self.assertEqual(code, 0, out)
        with zipfile.ZipFile(self.folder / "out/plates/petg-1.3mf") as plate:
            items = re.findall(r'<item [^>]*transform="([^"]+)"',
                               plate.read("3D/3dmodel.model").decode())
        self.assertEqual(min(float(one.split()[9]) for one in items), 23.0)

    def test_a_part_larger_than_the_bed_and_a_refused_run(self):
        self.assertEqual(self.run_slice()[0], 0)
        self.model(MODEL.format().replace("i * 30 + 20", "i * 30 + 120"))
        code, out = self.run_slice()
        self.assertEqual(code, 2, out)
        self.assertIn("larger than", out["reason"])
        self.assertIn("крышка", out["reason"])
        self.assertEqual(list((self.folder / "out").glob("*.gcode.3mf")), [])

    def test_what_printing_finds_is_not_clear(self):
        self.model(MODEL.format().replace(
            "cad.box(i * 30, i * 30 + 20, 0, 20, 0, 5)",
            "cad.box(i * 30, i * 30 + 20, 0, 20, 0, 2) + "
            "cad.box(i * 30 + 5, i * 30 + 5.3, 0, 20, 2, 5)").replace(
            "filaments=", "wall_mm=0.15, filaments="))
        code, out = self.run_slice()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["summary"], {"at_risk": 1})
        self.assertIn("lost_wall", out["problems"][0]["what"])
        self.assertIn("ends at 2 mm", self.run_slice(FAKE_TOP="2")[1]["reason"])

    def test_old_versions_go_and_a_broken_image_is_said(self):
        old = self.folder / "cache/agent3d/bambu-studio-1-2"
        other = self.folder / "cache/agent3d/bambu-studio-mine-keep"
        for folder in (old, other):
            folder.mkdir(parents=True)
        image = self.folder / "Studio.AppImage"
        image.write_text("#!/bin/sh\nmkdir squashfs-root\n")
        image.chmod(0o755)
        with mock.patch.dict(os.environ, XDG_CACHE_HOME=str(self.folder / "cache")):
            bambuslice._unpacked(image)
            self.assertEqual((old.exists(), other.exists()), (False, True))
            image.write_text("#!/bin/sh\necho broken >&2; exit 1\n")
            with self.assertRaisesRegex(Refusal, "cannot be unpacked.*broken"):
                bambuslice._unpacked(image)

    def test_an_app_image_is_unpacked_once(self):
        image = self.folder / "Studio.AppImage"
        image.write_text("#!/bin/sh\nmkdir -p squashfs-root && echo x >> " +
                         f"{self.folder}/times\n")
        image.chmod(0o755)
        with mock.patch.dict(os.environ, XDG_CACHE_HOME=str(self.folder / "cache")):
            first, second = bambuslice._unpacked(image), bambuslice._unpacked(image)
        self.assertEqual((first, first.name), (second, "AppRun"))
        self.assertEqual((self.folder / "times").read_text(), "x\n")


PRINTERS = """PRINTERS = {
    "toy": Printer(bed_mm=(100, 100, 100), profile="Toy Prusa", filaments={"petg": "PETG toy"}),
    "binary": Printer(bed_mm=(100, 100, 100), profile="Toy Binary", filaments={"petg": "PETG toy"}),
    "file": Printer(bed_mm=(100, 100, 100), profile="old.ini", filaments={"petg": "PETG old"}),
    "far": Printer(bed_mm=(256, 256, 256), profile="Toy 0.4", filaments={"petg": "PETG toy"})}
"""
EXPORTED = """# generated by PrusaSlicer
bed_shape = 0x0,100x0,100x100,0x100
filament_settings_id = "PETG old"
max_print_height = 100
nozzle_diameter = 0.4
printer_settings_id = Mine
print_settings_id = normal
gcode_flavor = marlin2
start_gcode = G28 ; mine
temperature = 235
"""
FILAMENT = EXPORTED.replace('"PETG old"', '"PLA own"').replace("= 0.4", "= 0.6").replace(
    "G28 ; mine", "G29 ; another printer").replace("235", "215")


class Prusa(Sliced.__base__):
    setUp, model, run_slice = Sliced.setUp, Sliced.model, Sliced.run_slice

    def printers(self):
        text = MODEL.format()
        start = text.index("PRINTER = ")
        self.model(text[:start] + PRINTERS + text[text.index("\n\ndef load", start):])
        (self.folder / "old.ini").write_text(EXPORTED, encoding="utf-8")

    def made(self):
        return sorted(p.name for p in (self.folder / "out").iterdir() if p.is_file())

    def test_by_name_from_a_file_and_binary(self):
        self.printers()
        code, out = self.run_slice(FAKE_WARNS="NAME")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["slicer"], out["summary"]), ("PrusaSlicer", {"at_risk": 1}))
        self.assertEqual(out["problems"][0]["bodies"], ["крышка"])
        row, = out["files"]
        self.assertEqual((row["time_min"], row["grams"], row["layers"]), (60.5, 4.2, 1))
        self.assertEqual(self.made(), ["agent3d-sliced.txt", "petg-1.gcode"])
        code, out = self.run_slice("--printer", "binary")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.made(), ["agent3d-sliced.txt", "petg-1.bgcode"])
        self.assertEqual((self.folder / "out/petg-1.bgcode").read_bytes(), b"GCDE")
        code, out = self.run_slice("--printer", "file")
        self.assertEqual((code, out.get("summary")), (0, {"clear": 1}), out)

    def test_what_is_wrong_is_refused_and_nothing_stays(self):
        self.printers()
        self.assertEqual(self.run_slice()[0], 0)
        for env, said in ((dict(FAKE_DROPS="1"), "bodies"), (dict(FAKE_TOP="2"), "ends at 2 mm"),
                          (dict(FAKE_SAYS='{"printer_settings_id": "other"}'), "is 'other'")):
            code, out = self.run_slice(**env)
            self.assertEqual(code, 2, out)
            self.assertIn(said, out["reason"])
            self.assertEqual(self.made(), [])
        self.assertIn("PRINTERS of model3d.py has", self.run_slice("--printer", "no")[1]["reason"])
        text = (self.folder / "model3d.py").read_text(encoding="utf-8")
        for old, new, said in (
                ('"Toy Prusa"', '"Toy Prussia"', "nearest: ['Toy Prusa'"),
                ('"PETG toy"}),\n    "binary"', '"PETG far"}),\n    "binary"', "['PETG toy']"),
                ('"Toy Prusa"', '"Toy Prusa", process="coarse"', "nearest: []"),
                ('"Toy Prusa"', '"Toy Prusa", slicer="cura"', "no slicer 'cura'")):
            with self.subTest(new):
                self.model(text.replace(old, new, 1))
                code, out = self.run_slice()
                self.assertEqual(code, 2, out)
                self.assertIn(said, out["reason"])

    def test_a_name_both_programs_have_is_not_guessed(self):
        (self.folder / "prusa/share/PrusaSlicer/profiles/Toy.ini").write_text(
            VENDOR.replace("[printer:Toy Prusa]", "[printer:Toy 0.4]\ninherits = *base*\n"
                           "default_print_profile = fine\n\n[printer:Toy Prusa]"), encoding="utf-8")
        self.assertIn("both slicers", self.run_slice()[1]["reason"])
        for slicer, name in (("prusaslicer", "PrusaSlicer"), ("bambu-studio", "Bambu Studio")):
            self.model(MODEL.format().replace("filaments=", f'slicer="{slicer}", filaments='))
            code, out = self.run_slice()
            self.assertEqual((code, out.get("slicer")), (0, name), out)


    def used(self, **env):
        """The settings in the G-code of the printer of the exported file."""
        code, out = self.run_slice("--printer", "file", **env)
        self.assertEqual(code, 0, out)
        return out, sliced.settings((self.folder / "out/petg-1.gcode").read_text(encoding="utf-8"))

    def change(self, old, new, file="model3d.py"):
        path = self.folder / file
        path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")

    def test_only_the_filament_is_taken_of_a_filament_file(self):
        self.printers()
        (self.folder / "pla.ini").write_text(FILAMENT, encoding="utf-8-sig")
        self.change('{"petg": "PETG old"}', '{"petg": "pla.ini"}')
        _, says = self.used()
        self.assertEqual((says["filament_settings_id"], says["temperature"]), ("PLA own", "215"))
        self.assertEqual((says["nozzle_diameter"], says["start_gcode"]), ("0.4", "G28 ; mine"))

    def test_one_part_at_a_time_is_off_and_said(self):
        self.printers()
        self.change("print_settings_id", "complete_objects = 1\nprint_settings_id", "old.ini")
        out, says = self.used()
        self.assertEqual(says["complete_objects"], "0")
        self.assertIn("complete_objects", out["note"])
        self.assertEqual((out["printer"], out["profile"]), ("file", "old.ini"))

    def test_a_lone_body_without_settings_keeps_its_name(self):
        self.printers()
        self.change(", print_settings=PrintSettings()", "")
        self.change('enumerate(("крышка", "base"))', 'enumerate(("крышка",))')
        self.change('installed=("крышка", "base")', 'installed=("крышка",)')
        self.assertEqual(self.run_slice()[0], 0)
        with zipfile.ZipFile(self.folder / "out/plates/petg-1.3mf") as plate:
            self.assertIn("крышка", plate.read("Metadata/Slic3r_PE_model.config").decode())
            self.assertEqual(plate.read("3D/3dmodel.model").count(b"<object "), 1)  # lone

    def test_what_a_file_or_the_bed_does_not_allow(self):
        self.printers()
        self.used()
        for env, said in ((dict(FAKE_AT="101 Y10"), "outside the bed"),
                          (dict(FAKE_SAYS='{"start_gcode": "G29"}'), "start_gcode is 'G29'")):
            code, out = self.run_slice("--printer", "file", **env)
            self.assertEqual(code, 2, out)
            self.assertIn(said, out["reason"])
            self.assertEqual(self.made(), [])
        for old, new, said in (
                ("print_settings_id", "post_process = /x.sh\nprint_settings_id", "never runs"),
                ("bed_shape", "no_shape", "has no ['bed_shape']"),
                ("bed_shape", "[print:a]\nbed_shape", "config bundle")):
            with self.subTest(said):
                (self.folder / "old.ini").write_text(EXPORTED.replace(old, new), encoding="utf-8")
                code, out = self.run_slice("--printer", "file")
                self.assertEqual(code, 2, out)
                self.assertIn(said, out["reason"])

    def test_a_refusal_leaves_no_old_file_of_this_printer(self):
        self.printers()
        self.used()
        self.assertEqual(self.run_slice("--printer", "no")[0], 2)
        self.assertEqual(self.made(), ["agent3d-sliced.txt", "petg-1.gcode"])
        self.assertNotEqual(self.run_slice("--body", "nothing")[0], 0)
        self.assertEqual(self.made(), [])


@unittest.skipUnless(shutil.which(os.environ.get(prusaslice.ENV) or "prusa-slicer"),
                     "PrusaSlicer is not installed")
class InstalledPrusa(unittest.TestCase):
    def test_bodies_keep_their_settings(self):
        from agent3d import PrintSettings, Printer, cad
        from agent3d.printing import orient, threemf
        printer = Printer(bed_mm=(225, 225, 250), profile="Creality Ender-3 (0.4 mm nozzle)",
                          filaments={"petg": "Generic PETG @CREALITY"})
        if printer.profile not in prusaslice.printers():
            self.skipTest(f"no profile {printer.profile}")
        items = []
        for name, layer in (("a", 0.2), ("b", 0.1)):
            mesh = orient.mesh(cad.solid(name, cad.box(0, 10, 0, 10, 0, 2)))[0].to_mesh64()
            items.append(dict(name=name, vertices=mesh.vert_properties[:, :3], faces=mesh.tri_verts,
                              material="petg", color="#808080", count=1,
                              settings=PrintSettings(layer_mm=layer)))
        ready = prusaslice.prepare(printer, {"petg"}, ROOT)
        with tempfile.TemporaryDirectory() as folder:
            plate, made = Path(folder, "petg-1.3mf"), Path(folder, "a.gcode")
            threemf.write(plate, items, (225, 225, 250), places=[(10, 10), (30, 10)], plate=True)
            done = ready["slice"](plate, "petg", {"a": 1, "b": 1}, made, ("a", 2.0))
            gcode = made.read_text(encoding="utf-8")
        self.assertEqual(done["layers"], 19)  # the first of 0.2, then b by 0.1
        self.assertIn("; start_gcode = ", gcode)

    def test_a_lone_body_a_filament_file_and_the_edge_of_the_bed(self):
        from agent3d import Printer, cad
        from agent3d.printing import orient, threemf
        by_name = Printer(bed_mm=(225, 225, 250), profile="Creality Ender-3 (0.4 mm nozzle)",
                          filaments={"petg": "Generic PETG @CREALITY"})
        if by_name.profile not in prusaslice.printers():
            self.skipTest(f"no profile {by_name.profile}")
        configs = prusaslice._from_vendor(by_name, {"petg"}, prusaslice.find())
        mesh = orient.mesh(cad.solid("крышка", cad.box(0, 10, 0, 10, 0, 1)))[0].to_mesh64()
        item = dict(name="крышка", vertices=mesh.vert_properties[:, :3], faces=mesh.tri_verts,
                    material="petg", color="#808080", count=1, settings=None)

        def write(plate, count, places):
            threemf.write(plate, [dict(item, count=count)], (225, 225, 250), places, plate=True,
                          named=True)
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            for name, more in (("old.ini", {}), ("pla.ini", {"nozzle_diameter": "0.6",
                                                             "filament_settings_id": "own"})):
                (home / name).write_text("".join(
                    f"{k} = {v}\n" for k, v in {**configs["petg"], **more}.items()), "utf-8-sig")
            printer = Printer(bed_mm=(225, 225, 250), profile="old.ini",
                              filaments={"petg": "pla.ini"})
            ready = prusaslice.prepare(printer, {"petg"}, home)
            plate, made = home / "petg-1.3mf", home / "a.gcode"
            write(plate, 1, [(20, 20)])
            ready["slice"](plate, "petg", {"крышка": 1}, made, ("крышка", 1.0))
            self.assertIn("; nozzle_diameter = 0.4", made.read_text(encoding="utf-8"))
            write(plate, 3, [(20, 20), (40, 20), (60, 20)])
            ready["slice"](plate, "petg", {"крышка": 3}, made, ("крышка", 1.0))
            write(plate, 1, [(4, 20)])
            with self.assertRaisesRegex(Refusal, "outside the bed"):
                ready["slice"](plate, "petg", {"крышка": 1}, made, ("крышка", 1.0))


@unittest.skipUnless(shutil.which(os.environ.get(bambuslice.ENV) or "bambu-studio"),
                     "Bambu Studio is not installed")
class Installed(unittest.TestCase):
    """The trap that made the command: a profile file as it lies."""

    def test_a_profile_without_what_it_inherits_is_caught(self):
        from agent3d import PrintSettings, cad
        from agent3d.printing import orient, threemf
        program, root = bambuslice.find()
        printer = "Bambu Lab P2S 0.4 nozzle"
        if printer not in bambuslice._index(root / "machine"):
            self.skipTest(f"no profile {printer}")
        whole = dict(
            machine=bambuslice.profile(root, "machine", printer, "profile"),
            process=bambuslice.profile(root, "process", "0.20mm Standard @BBL P2S", "process"),
            filament=bambuslice.profile(root, "filament", "Generic PETG @BBL P2S", "filaments"))
        files = {kind: bambuslice._index(root / kind)[one["name"]] for kind, one in whole.items()}
        mesh = orient.mesh(cad.solid("a", cad.box(0, 10, 0, 10, 0, 2)))[0].to_mesh64()
        item = dict(name="a", vertices=mesh.vert_properties[:, :3], faces=mesh.tri_verts,
                    material="petg", color="#808080", count=1, settings=PrintSettings())
        with tempfile.TemporaryDirectory() as folder:
            plate = Path(folder, "petg-1.3mf")
            threemf.write(plate, [item], (256, 256, 256), places=[(100, 100)], plate=True)
            made = Path(folder, "a.gcode.3mf")
            row = bambuslice.slice_one(program, whole, "Textured PEI Plate", "N7", plate, {"a": 1},
                                    made, ("a", 2.0))
            self.assertEqual(row["layers"], 10)
            # The same names, each file as it lies: the program ends well all the same.
            for kind, one in files.items():
                Path(folder, f"{kind}.json").write_text(json.dumps(one), encoding="utf-8")
            code, said = sliced.run(
                [program, "--load-settings", "machine.json;process.json", "--load-filaments",
                 "filament.json", "--arrange", "0", "--slice", "0", "--export-3mf",
                 "raw.gcode.3mf", "--outputdir", folder, plate], folder)
            self.assertEqual(code, 0, said)
            with self.assertRaisesRegex(Refusal, "printable_area"):
                bambuslice._checked(Path(folder, "raw.gcode.3mf"), whole, {"a": 1},
                                    ("a", 2.0))


if __name__ == "__main__":
    unittest.main()
