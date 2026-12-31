"""check: lids, ribs, turning, what stands assembled, connectors, state shapes."""
import math
from dataclasses import replace

from build123d import Pos, Rotation

from agent3d import Body
from agent3d.scene import Pair

from fault_base import (BOUGHT, Case, NO_APART, PRINTED, Step, UP, box, cad, hit, move, product,
                        solid)
from kicad_fixture import housed


def kicad_board(moved):
    """A board of a KiCad file in a housing: (cut-out, post) moved, mm."""
    main, tray, lid, plug = housed(*moved)
    parts = (*main.instances, solid("tray", tray), solid("lid", lid),
             solid("plug", plug, Body(material="bought_generic", made="bought", source="x")))
    pairs = (*main.pairs, Pair("main", "tray", "slides", "on the pins"),
             Pair("main", "tray", "held", "the lid, not drawn"),
             Pair("lid", "tray", "held", "screws, not drawn"),
             Pair("plug", "main.J1", "held", "its latch"))
    return product(parts, move("out", ("plug",), Step("-X", 15)), mated=main.mated, pairs=pairs)


def lipped(gap, lip=3.0):
    """A lid on a 60 x 40 box with a lip `gap` inside its walls. Printed pair:
    2 * (0.15 + 0.004 * 60) = 0.78 mm."""
    tray = cad.box(0, 60, 0, 40, 0, 20) - cad.box(2, 58, 2, 38, 2, 21)
    ring = cad.box(2 + gap, 58 - gap, 2 + gap, 38 - gap, 20 - lip, 20)
    ring -= cad.box(4, 56, 4, 36, 10, 21)
    lid = cad.box(0, 60, 0, 40, 20, 22) + ring
    return product([solid("tray", tray), solid("lid", lid)], move("open", ("lid",), UP))


def caught_in_shell(lip):
    """A cup in a shell open below, with `lip` of the shell under its flange:
    with a lip nothing takes the cup out. The cup rests 1.5 mm above it."""
    shell = cad.box(0, 30, 0, 20, 0, 14) - cad.box(2, 28, 2, 18, -1, 12)
    if lip:
        shell += cad.box(2, 2 + lip, 2, 18, 0, 1) + cad.box(28 - lip, 28, 2, 18, 0, 1)
    cup = cad.box(6, 24, 6, 14, 2.5, 8) + cad.box(3, 27, 6, 14, 2.5, 4)
    return product([solid("shell", shell), solid("cup", cup)])


def drawn_into_rail(sink):
    """The slider drawn `sink` into the rail it is declared to slide on."""
    return product([box("rail", 0, 60, 0, 10, 0, 2), box("slider", 0, 10, 0, 10, 2 - sink, 6)],
                   move("out", ("slider",), Step("+X", 60)),
                   pairs=(Pair("slider", "rail", "slides", "on the rail"),))


def sliding_pair(bump):
    """A slider on a rail it touches all the way, declared to slide; `bump` of
    the rail on the way drives into it."""
    rail = cad.box(0, 60, 0, 10, 0, 2)
    if bump:
        rail += cad.box(25, 27, 0, 10, 2, 2 + bump)
    return product([solid("rail", rail), box("slider", 0, 10, 0, 10, 2, 6)],
                   move("out", ("slider",), Step("+X", 60)),
                   pairs=(Pair("slider", "rail", "slides", "on the rail"),))


def post_by_rib(depth):
    """A slab with a thin post, drawn out 100 mm along +Y past a rib that stands
    `depth` mm into the way of the post; the post is met for only 3 mm of the
    travel, between the poses of an even grid."""
    slab = cad.box(0, 20, 0, 80, 0, 3) + cad.box(8, 12, 60, 61, 3, 10)
    rib = cad.box(12 - depth, 20, 105, 107, 6, 12) + cad.box(-5, 25, 0, 200, 12, 14)
    return product([solid("slab", slab), solid("wall", rib)], move("out", ("slab",), Step("+Y", 100)))


