"""A closed PETG box with a small computer in it: uv run agent3d heat"""
from agent3d import Body, Chain, Enclosure, Instance, Scene, State, cad
from agent3d.scene import Pair

PETG = Body(material="petg", made="printed", hole=False)


def load():
    box = cad.box(0, 120, 0, 80, 0, 40) - cad.box(2, 118, 2, 78, 2, 38)
    board = Body(material="pcb_fr4", made="bought", power_w=(2.5, 5.0), max_c=70,
                 mass_g=25)
    cell = Body(material="pouch_cell", made="bought", max_c=45, mass_g=60)
    scene = Scene(
        "warm-box",
        (cad.solid("box", box, Body(material="petg", made="printed", fill=1.0)),
         Instance("board", (15, 80, 20, 50, 8, 14), body=board),
         Instance("battery", (90, 110, 10, 70, 2, 12), body=cell)),
        heat=Enclosure(bodies=("box",), ambient_c=(18, 30)),
        chains=(Chain("cell under the lid", ("battery", "box"), axis="+Z",
                      at_least_mm=1.0),),
        pairs=tuple(Pair(part, "box", "snaps", "the box is drawn in one piece: "
                         "its lid is not modelled") for part in ("board", "battery")))
    closed = State("closed", installed=("box", "board", "battery"))
    return scene, {"closed": closed}, {}
