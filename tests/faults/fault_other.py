"""sight, stack, rest, drop, disassemble, heat, strength, printing."""
import math
from dataclasses import replace

from build123d import Cylinder, Polyline, Pos, Solid, extrude, make_face

from agent3d import (FOR_GOOD, Body, Chain, Cooling, Drop, Enclosure, Instance, Joint, Load, PrintSettings, Scene, Sight, Soft,
                     State, series)
from agent3d.scene import Pair

from agent3d import Step
from fault_base import BOUGHT, Case, PRINTED, UP, box, cad, hit, move, product, solid


def camera(window, **sight):
    """An eye at z = 0 behind a wall up to z = 11 with a window of this half size."""
    wall = cad.box(-20, 20, -20, 20, 10, 11)
    if sight.get("cone_deg"):
        wall -= cad.cylinder(2 * window, 9, 12)
    else:
        wall -= cad.box(-window, window, -4.2, 4.2, 9, 12)
    view = Sight("cam", at=(0, 0, 0), axis="+Z", reach_mm=50, up="+Y", **sight)
    return product([solid("wall", wall)], sights=(view,))


def cable_in_view(x):
    """A 2 mm cable 10 mm before a lens of 40 degrees: its field ends at x = 3.64."""
    cable = cad.wire("lead", [(x, -10, 10), (x, 10, 10)], (None, None), diameter_mm=2)
    view = Sight("cam", at=(0, 0, 0), axis="+Z", cone_deg=40, reach_mm=50, up="+Y")
    return product([box("board", -5, 5, -5, 5, -3, -1), cable], sights=(view,))


def cliff(nose):
    """A sensor 30 mm over the floor looks down, 10 degrees: a spot of radius 2.62.
    Wheels of radius 15 at x = 0, outer faces at y = +-22. With the edge at 60
    degrees the margin is nose / 2 + 2.62 - 22 * 0.866: nothing at nose = 32.86."""
    def wheel(y):
        return cad.cad.Pos(0, y, 15) * cad.cad.Rot(90, 0, 0) * cad.cad.Cylinder(15, 4)
    eye = Sight("cliff", at=(nose, 0, 30), axis="-Z", cone_deg=10, reach_mm=100,
                ignore=("sensor",), floor_mm=0, wheels=("left", "right"), forward="+X")
    return product([solid("left", wheel(20)), solid("right", wheel(-20)),
                    box("sensor", nose - 2, nose + 2, -3, 3, 30, 34)], sights=(eye,))


def cell_box(inside, at_least=0.5, at_most=None, measured=None):
    """A 10 mm pouch cell (+-0.5) on the floor of a printed box, a flat lid on the
    rim `inside` above the floor (+-0.2, shrinks by 0.4 %). Lowest gap:
    0.996 * inside - 10 - 0.7, highest + 1.4."""
    top = 2 + inside
    tray = cad.box(0, 60, 0, 40, 0, top) - cad.box(2, 58, 2, 38, 2, top + 1)
    pouch = Body(material="pouch_cell", made="bought")
    chain = Chain("lid", ("cell", "box", "lid"), axis="+Z", at_least_mm=at_least,
                  at_most_mm=at_most, measured_mm=measured or {})
    return product([solid("box", tray), box("cell", 10, 50, 8, 32, 2, 12, pouch),
                    solid("lid", cad.box(0, 60, 0, 40, top, top + 2))], chains=(chain,))


def robot(reach, head_g=100):
    """A base 40 x 40 of 100 g and a head `reach` to the side: over the edge when
    the centre of mass, reach * head / (100 + head), is beyond x = 20."""
    def heavy(grams):
        return Body(material="bought_generic", made="bought", mass_g=grams)
    return product([box("base", -20, 20, -20, 20, 0, 10, heavy(100)),
                    box("head", reach - 5, reach + 5, -5, 5, 100, 110, heavy(head_g))])


def filled_head(walls):
    """The head of the robot as a printed cube of 40, 45 mm out: with 1 wall it
    weighs about 10 g and the robot stands, with 10 walls about 35 g and it tips."""
    head = Body("pla", "printed", print_down="-Z",
                print_settings=PrintSettings(walls=walls, top=2, bottom=2, infill=0.05))
    return product([box("base", -20, 20, -20, 20, 0, 10,
                        Body(material="bought_generic", made="bought", mass_g=20)),
                    box("head", 25, 65, -20, 20, 100, 140, head)])


def shelf_over_board(over):
    """A tray with a shelf on two walls; `over` mm of each hang above the board,
    so no shift takes it from under one without going under the other."""
    tray = cad.box(0, 44, 0, 30, 0, 15) - cad.box(2, 42, 2, 28, 2, 16)
    tray += cad.box(2, 8 + over, 2, 28, 10, 12) + cad.box(30 - over, 42, 2, 28, 10, 12)
    return product([solid("tray", tray), box("board", 8, 30, 5, 25, 2, 4)])


def covered_board(over):
    """The tray of shelf_over_board with a lid over the board and a knob beside it: asked for the
    board alone, the lid comes off first, and the board is stuck only under a shelf."""
    scene, states, requests = shelf_over_board(over)
    return product([*scene.instances, box("lid", 6, 38, 6, 24, 15, 17), box("knob", 60, 66, 5, 25, 0, 6)])