def glued_sunk(sink):
    """A tape glued to its base, drawn `sink` into it; a glue line of 0.5 mm in the why does not
    make an overlap at rest right: only `mated` has that."""
    return product([box("base", 0, 20, 0, 20, 0, 5), box("tape", 0, 20, 0, 20, 5 - sink, 6)],
                   pairs=(Pair("tape", "base", "glued", "tape on a 0.5 mm glue line"),))


def walled_in_group(roof):
    """A shell locks a plate in its housing, so the two of the request `pull`,
    shell and the core in it, leave as one step; the cavity of the shell ends
    at `roof`: below the top, 38, the core is walled in."""
    shell = (cad.box(0, 30, 0, 30, 8, 38) - cad.box(5, 25, 5, 25, 13, roof)
             + cad.box(12, 18, 12, 18, 2.5, 8))
    housing = (cad.box(-5, 35, -5, 35, 0, 8) - cad.box(-2, 40, -2, 32, 2, 6)
               - cad.box(11, 19, 11, 19, 6, 9))
    plate = cad.box(0, 45, 0, 30, 3, 5) - cad.box(11, 19, 11, 19, 3, 5)
    return product([box("core", 10, 20, 10, 20, 18, 28), solid("shell", shell),
                    solid("housing", housing), solid("plate", plate)],
                   move("pull", ("core", "shell"), Step("+Z", 60)))


def sealed_cup(elsewhere):
    """A cup with a cover walled in it lifts out of a house as one group (the request `lift`),
    and inside it the cover has no way out: that is judged in the model `elsewhere`, or here."""
    house = cad.box(0, 40, 0, 40, 0, 40) - cad.box(5, 35, 5, 35, 5, 41)
    cup = cad.box(10, 30, 10, 30, 8, 30) - cad.box(12, 28, 12, 28, 10, 28)
    scene, states, requests = product(
        [solid("house", house), solid("cup", cup), box("cover", 13, 27, 13, 27, 11, 27)], move("lift", ("cup", "cover"), Step("+Z", 50)),
        pairs=(Pair("cup", "house", "held", "its weight"), Pair("cover", "cup", "held", "its weight")))
    if elsewhere:
        requests["lift"]["apart_in"] = elsewhere
    return scene, states, requests


def powered(name):
    """A state that gives power to a body by this name."""
    scene, states, requests = product([box("main.REL1", 0, 10, 0, 10, 0, 6)])
    return scene, {"closed": replace(states["closed"], power_w={name: 0.4})}, requests


def boxed_faces(faces):
    """A body given as the first faces of a 20 mm cube: five of them enclose nothing."""
    from build123d import Box, Shell, Solid
    shell = Shell(Box(20, 20, 20).faces()[:faces])
    return product([solid("moss", Solid(shell) if faces == 6 else shell)])


def accepted_gap(gap):
    """A slider passes a rib `gap` beside it, below the clearance; 0.5 is accepted."""
    return product([box("rib", 20, 22, 10 + gap, 14, 0, 6), box("slider", 0, 10, 0, 10, 0, 6)],
                   move("out", ("slider",), Step("+X", 40)),
                   pairs=(Pair("slider", "rib", "accepted", "tried on a print", gap_mm=0.5),))


def rib_beside_seat(high):
    """A part lifts off a floor; a rib of the floor `gap` beside it, `high` above. Bought: 1 mm."""
    def scene(gap):
        seat = cad.box(0, 14, 0, 10, 0, 1) + cad.box(10 + gap, 14, 0, 10, 1, 1 + high)
        return product([solid("seat", seat, BOUGHT), box("part", 0, 10, 0, 10, 1, 3)],
                       move("up", ("part",), UP))
    return scene


