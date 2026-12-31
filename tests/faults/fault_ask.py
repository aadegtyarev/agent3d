"""The question commands: overlaps, sweep, near, section, holes, screws, thin, fit."""
from agent3d import Screw
from agent3d.scene import Pair

from fault_base import Case, box, cad, product, solid


def two_boxes(second_x):
    """b stands from x = second_x; a ends at 10: overlap of 10 - second_x mm."""
    return product([box("a", 0, 10, 0, 10, 0, 10), box("b", second_x, second_x + 10, 0, 10, 0, 10)])


def switch_in_cutout(x):
    """A switch 9.6 wide in a cutout 10 wide (x 5 to 15), its left side at x: 5.2 is centred."""
    tray = cad.box(0, 20, 0, 20, 0, 10) - cad.box(5, 15, -1, 21, -1, 11)
    return product([solid("tray", tray), solid("switch", cad.box(x, x + 9.6, 2, 18, 0, 10))])


def boss_of(width):
    """A screw M3 into a boss of this width, a blind hole of 2.5 mm in the middle."""
    block = cad.box(10 - width / 2, 10 + width / 2, 10 - width / 2, 10 + width / 2, -12, 0) \
        - cad.cylinder(2.5, -6, 1).moved(cad.cad.Location((10, 10, 0)))
    plate = cad.box(0, 20, 0, 20, 0, 3) - cad.cylinder(3.4, -1, 4).moved(cad.cad.Location((10, 10, 0)))
    screw = Screw("s", thread_mm=3, length_mm=8, head_mm=(5.5, 2), at=(10, 10, 3), axis="-Z",
                  through={"plate": 3}, into="block", tool_mm=(6, 60), state="closed")
    return product([solid("plate", plate), solid("block", block)], screws=(screw,))


def rib_ahead(rib_y):
    """A tray pushed along +Y meets a rib standing at rib_y (it reaches 30 mm)."""
    return product([box("tray", 0, 20, 0, 40, 0, 5), box("rib", 5, 10, rib_y, rib_y + 2, 0, 8)])


def stop_on_rail(stop_y):
    """A tray that sits 0.1 mm into its rail (a snug slide) and a stop of 2 mm at stop_y."""
    return product([solid("tray", cad.box(0, 20, 0, 40, 0, 5)), solid("rail", cad.box(0, 20, 10, 100, -3, 0.1)),
                    solid("stop", cad.box(0, 20, stop_y, stop_y + 2, 0.1, 3))])


def chan_ceiling(height):
    """A tray 0.1 mm into the floor of a channel of one body, its ceiling at this height."""
    chan = cad.box(0, 20, 0, 100, -3, 0.1) + cad.box(0, 20, 0, 100, height, height + 3)
    return product([solid("tray", cad.box(0, 20, 0, 40, 0, 5)), solid("chan", chan)])


def angle_of(thickness):
    """An equal angle 20 x 20 of this thickness, 60 long in y."""
    return product([solid("angle", cad.box(0, 20, 0, 60, 0, thickness)
                          + cad.box(0, thickness, 0, 60, thickness, 20))])


def shelf_over_screw(height):
    """A screw of a plate (head at z = 3) and a shelf at this height: the screwdriver needs 60 mm."""
    plate = cad.box(0, 20, 0, 20, 0, 3) - cad.cylinder(3.4, -1, 4).moved(cad.cad.Location((10, 10, 0)))
    block = cad.box(0, 20, 0, 20, -12, 0) - cad.cylinder(2.5, -6, 1).moved(cad.cad.Location((10, 10, 0)))
    screw = Screw("s", thread_mm=3, length_mm=8, head_mm=(5.5, 2), at=(10, 10, 3), axis="-Z",
                  through={"plate": 3}, into="block", tool_mm=(6, 60), state="closed")
    return product([solid("plate", plate), solid("block", block),
                    solid("shelf", cad.box(-5, 25, -5, 25, height, height + 2))], screws=(screw,),
                   pairs=(Pair("shelf", "block", "held", "its bracket"),))


