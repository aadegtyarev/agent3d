"""check: screws and wires."""
from dataclasses import replace

from agent3d import Screw, State
from agent3d.scene import Pair

from fault_base import BOUGHT, Body, Case, Step, UP, box, cad, hit, move, product, solid


def screwed(extra=(), hole=2.5, lid_hole=3.4, boss_top=20, seat=23):
    """A lid held on a boss by one M3 x 10, the seat at z = 23."""
    lid = cad.box(0, 40, 0, 30, 20, 23) - cad.cad.Pos(10, 15, 21.5) * cad.cad.Cylinder(lid_hole / 2, 5)
    base = cad.box(0, 40, 0, 30, 0, 2) + cad.box(4, 16, 9, 21, 2, boss_top)
    base -= cad.cad.Pos(10, 15, 12) * cad.cad.Cylinder(hole / 2, 18)
    screw = Screw("screw", thread_mm=3, length_mm=10, head_mm=(5.5, 3), at=(10, 15, seat),
                  axis="-Z", through={"lid": 3}, into="base", tool_mm=(6, 50), state="closed")
    return product([solid("base", base), solid("lid", lid), *extra], screws=(screw,))


def lid_fastened(by):
    """The same lid on its boss: with the screw, a declared magnet, or nothing."""
    scene, _, _ = screwed()
    if by == "screw":
        return screwed()
    parts = [part for part in scene.instances if part.id != "screw"]
    held = (Pair("lid", "base", "held", "a magnet"),) if by == "magnet" else ()
    return product(parts, pairs=held)


def lid_off(held):
    """The lid lifts in the state where the screw is out, or still in."""
    scene, states, _ = screwed()
    states["out"] = State("out", installed=("base", "lid"), absent={"screw": "taken out"})
    return scene, states, move("open", ("lid",), UP, state="closed" if held else "out")


def shelf_over(height):
    """The tool needs 3 (head) + 50 mm above the seat: up to z = 76."""
    return screwed([box("shelf", 0, 30, 0, 30, height, height + 3)])


def tilted(made, about=(1, 0, 0)):
    """The same product turned 15 degrees: its screw along none of the axes."""
    scene, states, requests = made
    turn = cad.cad.Location((0, 0, 0), about, 15)
    seat = cad.cad.Vertex(10, 15, 23).moved(turn)
    axis = cad.cad.Vertex(0, 0, -1).moved(turn)
    screw = replace(scene.screws[0], at=(seat.X, seat.Y, seat.Z), axis=(axis.X, axis.Y, axis.Z))
    parts = [cad.solid(part.id, (part.shape or cad.box(*part.bounds)).moved(turn), part.body)
             for part in scene.instances if part.id != "screw"]
    return product(parts, screws=(screw,), pairs=scene.pairs)


def tilted_under_shelf(height):
    return tilted(shelf_over(height))


def tilted_beside_rib(x):
    """A rib on the lid, glued to it: the screw passes it of the screw on its way out; the
    head reaches x = 12.75."""
    scene, states, requests = screwed([box("rib", x, x + 2, 0, 30, 23, 30)])
    glued = replace(scene, pairs=(Pair("rib", "lid", "glued", "a rib"),))
    return tilted((glued, states, requests))


def tilted_under_roof(hole):
    """A roof of one with the base, its legs on the lid, over the screw: the
    screw leaves only through the hole in it. Turned about Y, the lid slides out."""
    roof = (cad.box(0, 40, 0, 30, 30, 33) + cad.box(36, 40, 0, 30, 23, 30)
            + cad.box(0, 4, 0, 30, 23, 30))
    roof -= cad.cad.Pos(10, 15, 31.5) * cad.cad.Cylinder(hole / 2, 5)
    scene, states, requests = screwed([solid("roof", roof)])
    glued = replace(scene, pairs=(Pair("roof", "base", "glued", "one print"),
                                  Pair("lid", "base", "slides", "it slides out"),
                                  Pair("lid", "roof", "slides", "it slides out")))
    return tilted((glued, states, requests), (0, 1, 0))