def ribs_beside_seat(*ribs):
    """A part lifts off a floor; ribs (side, aside, high) of the floor beside it, each
    `aside` + `back` away: with `back` = 0 one is nearer than the 1 mm needed."""
    def scene(back):
        seat = cad.box(-6, 16, 0, 10, 0, 1)
        for side, aside, high in ribs:
            x = (10 + aside + back, 16) if side > 0 else (-6, -aside - back)
            seat += cad.box(*x, 0, 10, 1, 1 + high)
        return product([solid("seat", seat, BOUGHT), box("part", 0, 10, 0, 10, 1, 3)],
                       move("up", ("part",), UP))
    return scene


def lid_in_stepped_rim(back):
    """A 60 x 40 printed lid in a rim of two steps, `back` farther out; 0.78 mm needed."""
    tray = cad.box(-5, 65, -5, 45, 0, 20)
    for aside, high in ((0.2, 0.47), (0.43, 0.78)):
        a = aside + back
        tray += (cad.box(-5, 65, -5, 45, 20, 20 + high)
                 - cad.box(-a, 60 + a, -a, 40 + a, 20, 20 + high))
    return product([solid("tray", tray), solid("lid", cad.box(0, 60, 0, 40, 20, 22))],
                   move("open", ("lid",), UP))


def rib_on_the_way(gap):
    """A board slides 40 mm out; half way a rib `gap` above it. Bought: 1 mm."""
    return product([box("board", 0, 20, 0, 20, 0, 2),
                    box("rib", 30, 32, 0, 20, 2 + gap, 8)],
                   move("out", ("board",), Step("+X", 40)))


def thin_rib(into):
    """A 0.05 mm sheet in the middle of a 100 mm stroke; `into` > 0 is in the way."""
    return product([box("board", 0, 2, 0, 20, 0, 2),
                    box("sheet", 51.3, 51.35, 0, 20, 2 - into, 8)],
                   move("out", ("board",), Step("+X", 100)))


def hinged(gap):
    """A lid turns up about its back edge under a shelf. Its far lower corner
    rises to 22 + hypot(40, 2) = 62.05 mm. Bought: 1 mm."""
    swing = Step(angle_deg=-110, about=(0, 0, 22), turn_axis="+Y")
    top = 62.05 + gap
    return product([box("lid", 0, 40, 0, 20, 20, 22),
                    box("shelf", -10, 20, 0, 20, top, top + 5)],
                   move("open", ("lid",), swing))


def pin_by_the_arc(radius):
    """A pin 0.5 mm thick at 45 degrees beside the arc of that corner (40.05)."""
    at = radius * 0.7071
    return product([box("lid", 0, 40, 0, 20, 20, 22),
                    box("pin", at - 0.25, at + 0.25, 5, 6, 22 + at - 0.25, 22 + at + 0.25)],
                   move("open", ("lid",), Step(angle_deg=-90, about=(0, 0, 22),
                                               turn_axis="+Y")))


def battery_under_lid(gap, measured=True):
    """A battery under a lid that lifts off; `gap` is left above it."""
    cell = BOUGHT if measured else BOUGHT.__class__(
        material="bought_generic", made="bought", measured=False)
    return product([box("battery", 5, 25, 5, 15, 0, 20 - gap, cell),
                    box("lid", 0, 30, 0, 20, 20, 22)], move("open", ("lid",), UP))


def unmeasured_battery(gap):
    return battery_under_lid(gap, measured=False)


def unmeasured_battery_held(gap):
    """The same, the lid held and the battery in it: only the gap is left to find. 1.0 mm is
    asked of a measured battery, 2.0 of this one."""
    scene, states, requests = unmeasured_battery(gap)
    return replace(scene, pairs=(Pair("lid", "battery", "held", "its latch"),
                                 Pair("battery", "lid", "held", "its pocket"))), states, requests


def taller_in_own_scene(gap):
    """The request brings its own scene with another battery."""
    scene, states, requests = battery_under_lid(5)
    requests["open"]["scene"] = battery_under_lid(gap)[0]
    return scene, states, requests


