"""A small test print for the three numbers of Printer(...), one part of a few grams.

Hold it with the cut-off corner of the base at the front left; sizes grow from
left to right.

- Front row: six low blocks with five slits between them, 0.1 0.2 0.3 0.4 0.5 mm,
  open through the base too. Hold it against a lamp and look down the slits, or
  try feelers: the narrowest slit that is open all the way is
  Printer(gap_mm=...).
- Middle row: five walls, 0.45 0.6 0.8 1.0 1.2 mm (0.45 is one line, a thinner
  wall is not printed at all). Push each with a finger and measure it: the
  thinnest one that stands firm and measures what is drawn is
  Printer(wall_mm=...).
- Back right: six tongues leaning back, 30 40 45 50 60 70 degrees from the
  vertical. Look at their undersides: the steepest one that is still clean is
  Printer(overhang_deg=...).
- Back left: a bridge 20 mm long; does it sag.
- The tab on the right: holes drawn 2, 2.5 and 3 mm (for M2, M2.5, M3), the smallest at
  the front. Measure them; draw your holes larger by what is missing.

`agent3d printing` and `agent3d slice` call it at_risk, and the slicer may warn:
that is the test.
"""
from build123d import Box, Cylinder, Pos, Rot

from agent3d import Body, PrintSettings, Printer, Scene, State, cad

PRINTER = Printer(bed_mm=(256, 256, 256), profile="Bambu Lab P2S 0.4 nozzle",
                  filaments={"petg": "Generic PETG @BBL P2S"})
SLOTS = (0.1, 0.2, 0.3, 0.4, 0.5)
WALLS = (0.45, 0.6, 0.8, 1.0, 1.2)
TONGUES = (30, 40, 45, 50, 60, 70)
HOLES = (2.0, 2.5, 3.0)
BASE = 1.2


def box(x0, x1, y0, y1, z0, z1):
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def shape():
    part = box(0, 80, 0, 46, 0, BASE) - Rot(0, 0, 45) * Box(6, 6, 10)
    x = 4
    for gap in (0, *SLOTS):  # blocks in a row, a slot between every two
        if gap:
            part -= box(x, x + gap, 0, 8, -1, BASE)  # the slit goes through the base
        x += gap
        part += box(x, x + 6, 4, 8, 0, 4)
        x += 6
    for number, wall in enumerate(WALLS):
        part += box(6 + 12 * number, 6 + 12 * number + wall, 14, 24, 0, 10)
    for x in (4, 26):
        part += box(x, x + 3, 32, 40, 0, 10)
    part += box(4, 29, 32, 40, 10, 11.2)
    for number, angle in enumerate(TONGUES):  # out of a rail, towards the back
        x = 34 + 7 * number
        tongue = Rot(-angle, 0, 0) * box(0, 6, 0, 1.2, 0, 10)
        part += Pos(x, 34, 8) * tongue
        part += box(x, x + 7, 31, 35.4, 0, 9)  # holds the root of the tongue
    part += box(78, 90, 4, 28, 0, 3)
    for number, size in enumerate(HOLES):
        part -= Pos(84, 9 + 7 * number, 2) * Cylinder(size / 2, 10)
    return part


def load():
    body = Body("petg", "printed", print_down="-Z", print_settings=PrintSettings())
    return Scene("printer-test", (cad.solid("test", shape(), body),)), \
        {"all": State("all", installed=("test",))}, {}
