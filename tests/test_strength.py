"""The strength check: the physics, the answer and the boundaries.

The tests of the physics need gmsh and scikit-fem; they are skipped when
those are not installed, because they belong to the optional extra of the
strength check and not to the assembly check.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import unittest
from pathlib import Path
from types import SimpleNamespace

try:
    import numpy  # noqa: F401  the strength utility cannot be imported without it
except ImportError:
    raise unittest.SkipTest("the strength extra is not installed")

from model_assembly_checker.answer import Refusal
from model_assembly_checker.project import open_project
from model_assembly_checker.scene import Body, Instance, Joint, Load, Scene, State

beam = open_project(Path(__file__).resolve().parents[1] / "examples/beam")

try:
    import gmsh  # noqa: F401
    import skfem  # noqa: F401
    FEM = True
except ImportError:
    FEM = False

try:
    import pyamg  # noqa: F401
    PYAMG = True
except ImportError:
    PYAMG = False

E = 2000.0
NU = 0.38
LENGTH = 200.0
WIDTH = 10.0
HEIGHT = 10.0


@unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
class TractionSpreadTest(unittest.TestCase):
    """The rigid spread of a load: the assembled tractions carry exactly the
    force and the moment the scene declared, over the spot or the window."""

    def setUp(self):
        import numpy as np
        from skfem import Basis, ElementTetP2, ElementVector, MeshTet
        from model_assembly_checker.strength import fem
        self.np = np
        self.fem = fem
        points, tets = fem.mesh(box=(0, 0, 0, 20.0, 20.0, 20.0), size_mm=5.0)
        self.mesh = MeshTet(points.T, tets.T)
        self.basis = Basis(self.mesh, ElementVector(ElementTetP2()))

    def resultants(self, rhs, at):
        """The force and the moment about at, read on the six rigid modes.

        A load vector b does the work b·u on a displacement u; on a rigid
        motion that work is u·(the resultant force) or w·(the resultant
        moment about the origin), so the modes read the resultants off the
        assembled vector without repeating the spread's own arithmetic.
        """
        work = self.fem._rigid_modes(self.basis).T @ rhs
        return work[:3], work[3:] - self.np.cross(at, work[:3])

    def test_a_bare_force_over_the_spot_carries_no_moment(self):
        load = ((20.0, 10.0, 10.0), 6.0, (10.0, 0.0, 0.0))
        rhs = self.fem._traction(self.mesh, self.basis, load)
        force, moment = self.resultants(rhs, self.np.array(load[0], float))
        self.assertTrue(self.np.allclose(force, [10.0, 0.0, 0.0], atol=1e-8))
        self.assertTrue(self.np.allclose(moment, 0.0, atol=1e-6))

    def test_the_tractions_carry_the_declared_moment(self):
        load = ((20.0, 10.0, 10.0), 6.0, (10.0, 0.0, 0.0))
        declared = (0.0, -20.0, 30.0)
        rhs = self.fem._traction(self.mesh, self.basis, load,
                                 moment_n_mm=declared)
        force, moment = self.resultants(rhs, self.np.array(load[0], float))
        self.assertTrue(self.np.allclose(force, [10.0, 0.0, 0.0], atol=1e-8))
        self.assertTrue(self.np.allclose(moment, declared, atol=1e-6))

    def test_the_tractions_of_a_window_carry_the_force_and_the_moment(self):
        window = {"axis": (0.0, 0.0, 1.0), "centre": (10.0, 10.0, 0.0),
                  "r_mm": (9.0, 11.0), "along_mm": (5.0, 15.0)}
        load = ((10.0, 10.0, 10.0), 6.0, (0.0, -30.0, 0.0))
        declared = (5.0, 0.0, -10.0)
        rhs = self.fem._traction(self.mesh, self.basis, load,
                                 moment_n_mm=declared, window=window)
        force, moment = self.resultants(rhs, self.np.array(load[0], float))
        self.assertTrue(self.np.allclose(force, [0.0, -30.0, 0.0], atol=1e-8))
        self.assertTrue(self.np.allclose(moment, declared, atol=1e-6))

    def test_the_window_selects_exactly_the_faces_inside_the_cylinder(self):
        import numpy as np
        from skfem import MeshTet
        points, tets = self.fem.mesh(box=(0, 0, 0, 20.0, 20.0, 20.0),
                                     size_mm=5.0)
        mesh = MeshTet(points.T, tets.T)
        window = {"axis": (0.0, 0.0, 1.0), "centre": (10.0, 10.0, 0.0),
                  "r_mm": (9.0, 11.0), "along_mm": (5.0, 15.0)}
        chosen = self.fem._window_faces(mesh, window)
        # the expected set, read from the mesh on its own: the boundary faces
        # whose midpoint lies in the band of radii and the range along the axis
        faces = np.sort(np.concatenate(
            [tets[:, [0, 1, 2]], tets[:, [0, 1, 3]], tets[:, [0, 2, 3]],
             tets[:, [1, 2, 3]]], 0), 1)
        boundary = np.unique(faces, axis=0, return_counts=True)
        boundary = boundary[0][boundary[1] == 1]
        middle = points[boundary].mean(axis=1)
        d = middle - np.array([10.0, 10.0, 0.0])
        s = d @ np.array([0.0, 0.0, 1.0])
        rho = np.linalg.norm(d - np.outer(s, [0.0, 0.0, 1.0]), axis=1)
        inside = ((rho >= 9.0) & (rho <= 11.0) & (s >= 5.0) & (s <= 15.0))
        self.assertGreater(int(inside.sum()), 0)
        self.assertEqual(len(chosen), int(inside.sum()))
        got = points[mesh.facets[:, chosen]].mean(axis=0)
        want = middle[inside]
        got = got[np.lexsort((got[:, 2], got[:, 1], got[:, 0]))]
        want = want[np.lexsort((want[:, 2], want[:, 1], want[:, 0]))]
        self.assertTrue(np.allclose(got, want, atol=1e-9))


@unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
class BarUnderLoadTest(unittest.TestCase):
    """A bar of known shape under a known load: the answer is known too."""

    def setUp(self):
        from model_assembly_checker.strength import fem
        self.fem = fem
        self.points, self.tets = fem.mesh(box=(0, 0, 0, LENGTH, WIDTH, HEIGHT),
                                          size_mm=4.0)

    def test_the_bar_under_tension_carries_the_force(self):
        result = self.fem.field(
            self.points, self.tets, youngs=E, poisson=NU,
            load=((LENGTH, WIDTH / 2, HEIGHT / 2), 8.0, (100.0, 0.0, 0.0)),
            fixed=((0.0, WIDTH / 2, HEIGHT / 2), 8.0))
        middle = (result["at"][:, 0] > 90) & (result["at"][:, 0] < 110)
        self.assertTrue(middle.any())
        # 100 N over a 10 x 10 mm section: 1 MPa, and the far field carries it
        self.assertAlmostEqual(result["stress"][middle].mean(), 1.0, places=2)
        # the peak is at the grip, where the material is held
        self.assertLess(result["at"][result["stress"].argmax()][0], 20.0)

    def test_the_nominal_of_the_bar_under_tension_is_the_force_over_the_area(self):
        load = ((LENGTH, WIDTH / 2, HEIGHT / 2), 8.0, (100.0, 0.0, 0.0))
        fixed = ((0.0, WIDTH / 2, HEIGHT / 2), 8.0)
        at_margin = self.fem.stress(self.points, self.tets, youngs=E, poisson=NU,
                                    load=load, fixed=fixed)
        # at the default margin the nominal reads the ring past the rim of the
        # grip: it stays below the peak and does not claim the far field
        self.assertLess(at_margin["nominal_mpa"], at_margin["max_principal_mpa"])
        self.assertEqual(at_margin["nominal_margin_mm"], 1.0)
        self.assertIn("held boundary", at_margin["nominal_region"])
        # read far from the grip, past the ring that decays over a section
        # height: 100 N over a 10 x 10 mm section is 1 MPa, and it carries it
        far = self.fem.stress(self.points, self.tets, youngs=E, poisson=NU,
                              load=load, fixed=fixed, margin_mm=16.0)
        self.assertAlmostEqual(far["nominal_mpa"], 1.0, delta=0.05)
        self.assertEqual(far["nominal_margin_mm"], 16.0)

    def test_the_bar_under_bending_carries_the_moment(self):
        result = self.fem.stress(
            self.points, self.tets, youngs=E, poisson=NU,
            load=((LENGTH, WIDTH / 2, HEIGHT / 2), 8.0, (0.0, 0.0, -100.0)),
            fixed=((0.0, WIDTH / 2, HEIGHT / 2), 8.0))
        span = LENGTH - 8.0
        nominal = 6 * 100.0 * span / (WIDTH * HEIGHT * HEIGHT)
        # the peak is above the nominal stress of the beam: the grip concentrates
        self.assertGreater(result["max_principal_mpa"], nominal)
        self.assertLess(result["max_principal_mpa"], 4 * nominal)
        self.assertLess(result["at"][0], 20.0)

    def test_the_nominal_of_the_bar_under_bending_stays_clear_of_the_grip(self):
        result = self.fem.stress(
            self.points, self.tets, youngs=E, poisson=NU,
            load=((LENGTH, WIDTH / 2, HEIGHT / 2), 8.0, (0.0, 0.0, -100.0)),
            fixed=((0.0, WIDTH / 2, HEIGHT / 2), 8.0))
        # 6 F L / (b h^2) at the grip section: 120 MPa; the nominal, read past
        # the rim of the grip, stays near the beam value
        analytic = 6 * 100.0 * LENGTH / (WIDTH * HEIGHT * HEIGHT)
        self.assertAlmostEqual(result["nominal_mpa"], analytic,
                               delta=0.15 * analytic)
        # the peak at the rim of the grip stands clearly above the nominal
        self.assertLess(result["nominal_mpa"], 0.9 * result["max_principal_mpa"])
        self.assertEqual(result["nominal_margin_mm"], 1.0)

    def test_the_mesh_of_a_body_without_a_solid_is_its_box(self):
        from model_assembly_checker.strength import core
        instance = Instance("bar", (0.0, LENGTH, 0.0, WIDTH, 0.0, HEIGHT),
                            body=Body(material="petg"))
        points, tets = core._mesh(instance, 4.0)
        self.assertEqual(len(points), len(self.points))


class SyntheticProjectTest(unittest.TestCase):
    """The answer of the utility: the conditions, the verdict, the shape."""

    def setUp(self):
        from model_assembly_checker.strength import core
        self.core = core

    @unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
    def test_the_answer_repeats_the_conditions_of_the_calculation(self):
        answer = self.core.check(beam, "steady", "beam", size_mm=6.0)
        self.assertEqual(answer["model"], "beam")
        self.assertEqual(answer["state"], "loaded")
        self.assertEqual(answer["case"], "steady")
        self.assertEqual(answer["body"], "beam")
        self.assertEqual(answer["joint"], "support")
        self.assertEqual(answer["limit_mpa"], 12.0)
        self.assertEqual(answer["threshold"], 12.0)
        self.assertEqual(answer["mesh_mm"], 6.0)
        self.assertIn(answer["solver"], ("direct", "cg+amg"))
        self.assertIn(answer["status"], ("within_limit", "exceeded"))
        self.assertGreater(answer["max_principal_mpa"], 0.0)
        # the nominal stands next to the peak, with its margin and its region
        self.assertGreater(answer["nominal_mpa"], 0.0)
        self.assertEqual(answer["nominal_margin_mm"], 1.0)
        self.assertIn("re-entrant", answer["nominal_region"])

    @unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
    @unittest.skipUnless(PYAMG, "pyamg is not installed")
    def test_a_solve_above_the_limit_names_cg_with_the_multigrid(self):
        from unittest import mock
        from model_assembly_checker.strength import fem
        with mock.patch.object(fem, "SOLVER_DOF_LIMIT", 0):
            answer = self.core.check(beam, "pull", "beam", size_mm=6.0)
        self.assertEqual(answer["solver"], "cg+amg")
        self.assertEqual(answer["status"], "within_limit")

    @unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
    def test_without_pyamg_the_solve_falls_back_to_the_direct_one(self):
        import sys
        from unittest import mock
        from model_assembly_checker.strength import fem
        reference = self.core.check(beam, "pull", "beam", size_mm=6.0)
        self.assertEqual(reference["solver"], "direct")
        with mock.patch.object(fem, "SOLVER_DOF_LIMIT", 0), \
                mock.patch.dict(sys.modules, {"pyamg": None}):
            answer = self.core.check(beam, "pull", "beam", size_mm=6.0)
        self.assertEqual(answer["solver"], "direct")
        # the fallback peak is the direct one, on the same small fixture
        self.assertAlmostEqual(answer["max_principal_mpa"],
                               reference["max_principal_mpa"], delta=0.01)

    @unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
    def test_the_answer_of_a_bare_force_names_no_moment_and_no_window(self):
        answer = self.core.check(beam, "steady", "beam", size_mm=6.0)
        self.assertNotIn("moment_n_mm", answer)
        self.assertNotIn("window", answer)
        # the answer of the old load shape keeps exactly its old conditions
        self.assertEqual(set(answer), {"model", "state", "case", "body",
                                       "joint", "limit_mpa", "threshold",
                                       "mesh_mm", "solver", "status",
                                       "max_principal_mpa", "at",
                                       "nominal_mpa", "nominal_margin_mm",
                                       "nominal_region", "note"})

    @unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
    def test_the_answer_repeats_a_declared_moment_and_window(self):
        window = {"axis": (1.0, 0.0, 0.0), "centre": (10.0, 5.0, 5.0),
                  "r_mm": (0.0, 6.0), "along_mm": (-6.0, 6.0)}
        scene = Scene(model="x", instances=(
            Instance("body", (0.0, 10.0, 0.0, 10.0, 0.0, 10.0),
                     body=Body(material="petg")),
        ), joints=(Joint(a="body", kind="support",
                         at=((0.0, 5.0, 5.0), 8.0)),),
            loads=(Load(case="c", on="body", at=((10.0, 5.0, 5.0), 6.0),
                        force_n=(0.0, 0.0, -10.0), moment_n_mm=(1.0, -2.0, 3.0),
                        window=window),),
            limits={"c": (12.0, ("body",))})

        class Project:
            def load(self):
                return scene, {"s": None}, {}

        answer = self.core.check(Project(), "c", "body", size_mm=6.0)
        self.assertIn(answer["status"], ("within_limit", "exceeded"))
        self.assertEqual(answer["moment_n_mm"], [1.0, -2.0, 3.0])
        self.assertEqual(answer["window"],
                         {key: list(value) for key, value in window.items()})
        # the nominal reads past the faces of the window, not past the spot
        self.assertIn("window", answer["nominal_region"])

    @unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
    def test_the_verdict_follows_the_limit(self):
        answer = self.core.check(beam, "pull", "beam", size_mm=6.0)
        # 100 N over 100 mm2 is 1 MPa, and the grip concentrates it a little
        self.assertLess(answer["max_principal_mpa"], 12.0)
        self.assertEqual(answer["status"], "within_limit")

    def test_a_body_of_an_unknown_material_is_unknown(self):
        scene = Scene(model="x", instances=(
            Instance("body", (0.0, 10.0, 0.0, 10.0, 0.0, 10.0),
                     body=Body(material="unobtainium")),
        ), joints=(Joint(a="body", kind="support", at=((0.0, 5.0, 5.0), 8.0)),),
            loads=(Load(case="c", on="body", at=((10.0, 5.0, 5.0), 8.0),
                        force_n=(0.0, 0.0, -10.0)),),
            limits={"c": (5.0, ("body",))})

        class Project:
            def load(self):
                return scene, {"s": None}, {}

        answer = self.core.check(Project(), "c", "body")
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("material", answer["reason"])
        # the nominal belongs to a computed answer only
        self.assertNotIn("nominal_mpa", answer)

    def test_a_body_without_a_limit_is_unknown(self):
        scene = Scene(model="x", instances=(
            Instance("body", (0.0, 10.0, 0.0, 10.0, 0.0, 10.0),
                     body=Body(material="petg")),
        ), joints=(Joint(a="body", kind="support", at=((0.0, 5.0, 5.0), 8.0)),),
            loads=(Load(case="c", on="body", at=((10.0, 5.0, 5.0), 8.0),
                        force_n=(0.0, 0.0, -10.0)),))

        class Project:
            def load(self):
                return scene, {"s": None}, {}

        answer = self.core.check(Project(), "c", "body")
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("limit", answer["reason"])

    def test_a_body_without_a_support_is_unknown(self):
        scene = Scene(model="x", instances=(
            Instance("body", (0.0, 10.0, 0.0, 10.0, 0.0, 10.0),
                     body=Body(material="petg")),
        ), loads=(Load(case="c", on="body", at=((10.0, 5.0, 5.0), 8.0),
                       force_n=(0.0, 0.0, -10.0)),),
            limits={"c": (5.0, ("body",))})

        class Project:
            def load(self):
                return scene, {"s": None}, {}

        answer = self.core.check(Project(), "c", "body")
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("joint", answer["reason"])


class StopJointTest(unittest.TestCase):
    """A stop is one-sided: it bears where the load presses the body into it,
    and its declared gap is checked against the measured one as a finding of
    its own, apart from the verdict of the stress.
    """

    BEAM_BOX = (0.0, 200.0, 0.0, 10.0, 0.0, 10.0)
    BLOCK_BOX = (202.0, 206.0, 0.0, 10.0, 0.0, 10.0)

    def setUp(self):
        from model_assembly_checker.strength import core
        self.core = core

    def project(self, scene):
        class Project:
            def load(self):
                return scene, {"s": None}, {}
        return Project()

    def scene(self, *, gap_mm=5.0, force=(100.0, 0.0, 0.0), b="block",
              material="petg", support=False, second_stop=False):
        joints = [Joint(a="beam", b=b, kind="stop",
                        at=((200.0, 5.0, 5.0), 8.0), gap_mm=gap_mm)]
        if support:
            joints.insert(0, Joint(a="beam", kind="support",
                                   at=((0.0, 5.0, 5.0), 8.0)))
        if second_stop:
            joints.append(Joint(a="beam", b="block", kind="stop",
                                at=((200.0, 5.0, 0.0), 4.0), gap_mm=2.0))
        return Scene(model="stop", instances=(
            Instance("beam", self.BEAM_BOX, body=Body(material=material)),
            Instance("block", self.BLOCK_BOX, body=Body(material=material)),
        ), joints=tuple(joints),
            loads=(Load(case="c", on="beam", at=((200.0, 5.0, 5.0), 8.0),
                        force_n=force),),
            limits={"c": (12.0, ("beam",))})

    def test_the_gap_of_two_boxes_is_the_distance_of_their_bodies(self):
        beam = Instance("beam", self.BEAM_BOX, body=Body(material="petg"))
        block = Instance("block", self.BLOCK_BOX, body=Body(material="petg"))
        self.assertAlmostEqual(self.core._measured_gap(beam, block), 2.0)

    def test_a_declared_gap_that_differs_from_the_measured_one_is_its_own_finding(self):
        finding = self.core._gap_finding(self.scene(), self.scene().joints[0],
                                         self.scene().instances[0])
        self.assertEqual(finding["status"], "mismatch")
        self.assertEqual(finding["declared_gap_mm"], 5.0)
        self.assertEqual(finding["measured_gap_mm"], 2.0)
        self.assertEqual(finding["difference_mm"], -3.0)

    def test_a_declared_gap_that_matches_the_measured_one_agrees(self):
        scene = self.scene(gap_mm=2.0)
        finding = self.core._gap_finding(scene, scene.joints[0], scene.instances[0])
        self.assertEqual(finding["status"], "match")
        self.assertEqual(finding["measured_gap_mm"], 2.0)

    def test_the_gap_of_a_stop_against_the_ground_is_not_measured(self):
        scene = self.scene(b=None)
        finding = self.core._gap_finding(scene, scene.joints[0], scene.instances[0])
        self.assertEqual(finding["status"], "not_measured")
        self.assertIn("ground", finding["reason"])

    def test_the_gap_to_a_body_outside_the_scene_is_not_measured(self):
        scene = self.scene(b="ghost")
        finding = self.core._gap_finding(scene, scene.joints[0], scene.instances[0])
        self.assertEqual(finding["status"], "not_measured")
        self.assertIn("ghost", finding["reason"])

    def test_the_gap_of_a_body_with_a_shape_is_not_measured(self):
        scene = self.scene()
        shaped = Instance("beam", self.BEAM_BOX, body=Body(material="petg"),
                          shape=object())
        finding = self.core._gap_finding(scene, scene.joints[0], shaped)
        self.assertEqual(finding["status"], "not_measured")
        self.assertIn("CAD shape", finding["reason"])

    @unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
    def test_a_stop_bears_where_the_load_presses_the_body_into_it(self):
        answer = self.core.check(self.project(self.scene()), "c", "beam",
                                 size_mm=6.0)
        self.assertEqual(answer["joint"], "stop")
        self.assertEqual(answer["stop"], {"direction": "+x", "engaged": True})
        self.assertIn(answer["status"], ("within_limit", "exceeded"))
        self.assertEqual(answer["gap"]["status"], "mismatch")

    @unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
    def test_a_stop_does_not_pull_the_body_back(self):
        answer = self.core.check(self.project(self.scene(force=(-100.0, 0.0, 0.0))),
                                 "c", "beam", size_mm=6.0)
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("stop", answer["reason"])
        self.assertFalse(answer["stop"]["engaged"])
        # the gap finding stands on its own even where the answer is unknown
        self.assertEqual(answer["gap"]["status"], "mismatch")

    @unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
    def test_an_engaged_stop_is_an_additional_support_of_the_body(self):
        pressed = self.core.check(self.project(self.scene(support=True)),
                                  "c", "beam", size_mm=6.0)
        self.assertEqual(pressed["joint"], "support+stop")
        self.assertTrue(pressed["stop"]["engaged"])
        self.assertIn(pressed["status"], ("within_limit", "exceeded"))
        idle = self.core.check(
            self.project(self.scene(support=True, force=(0.0, 0.0, -100.0))),
            "c", "beam", size_mm=6.0)
        self.assertEqual(idle["joint"], "support")
        self.assertFalse(idle["stop"]["engaged"])
        self.assertIn(idle["status"], ("within_limit", "exceeded"))

    def test_an_unknown_material_stays_unknown_beside_the_gap_finding(self):
        answer = self.core.check(
            self.project(self.scene(material="unobtainium")), "c", "beam")
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("material", answer["reason"])
        self.assertEqual(answer["gap"]["status"], "mismatch")

    def test_several_stops_of_one_body_are_not_resolved(self):
        answer = self.core.check(
            self.project(self.scene(second_stop=True)), "c", "beam")
        self.assertEqual(answer["status"], "unknown")
        self.assertIn("several stops", answer["reason"])


@unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
class RefusedTest(unittest.TestCase):
    """What must not give a verdict."""

    def check(self, *, at=((0.0, 5.0, 5.0), 8.0), loads=1, state=None):
        from model_assembly_checker.strength import core
        load = Load(case="c", on="beam", at=((100.0, 5.0, 5.0), 8.0),
                    force_n=(0.0, 0.0, -5.0))
        scene = Scene(model="m", instances=(
            Instance("beam", (0, 100, 0, 10, 0, 10), body=Body(material="petg")),),
            joints=(Joint(a="beam", kind="support", at=at),),
            loads=(load,) * loads, limits={"c": (12.0, ("beam",))})
        project = SimpleNamespace(load=lambda: (scene, {"s": State("s", ("beam",))}, {}))
        return core.check(project, "c", "beam", state=state, size_mm=4.0)

    def test_a_support_in_the_air_holds_nothing(self):
        with self.assertRaisesRegex(ValueError, "support .* holds no face"):
            self.check(at=((-50.0, 5.0, 5.0), 8.0))

    def test_two_loads_of_one_case_on_a_body_are_refused(self):
        with self.assertRaisesRegex(ValueError, "2 loads"):
            self.check(loads=2)

    def test_an_unknown_state_is_not_found(self):
        with self.assertRaisesRegex(Refusal, "no state 'typo'"):
            self.check(state="typo")

    def test_the_note_names_the_solver_that_was_used(self):
        answer = self.check()
        self.assertEqual(answer["solver"], "direct")
        self.assertIn("Solved directly", answer["note"])
        self.assertNotIn("multigrid", answer["note"])


class CommandLineTest(unittest.TestCase):
    """What the command says when it cannot answer: JSON and an exit code."""

    def run_cli(self, *args):
        import json
        import subprocess
        import sys
        done = subprocess.run([sys.executable, "-m", "model_assembly_checker.strength.cli", *args],
                              capture_output=True, text=True,
                              cwd=Path(__file__).resolve().parents[1])
        return done.returncode, json.loads(done.stdout or "null"), done.stderr

    def test_an_unknown_body_is_not_found(self):
        code, out, _ = self.run_cli("--project", "examples/beam", "--case", "steady",
                                    "--body", "ghost")
        self.assertEqual((code, out["status"]), (1, "not_found"))

    def test_a_folder_without_checks_is_an_invalid_request(self):
        code, out, _ = self.run_cli("--list")
        self.assertEqual((code, out["status"]), (2, "invalid_request"))
        self.assertIn("checks.py", out["reason"])

    @unittest.skipUnless(FEM, "the strength extra (gmsh, scikit-fem) is not installed")
    def test_a_load_that_holds_no_face_is_an_invalid_request(self):
        import tempfile
        checks = """
