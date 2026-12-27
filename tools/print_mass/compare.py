"""The filament of agent3d.printing.fill against PrusaSlicer's, on test shapes
with the slicer's default settings; one is given: a first layer as high as the
others, as every printer profile has it (the bare default is 0.35 mm).

    uv run python tools/print_mass/compare.py /path/to/prusa-slicer
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from build123d import Box, BuildSketch, Cylinder, Plane, Polygon, Pos, Sphere, extrude

from agent3d import PrintSettings, cad
from agent3d.printing import fill, orient, threemf

SHAPES = {
    "block": Box(40, 40, 20),
    "dome": Sphere(15) - Pos(0, 0, -20) * Box(40, 40, 40),
    "thin box": Box(40, 30, 20) - Pos(0, 0, 2) * Box(37.6, 27.6, 20),
    "fins": Pos(0, 0, -9) * Box(40, 30, 2) + Pos(-10, 0, 0) * Box(1.2, 30, 20)
            + Pos(10, 0, 0) * Box(2, 30, 20),
    "roof": extrude(Plane.XZ * Polygon((-20, 0), (20, 0), (0, 12), align=None), 30),
    "clip": Box(10, 8, 6) - Pos(2, 0, 1) * Box(6, 4, 4),
    "plate": Box(60, 40, 3) - Cylinder(4, 3),
    "bracket": Box(30, 20, 4) + Pos(-13, 0, 14) * Box(4, 20, 24) - Pos(5, 0, 0) * Cylinder(2.5, 4),
}
SETTINGS = [PrintSettings(walls=1, top=2, bottom=2, infill=0.05, pattern="grid"),
            PrintSettings(walls=2, top=5, bottom=4, infill=0.15),
            PrintSettings(walls=3, top=4, bottom=3, infill=0.25, pattern="grid"),
            PrintSettings(walls=4, top=6, bottom=6, infill=0.4)]


def _item(shape, settings):
    solid = orient.mesh(cad.solid("part", shape))[0]
    solid = solid.translate([-v for v in solid.bounding_box()[:3]])
    data = solid.to_mesh64()
    return solid, dict(name="part", vertices=data.vert_properties[:, :3], faces=data.tri_verts,
                       material="pla", color="#808080", count=1, settings=settings)


def sliced(slicer, item, folder):
    """mm3 of filament: the slicer's defaults, without a skirt, first layer 0.2."""
    model, gcode = folder / "a.3mf", folder / "a.gcode"
    threemf.write(model, [item], (200, 200, 200))
    subprocess.run([slicer, "--datadir", folder / "data", "--skirts", "0",
                    "--first-layer-height", "0.2", "-g", model,
                    "-o", gcode], check=True, capture_output=True, timeout=120)
    return 1000 * float(re.search(r"filament used \[cm3\] = ([\d.]+)", gcode.read_text())[1])


def one(slicer, solid, item):
    with tempfile.TemporaryDirectory() as folder:
        return sliced(slicer, item, Path(folder))


def main():
    # The CAD mesher is not safe in threads: the meshes first, then the slicer.
    jobs = [(name, number, *_item(shape, settings)) for name, shape in SHAPES.items()
            for number, settings in enumerate(SETTINGS)]
    with ThreadPoolExecutor(4) as pool:
        theirs = list(pool.map(lambda job: one(sys.argv[1], *job[2:]), jobs))
    for number, settings in enumerate(SETTINGS):
        print(f"set {number + 1}: walls {settings.walls}, top {settings.top}, bottom "
              f"{settings.bottom}, {settings.infill:.0%} {settings.pattern}")
    for (name, number, solid, _), their in zip(jobs, theirs):
        ours = fill.volume(solid, SETTINGS[number])
        print(f"{name:9} set {number + 1}  solid {solid.volume():7.0f}  slicer {their:7.0f}  "
              f"ours {ours:7.0f}  {ours / their - 1:+.1%}")


if __name__ == "__main__":
    main()