def wall_beside(room):
    """The tool is 6 mm thick: its side is at x = 13."""
    return screwed([box("wall", 13 + room, 15 + room, 0, 30, 30, 60)])


def wired(points, bodies, diameter=2.0, requests=None, **wire):
    cable = cad.wire("lead", points, ("a", "b"), diameter_mm=diameter, **wire)
    names = [p.id for p in bodies]
    mated = {("led", "lid"): "glued"} if "led" in names else {}
    return product([*bodies, cable], requests, mated=mated)


def lamp(slack):
    """The lid with the far connector lifts 30 mm: the ends get 41 mm apart,
    the wire is 11 mm and the slack."""
    ends = [box("a", 7, 13, 7, 13, 0, 5), box("b", 7, 13, 7, 13, 16, 20),
            box("lid", 0, 20, 0, 20, 20, 22)]
    return wired([(10, 10, 5), (10, 10, 16)], ends, slack_mm=slack,
                 requests=move("open", ("lid", "b"), UP))


def corner(leg):
    """A 2 mm wire: inside radius 4 mm, the centre line 5: legs of 5 mm."""
    ends = [box("a", -4, 0, -3, 3, -3, 3), box("b", leg - 3, leg + 3, leg, leg + 4, -3, 3)]
    return wired([(0, 0, 0), (leg, 0, 0), (leg, leg, 0)], ends)


def through_wall(hole):
    """A 2 mm wire through a wall with a hole of this diameter."""
    wall = cad.box(10, 12, -6, 6, -6, 6)
    if hole:
        wall -= cad.cad.Pos(11, 0, 0) * cad.cad.Rot(0, 90, 0) * cad.cad.Cylinder(hole / 2, 4)
    ends = [box("a", -4, 0, -3, 3, -3, 3), box("b", 22, 26, -3, 3, -3, 3), solid("wall", wall)]
    return wired([(0, 0, 0), (22, 0, 0)], ends)


def loose_end(away):
    """The wire ends `away` from its second connector."""
    ends = [box("a", -4, 0, -3, 3, -3, 3), box("b", 20 + away, 24 + away, -3, 3, -3, 3)]
    return wired([(0, 0, 0), (20, 0, 0)], ends)


def under_lid(top):
    """The wire loops up to `top` under a lid whose underside is at z = 20."""
    ends = [box("a", -6, 0, -3, 3, 0, 6), box("b", 30, 36, -3, 3, 0, 6),
            box("lid", -6, 36, -5, 5, 20, 22)]
    z = top - 1
    return wired([(0, 0, 3), (8, 0, 3), (8, 0, z), (22, 0, z), (22, 0, 3), (30, 0, 3)], ends)


def wall_as_end(end):
    """Guide, "An end body is a connector...": within end_mm of the point the
    wire is not judged against it, so a wall named in `ends` needs no hole."""
    ends = [box("a", -4, 0, -3, 3, -3, 3), box("b", 20, 20 + end, -6, 6, -6, 6)]
    cable = cad.wire("lead", [(0, 0, 0), (20 + min(end, 1.5), 0, 0)], ("a", "b"), diameter_mm=2)
    return product([*ends, cable])


def screw_into(bottom):
    """The pilot hole starts at z = `bottom`; the screw's tip is at z = 13."""
    base = cad.box(0, 40, 0, 30, 0, 2) + cad.box(4, 16, 9, 21, 2, 20)
    base -= cad.cad.Pos(10, 15, (bottom + 21) / 2) * cad.cad.Cylinder(1.25, 21 - bottom)
    scene, states, requests = screwed()
    instances = tuple(solid("base", base) if i.id == "base" else i
                      for i in scene.instances if i.id != "screw")
    return product(list(instances), screws=scene.screws)