def grown_by_variant(grow):
    scene, states, requests = battery_under_lid(1.05)
    return scene, states, requests


def plug_before_wall(room):
    """A plug is pulled 10 mm towards a wall `room` away. Bought: 1 mm."""
    return product([box("plug", 0, 8, 0, 6, 0, 6),
                    box("wall", 8 + room, 10 + room, -5, 10, -5, 10)],
                   move("pull", ("plug",), Step("+X", 10)))


def plug_in_socket(hook):
    """A plug pressed 3 mm into a block (mated) is pulled out; `hook` is the
    length of a catch of the socket that hangs in its way."""
    socket = cad.box(0, 5, 0, 10, 0, 10)
    if hook:
        socket += cad.box(0, 13 + hook, 0, 10, 11, 12)
        socket += cad.box(13, 13 + hook, 0, 10, 2 if hook > 2 else 6, 11)
    plug = cad.box(2, 12, 2, 8, 2, 8)
    return product([solid("socket", socket), solid("plug", plug)],
                   move("pull", ("plug",), Step("+X", 20)),
                   mated={("plug", "socket"): "pressed in 3 mm"})


def clip_in_wall(depth):
    """A clip of the lid drawn `depth` into the wall: 1 x 1 mm of contact."""
    lid = cad.box(0, 20, 0, 20, 10, 12) + cad.box(2 - depth, 3, 5, 6, 9, 10)
    wall = cad.box(0, 2, 0, 20, 0, 10)
    return product([solid("wall", wall), solid("lid", lid)])


def cushion(room):
    """A soft cushion 16 wide bulges to 19.6 when squeezed; walls `room` beside it."""
    drawn = cad.box(-8, 8, -8, 8, 0, 10)
    buckled = cad.box(-9.8, 9.8, -8, 8, 0, 4)
    walls = (cad.box(-12, -9.8 - room, -8, 8, 0, 3) + cad.box(9.8 + room, 12, -8, 8, 0, 3)
             + cad.box(-12, 12, -8, 8, -2, 0))
    return product([solid("walls", walls), solid("cushion", drawn)],
                   shapes={"cushion": buckled})


def pressed_button(gap):
    """A sprung button stands 2 mm lower in the state and is pulled out past a
    rail `gap` beside it. Bought: 1 mm."""
    low = Pos(0, 0, -2) * cad.box(0, 6, 0, 6, 4, 8)
    return product([solid("button", cad.box(0, 6, 0, 6, 4, 8), BOUGHT),
                    box("rail", 6 + gap, 9 + gap, 0, 6, -1, 2.5)],
                   move("out", ("button",), Step("+Y", 10)), shapes={"button": low})


def shifted_through_wall(shift):
    """A shift is not checked, only its end: here it jumps over a wall."""
    return product([box("part", 0, 5, 0, 5, 0, 5), box("wall", 10, 12, -5, 10, -5, 10)],
                   move("jump", ("part",), [Step("+X", shift, mode="shift"),
                                            Step("+Z", 30)]))


def block_over_crumb(radius):
    """A solid block turns over a crumb of 0.1 mm: inside its sweep, or beyond it
    (the far corner is at 40.05)."""
    at = radius * 0.7071
    return product([box("block", 0, 40, -10, 10, 20, 22),
                    box("crumb", at, at + 0.1, 0, 0.1, 22 + at, 22 + at + 0.1)],
                   move("open", ("block",), Step(angle_deg=-90, about=(0, 0, 22),
                                                 turn_axis="+Y")))


def second_leg(post):
    """Up 10, then 30 along X past a post whose face is `post` above the lid."""
    return product([box("lid", 0, 10, 0, 10, 0, 2),
                    box("post", 25, 27, 0, 10, 12 + post, 20)],
                   move("off", ("lid",), [Step("+Z", 10), Step("+X", 30)]))


