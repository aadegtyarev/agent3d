"""The strength check of one body: known answers, the answer and its refusals.

What computes needs the optional extra of the strength check and is skipped
without it.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from agent3d.project import open_project, read
from agent3d.scene import Body, Instance, Joint, Load, Scene

ROOT = Path(__file__).resolve().parents[1]
beam = open_project(ROOT / "examples/beam")
beam_scene = read(beam)[0]

try:
    from agent3d.strength import core
except ImportError:
    core = None

NEEDS_FEM = unittest.skipUnless(core, "the strength extra is not installed")

try:
    from agent3d import cad
except ImportError:
    cad = None

E, NU = 2000.0, 0.35
PLASTIC = Body(material_data={"force": {"youngs_mpa": E, "poisson": NU}})


def bar(key, x0, x1, z0=0.0, z1=None, width=10.0, body=PLASTIC):
    return Instance(key, (x0, x1, 0.0, width, z0, z0 + 10.0 if z1 is None else z1), body=body)


def face(body, axis, point):
    """A support that holds one planar end face: a huge ball that touches it."""
    centre = list(point)
    centre[axis] -= 1e5
    return Joint(body, kind="support", at=(tuple(centre), 1e5 + 0.01))


def end_load(on, centre, force, **declared):
    """A force over the whole end face across x."""
    window = {"axis": (1, 0, 0), "centre": centre, "r_mm": (0.0, 40.0),
              "along_mm": (-0.01, 0.01)}
    return Load("c", on, (centre, 1.0), force, window=window, **declared)


def scene(bodies, joints, loads, limit=30.0):
    return Scene(model="test", instances=tuple(bodies), joints=tuple(joints),
                 loads=tuple(loads), limits={"c": (limit, ())})


def computed(sce, body, size_mm=5.0):
    """The answer about a body, and what the calculation found about all."""
    found, real = {}, core.compute

    def keep(job):
        out = real(job)
        found.update(out.get("results", {}))
        return out

    with mock.patch.object(core, "compute", keep):
        answer = core.check(sce, "c", body, size_mm)
    return answer, found


def in_worker(code):
    """An answer computed with a changed constant of the calculation process."""
    script = ("import sys, pickle, ngsolve\n"
              "from agent3d.strength import core, ngsolve_adapter as worker\n" + code)
    done = subprocess.run([sys.executable, "-c", script], cwd=ROOT,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


@NEEDS_FEM
class BarTest(unittest.TestCase):
    """A bar 100 x 10 x 10 held by one end face: the textbook answers."""

    def check(self, force, held=None, **declared):
        held = held or face("bar", 0, (0.0, 5.0, 5.0))
        sce = scene([bar("bar", 0.0, 100.0)], [held],
                    [end_load("bar", (100.0, 5.0, 5.0), force, **declared)], limit=12.0)
        return computed(sce, "bar", 4.0)

    def test_tension_is_the_force_over_the_area(self):
        with mock.patch.object(core, "NOMINAL_MM", 16.0):
            answer, found = self.check((100.0, 0.0, 0.0))
        self.assertAlmostEqual(answer["nominal_mpa"], 1.0, delta=0.02)
        self.assertEqual(answer["nominal_margin_mm"], 16.0)
        self.assertAlmostEqual(found["bar"]["displacement_mm"], 100.0 / E, delta=0.001)
        self.assertEqual(answer["joints"][0]["force_n"], [-100.0, 0.0, 0.0])
        # the grip concentrates: the peak is there, above the far field
        self.assertLess(answer["at"][0], 10.0)
        self.assertEqual(answer["status"], "within_limit")

    def test_bending_is_that_of_the_beam(self):
        answer, found = self.check((0.0, 0.0, -20.0))
        inertia, shear = 10.0 ** 4 / 12, E / 2 / (1 + NU)
        sag = 20 * 100 ** 3 / (3 * E * inertia) + 20 * 100 / (5 / 6 * shear * 100)
        self.assertAlmostEqual(found["bar"]["displacement_mm"], sag, delta=0.02 * sag)
        stress = 6 * 20 * 100 / 10 ** 3
        self.assertAlmostEqual(answer["nominal_mpa"], stress, delta=0.1 * stress)
        self.assertGreater(answer["max_principal_mpa"], answer["nominal_mpa"])
        self.assertEqual(answer["status"], "exceeded")

    def test_a_declared_moment_reaches_the_support(self):
        disc = Joint("bar", kind="support", at=((0.0, 5.0, 5.0), 5.0))
        answer, _ = self.check((10.0, 0.0, 0.0), disc, moment_n_mm=(30.0, -200.0, 50.0))
        support = answer["joints"][0]
        for got, want in zip(support["force_n"] + support["moment_n_mm"],
                             [-10.0, 0.0, 0.0, -30.0, 200.0, -50.0]):
            self.assertAlmostEqual(got, want, delta=0.005 * max(1.0, abs(want)))
        self.assertEqual(answer["moment_n_mm"], [30.0, -200.0, 50.0])
        self.assertIn("window", answer)


@NEEDS_FEM
@unittest.skipUnless(cad, "the cad extra (build123d) is not installed")
class HoleTest(unittest.TestCase):

    def test_a_plate_with_a_hole_concentrates_as_the_handbook_says(self):
        shape = cad.box(0, 100, 0, 40, 0, 3) - cad.cad.Pos(50, 20, 1.5) * cad.cad.Cylinder(5, 3)
        plate = cad.solid("plate", shape, PLASTIC)
        sce = scene([plate], [face("plate", 0, (0.0, 20.0, 1.5))],
                    [end_load("plate", (100.0, 20.0, 1.5), (120.0, 0.0, 0.0))])
        answer = core.check(sce, "c", "plate", 2.5)
        # Peterson, d/W = 0.25: 2.42 on the net section of 1 MPa gross
        self.assertAlmostEqual(answer["max_principal_mpa"], 2.42 / 0.75, delta=0.2)  # read at the rim of the hole
        self.assertAlmostEqual(answer["at"][0], 50.0, delta=1.5)


@NEEDS_FEM
class AnswerTest(unittest.TestCase):

    def test_the_answer_repeats_the_conditions_of_the_calculation(self):
        answer = core.check(beam_scene, "steady", "beam", size_mm=6.0)
        self.assertEqual(set(answer), {"model", "state", "case", "body", "joint",
                                       "limit_mpa", "mesh_mm", "status",
                                       "source", "joints", "max_principal_mpa", "at",
                                       "nominal_mpa", "nominal_margin_mm", "note"})
        self.assertEqual([answer[key] for key in ("model", "state", "case", "body", "joint",
                                                  "limit_mpa", "mesh_mm")],
                         ["beam", "loaded", "steady", "beam", "support", 12.0, 6.0])
        self.assertEqual(answer["source"], beam.LOADS[0].source)

    def test_what_the_scene_does_not_say_is_unknown(self):
        body = bar("body", 0.0, 10.0)
        support = Joint("body", kind="support", at=((0.0, 5.0, 5.0), 8.0))
        load = Load("c", "body", ((10.0, 5.0, 5.0), 8.0), (0.0, 0.0, -10.0))
        whole = scene([body], [support], [load])
        for what, edited, word in (
                ("material", replace(whole, instances=(
                    replace(body, body=Body(material="unobtainium")),)), "material"),
                ("limit", replace(whole, limits={}), "limit"),
                ("support", replace(whole, joints=()), "joint"),
                ("point", replace(whole, joints=(replace(support, at=None),)), "point")):
            with self.subTest(what):
                answer = core.check(edited, "c", "body")
                self.assertEqual(answer["status"], "unknown")
                self.assertIn(word, answer["reason"])
                self.assertNotIn("nominal_mpa", answer)

    def test_a_support_in_the_air_and_two_loads_are_refused(self):
        sce = scene([bar("beam", 0.0, 100.0)],
                    [Joint("beam", kind="support", at=((-50.0, 5.0, 5.0), 8.0))],
                    [end_load("beam", (100.0, 5.0, 5.0), (0.0, 0.0, -5.0))])
        with self.assertRaisesRegex(ValueError, "support .* holds no face"):
            core.check(sce, "c", "beam", 5.0)
        with self.assertRaisesRegex(ValueError, "2 loads"):
            core.check(replace(sce, loads=sce.loads * 2), "c", "beam")


@NEEDS_FEM
class FailureTest(unittest.TestCase):
    """No mesh or no convergence is `unknown` with a reason."""

    JOB = ("from tests.test_strength import beam_scene\n"
           "real = core.compute\n"
           "def patched(job):\n"
           "    import tempfile\n"
           "    for n, part in enumerate(job['bodies'].values()):\n"
           "        part['source'] = part.pop('instance').bounds\n"
           "    try:\n"
           "        return worker.calculate(job, tempfile.mkdtemp())\n"
           "    except worker.Unsettled as why:\n"
           "        return dict(unknown=str(why), by_chance=why.by_chance)\n"
           "worker.ng.SetNumThreads(1)\n"
           "core.compute = patched\n"
           "print(core.check(beam_scene, 'pull', 'beam', 6.0)['reason'])\n")

    def test_a_mesher_that_does_not_finish_is_named(self):
        out = in_worker("worker.MESH_SECONDS = 0\n" + self.JOB)
        self.assertIn("no mesh of beam: setting 1: no mesh in 0 s", out)

    def test_a_solve_that_does_not_converge_is_named(self):
        out = in_worker("worker.np.isfinite = lambda value: False\n" + self.JOB)
        self.assertIn("did not converge", out)


class CommandLineTest(unittest.TestCase):
    """What the command says when it cannot answer: JSON and an exit code."""

    def run_cli(self, *args, without=()):
        code = (f"import sys; sys.modules.update(dict.fromkeys({without!r})); "
                "from agent3d.cli import main; "
                "sys.exit(main(['strength', *sys.argv[1:]]))")
        done = subprocess.run([sys.executable, "-c", code, *args],
                              capture_output=True, text=True, cwd=ROOT)
        return done.returncode, json.loads(done.stdout or "null"), done.stderr

    def test_without_the_extra_the_list_works_and_a_check_names_it(self):
        without = ("numpy", "ngsolve")
        code, out, err = self.run_cli("--project", "examples/beam", "--list", without=without)
        self.assertEqual((code, out["model"]), (0, "beam"), err)
        code, out, err = self.run_cli("--project", "examples/beam", "--case", "steady",
                                      "--body", "beam", without=without)
        self.assertEqual((code, out["status"]), (2, "invalid_request"), err)
        self.assertIn("[strength]", out["reason"])

    @NEEDS_FEM
    def test_the_answer_alone_is_on_the_standard_output(self):
        code, out, err = self.run_cli("--project", "examples/beam", "--case", "pull",
                                      "--body", "beam", "--mesh-mm", "6")
        self.assertEqual((code, out["status"]), (0, "within_limit"), err)
        self.assertIn("unknowns", err)

    @NEEDS_FEM
    def test_an_unknown_body_is_not_found(self):
        code, out, _ = self.run_cli("--project", "examples/beam", "--case", "steady",
                                    "--body", "ghost")
        self.assertEqual((code, out["status"]), (1, "not_found"))

    def test_a_folder_without_checks_is_an_invalid_request(self):
        code, out, _ = self.run_cli("--list")
        self.assertEqual((code, out["status"]), (2, "invalid_request"))
        self.assertIn("model3d.py", out["reason"])


class DependenciesTest(unittest.TestCase):
    """The assembly check must not pull the heavy libraries of the strength."""

    def run_python(self, code):
        result = subprocess.run([sys.executable, "-c", "import sys; " + code],
                                capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_what_a_project_imports_is_light(self):
        self.run_python("from agent3d import Scene, Operation; "
                        "heavy = {'build123d', 'ngsolve', 'netgen', 'numpy'} & set(sys.modules); "
                        "assert not heavy, heavy")

    def test_the_assembly_check_does_not_import_the_fem_libraries(self):
        self.run_python("import agent3d.cli; assert 'ngsolve' not in sys.modules")

    @NEEDS_FEM
    def test_the_solver_and_the_cad_kernel_are_not_in_this_process(self):
        self.run_python("import agent3d.strength.core; "
                        "heavy = {'build123d', 'ngsolve', 'netgen'} & set(sys.modules); "
                        "assert not heavy, heavy")


if __name__ == "__main__":
    unittest.main()