def thin_lid(thickness):
    """The record says 3 mm of lid; the lid drawn is thinner."""
    scene, _, _ = screwed()
    screw = scene.screws[0]
    lid = cad.box(0, 40, 0, 30, 20, 20 + thickness) - cad.cad.Pos(10, 15, 21.5) * cad.cad.Cylinder(1.7, 5)
    base = next(i for i in scene.instances if i.id == "base")
    screw = screw._replace(at=(10, 15, 20 + thickness)) if hasattr(screw, "_replace") else \
        Screw("screw", thread_mm=3, length_mm=10, head_mm=(5.5, 3), at=(10, 15, 20 + thickness),
              axis="-Z", through={"lid": 3}, into="base", tool_mm=(6, 50), state="closed")
    return product([base, solid("lid", lid)], screws=(screw,))


def speck_in_tool(x):
    """A speck of 0.5 mm wholly inside the screwdriver's cylinder (radius 3)."""
    return screwed([box("speck", x, x + 0.5, 15, 15.5, 50, 50.5)])


def three_legs(middle):
    """Two corners of 90 degrees share the middle leg: each takes 5 mm of it."""
    ends = [box("a", -4, 0, -3, 3, -3, 3), box("b", 8, 14, middle - 3, middle + 3, -3, 3)]
    return wired([(0, 0, 0), (8, 0, 0), (8, middle, 0), (0, middle, 0)],
                 [ends[0], box("b", -4, 0, middle - 3, middle + 3, -3, 3)])


def sharp_turn(leg):
    """A turn of 135 degrees: the bend of 5 mm needs legs of 5 * tan(67.5) = 12.07."""
    far = (leg - leg * 0.7071, leg * 0.7071, 0)
    ends = [box("a", -4, 0, -3, 3, -3, 3),
            box("b", far[0] - 3, far[0], far[1], far[1] + 3, -3, 3)]
    return wired([(0, 0, 0), (leg, 0, 0), far], ends)


def cut_cable(bought):
    """A ready cable of `bought` mm on a path of 30."""
    ends = [box("a", -6, 0, -3, 3, -3, 3), box("b", 30, 36, -3, 3, -3, 3)]
    return wired([(0, 0, 0), (30, 0, 0)], ends, bought_mm=bought)


def swung_end(slack):
    """A lid turns 180 degrees about x = 0 and takes the far end with it: the
    ends start 20 apart and get 20 + hypot(20, 20) = 48.28 apart on the way."""
    ends = [box("a", 17, 23, -3, 3, -5, 0), box("b", 17, 23, -3, 3, 20, 24)]
    return wired([(20, 0, 0), (20, 0, 20)], ends, slack_mm=slack,
                 requests=move("open", ("b",), Step(angle_deg=-180, about=(0, 0, 0),
                                                    turn_axis="+Y")))


def wire_beside_board(gap):
    """A board leaves along X past a wire that runs `gap` above it: 1 mm needed."""
    ends = [box("a", 30, 36, -9, -3, 0, 12), box("b", 30, 36, 23, 29, 0, 12)]
    z = 2 + gap + 1
    return wired([(33, -3, z), (33, 23, z)], [*ends, box("board", 0, 20, 0, 20, 0, 2)],
                 requests=move("out", ("board",), Step("+X", 40)))


def counterbore(bore):
    """The head sits 3 mm deep in a bore of the lid; the screwdriver is 6 mm."""
    scene, _, _ = screwed()
    lid = cad.box(0, 40, 0, 30, 20, 26) - cad.cad.Pos(10, 15, 23) * cad.cad.Cylinder(1.7, 8)
    lid -= cad.cad.Pos(10, 15, 24.5) * cad.cad.Cylinder(bore / 2, 3)
    base = next(i for i in scene.instances if i.id == "base")
    return product([base, solid("lid", lid)], screws=scene.screws)