def slid_or_lifted(slide):
    """A board that stands on its support, lifted (sound) or dragged along it."""
    return product([box("board", 0, 20, 0, 20, 2, 4), box("shelf", -5, 60, -5, 25, 0, 2)],
                   move("out", ("board",), Step("+X" if slide else "+Z", 10)))


def long_rail(gap):
    """A printed rail of 200 mm: 0.15 + 0.004 * 200 + 0.5 bought = 1.45 mm."""
    return product([box("slider", 0, 10, 0, 10, 0, 5),
                    box("rail", -50, 150, 10 + gap, 14 + gap, 0, 5, PRINTED)],
                   move("out", ("slider",), Step("+X", 40)))


def of_material(name):
    body = Body(material=name, made="printed", hole=False)
    return product([box("lid", 0, 20, 0, 20, 10, 12, body), box("wall", 25, 27, 0, 20, 0, 20)],
                   move("open", ("lid",), UP))


def lip(height):
    return lambda gap: lipped(gap, height)


def shifted_into_wall(shift):
    """A shift is not checked, but its end is, by the step that follows."""
    return product([box("part", 0, 5, 0, 5, 0, 5), box("wall", 10, 12, -5, 10, -5, 10)],
                   move("jump", ("part",), [Step("+X", shift, mode="shift"), Step("+Z", 30)]))


def lift_then_turn(gap):
    """The hinge rides up 10 mm before the lid turns: the corner reaches 72.05."""
    swing = Step(angle_deg=-110, about=(0, 0, 32), turn_axis="+Y")
    return product([box("lid", 0, 40, 0, 20, 20, 22),
                    box("shelf", -10, 20, 0, 20, 72.05 + gap, 80)],
                   move("open", ("lid",), [Step("+Z", 10), swing]))


def plug_through_web(web):
    """A web of the socket, `web` mm thick, across the way of a mated plug."""
    socket = cad.box(0, 5, 0, 10, 0, 10)
    if web:
        socket += cad.box(0, 14, 0, 10, 11, 12) + cad.box(13, 13 + web, 0, 10, 6, 11)
    plug = cad.box(2, 12, 2, 8, 2, 8)
    return product([solid("socket", socket), solid("plug", plug)],
                   move("pull", ("plug",), Step("+X", 20)), mated={("plug", "socket"): "pressed 3 mm in"})


OPEN = hit("open", "at_risk", "lid", "tray")
SHUT = "assembled:closed"
def lid_left_out(absent):
    """A lid through the wall of its box, which nobody sees while no state holds it."""
    lid = (0, 20, 0, 20, 10, 12) if not absent else (0, 20, 0, 20, 5, 7)
    return product([box("box", 0, 20, 0, 20, 0, 10), box("lid", *lid)], absent=absent)


def board_from(source):
    """A bought board on a plate; its sizes come from a drawing, or from memory."""
    bought = Body(material="bought_generic", made="bought", source=source)
    return product([box("plate", 0, 20, 0, 20, 0, 2), box("board", 2, 18, 2, 18, 2, 4, bought)])


def declared_switch(over, why="the switch sits in its bay"):
    """A switch in a tray, meant to touch (`mated`): `over` mm of it are in the
    wall, or that much room beside it with a negative number."""
    tray = cad.box(0, 30, 0, 20, 0, 15) - cad.box(2, 28, 2, 18, 2, 16)
    return product([solid("tray", tray), box("switch", 2 - over, 12 - over, 6, 14, 2, 8)],
                   mated={("switch", "tray"): why})


def declared_switch_said(over):
    """The same, and the why says how far it goes in: 0.8 mm."""
    return declared_switch(over, "the switch presses 0.8 mm into the wall")