def pin_in_hole(hole):
    """A pin of 6 mm in a hole of this diameter."""
    plate = cad.box(0, 20, 0, 20, 0, 10) - cad.cylinder(hole, -1, 11).moved(cad.cad.Location((10, 10, 0)))
    return product([solid("plate", plate),
                    solid("pin", cad.cylinder(6, 0, 10).moved(cad.cad.Location((10, 10, 0))))])


def hole_at(x):
    """A hole at x, the board hole it has to meet is at x = 10."""
    plate = cad.box(0, 30, 0, 20, 0, 10) - cad.cylinder(3, -1, 11).moved(cad.cad.Location((x, 10, 0)))
    return product([solid("plate", plate)])


def screw_of(length):
    """A plate of 3 mm over a block with a blind hole of 6 mm: the screw is 8 mm and fits."""
    plate = cad.box(0, 20, 0, 20, 0, 3) - cad.cylinder(3.4, -1, 4).moved(cad.cad.Location((10, 10, 0)))
    block = cad.box(0, 20, 0, 20, -12, 0) - cad.cylinder(2.5, -6, 1).moved(cad.cad.Location((10, 10, 0)))
    screw = Screw("s", thread_mm=3, length_mm=length, head_mm=(5.5, 2), at=(10, 10, 3), axis="-Z",
                  through={"plate": 3}, into="block", tool_mm=(6, 60), state="closed")
    return product([solid("plate", plate), solid("block", block)], screws=(screw,))


def wall(thickness):
    return product([solid("wall", cad.box(0, 30, 0, 30, 0, thickness))])


def plate_of(width):
    """A plate of this width in x; the check of the project, plugins/plate_width.py, wants 10."""
    return product([solid("plate", cad.box(0, width, 0, 20, 0, 10))])


def opening(height):
    """A wall 3 mm thick with an opening of this height (z 1.5 up) for a plug 6.5 high."""
    return product([solid("wall", cad.box(0, 20, 0, 3, 0, 10) - cad.box(5, 15, -1, 4, 1.5, 1.5 + height))])


def peg(diameter):
    """A round peg of this diameter standing in z, root at z = 0."""
    return product([solid("peg", cad.cylinder(diameter, 0, 40))])


def case_of(side):
    """A closed case of this side in mm, a plate it stands on at its bottom."""
    return product([solid("case", cad.box(0, side, 0, side, 0, side)),
                    solid("plate", cad.box(-10, side + 10, -10, side + 10, -5, 0))])


def arm_of(radius):
    """An arm 20 x 6 x 60 on a plate (top at z = 5), the root edges across it filleted."""
    arm = cad.box(0, 20, 0, 6, 5, 65) + cad.box(-20, 40, -20, 26, 0, 5)
    axis = cad.cad.Axis
    root = arm.edges().filter_by(axis.X).filter_by_position(axis.Y, -0.01, 6.01)
    return product([solid("arm", cad.cad.fillet(root.filter_by_position(axis.Z, 4.99, 5.01), radius))])


def cup_in_case(lip, held=True):
    """A cup in a case open below, `lip` mm of a wall under its flange (no way out but a short
    shift); the cup is held to the case by its weight, or by nothing."""
    case = cad.box(0, 30, 0, 20, 0, 12) - cad.box(2, 28, 2, 18, -1, 10)
    if lip:
        case += cad.box(2, 2 + lip, 2, 18, 0, 1)
    cup = cad.box(4, 26, 4, 16, 1, 6) + cad.box(3, 27, 4, 16, 1, 2)
    return product([solid("case", case), solid("cup", cup)],
                   pairs=(Pair("cup", "case", "held", "its weight"),) if held else ())


def clipped_core(why):
    """A core in a case, held by a clip that the order takes by hand 0.6 mm deep: the why gives
    the depth, or does not."""
    case = cad.box(0, 40, 0, 30, 0, 20) - cad.box(2, 38, 2, 28, 2, 30) + cad.box(2, 3, 2, 28, 15, 16)
    return product([solid("case", case), solid("core", cad.box(2.4, 37.6, 2.4, 27.6, 2, 12))],
                   pairs=(Pair("core", "case", "snaps", why),))