def long_screw_short_driver(height):
    """tool_mm[1] = 5 < length 10: the screw must still get out: 23 + 3 + 10 = 36."""
    scene, _, _ = screwed()
    screw = Screw("screw", thread_mm=3, length_mm=10, head_mm=(5.5, 3), at=(10, 15, 23),
                  axis="-Z", through={"lid": 3}, into="base", tool_mm=(6, 5), state="closed")
    others = [i for i in scene.instances if i.id != "screw"]
    return product([*others, box("shelf", 0, 30, 0, 30, height, height + 3)], screws=(screw,))


def flap_over_screw(sag):
    """A soft flap is drawn beside the screw and sags over it in the state."""
    scene, _, _ = screwed()
    flap = cad.box(18, 26, 12, 18, 40, 41)
    others = [i for i in scene.instances if i.id != "screw"]
    return product([*others, solid("flap", flap, BOUGHT)], screws=scene.screws,
                   shapes={"flap": cad.cad.Pos(-sag, 0, 0) * flap} if sag else {})


def end_past_the_nut(hole):
    """An M4 x 10 whose end stands out of its nut, drawn with the tapping hole:
    it turns out, unless the hole above it, in a roof of the lid, is narrower than
    its head of 7 mm."""
    lid = cad.box(0, 30, 0, 30, 20, 23) - cad.cad.Pos(15, 15, 21.5) * cad.cad.Cylinder(2.25, 5)
    nut = cad.box(11, 19, 11, 19, 17, 20) - cad.cad.Pos(15, 15, 18.5) * cad.cad.Cylinder(1.65, 3)
    lid += cad.box(0, 3, 0, 30, 23, 40) + (cad.box(0, 30, 0, 30, 40, 42)
                                           - cad.cad.Pos(15, 15, 41) * cad.cad.Cylinder(hole / 2, 2))
    screw = Screw("screw", thread_mm=4, length_mm=10, head_mm=(7, 3), at=(15, 15, 23),
                  axis="-Z", through={"lid": 3}, into="nut", tool_mm=(8, 5), state="closed")
    return product([solid("nut", nut, Body(material="bought_generic", made="bought", thread=True,
                                           hole=True)),
                    solid("lid", lid)],
                   screws=(screw,))


def roof_of_the_nut(hole, length=10):
    """An M4 x 10 in the floor of a closed frame that is its own nut: the head
    of 7 mm must pass the hole in the roof. What it hits of a roof with a hole
    of 6.4 mm is less than what the thread shares with the frame."""
    frame = (cad.box(-8, 8, -8, 8, -14, 31) - cad.box(-5, 5, -5, 5, 0, 30)
             - cad.cylinder(3.3, -12, 0) - cad.cylinder(hole, 29, 32))
    screw = Screw("screw", thread_mm=4, length_mm=length, head_mm=(7, 3), at=(0, 0, 0),
                  axis="-Z", through={}, into="nut", tool_mm=(8, 5), state="closed")
    return product([solid("nut", frame, Body(material="bought_generic", made="bought",
                                             thread=True, hole=True))], screws=(screw,))


def sat(result, *bodies):
    return hit("screw:screw", result, *bodies)


