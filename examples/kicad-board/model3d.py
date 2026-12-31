"""A KiCad board on the floor of a tray: uv run agent3d ready --project examples/kicad-board"""
from agent3d import Body, Scene, State, cad, kicad
from agent3d.scene import Pair

# No 3D models here: each height is given. A real board brings its models.
MAIN = kicad.read_board("main", "board.kicad_pcb", heights={"J1": 3.2, "U1": 1.8, "R1": 0.6})


def load():
    tray = cad.box(-6, 46, -5, 35, -5, -3) + cad.box(-6, -4, -5, 35, -3, 3)
    for (x, y, z), diameter in MAIN.holes:
        tray += cad.cad.Pos(x, y) * cad.cylinder(diameter - 0.4, -3, 1.2)
    scene = Scene("kicad-board", (*MAIN.instances, cad.solid("tray", tray, Body(
        material="petg", made="printed", hole=False))),
        pairs=(*MAIN.pairs, Pair("main", "tray", "slides", "on the pins of the tray"),
                                  Pair("main", "tray", "held", "a lid, not drawn")))
    return scene, {"in": State("in", (*MAIN.ids, "tray"), mated=MAIN.mated)}, {}