def lipped_cup(lip):
    """A cup under an open case, `lip` mm of one wall under its flange: off only
    by a short shift, which `ready` does not search."""
    case = cad.box(0, 30, 0, 20, 0, 12) - cad.box(2, 28, 2, 18, -1, 10)
    if lip:
        case += cad.box(2, 2 + lip, 2, 18, 0, 1)
    cup = cad.box(4, 26, 4, 16, 1, 6) + cad.box(3, 27, 4, 16, 1, 2)
    return product([solid("case", case), solid("cup", cup)],
                   pairs=(Pair("cup", "case", "held", "its weight"),))


def lipped_cup_tilted(declared):
    """The same cup turned 37 degrees about X: the way `disassemble` finds (a
    short shift, then straight out along the tilted axis) declared by a vector."""
    turn = Rotation(37, 0, 0)
    case = cad.box(0, 30, 0, 20, 0, 12) - cad.box(2, 28, 2, 18, -1, 10) + cad.box(2, 4, 2, 18, 0, 1)
    cup = cad.box(4, 24, 4, 16, 2, 7) + cad.box(3, 25, 4, 16, 2, 3)
    out = (0.0, math.sin(math.radians(37)), -math.cos(math.radians(37)))
    return product([solid("case", case.moved(turn)), solid("cup", cup.moved(turn))],
                   move("cup out", ("cup",), [Step("+X", 1.6), Step(out, 7)]) if declared else None,
                   pairs=(Pair("cup", "case", "held", "its weight"),))


def tilted_slot(rib, degrees=30):
    """A block in a slot of a tray, all turned `degrees` about Y: down 0.5 mm along
    Z, then out along the slot, a vector; `rib` mm high stands in the slot."""
    turn, t = Rotation(0, degrees, 0), math.radians(degrees)
    tray = cad.box(-30, 30, -20, 20, 0, 10) - cad.box(-30, 30, -7, 7, 0, 8)
    if rib:
        tray += cad.box(16, 20, -7, 7, 0, rib)
    block = cad.box(-9.5, 9.5, -4.5, 4.5, 2, 5)
    out = (math.cos(t), 0.0, -math.sin(t))
    return product([solid("tray", tray.moved(turn)), solid("block", block.moved(turn))],
                   move("block out", ("block",), [Step("-Z", 0.5), Step(out, 42)]),
                   pairs=(Pair("block", "tray", "held", "its weight"),))