SHUT = "assembled:closed"
CASES = [
    Case("screw_forgotten", "requests", lid_fastened, "screw", "none", ("not_held", "lid")),
    Case("magnet_not_said", "requests", lid_fastened, "magnet", "none", ("not_held", "lid")),
    Case("tool_under_shelf", "requests", shelf_over, 76.05, 75.95, sat("blocked", "tool:screw", "shelf")),
    Case("tool_under_shelf_tilted", "requests", tilted_under_shelf, 76.05, 75.95,
         sat("blocked", "tool:screw", "shelf")),
    Case("screw_passes_rib_tilted", "requests", tilted_beside_rib, 14.5, 13.05,
         hit("apart:closed", "at_risk", "screw", "rib")),
    Case("screw_under_roof_tilted", "requests", tilted_under_roof, 10, 5,
         hit("apart:closed", "unknown", "screw", "roof")),
    Case("tool_by_wall", "requests", wall_beside, 0.05, -0.05, sat("blocked", "tool:screw", "wall")),
    # Guide: a thread farther than 0.1 mm from the shank holds nothing.
    Case("thread_in_wide_hole", "requests", lambda d: screwed(hole=d), 3.1, 3.3,
         sat("blocked", "screw", "base")),
    Case("boss_too_low", "requests", lambda top: screwed(boss_top=top), 20, 18,
         sat("blocked", "screw", "base")),
    # Guide: a hole for the shank is at least 0.75 * 3 = 2.25 mm.
    Case("lid_hole_small", "requests", lambda d: screwed(lid_hole=d), 3.4, 2.0,
         sat("blocked", "screw", "lid")),
    Case("head_in_the_air", "requests", lambda z: screwed(seat=z), 23, 23.5,
         sat("blocked", "screw", "lid")),
    Case("lid_still_screwed", "requests", lid_off, False, True, hit("open", "blocked", "lid", "screw")),
    Case("wire_too_short", "requests", lamp, 30.05, 29.95, hit("wire:lead", "blocked", "lead")),
    Case("wire_bent_tight", "requests", corner, 5.05, 4.95, hit("wire:lead", "at_risk", "lead")),
    Case("wire_no_hole", "requests", through_wall, 2.1, 0, hit(SHUT, "blocked", "lead", "wall")),
    Case("wire_hole_small", "requests", through_wall, 2.1, 1.9, hit(SHUT, "blocked", "lead", "wall")),
    Case("wire_loose_end", "requests", loose_end, 0.45, 0.55, hit("wire:lead", "blocked", "lead")),
    Case("wire_pinched", "requests", under_lid, 19.95, 20.05, hit(SHUT, "blocked", "lead", "lid")),
    Case("limit_wall_as_wire_end", "requests", wall_as_end, 1.5, 2, None),
    Case("pilot_too_shallow", "requests", screw_into, 12.9, 13.5, sat("blocked", "screw", "base")),
    Case("lid_thinner_than_record", "requests", thin_lid, 3, 2, sat("blocked", "screw", "lid")),
    Case("speck_in_tool", "requests", speck_in_tool, 13.1, 10.5,
         sat("blocked", "tool:screw", "speck")),
    Case("wire_shared_leg", "requests", three_legs, 10.05, 9.95,
         hit("wire:lead", "at_risk", "lead")),
    Case("wire_sharp_turn", "requests", sharp_turn, 12.2, 11.9, hit("wire:lead", "at_risk", "lead")),
    Case("wire_bought_short", "requests", cut_cable, 30.05, 29.95,
         hit("wire:lead", "blocked", "lead")),
    Case("wire_swung_lid", "requests", swung_end, 28.35, 28.2, hit("wire:lead", "blocked", "lead")),
    Case("wire_over_board", "requests", wire_beside_board, 1.05, 0.95,
         hit("out", "at_risk", "board", "lead")),
    Case("screw_in_counterbore", "requests", counterbore, 6.2, 5.8,
         sat("blocked", "tool:screw", "lid")),
    Case("screw_cannot_get_out", "requests", long_screw_short_driver, 36.05, 35.95,
         sat("blocked", "tool:screw", "shelf")),
    Case("end_past_nut", "requests", end_past_the_nut, 10, 6,
         hit("apart:closed", "unknown", "screw", "lid")),
    Case("roof_of_nut", "requests", roof_of_the_nut, 10, 6.4,
         hit("apart:closed", "unknown", "screw", "nut")),
    Case("roof_of_nut_short_screw", "requests", lambda hole: roof_of_the_nut(hole, 4), 10, 6.4,
         hit("apart:closed", "unknown", "screw", "nut")),
    Case("flap_sags_over_screw", "requests", flap_over_screw, 0, 8,
         sat("blocked", "tool:screw", "flap")),
]
