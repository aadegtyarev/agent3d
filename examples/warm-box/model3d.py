"""A closed PETG box with a small computer in it: uv run agent3d heat"""
from agent3d import Body, Chain, Enclosure, Instance, Scene, State, cad

PETG = Body(material="petg", made="printed", hole=False, fill=1.0)
SOURCE = "made up for this example; yours: a link to the drawing"


def load():
    box = cad.box(0, 120, 0, 80, 0, 38) - cad.box(2, 118, 2, 78, 2, 38)
    for x in (18, 77):  # the posts under the board
        for y in (23, 47):
            box += cad.box(x - 2, x + 2, y - 2, y + 2, 2, 8)
    board = Body(material="pcb_fr4", made="bought", source=SOURCE, power_w=(2.5, 5.0), max_c=70,
                 mass_g=25)
    cell = Body(material="pouch_cell", made="bought", source=SOURCE, max_c=45, mass_g=60)
    scene = Scene(
        "warm-box",
        (cad.solid("box", box, PETG),
         cad.solid("lid", cad.box(0, 120, 0, 80, 38, 40), PETG),
         Instance("board", (15, 80, 20, 50, 8, 14), body=board),
         Instance("battery", (90, 110, 10, 70, 2, 12), body=cell)),
        heat=Enclosure(bodies=("box", "lid"), ambient_c=(18, 30)),
        chains=(Chain("cell under the lid", ("battery", "box", "lid"), axis="+Z",
                      at_least_mm=1.0),))
    closed = State("closed", installed=("box", "lid", "board", "battery"))
    return scene, {"closed": closed}, {}