def pressed_snap(why):
    """Two blocks overlapping 0.3 mm, declared a snap and also mated by this why."""
    return product([solid("a", cad.box(0, 10, 0, 10, 0, 10)), solid("b", cad.box(9.7, 19.7, 0, 10, 0, 10))],
                   mated={("a", "b"): why}, pairs=(Pair("a", "b", "snaps", "a clip"),))


def cup_held_by(declared):
    return cup_in_case(0, bool(declared))


CASES = [
    Case("overlap_of_two", "overlaps", two_boxes, 10.5, 9, ("overlap", "a", "b")),
    Case("switch_off_centre", "overlaps", switch_in_cutout, 5.2, 6.1, ("off_centre", "tray", "switch")),
    Case("rib_on_the_way", "sweep", rib_ahead, 80, 45, ("meets", "rib"),
         args=("tray", "--along", "+Y", "--mm", "30")),
    Case("stop_on_a_rubbed_rail", "sweep", stop_on_rail, 95, 60, ("meets", "stop"),
         args=("tray", "--along", "+Y", "--mm", "50")),
    Case("ceiling_of_the_rubbed_floor", "sweep", chan_ceiling, 40, 10, ("meets", "chan"),
         args=("tray", "--along", "+Z", "--mm", "20")),
    Case("neighbours_close", "near", two_boxes, 18, 12, ("near", "a", "b")),
    Case("pin_tight_in_hole", "section", pin_in_hole, 6.2, 5.8, ("too_tight",),
         args=("Z=5",)),
    Case("hole_off_its_mate", "holes", hole_at, 10, 11.3, ("off",),
         args=("plate", "--near", "10,10,5")),
    Case("screw_too_long", "screws", screw_of, 8, 11, ("tip_in_solid", "s")),
    Case("wall_round_the_thread", "screws", boss_of, 8, 3.7, ("splits", "s")),
    Case("wall_too_thin", "thin", wall, 1.0, 0.5, ("thin", "wall"), args=("--under", "0.8")),
    Case("ready_screw", "ready", screw_of, 8, 11, ("screws",)),
    Case("ready_project_check", "ready", plate_of, 12, 8, ("plate_width",)),
    Case("run_project_check", "run", plate_of, 12, 8, ("found",), args=("plate_width",)),
    Case("plug_against_opening", "fit", opening, 7, 6, ("meets", "wall"),
         args=("10x6.5x5", "--at", "10,-20,5", "--along", "+Y", "--mm", "40")),
    Case("peg_under_load", "run", peg, 12, 8, ("found",),
         args=("stress", "peg", "--at", "Z=5", "--force", "100", "--arm", "50", "--dir", "X",
               "--allowed", "40")),
    Case("angle_under_load", "run", angle_of, 4, 3, ("found",),
         args=("stress", "angle", "--at", "Y=30", "--force", "100", "--arm", "20", "--dir", "X",
               "--allowed", "8")),
    Case("ready_apart", "ready", cup_in_case, 0, 2, ("ways",)),
    Case("ready_snaps", "ready", clipped_core, "a clip, 0.6 mm", "a clip", ("snaps",)),
    Case("ready_press_fit_of_a_snap", "ready", pressed_snap, "0.3 mm press fit", "a press fit",
         ("overlaps",)),
    Case("ready_held", "ready", cup_held_by, 1, 0, ("held",)),
    Case("ready_screwdriver", "ready", shelf_over_screw, 80, 15, ("ways",)),
    Case("case_wall_hot", "run", case_of, 80, 40, ("found",),
         args=("skin_heat", "case", "--power", "5", "--ambient", "30", "--h", "5..10",
               "--except", "Z=0", "--limit", "70")),
    Case("arm_root_fillet", "run", arm_of, 3, 0.4, ("found",),
         args=("fem", "arm", "--fix", "Z=0", "--load", "Z=65", "--force", "0,24.76,0",
               "--allowed", "20")),
]
