"""A small test print for the three numbers of Printer(...), one part of a few grams.

Print it, then look and measure. The chamfered corner of the base is at the
front left; sizes grow from the left (X).

- Front row, five slots between blocks, 0.1 0.2 0.3 0.4 0.5 mm: the narrowest
  one that light comes through from top to bottom is Printer(gap_mm=...).
- Middle row, five walls, 0.4 0.6 0.8 1.0 1.2 mm: the thinnest one that stands
  firm and measures what is drawn is Printer(wall_mm=...).
- Back right, six tongues at 30 40 45 50 60 70 degrees from the vertical: the
  steepest with a clean underside is Printer(overhang_deg=...).
- Back left, a 20 mm bridge: does it sag.
- The tab on the right, holes of 2, 2.5 and 3 mm (M2, M2.5, M3) from the front:
  draw holes larger by what the caliper finds missing.

`agent3d printing` calls it at_risk, and the slicer may warn: that is the test.
"""
from build123d import Box, Cylinder, Pos, Rot

from agent3d import Body, PrintSettings, Printer, Scene, State, cad

PRINTER = Printer(bed_mm=(256, 256, 256), profile="Bambu Lab P2S 0.4 nozzle",
                  filaments={"petg": "Generic PETG @BBL P2S"})
SLOTS = (0.1, 0.2, 0.3, 0.4, 0.5)
WALLS = (0.4, 0.6, 0.8, 1.0, 1.2)
TONGUES = (30, 40, 45, 50, 60, 70)
HOLES = (2.0, 2.5, 3.0)
BASE = 1.2


def box(x0, x1, y0, y1, z0, z1):
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def shape():
    part = box(0, 80, 0, 46, 0, BASE) - Rot(0, 0, 45) * Box(6, 6, 10)
    x = 4
    for gap in (0, *SLOTS):  # blocks in a row, a slot between every two
        x += gap
        part += box(x, x + 6, 4, 8, 0, 8)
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
