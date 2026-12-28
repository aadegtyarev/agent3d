"""Small .kicad_pcb files written by hand: the form of KiCad 8 and 9."""
import tempfile
from pathlib import Path

from agent3d import cad, kicad


def pad(kind="smd", at=(0, 0), size=(1, 1), drill=None, net=None, number="1"):
    return (f'(pad "{number}" {kind} circle (at {at[0]} {at[1]}) (size {size[0]} {size[1]})'
            + (f" (drill {drill})" if drill else "") + (f' (net 1 "{net}")' if net else "") + ")")


def footprint(reference, at, side="F", value="V", pads=None, models=(), attr="smd", extra=""):
    """at: (x, y, angle) in KiCad's coordinates; models: (path, offset, scale, rotate)."""
    drawn = "".join(f'(model "{path}" (offset (xyz {o})) (scale (xyz {s})) (rotate (xyz {r})))'
                    for path, o, s, r in models)
    return (f'(footprint "lib:{reference}_case" (layer "{side}.Cu") (at {at[0]} {at[1]} {at[2]}) '
            f'(property "Reference" "{reference}") (property "Value" "{value}") (attr {attr}) '
            f'{extra}{pad() if pads is None else pads}{drawn})')


def line(a, b, layer="Edge.Cuts"):
    return f'(gr_line (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (layer "{layer}"))'


def rectangle(x0, y0, x1, y1):
    return f'(gr_rect (start {x0} {y0}) (end {x1} {y1}) (layer "Edge.Cuts"))'


def board(*items, outline=None, version=20241229, thickness=1.6):
    """A 40 x 30 board whose corner is at (100, 100), unless outline says otherwise."""
    return (f"(kicad_pcb (version {version}) (general (thickness {thickness})) "
            f"{rectangle(100, 100, 140, 130) if outline is None else outline} "
            + " ".join(items) + ")\n")


def housed(cut_y=0.0, post_x=0.0):
    """A board with a tall connector at its left edge on the pins of a tray, a lid
    with a slot for the connector: cut_y moves the slot, post_x one post."""
    folder = Path(tempfile.mkdtemp())
    holes = [footprint(f"H{n}", (x, y, 0), pads=pad("np_thru_hole", size=(3, 3), drill=3))
             for n, (x, y) in enumerate(((105, 105), (135, 105), (120, 125)), 1)]
    (folder / "board.kicad_pcb").write_text(board(
        *holes, footprint("J1", (103, 115, 0), pads=pad(size=(6, 8)))))
    main = kicad.read_board("main", folder / "board.kicad_pcb", heights={"J1": 6})
    tray = cad.box(-8, 46, -6, 36, -7, -5)
    for number, ((x, y, _), _) in enumerate(main.holes):
        tray += cad.cad.Pos(x + (post_x if number == 0 else 0), y) * (
            cad.cylinder(5, -5, 0) + cad.cylinder(1.6, 0, 1.2))
    # The connector reaches 8 x 6 mm over x 0..6; the slot leaves 3 mm round it.
    lid = cad.box(-8, -6, -6, 36, -5, 14) - cad.box(-9, -5, 8 + cut_y, 22 + cut_y, 0, 11)
    lid += cad.box(-6, 46, -6, 36, 12, 14)
    plug = cad.box(-14, -3, 11, 19, 1.6, 7.6)
    return main, tray, lid, plug