def leaning_part(over):
    """A part in a pocket under a lip, the whole leaning by 10 degrees; the lip
    takes `over` mm of it from above: with none it comes out along the pocket."""
    pocket = cad.box(0, 30, 0, 20, 0, 15) - cad.box(2, 28, 2, 18, 2, 16)
    pocket += cad.box(2, 4 + over, 2, 18, 13, 15)
    part = cad.box(5, 27, 4.4, 15.6, 2, 9)
    place = cad.cad.Rot(0, 10, 0)
    return product([solid("pocket", pocket.moved(place)), solid("part", part.moved(place))])


def arch_pad(made):
    """A soft pad, an arch with a rounded top, pressed 2.5 mm into the box over it (a declared
    mated pair). made = (mm of the height of its hollow, mm of a rigid cup floor of the box
    under the pad, x where a rigid ledge of the box under each leg begins, or 0 for none): a
    hollow that reaches the box drags the roof of the pad through the material of the box on
    the way out, down (at risk); a floor or a ledge is a catch (stuck)."""
    import build123d as bd
    hollow, floor, *ledge = made
    pad = bd.Box(30, 7, 9, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    pad = bd.fillet(pad.edges().filter_by(lambda edge: edge.center().Z > 8.9), 2.5)
    pad -= bd.Box(24, 8, hollow, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    printer = cad.box(-40, 40, -20, 20, 6.5, 30)
    if floor:
        printer += (cad.box(-18, 18, -6, 6, -3 - floor, -3) + cad.box(-18, 18, 3.6, 6, -3, 6.5)
                    + cad.box(-18, 18, -6, -3.6, -3, 6.5) + cad.box(16, 18, -6, 6, -3, 6.5)
                    + cad.box(-18, -16, -6, 6, -3, 6.5))
    if ledge:
        printer += (cad.box(-18, 18, 3.6, 6, -3, 6.5) + cad.box(-18, 18, -6, -3.6, -3, 6.5)
                    + cad.box(16, 18, -6, 6, -3, 6.5) + cad.box(-18, -16, -6, 6, -3, 6.5))
        for side in (1, -1):
            printer += cad.box(*sorted((side * ledge[0], side * 16.5)), -6, 6, -1.5, -0.5)
    parts = [solid("pad", pad), solid("printer", printer)]
    return product(parts, mated={("pad", "printer"): "the pad is compressed 2.5 mm"})


def arch_pad_two_moves(wall):
    """The hollow arch pad with a floor 3.5 mm under it, so down is closed, and its way out
    is down 3 mm and then +X; `wall`: a rigid wall beside it on the second move. The first
    move drags the roof of the pad through the box (at risk), the second is free or caught."""
    scene, states, _ = arch_pad((7.5, 0))
    pad, printer = scene.instances
    printer = cad.box(-40, 40, -20, 20, 6.5, 30) + cad.box(-18, 18, -6, 6, -4.5, -3.5)
    if wall:
        printer += cad.box(16, 18, -6, 6, -4.5, 6.5)
    requests = move("out", ("pad",), [Step("-Z", 3), Step("+X", 40)])
    return product([pad, solid("printer", printer)], requests,
                   mated={("pad", "printer"): "the pad is compressed 2.5 mm"})


def open_side(gap):
    """A battery in a box with a lid; `gap` mm of the side wall are cut away
    beside it (0: none, the battery leaves only after the lid)."""
    tray = cad.box(0, 30, 0, 20, 0, 15) - cad.box(2, 28, 2, 18, 2, 16)
    if gap:
        tray -= cad.box(27, 31, 2, 18, 2, 16)
    return product([solid("tray", tray), box("battery", 6, 24, 5, 15, 3, 11),  # no floor to drag on
                    solid("lid", cad.box(0, 30, 0, 20, 15, 17))])


def warm(watts, cell=False):
    """A closed 100 x 80 x 40 box, a chip in the middle. About 0.02 m2 of wall."""
    shell = cad.box(0, 100, 0, 80, 0, 40) - cad.box(2, 98, 2, 78, 2, 38)
    chip = Body(material="pcb_fr4", made="bought", power_w=watts, max_c=85 if not cell else 150)
    inside = [box("chip", 30, 60, 25, 55, 10, 13, chip)]
    if cell:
        inside.append(box("cell", 70, 90, 20, 60, 10, 20,
                          Body(material="pouch_cell", made="bought", max_c=45)))
    return product([solid("shell", shell), *inside],
                   heat=Enclosure(bodies=("shell",), ambient_c=(20, 30)))


def warm_cell(watts):
    return warm(watts, cell=True)


def on_heatsink(k_w):
    """The 2 W chip of warm() given `k_w` K/W to the air by a heatsink."""
    scene, states, requests = warm(2)
    shell, chip = scene.instances
    chip = replace(chip, body=replace(chip.body, sink={"air": k_w}))
    return replace(scene, instances=(shell, chip)), states, requests


def behind_slit(gap):
    """The 2 W chip on a heatsink, the box open by two holes of 40 cm² behind a
    slit 200 mm wide, `gap` mm open and 30 mm long."""
    scene, states, requests = on_heatsink(20)
    vents = Cooling(low_cm2=40, high_cm2=40, slot_mm=(200, gap, 30))
    return replace(scene, heat=replace(scene.heat, vents=vents)), states, requests


def behind_two_slits(gap):
    """behind_slit with two slits in series: one 20 mm open and one `gap` mm."""
    scene, states, requests = on_heatsink(20)
    vents = Cooling(low_cm2=40, high_cm2=40, slot_mm=((200, 20, 30), (200, gap, 30)))
    return replace(scene, heat=replace(scene.heat, vents=vents)), states, requests


def behind_a_named_slit(named):
    """behind_slit(0.5) on one of two vents of the low row: a slit 0.5 mm open; named,
    only the air through that vent meets it, the other vent stays free; unnamed it
    is in series with all the air."""
    scene, states, requests = on_heatsink(20)
    slit = (200, 0.5, 30, ("gill",)) if named else (200, 0.5, 30)
    vents = Cooling(low_cm2={"gill": 40, "grille": 40}, high_cm2=40, slot_mm=slit)
    return replace(scene, heat=replace(scene.heat, vents=vents)), states, requests


def in_a_jet(cm2):
    """The 2 W chip of warm() (limit 85 °C), a fan of 10 m³/h through two openings
    of 40 cm², the chip in a stream `cm2` wide (a wide one is hardly a jet)."""
    scene, states, requests = warm(2)
    vents = Cooling(low_cm2=40, high_cm2=40, fan_m3_h=10, in_jet={"chip": cm2})
    return replace(scene, heat=replace(scene.heat, vents=vents)), states, requests


def fan_beside(leak_cm2):
    """The 2 W chip and a cell of 45 °C in the box, blown at from outside by a fan
    of 10 m³/h and 20 Pa through two openings of 2 cm2, `leak_cm2` open beside them."""
    scene, states, requests = warm_cell(2)
    vents = Cooling(low_cm2=2, high_cm2=2, fan_m3_h=10, fan_pa=20, fan_leak_cm2=leak_cm2)
    return replace(scene, heat=replace(scene.heat, vents=vents)), states, requests


def heatsink_in_this_cooling(k_w):
    """The 2 W chip on a heatsink of 5 K/W, which this cooling gives `k_w` K/W."""
    scene, states, requests = on_heatsink(5)
    vents = Cooling(low_cm2=40, high_cm2=40, sink_air={"chip": k_w})
    return replace(scene, heat=replace(scene.heat, vents=vents)), states, requests


def beam(force, height=10):
    """A cantilever 100 x 10 x height with `force` on its end: the stress at the
    root is 6 * force * 100 / (10 * height^2), limit 12 MPa."""
    scene = Scene("fault", (box("beam", 0, 100, 0, 10, 0, height, PRINTED),),
                  joints=(Joint(a="beam", kind="support", at=((0, 5, height / 2), 9)),),
                  loads=(Load(case="push", on="beam", at=((100, 5, height / 2), 8),
                              force_n=(0, 0, -force), state="closed", source="case"),),
                  limits={"push": (12.0, ("beam",))})
    return scene, {"closed": State("closed", installed=("beam",))}, {}


def thinner_beam(height):
    return beam(5, height)


def hinged_beam(height):
    """A beam 100 x 10 x height on a hinge at each end, 20 N down at mid-span: the
    stress at mid-span is 6 * (20 * 100 / 4) / (10 * height^2), limit 30 MPa; held
    by clamps it would be half of that."""
    hinge = lambda x: Joint(a="beam", kind="hinge", at=((x, 5, height / 2), 5.2),
                            axis=(0, 1, 0))
    scene = Scene("fault", (box("beam", 0, 100, 0, 10, 0, height, PRINTED),),
                  joints=(hinge(0), hinge(100)),
                  loads=(Load(case="push", on="beam", at=((50, 5, height), 3),
                              force_n=(0, 0, -20), state="closed", source="case"),),
                  limits={"push": (30.0, ("beam",))})
    return scene, {"closed": State("closed", installed=("beam",))}, {}


def inertial_cantilever(g):
    """A cantilever 100 x 10 x 10 under its own weight at `g` g: the stress at the
    root is 0.0374 * g MPa, limit 12 MPa."""
    scene, states, requests = beam(0)
    scene = replace(scene,
                    instances=(box("beam", 0, 100, 0, 10, 0, 10, replace(PRINTED, fill=1.0)),),
                    loads=(Load(case="push", accel_g=(0, 0, -g), state="closed"),))
    return scene, states, requests


def hinges_about_one_line(offset):
    """A bar on two hinges about x, 100 mm apart, the second one `offset` mm aside
    the line of the first, and a moment of 10 N*mm about x: with both on one line
    nothing holds the turn."""
    hinge = lambda x, y: Joint(a="beam", kind="hinge", at=((x, y, 5), 5.2), axis=(1, 0, 0))
    scene = Scene("fault", (box("beam", 0, 100, 0, 10, 0, 10, PRINTED),),
                  joints=(hinge(0, 5), hinge(100, 5 + offset)),
                  loads=(Load(case="push", on="beam", at=((50, 5, 10), 3), force_n=(0, 0, 0),
                              moment_n_mm=(10, 0, 0), state="closed", source="case"),),
                  limits={"push": (40.0, ("beam",))})
    return scene, {"closed": State("closed", installed=("beam",))}, {}


def limit_of_a_body(limit, names="beam"):
    """beam(4) with its limit written for the body: {body: MPa}; the stress is 2.4 MPa."""
    scene, states, requests = beam(4)
    return replace(scene, limits={"push": {names: limit}}), states, requests


def limit_names_the_body(named):
    """The same, the limit of the case naming the beam, or another body only."""
    return limit_of_a_body(12.0, "beam" if named else "cover")


def support_of_a_case(cases):
    """The beam of beam(4) pushed in "push" and "pull": the root holds it in `cases`,
    the tip in "pull" only (then the push and the pull are a mirror of each other)."""
    scene, states, requests = beam(4)
    root = replace(scene.joints[0], cases=cases)
    tip = Joint(a="beam", kind="support", at=((100, 5, 5), 9), cases=("pull",))
    pull = Load(case="pull", on="beam", at=((0, 5, 5), 8), force_n=(0, 0, -4),
                state="closed", source="case")
    return (replace(scene, joints=(root, tip), loads=(*scene.loads, pull),
                    limits={**scene.limits, "pull": (12.0, ("beam",))}), states, requests)


def two_loads(force):
    """beam(4) with two loads of `force` each on its tip: the stress of the sum, 0.6 * force
    MPa, limit 12 MPa (one of them alone is not over it at 30 N)."""
    scene, states, requests = beam(force)
    return replace(scene, loads=scene.loads * 2), states, requests


def battery_on_a_bar(grams):
    """A bar of PETG held at one end, a bought battery of `grams` (no elastic data)
    joined to its tip, in a field of 100 g: its mass bends the bar, about 1 MPa per gram;
    limit 30 MPa."""
    scene, states, requests = beam(0)
    battery = box("battery", 100, 120, 0, 10, 0, 10,
                  Body(material="bought_generic", made="bought", mass_g=grams))
    bar = replace(scene.instances[0], body=replace(PRINTED, mass_g=0.001))
    return (replace(scene, instances=(bar, battery),
                    joints=(*scene.joints, Joint(a="beam", b="battery", at=((100, 5, 5), 6))),
                    loads=(Load(case="push", accel_g=(0, 0, -100), state="closed"),),
                    limits={"push": (30.0, ("beam",))}),
            {"closed": State("closed", installed=("beam", "battery"))}, requests)


def struck_bar(free):
    """A bar 100 x 10 x 10 of 100 g struck at its end face, 10 g into a support there: the
    root of a clamped bar bends 2.9 MPa, a free one at most 0.8 (the field is 4 a0 at the
    struck end, -2 a0 at the far one); limit 2 MPa."""
    scene, states, requests = beam(0)
    bar = replace(scene.instances[0], body=replace(PRINTED, mass_g=100.0))
    field = (dict(free=True) if free else {})
    return (replace(scene, instances=(bar,), joints=(Joint(a="beam", kind="support",
                                                           at=((0, 5, 5), 4.9)),),
                    loads=(Load(case="push", accel_g=(0, 0, -10), state="closed", **field),),
                    limits={"push": (2.0, ("beam",))}), states, requests)


def battery_beside(joined):
    """battery_on_a_bar(5) with its battery joined to the bar, or not: unjoined, its weight is
    missing from the field and the answer names it."""
    scene, states, requests = battery_on_a_bar(5)
    return (scene if joined else replace(scene, joints=scene.joints[:-1])), states, requests


def printed(shape, **printer):
    return product([solid("part", shape, Body(material="petg", made="printed",
                                              print_down="-Z"))]), printer


def thin_wall(width):
    """Two nozzles of 0.4: 0.8 mm."""
    return printed(cad.box(0, 20, 0, 20, 0, 1) + cad.box(0, width, 0, 20, 1, 8))[0]


def narrow_slot(width):
    """gap_mm 0.3."""
    return printed(cad.box(0, 20, 0, 20, 0, 8) - cad.box(10, 10 + width, -1, 21, 2, 9))[0]


def ledge(reach):
    """A flat ledge; 2.5 mm and less are small_overhangs."""
    return printed(cad.box(0, 4, 0, 20, 0, 20) + cad.box(4, 4 + reach, 0, 20, 14, 18))[0]


def posed_ledge(owner):
    """ledge(2.7) on a station that lifts it out (the request `lift`); `owner` names the
    other model that prints the part, None: this model does."""
    scene, states, requests = ledge(2.7)
    requests = move("lift", ("part",), UP)
    if owner:
        requests["lift"]["apart_in"] = owner
    return scene, states, requests


def slope(degrees):
    """A side leaning out by this angle from the vertical; 45 + 2.5 allowed."""
    out = 10 * math.tan(math.radians(degrees))
    face = make_face(Polyline((0, 0, 0), (10, 0, 0), (10 + out, 0, 10), (0, 0, 10), close=True))
    return printed(extrude(face, amount=10, dir=(0, 1, 0)))[0]


def hanging_tooth(short):
    """A tooth under a bridge starts in the air when it is short of the floor."""
    frame = (cad.box(0, 20, 0, 10, 0, 1) + cad.box(0, 2, 0, 10, 1, 12)
             + cad.box(18, 20, 0, 10, 1, 12) + cad.box(0, 20, 0, 10, 12, 14))
    return printed(frame + cad.box(9, 11, 0, 10, 1 + short, 12))[0]


def big(size):
    """A cube on a bed of 50 x 50 x 50."""
    scene, states, requests = printed(cad.box(0, size, 0, size, 0, size))[0]
    return Scene(scene.model, scene.instances), states, requests


def wall_at_reach(distance):
    wall = box("wall", -20, 20, -20, 20, distance, distance + 1)
    view = Sight("cam", at=(0, 0, 0), axis="+Z", cone_deg=30, reach_mm=50)
    return product([wall], sights=(view,))


def fisheye(degrees):
    """A post at this angle off the axis; the frame reaches 64 along X."""
    x, z = 30 * math.sin(math.radians(degrees)), 30 * math.cos(math.radians(degrees))
    view = Sight("cam", at=(0, 0, 0), axis="+Z", fov_deg=(128, 96), lens="fisheye",
                 reach_mm=50, up="+Y")
    return product([box("post", x, x + 0.5, -0.5, 0.5, z - 0.5, z)], sights=(view,))


def flap_in_state(window):
    """A soft flap is drawn clear of the lens and sags into the field in the state."""
    view = Sight("cam", at=(0, 0, 0), axis="+Z", cone_deg=40, reach_mm=50)
    flap = cad.box(6, 12, -3, 3, 10, 11)
    low = Pos(-window, 0, 0) * flap
    return product([solid("flap", flap, BOUGHT)], shapes={"flap": low}, sights=(view,))


def swollen_cell(swell):
    scene, states, requests = cell_box(11.3)
    cell = cad.box(10, 50, 8, 32, 2, 12 + swell)
    state = states["closed"]
    scene = Scene(scene.model, tuple(solid("cell", cad.box(10, 50, 8, 32, 2, 12), i.body)
                                     if i.id == "cell" else i for i in scene.instances),
                  chains=scene.chains)
    if swell:
        state = State("closed", installed=state.installed, shapes={"cell": cell})
    return scene, {"closed": state}, requests


def rib_in_cell(height):
    """A rib on the floor digs into the cell: the floor is no longer what it lies on."""
    scene, states, requests = cell_box(11.3)
    if not height:
        return scene, states, requests
    tray = cad.box(0, 60, 0, 40, 0, 13.3) - cad.box(2, 58, 2, 38, 2, 14.3)
    tray += cad.box(20, 22, 2, 38, 2, 2 + height)
    others = tuple(i for i in scene.instances if i.id != "box")
    return (Scene(scene.model, (solid("box", tray), *others), chains=scene.chains),
            states, requests)


def tripod(x):
    """Three feet at (-20, -20), (20, -20), (-20, 20): the edge is x + y = 0. The
    centre of mass at (x, x) is outside it for x > 0, though inside the square."""
    heavy = Body(material="bought_generic", made="bought", mass_g=100)
    light = Body(material="bought_generic", made="bought", mass_g=0.01)
    feet = [box(f"foot{i}", a - 1, a + 1, b - 1, b + 1, 0, 2, light)
            for i, (a, b) in enumerate(((-20, -20), (20, -20), (-20, 20)))]
    return product([*feet, box("body", x - 5, x + 5, x - 5, x + 5, 30, 40, heavy)])


def shallow_block(depth):
    """50 tall, pushed at the top of the front face with friction 0.5: it tips
    over the back edge before it slides when depth / 2 < 0.5 * 50."""
    heavy = Body(material="bought_generic", made="bought", mass_g=200)
    return product([box("block", 0, 100, 0, depth, 0, 50, heavy)])


def loose_support(far):
    scene, states, requests = beam(4)
    scene = Scene(scene.model, scene.instances, loads=scene.loads, limits=scene.limits,
                  joints=(Joint(a="beam", kind="support", at=((-far, 5, 5), 9)),))
    return scene, states, requests


def post(side):
    """A post 30 high: its base is too small under 0.05 * 30^2 = 45 mm2."""
    return printed(cad.box(0, side, 0, side, 0, 30))[0]


def bridged(span):
    """Flat spans of 10 mm and more are a bridge."""
    return printed(cad.box(0, 2, 0, 10, 0, 10) + cad.box(2 + span, 4 + span, 0, 10, 0, 10)
                   + cad.box(0, 4 + span, 0, 10, 10, 12))[0]


def crumb_in_air(crumb):
    """A speck 0.3 mm wide under a bridge, 1 mm short of the floor."""
    frame = (cad.box(0, 12, 0, 10, 0, 1) + cad.box(0, 2, 0, 10, 1, 12)
             + cad.box(10, 12, 0, 10, 1, 12) + cad.box(0, 12, 0, 10, 12, 14))
    if crumb:
        frame += cad.box(5.85, 6.15, 4, 6, 2, 12)
    return printed(frame)[0]


def eye_in_window(front):
    """The lens under a cover drawn from z = `front`."""
    view = Sight("cam", at=(0, 0, 0), axis="+Z", cone_deg=30, reach_mm=50)
    return product([box("cover", -30, 30, -30, 30, front, front + 1),
                    box("board", -5, 5, -5, 5, -3, -2)], sights=(view,))


def floating_lid(above):
    """The lid is drawn `above` the rim: up to 0.5 mm is closed, more is no loop."""
    scene, states, requests = cell_box(11.3)
    lid = solid("lid", cad.box(0, 60, 0, 40, 13.3 + above, 15.3 + above))
    others = tuple(i for i in scene.instances if i.id != "lid")
    return Scene(scene.model, (*others, lid), chains=scene.chains), states, requests


def short_contact(gap):
    """A part 100 long leaves beside a strip of 20, `gap` mm across. Over their
    own sizes they need 0.15 + 0.4 + 0.15 + 0.08 = 0.78; with the declared base
    of 20 mm 0.46."""
    long = Body("petg", "printed", hole=False, base_mm={"strip": (20, "located by the strip")})
    parts = [box("rear", 0, 10, 0, 100, 0, 5, long),
             box("strip", -2 - gap, -gap, 40, 60, 0, 5, PRINTED)]
    return product(parts, move("off", ["rear"], UP))


def peak_load(watts):
    return warm((0.5, watts))


def peak_through_a_pad(minutes):
    """5 W for `minutes` after 0.5 W, the chip on a heatsink of 3 K/W; the box
    has a mass, so a short peak does not warm it through."""
    scene, states, requests = warm((0.5, 5))
    shell, chip = scene.instances
    shell = replace(shell, body=replace(shell.body, mass_g=300))
    chip = replace(chip, body=replace(chip.body, sink={"air": 3}))
    return (replace(scene, instances=(shell, chip),
                    heat=replace(scene.heat, peak_min=minutes)), states, requests)


def warm_covered(share):
    """The 0.5 W chip of warm(), allowed 71 °C (70 and 72 at its peak with the
    long sides 0.2 and wholly covered): the floor covered, the long sides by `share`."""
    scene, states, requests = warm(0.5)
    shell, chip = scene.instances
    chip = replace(chip, body=replace(chip.body, max_c=71))
    covered = {"-Y": share, "+Y": share, "-Z": 1.0}
    return replace(scene, instances=(shell, chip),
                   heat=replace(scene.heat, covered=covered)), states, requests


def peak_of_a_state(minutes):
    """peak_through_a_pad() with its peak given by the state, over the box's own
    5 minutes; FOR_GOOD: the state says the peak lasts for good."""
    scene, states, requests = peak_through_a_pad(5)
    return scene, {name: replace(state, peak_min=minutes) for name, state in states.items()}, requests


def cell_limit_of_a_state(limit):
    """warm_cell(2): the cell's own limit is 45 °C; the state says `limit` for it."""
    scene, states, requests = warm_cell(2)
    return scene, {name: replace(state, max_c={"cell": limit}) for name, state in states.items()}, requests


def beam_with_a_stand_in(present):
    """beam(4) with a pad of PETG on its side, stopped by it, neither loaded nor
    fixed: in the state of the case or not."""
    scene, states, requests = beam(4)
    pad = box("pad", 0, 100, 10, 12, 0, 10, PRINTED)
    scene = replace(scene, instances=(*scene.instances, pad),
                    joints=(*scene.joints, Joint(a="pad", b="beam", kind="stop")))
    installed = ("beam", "pad") if present else ("beam",)
    return scene, {"closed": State("closed", installed=installed)}, requests


def printed_instruction(gap):
    """A printed block in a printed tray, `gap` mm aside: the order of assembly is
    drawn only of a gap that is enough."""
    tray = cad.box(0, 24, 0, 20, 0, 10) - cad.box(2, 22, 2, 18, 2, 11)
    scene, states, requests = product(
        [solid("tray", tray), solid("block", cad.box(2 + gap, 22 - gap, 2 + gap, 18 - gap, 2, 8))],
        pairs=(Pair("block", "tray", "held", "its weight"),))
    return replace(scene, model="fault_instruction"), states, requests  # its own kept answers


def wheel_on_a_ring(way, curve=((0, 0), (8, 600))):
    """A hub of 30 x 12 x 35 between two soft plates on its sides, the axle along Y. Asked: 5 mm of
    soft travel whichever way it falls."""
    hub = Instance("hub", (-15, 15, -6, 6, -35, 0), body=Body(mass_g=300))
    plates = [Instance(f"plate{n}", (-15, 15, *y, -35, 0), body=Body(mass_g=5))
              for n, y in enumerate(((6, 14), (-14, -6)))]
    soft = (Soft(("hub",), force=curve, **way), Soft(("plate0", "plate1"), travel_mm=9))
    return product([hub, *plates], drop=Drop(height_mm=700, travel_mm=5, soft=soft))


def wheel_across_its_axle(give):
    """A ring spring (radial) gives in every direction across the axle; a spring along an axis
    only within 45 degrees of it, the rest is hard."""
    return wheel_on_a_ring(dict(radial="+Y") if give == "radial" else dict(axis="+Z"))


def cap_behind_a_spring(capped):
    """The same wheel on a ring that gives 4 mm: with a cap behind it (series) 7 mm, enough."""
    spring, cap = ((0, 0), (4, 600)), ((0, 0), (3, 600))
    return wheel_on_a_ring(dict(radial="+Y"), series(spring, cap) if capped else spring)


def spun_block(spin):
    """A core of 200 g in a soft block, a landing from 70 cm tilted up to 20 degrees, 480 g allowed:
    the corner comes faster as the thing turns on (a positive spin tips it further): 121.5 rad/s is the limit, g rises 1.3 per rad/s."""
    core = Instance("core", (-20, 20, -20, 20, -20, 20), body=Body(mass_g=200))
    shell = Instance("shell", (-30, 30, -30, 30, -30, 30), body=Body(mass_g=20))
    soft = Soft(("shell",), force=((0, 0), (7, 2000)), wall_mm=3)
    return product([core, shell], drop=Drop(height_mm=700, travel_mm=5, soft=(soft,), limit_g=480,
                                            tilt_deg=20, spin_rad_s=spin))


def drilled(x):
    """A block of 40 x 20 x 10 with a hole of radius 2 at x, cut by a tool moved with `Pos`;
    `origin plate 22 10 5` asks for the face at x = 22: with the hole at x = 20 it is the wall
    (the cut, then the cylinder), with the hole at x = 30 the point lies 5 mm inside the material
    (a solid measures 0 from inside: it must not be answered as a face of the box)."""
    plate = Solid.make_box(40, 20, 10) - Pos(x, 10, 5) * Cylinder(2, 20)
    return product([solid("plate", plate)])


CASES = [
    Case("wheel_across_its_axle", "drop", wheel_across_its_axle, "radial", "axis", ("short",)),
    Case("cap_behind_the_spring", "drop", cap_behind_a_spring, True, False, ("short",)),
    Case("landing_with_a_spin", "drop", spun_block, 105, 140, ("short",)),
    Case("assembly_of_a_bad_product", "picture", printed_instruction, 1.0, 0.1,
         ("refused", "not good to print: settle these first"), args=("--assembly",)),
    Case("declared_base_too_close", "requests", short_contact, 0.5, 0.42, hit("off", "at_risk", "rear", "strip")),
    # The window must reach 11 * tan(30) = 6.35 (and 11 * tan(20) = 4.0 upwards).
    Case("camera_sees_housing", "sight", lambda r: camera(r, cone_deg=60), 6.55, 6.15,
         ("cam", "wall")),
    Case("lens_sees_housing", "sight", lambda r: camera(r, fov_deg=(60, 40)), 6.45, 6.25,
         ("cam", "wall")),
    Case("cable_before_lens", "sight", cable_in_view, 4.9, 4.4, ("cam", "lead")),
    Case("cliff_seen_late", "sight", cliff, 34, 31.7, ("cliff", "late")),
    # Lowest gap 0.5 at inside = 11.245.
    Case("lid_over_cell", "stack", cell_box, 11.30, 11.20, ("lid", "at_risk")),
    Case("cell_too_thick", "stack", cell_box, 11.30, 10.50, ("lid", "exceeded")),
    # Highest gap 2.0 at inside = 11.345.
    Case("cell_rattles", "stack", lambda h: cell_box(h, at_most=2.0), 11.30, 11.40,
         ("lid", "at_risk")),
    # Measured +-0.05: lowest 0.996 * 11.5 - m - 0.25 >= 0.5 while m <= 10.70.
    Case("measured_cell_thicker", "stack", lambda m: cell_box(11.5, measured={"cell": m}),
         10.6, 10.9, ("lid", "at_risk")),
    # Centre of mass at x = 19 and 21.
    Case("robot_head_far", "rest", robot, 38, 42, ("tips",)),
    Case("robot_head_heavy", "rest", lambda g: robot(50, g), 60, 80, ("tips",)),
    Case("board_under_shelf", "disassemble", shelf_over_board, -1.05, 0.5, ("stuck", "board")),
    Case("board_close_to_shelf", "disassemble", shelf_over_board, -1.05, -0.3,
         ("at_risk", "board")),
    Case("covered_board_under_shelf", "disassemble", covered_board, -1.05, 0.5, ("stuck", "board"),
         args=("--body", "board")),
    Case("arch_pad_drags_out", "disassemble", arch_pad, (6.5, 0), (7.5, 0), ("at_risk", "pad")),
    Case("arch_pad_over_a_ledge", "disassemble", arch_pad, (6.5, 0, 16), (7.5, 0, 12),
         ("stuck", "pad")),
    Case("arch_pad_wall_on_a_second_move", "disassemble", arch_pad_two_moves, False, True,
         ("stuck", "pad"), soft=(("at_risk", "pad"), ("at_risk", "printer"))),
    Case("arch_pad_over_a_floor", "disassemble", arch_pad, (6.5, 0), (7.5, 1), ("stuck", "pad")),
    Case("battery_not_held", "disassemble", open_side, 0, 1, ("loose", "battery")),
    Case("lip_over_a_leaning_part", "disassemble", leaning_part, 0, 3, ("stuck", "part")),
    Case("chip_overheats", "heat", warm, 0.5, 12, ("chip", "exceeded")),
    Case("cell_cooked", "heat", warm_cell, 0.3, 12, ("cell", "exceeded")),
    Case("beam_overloaded", "strength", beam, 4, 30, ("push/beam", "exceeded")),
    Case("beam_too_thin", "strength", thinner_beam, 10, 4, ("push/beam", "exceeded")),
    # Simply supported, 300 / height^2 = 3.3 and 33.3 MPa; clamped, half of it.
    Case("beam_on_hinges", "strength", hinged_beam, 9.5, 3, ("push/beam", "exceeded")),
    Case("beam_under_its_weight", "strength", inertial_cantilever, 20, 600,
         ("push/beam", "exceeded")),
    Case("limit_of_a_body", "strength", limit_of_a_body, 12.0, 1.0, ("push/beam", "exceeded")),
    Case("limit_names_the_body", "strength", limit_names_the_body, True, False,
         ("push/beam", "unknown")),
    Case("support_of_a_case", "strength", support_of_a_case, ("push",), ("pull",),
         ("push/beam", "unknown")),
    Case("two_loads_on_a_body", "strength", two_loads, 2, 15, ("push/beam", "exceeded")),
    Case("battery_mass_in_the_field", "strength", battery_on_a_bar, 5, 50,
         ("push/beam", "exceeded")),
    Case("free_body_struck", "strength", struck_bar, True, False, ("push/beam", "exceeded")),
    Case("battery_not_joined", "strength", battery_beside, True, False, ("push", "no_joint")),
    Case("hinges_on_one_line", "strength", hinges_about_one_line, 4, 0, ("push/beam", "unknown")),
    Case("thin_wall", "printing", thin_wall, 0.9, 0.7, ("part", "thin_wall")),
    Case("narrow_slot", "printing", narrow_slot, 0.38, 0.22, ("part", "narrow_gap")),
    Case("ledge_overhang", "printing", ledge, 2.3, 2.7, ("part", "overhang")),
    Case("printing_of_another_model", "ready", posed_ledge, "ledge_overhang.bad", None, ("printing",)),
    Case("printing_of_a_body_built_otherwise", "ready", posed_ledge, "ledge_overhang.bad",
         "ledge_overhang.good", ("printing",)),
    Case("steep_slope", "printing", slope, 42, 55, ("part", "overhang")),
    Case("tooth_in_air", "printing", hanging_tooth, 0, 1, ("part", "in_air")),
    Case("does_not_fit_bed", "printing", big, 49.9, 50.1, ("part", "too_big")),
    Case("beyond_reach", "sight", wall_at_reach, 50.1, 49.9, ("cam", "wall")),
    Case("fisheye_post", "sight", fisheye, 66, 62, ("cam", "post")),
    Case("flap_sags_into_view", "sight", flap_in_state, 0, 4, ("cam", "flap")),
    Case("cell_swells", "stack", swollen_cell, 0, 1, ("lid", "exceeded")),
    Case("rib_under_cell", "stack", rib_in_cell, 0, 1, ("lid", "unknown")),
    Case("tripod_tips", "rest", tripod, -1, 1, ("tips",)),
    Case("tips_under_a_push", "rest", shallow_block, 52, 48, ("push", "tips"),
         args=("--push", "50,0,50,+Y", "--friction", "0.5")),
    Case("beam_near_limit", "strength", beam, 4, 10, ("push/beam", "at_risk")),
    Case("beam_held_by_nothing", "strength", loose_support, 0, 50, ("push/beam", "unknown")),
    Case("post_small_base", "printing", post, 6.8, 6.6, ("part", "small_base")),
    Case("long_bridge", "printing", bridged, 9.5, 10.5, ("part", "bridge")),
    Case("crumb_in_air", "printing", crumb_in_air, False, True, ("part", "in_air")),
    Case("eye_under_cover", "sight", eye_in_window, 60, 20, ("cam", "cover")),
    Case("eye_inside_body", "sight", eye_in_window, 60, -0.5, ("cam", "cover")),
    Case("lid_drawn_floating", "stack", floating_lid, 0.4, 0.6, ("lid", "unknown")),
    Case("chip_hot_at_peak", "heat", peak_load, 0.5, 12, ("chip", "at_risk")),
    Case("long_peak_through_a_pad", "heat", peak_through_a_pad, 0.5, 600, ("chip", "at_risk")),
    Case("chip_without_way_out", "heat", on_heatsink, 5, 200, ("chip", "exceeded")),
    Case("vents_into_a_slit", "heat", behind_slit, 20, 0.5, ("chip", "at_risk")),
    Case("two_slits_in_series", "heat", behind_two_slits, 20, 0.5, ("chip", "at_risk")),
    Case("slit_on_chosen_vents", "heat", behind_a_named_slit, True, False, ("chip", "at_risk")),
    Case("chip_in_the_jet", "heat", in_a_jet, 2, 200, ("chip", "at_risk")),
    Case("fan_air_escaping_beside", "heat", fan_beside, 0.01, 200, ("cell", "at_risk")),
    Case("heatsink_in_a_cooling", "heat", heatsink_in_this_cooling, 5, 200, ("chip", "exceeded")),
    Case("covered_side_share", "heat", warm_covered, 0.2, 1.0, ("chip", "at_risk")),
    Case("peak_of_a_state", "heat", peak_of_a_state, 5, FOR_GOOD, ("chip", "at_risk")),
    Case("limit_of_a_state", "heat", cell_limit_of_a_state, 60, 20, ("cell", "exceeded")),
    Case("stand_in_not_in_the_state", "strength", beam_with_a_stand_in, False, True,
         ("push/beam", "floating")),
    Case("robot_head_more_walls", "rest", filled_head, 1, 10, ("tips",)),
    Case("slope_near_45", "printing", slope, 46, 49, ("part", "overhang")),
    Case("point_off_the_face", "origin", drilled, 20, 30, ("unknown",),
         args=("plate", "22", "10", "5")),
]
