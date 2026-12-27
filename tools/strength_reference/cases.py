"""The cases of the comparison: geometry, joints, loads."""
import math

from agent3d import cad
from agent3d.scene import Body, Joint, Load, Scene

PLASTIC = Body(material_data={"force": {"youngs_mpa": 2000.0, "poisson": 0.35}})


def box(x0, x1, y0, y1, z0, z1):
    return cad.box(x0, x1, y0, y1, z0, z1)


def support(body, axis, point):
    """A support that holds one planar end face: a huge ball that touches it."""
    centre = list(point)
    centre[axis] -= 1e5
    return Joint(body, kind="support", at=(tuple(centre), 1e5 + 0.01))


def face_load(body, centre, force, axis=(1, 0, 0), radius=30.0):
    """A force over the faces in a disc: the whole end face by default."""
    window = {"axis": axis, "centre": centre, "r_mm": (0.0, radius), "along_mm": (-0.01, 0.01)}
    return Load("c", body, (centre, 1.0), force, window=window)


def scene(bodies, joints, loads):
    return Scene(model="reference", joints=tuple(joints), loads=tuple(loads),
                 limits={"c": (100.0, ())},
                 instances=tuple(cad.solid(name, shape, PLASTIC)
                                 for name, shape in bodies.items()))


def stopped(post, load=-5.0, beam=None, post_foot=(67.5, 5, -10), height=6.0, **more):
    """A cantilever 80 x 10 over a post that stands on the ground."""
    return scene(
        {"beam": beam or box(0, 80, 0, 10, 0, height), "post": post},
        [support("beam", 0, (0, 5, height / 2)), support("post", 2, post_foot),
         Joint("beam", "post", "stop")],
        [face_load("beam", (80, 5, height / 2), (0, 0, load))])


def a_hole():
    shape = box(0, 60, 0, 16, 0, 8) - cad.cad.Pos(20, 8, 4) * cad.cad.Cylinder(3, 8)
    return scene({"a": shape}, [support("a", 0, (0, 8, 4))],
                 [face_load("a", (60, 8, 4), (0, 0, -40))])


def b_ell():
    bd = cad.cad
    shape = (bd.Pos(4, 8, 25) * bd.Box(8, 16, 50) + bd.Pos(20, 8, 46) * bd.Box(40, 16, 8)).clean()
    corner = [e for e in shape.edges()
              if abs(e.center().X - 8) < 1e-6 and abs(e.center().Z - 42) < 1e-6]
    return scene({"a": bd.fillet(corner, 5)}, [support("a", 2, (4, 8, 0))],
                 [face_load("a", (40, 8, 46), (0, 0, -30))])


def two_bars(*spots):
    return scene({"base": box(0, 50, 0, 12, 0, 6), "arm": box(35, 90, 0, 12, 6, 12)},
                 [support("base", 0, (0, 6, 3)),
                  *(Joint("arm", "base", at=((x, 6, 6), r)) for x, r in spots)],
                 [face_load("arm", (90, 6, 9), (0, 0, -10))])


def d_lid():
    return scene({"base": box(0, 50, 0, 36, 0, 6), "lid": box(0, 50, 0, 36, 6, 8)},
                 [support("base", 0, (0, 18, 3)),
                  *(Joint("lid", "base", at=((x, y, 6), 3.5))
                    for x, y in ((6, 6), (44, 6), (6, 30), (44, 30)))],
                 [face_load("lid", (18, 14, 8), (5, 0, -20), axis=(0, 0, 1), radius=5.0)])


def ground_stop():
    return scene({"beam": box(0, 80, 0, 10, 0, 6)},
                 [support("beam", 0, (0, 5, 3)),
                  Joint("beam", kind="stop", at=((67.5, 5, 0), 14.0), gap_mm=0.2)],
                 [face_load("beam", (80, 5, 3), (0, 0, -5))])


def plate_stud():
    return scene(
        {"beam": box(0, 60, 0, 40, 0, 3), "post": box(46, 52, 33, 39, -8, -0.1)},
        [support("beam", 0, (0, 20, 1.5)), support("post", 2, (49, 36, -8)),
         Joint("beam", "post", "stop")],
        [face_load("beam", (60, 20, 1.5), (0, 0, -20))])


def two_stops():
    return scene(
        {"beam": box(0, 80, 0, 10, 0, 6), "p1": box(36, 44, 0, 10, -10, -0.05),
         "p2": box(72, 80, 0, 10, -10, -0.6)},
        [support("beam", 0, (0, 5, 3)), support("p1", 2, (40, 5, -10)),
         support("p2", 2, (76, 5, -10)), Joint("beam", "p1", "stop"),
         Joint("beam", "p2", "stop")],
        [face_load("beam", (80, 5, 3), (0, 0, -20))])


def round_top():
    bd = cad.cad
    crown = bd.Pos(70, 5, -8.2) * bd.Rot(90, 0, 0) * bd.Cylinder(8, 10)
    post = box(64, 76, 0, 10, -12, -0.2) & (crown + box(64, 76, 0, 10, -12, -8.2))
    return stopped(post, post_foot=(70, 5, -12))


def wedge3():
    bd = cad.cad
    cut = bd.Pos(55, 5, -0.2) * bd.Rot(0, 3, 0) * bd.Pos(0, 0, 20) * bd.Box(80, 30, 40)
    return stopped(box(55, 80, 0, 10, -10, 5) - cut, post_foot=(67, 5, -10))


def tilt30():
    bd = cad.cad
    turned = bd.Pos(80, 5, 0) * bd.Rot(0, -30, 0) * bd.Pos(0, 0, -20)
    beam = box(0, 80, 0, 10, 0, 12) - turned * bd.Box(60, 30, 40)
    gap = 0.2 * math.sin(math.radians(30)), 0.0, -0.2 * math.cos(math.radians(30))
    post = box(62, 86, 0, 10, -10, 14) & (bd.Pos(*gap) * (turned * bd.Box(20, 30, 40)))
    return stopped(post, load=-20.0, beam=beam, post_foot=(74, 5, -10), height=12.0)


CASES = {
    "a_hole": a_hole, "b_ell": b_ell,
    "c_one": lambda: two_bars((42, 5.0)),
    "c_two": lambda: two_bars((38, 3.5), (48, 3.5)),
    "d_lid": d_lid,
    "e_narrow": lambda: stopped(box(72, 76, 0, 10, -10, -0.2), post_foot=(74, 5, -10)),
    "e_wide": lambda: stopped(box(55, 80, 0, 10, -10, -0.2)),
    "ground_stop": ground_stop, "plate_stud": plate_stud, "two_stops": two_stops,
    "round_top": round_top, "wedge3": wedge3, "tilt30": tilt30,
}