CASES = [
    Case("tilted_path_of_two_vectors", "requests", tilted_slot, 0, 4,
         hit("block out", "blocked", "block", "tray")),
    Case("tilted_way_not_declared", "requests", lipped_cup_tilted, True, False,
         ("apart:closed", "unknown", frozenset({"cup", "case"}))),
    Case("off_by_two_moves_only", "requests", lipped_cup, 0, 2,
         ("apart:closed", "unknown", frozenset({"cup", "case"}))),
    Case("power_of_no_body", "requests", powered, "main.REL1", "REL1",
         ("refused", "ValueError: state 'closed', power_w of 'REL1': the scene does not have "
                     "it; the nearest: main.REL1")),
    Case("open_shell_body", "requests", boxed_faces, 6, 5,
         ("refused", "ValueError: moss: a Shell without a volume, not a solid")),
    Case("caught_in_shell", "requests", caught_in_shell, 0, 2,
         hit("apart:closed", "unknown", "cup", "shell")),
    Case("thin_rib_on_the_way", "requests", post_by_rib, -5, 0.3,
         hit("out", "blocked", "slab", "wall")),
    Case("deep_rib_on_the_way", "requests", post_by_rib, -5, 3,
         hit("out", "blocked", "slab", "wall")),
    Case("glued_sunk_into_base", "requests", glued_sunk, 0, 0.5,
         hit("assembled:closed", "blocked", "tape", "base")),
    Case("declared_overlap_named", "requests", declared_switch, -2, 0.8,
         hit("assembled:closed", "blocked", "switch", "tray")),
    Case("declared_overlap_deeper_than_said", "requests", declared_switch_said, 0.8, 2,
         hit("assembled:closed", "blocked", "switch", "tray"),
         args=(NO_APART,)),
    Case("walled_in_group", "requests", walled_in_group, 40, 33,
         hit("apart:closed", "unknown", "core", "shell")),
    Case("sealed_cup_elsewhere", "requests", sealed_cup, "walled_in_group.good", None,
         hit("apart:closed", "unknown", "cover", "cup")),
    Case("accepted_gap_narrower", "requests", accepted_gap, 0.5, 0.3,
         hit("out", "at_risk", "slider", "rib")),
    Case("slider_in_rail", "requests", drawn_into_rail, 0, 0.5,
         hit("assembled:closed", "blocked", "slider", "rail")),
    Case("sliding_pair_bump", "requests", sliding_pair, 0, 0.2,
         hit("out", "blocked", "slider", "rail")),
    # 0.78 mm needed: 0.05 to both sides.
    Case("lip_tight", "requests", lipped, 0.83, 0.73, OPEN),
    Case("lip_into_wall", "requests", lipped, 0.83, -0.2, hit(SHUT, "blocked", "lid", "tray")),
    # A lip of 0.5 mm with 0.1 aside: after 0.39 mm of travel the gap there is still 0.1.
    Case("lip_low", "requests", lambda g: lipped(g, 0.5), 0.83, 0.1, OPEN),
    # Guide, "What seats does not see": flush, no higher than 0.1 * required_mm = 0.078.
    Case("limit_lip_lower_than_seats", "requests", lambda g: lipped(g, 0.05), 0.83, 0.0, None),
    Case("rib_close", "requests", rib_on_the_way, 1.05, 0.95, hit("out", "at_risk", "board", "rib")),
    Case("rib_in_way", "requests", rib_on_the_way, 1.05, -0.05, hit("out", "blocked", "board", "rib")),
    Case("thin_rib_mid_stroke", "requests", thin_rib, -1.05, 0.05,
         hit("out", "blocked", "board", "sheet")),
    Case("turning_lid_close", "requests", hinged, 1.1, 0.95, hit("open", "at_risk", "lid", "shelf")),
    Case("turning_lid_hits", "requests", hinged, 1.1, -0.1, hit("open", "blocked", "lid", "shelf")),
    Case("turning_lid_thin_pin", "requests", pin_by_the_arc, 41.6, 39.5,
         hit("open", "blocked", "lid", "pin")),
    Case("battery_close", "requests", battery_under_lid, 1.05, 0.95,
         hit("open", "at_risk", "battery", "lid")),
    Case("battery_too_tall", "requests", battery_under_lid, 1.05, -0.05,
         hit(SHUT, "blocked", "battery", "lid")),
    Case("battery_unmeasured", "requests", unmeasured_battery, 2.05, 0.95,
         hit("open", "at_risk", "battery", "lid")),
    Case("ready_gap_waits_for_a_size", "ready", unmeasured_battery_held, 1.05, 0.95, ("ways",)),
    Case("own_scene_battery", "requests", taller_in_own_scene, 1.05, -0.05,
         hit("open", "blocked", "battery", "lid")),
    Case("plug_no_room", "requests", plug_before_wall, 11.05, 10.95,
         hit("pull", "at_risk", "plug", "wall")),
    Case("plug_catch_drags", "requests", plug_in_socket, 0, 1,
         hit("pull", "at_risk", "plug", "socket")),
    Case("plug_catch_locks", "requests", plug_in_socket, 0, 4,
         hit("pull", "blocked", "plug", "socket")),
    # 0.05 mm3 of overlap.
    # Both sound ones touch or nearly touch what they would slide along when taken
    # apart, which the question of that stage rightly says: asked without it.
    Case("clip_in_wall", "requests", clip_in_wall, 0.0, 0.05, hit(SHUT, "blocked", "lid", "wall"),
         args=(NO_APART,)),
    Case("cushion_bulges", "requests", cushion, 0.05, -0.05,
         hit(SHUT, "blocked", "cushion", "walls"), args=(NO_APART,)),
    Case("button_down_rail", "requests", pressed_button, 1.05, 0.95,
         hit("out", "at_risk", "button", "rail")),
    Case("limit_shift_unchecked", "requests", shifted_through_wall, 1, 20, None),
    Case("turning_over_crumb", "requests", block_over_crumb, 41.5, 30,
         hit("open", "blocked", "block", "crumb")),
    Case("second_leg_into_post", "requests", second_leg, 1.05, -0.05,
         hit("off", "blocked", "lid", "post")),
    Case("second_leg_close", "requests", second_leg, 1.05, 0.95, hit("off", "at_risk", "lid", "post")),
    Case("dragged_on_support", "requests", slid_or_lifted, False, True,
         hit("out", "at_risk", "board", "shelf")),
    Case("long_printed_rail", "requests", long_rail, 1.5, 1.4, hit("out", "at_risk", "slider", "rail")),
    Case("unknown_material", "requests", of_material, "petg", "nylon",
         hit("open", "unknown", "lid", "wall")),
    # 0.25 high and 0.7 high: both above what the guide says seats does not see.
    Case("lip_0_25_no_gap", "requests", lip(0.25), 0.83, 0.0, OPEN),
    Case("lip_0_7_gap_0_15", "requests", lip(0.7), 0.83, 0.15, OPEN),
    Case("battery_taller_variant", "requests", battery_under_lid, 2.15, 2.05,
         hit("open", "at_risk", "battery", "lid"), args=("--variant", "taller")),
    Case("shifted_into_wall", "requests", shifted_into_wall, 1, 8,
         hit("jump", "blocked", "part", "wall")),
    Case("hinge_after_lift", "requests", lift_then_turn, 1.1, -0.1,
         hit("open", "blocked", "lid", "shelf")),
    Case("plug_thin_web", "requests", plug_through_web, 0, 0.05,
         hit("pull", "at_risk", "plug", "socket")),
    # 0.78 needed. A lip 1.0 high with 0.55 aside stands higher than the seat rule passes.
    Case("lip_under_required", "requests", lip(1.0), 0.83, 0.55, OPEN),
    # 1.0 needed. Both left the seat by measurements at 2 and at 0.5 of the clearance.
    Case("rib_high_near_required", "requests", rib_beside_seat(1.5), 1.05, 0.9,
         hit("up", "at_risk", "part", "seat")),
    # Each rib alone was named; together they hid each other: the rate was theirs.
    Case("two_ribs", "requests", ribs_beside_seat((1, 0.25, 0.6), (-1, 0.55, 1.0)), 1.0, 0.0,
         hit("up", "at_risk", "part", "seat")),
    Case("stair_beside_seat", "requests",
         ribs_beside_seat((1, 0.25, 0.6), (1, 0.5, 1.05), (1, 0.75, 1.3)), 1.0, 0.0,
         hit("up", "at_risk", "part", "seat")),
    Case("lid_in_stepped_rim", "requests", lid_in_stepped_rim, 1.0, 0.0, OPEN),
    Case("rib_low_half_aside", "requests", rib_beside_seat(1.1), 1.05, 0.5,
         hit("up", "at_risk", "part", "seat")),
    Case("lid_in_no_state", "requests", lid_left_out, (), ("lid",), ("never_installed", "lid")),
    Case("board_from_memory", "requests", board_from, "https://example.com/board.pdf", None,
         ("no_source", "board")),
    Case("kicad_cutout_beside_its_connector", "requests", kicad_board, (0, 0), (5, 0),
         hit("out", "blocked", "plug", "lid")),
    Case("kicad_post_beside_its_hole", "requests", kicad_board, (0, 0), (0, 2),
         hit("assembled:closed", "blocked", "main", "tray")),
]