from dataclasses import replace
from model_assembly_checker.project import open_project

beam = open_project("examples/beam")


def load():
    scene, states, requests = beam.load()
    nowhere = replace(scene.loads[0], at=((100.0, 5.0, 50.0), 1.0))
    return replace(scene, loads=(nowhere,)), states, requests
"""
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "checks.py").write_text(checks)
            code, out, err = self.run_cli("--project", temp, "--case", "steady",
                                          "--body", "beam", "--mesh-mm", "6")
        self.assertEqual((code, out["status"]), (2, "invalid_request"), err)
        self.assertIn("spot", out["reason"])


class DependenciesTest(unittest.TestCase):
    """The assembly check must not pull the heavy libraries of the strength."""

    def test_what_a_project_imports_is_light(self):
        import subprocess
        import sys
        code = ("import sys; from model_assembly_checker import Scene, Operation; "
                "heavy = {'build123d', 'gmsh', 'skfem', 'numpy'} & set(sys.modules); "
                "assert not heavy, heavy")
        result = subprocess.run([sys.executable, "-c", code],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_assembly_check_does_not_import_the_fem_libraries(self):
        import subprocess
        import sys
        code = ("import sys; import model_assembly_checker.assembly.cli; "
                "assert 'gmsh' not in sys.modules, 'gmsh was imported'; "
                "assert 'skfem' not in sys.modules, 'skfem was imported'")
        result = subprocess.run([sys.executable, "-c", code],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_strength_check_does_not_import_the_cad_kernel(self):
        import subprocess
        import sys
        code = ("import sys; import model_assembly_checker.strength.core; "
                "assert 'build123d' not in sys.modules, 'build123d was imported'")
        result = subprocess.run([sys.executable, "-c", code],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
