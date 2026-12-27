"""The MuJoCo model of one state: model.xml (MJCF) and its meshes, SI units.

Only what the 3D model knows is written: which bodies are one rigid thing,
their mass, centre and inertia from the solids, their shapes and the hinges
the project declares. The include of the project adds the rest.
"""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import re
import xml.etree.ElementTree as xml
from itertools import combinations
from pathlib import Path

import numpy as np
import pyvista

from . import collision, rest
from .answer import BAD_REQUEST, Refusal
from .boxes import along
from .visual import model as look

MARK = "agent3d export mujoco"
ROOT = "root"
"""the free body: everything no hinge names"""
NOTE = (f" {MARK}: written again by every export, include it from a file of your own. "
        "SI units, angles in degrees; coordinates are the model's. Friction, damping, "
        "stiffness, motors and sensors are not set: MuJoCo's defaults stand there. ")
_OVERLAP_MM3 = 1.0


def write(scene, state, folder):
    """Write the folder; what the answer says about it."""
    parts = [p for p in scene.instances if p.id in state.installed
             and not (p.body and p.body.made == "virtual")]
    masses = {p.id: rest.mass_of(p) for p in parts}
    unknown = {key: why for key, why in masses.items() if isinstance(why, str)}
    if unknown:  # as rest answers: a guessed mass would look like a known one
        return dict(result="unknown", without_mass=unknown)
    groups = _groups(scene, parts, masses)
    folder = Path(folder)
    _ours(folder / "model.xml")
    (folder / "meshes").mkdir(parents=True, exist_ok=True)
    carriers = {h.name: groups.get(h.on or ROOT, []) for h in scene.hinges}
    shapes = {p.id: collision.shape(p, [o for o in (*group, *carriers.get(name, ()))
                                        if o is not p])
              for name, group in groups.items() for p in group}
    bodies, total, centre = _tree(scene, state, groups, masses, shapes, folder)
    return dict(result="written", folder=str(folder), file=str(folder / "model.xml"),
                mass_g=round(total, 2), com_mm=_round(centre), bodies=bodies,
                lowest_z_m=round(min(s["solid"].bounding_box()[2]
                                     for s in shapes.values()) / 1000, 6),
                shapes={key: s["told"] for key, s in shapes.items()},
                soft_as_rigid=sorted(p.id for p in parts if p.body.material == "tpu"),
                start_overlaps=_overlaps(scene, state, groups, shapes),
                assumed_steel=[p.id for p in parts if p.body is rest.screws.BOUGHT])


def _groups(scene, parts, masses):
    """{name: its bodies}, the free body first; a screw goes with what holds it."""
    turns = {key: hinge.name for hinge in scene.hinges for key in hinge.bodies}
    for screw in scene.screws:
        turns.setdefault(screw.id, turns.get(screw.into, ROOT))
    groups = {name: [p for p in parts if turns.get(p.id, ROOT) == name]
              for name in (ROOT, *(h.name for h in scene.hinges))}
    groups = {name: group for name, group in groups.items() if group}
    for hinge in scene.hinges:
        if hinge.name in groups and hinge.on is not None and hinge.on not in groups:
            raise Refusal(BAD_REQUEST, f"hinge {hinge.name!r} is on {hinge.on!r}, "
                                       "which has no body in this state")
    weightless = [name for name, group in groups.items()
                  if not sum(masses[p.id] for p in group)]
    if ROOT not in groups or weightless:
        raise Refusal(BAD_REQUEST, "a body of the simulator has no mass: "
                                   f"{weightless or [ROOT]}; every hinge and the rest need one")
    return groups


def _ours(file):
    if file.exists() and MARK not in file.read_text(errors="replace"):
        raise Refusal(BAD_REQUEST, f"{file} is not an export: name another --out")


def inertia(parts, masses):
    """(grams, centre mm, tensor about it in g·mm²) of the bodies as one."""
    total = sum(masses[p.id] for p in parts)
    centre = sum(masses[p.id] * rest.centroid_of(p) for p in parts) / total
    tensor = np.zeros((3, 3))
    for part in parts:
        solid, arm = look.solid(part), rest.centroid_of(part) - centre
        tensor += masses[part.id] * (np.array(solid.matrix_of_inertia) / solid.volume
                                     + (arm @ arm) * np.eye(3) - np.outer(arm, arm))
    return total, centre, tensor


def _tree(scene, state, groups, masses, shapes, folder):
    """Write model.xml and the meshes; (the bodies, total grams, centre mm)."""
    top = xml.Element("mujoco", model=scene.model)
    top.append(xml.Comment(NOTE))
    xml.SubElement(top, "compiler", angle="degree")
    asset, world = xml.SubElement(top, "asset"), xml.SubElement(top, "worldbody")
    hinges = {hinge.name: hinge for hinge in scene.hinges}
    colours, stems = look.colours(scene.instances), set()
    nodes, origins, told, moments = {}, {}, {}, []
    pending = list(groups)
    while pending:  # a hinge after the one that carries it
        name = next(n for n in pending if n == ROOT or (hinges[n].on or ROOT) in nodes)
        pending.remove(name)
        hinge = hinges.get(name)
        parent = None if hinge is None else hinge.on or ROOT
        origins[name] = np.zeros(3) if hinge is None else np.array(hinge.about, float)
        node = nodes[name] = xml.SubElement(
            nodes.get(parent, world), "body", name=name,
            pos=_metres(origins[name] - origins.get(parent, 0)))
        _joint(node, hinge)
        grams, centre, tensor = inertia(groups[name], masses)
        moments.append(grams * centre)
        xml.SubElement(node, "inertial", mass=_text(grams / 1000),
                       pos=_metres(centre - origins[name]),
                       fullinertia=_text(*(tensor[[0, 1, 2, 0, 0, 1],
                                                  [0, 1, 2, 1, 2, 2]] * 1e-9)))
        for part in groups[name]:
            stem = re.sub(r"[^\w.-]+", "_", part.id)
            if stem.casefold() in stems:
                raise Refusal(BAD_REQUEST, f"two bodies would share the mesh file {stem!r}")
            stems.add(stem.casefold())
            _geoms(node, asset, folder, stem, part, shapes[part.id], origins[name],
                   colours[part.id])
        told[name] = dict(joint="free" if hinge is None else "hinge", on=parent,
                          mass_g=round(grams, 2), bodies=[p.id for p in groups[name]])
    _excludes(top, state, groups)
    xml.indent(top)
    xml.ElementTree(top).write(folder / "model.xml", encoding="utf-8", xml_declaration=True)
    total = sum(masses[p.id] for group in groups.values() for p in group)
    return told, total, sum(moments) / total


def _joint(node, hinge):
    if hinge is None:
        xml.SubElement(node, "freejoint", name=ROOT)
        return
    axis = hinge.turn_axis
    joint = xml.SubElement(node, "joint", name=hinge.name, type="hinge",
                           axis=_text(*(along(axis, 1.0) if isinstance(axis, str) else axis)))
    if hinge.range_deg is not None:
        joint.set("range", _text(*hinge.range_deg))


def _geoms(node, asset, folder, stem, part, shape, origin, colour):
    """The mesh to look at (no contacts) and the shapes that touch."""
    rgba = _text(*(int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)), 1)
    seen = dict(type="mesh", mesh=_mesh(asset, folder, stem, shape["seen"]),
                pos=_metres(-origin), rgba=rgba)
    xml.SubElement(node, "geom", seen, contype="0", conaffinity="0", group="2")
    for number, (kind, value) in enumerate(shape["touch"], start=1):
        many = len(shape["touch"]) > 1
        name = f"{part.id}.{number}" if many else part.id
        if kind == "mesh":
            sizes = dict(mesh=_mesh(asset, folder, f"{stem}.c{number}", value),
                         pos=_metres(-origin))
        elif kind == "box":
            low, high = np.reshape(value, (3, 2)).T
            sizes = dict(size=_metres((high - low) / 2), pos=_metres((low + high) / 2 - origin))
        elif kind == "cylinder":
            start, end, radius = value
            sizes = dict(size=_metres([radius]),
                         fromto=_metres([*(start - origin), *(end - origin)]))
        else:
            centre, radius = value
            sizes = dict(size=_metres([radius]), pos=_metres(centre - origin))
        xml.SubElement(node, "geom", sizes, name=name, type=kind, rgba=rgba, group="3")


def _mesh(asset, folder, stem, solid):
    """Write the triangles of a Manifold in metres; the name of the asset."""
    mesh = solid.to_mesh64()
    pyvista.PolyData.from_regular_faces(
        np.asarray(mesh.vert_properties)[:, :3] / 1000,
        np.asarray(mesh.tri_verts).astype(int)).save(folder / "meshes" / f"{stem}.stl")
    xml.SubElement(asset, "mesh", name=stem, file=f"meshes/{stem}.stl")
    return stem


def _mated(state, groups):
    """Pairs of simulator bodies that the state declares to touch."""
    of = {p.id: name for name, group in groups.items() for p in group}
    pairs = {tuple(sorted((of[a], of[b]))) for a, b in state.mated if a in of and b in of}
    return sorted((a, b) for a, b in pairs if a != b)


def _excludes(top, state, groups):
    pairs = _mated(state, groups)
    if pairs:
        contact = xml.SubElement(top, "contact")
        for first, second in pairs:
            xml.SubElement(contact, "exclude", body1=first, body2=second)


def _overlaps(scene, state, groups, shapes):
    """Shapes that already overlap where MuJoCo will push them apart."""
    carried = {tuple(sorted((h.name, h.on or ROOT))) for h in scene.hinges}
    allowed = carried | set(_mated(state, groups))
    found = []
    for first, second in combinations(groups, 2):
        if tuple(sorted((first, second))) in allowed:
            continue
        for a in groups[first]:
            for b in groups[second]:
                volume = (shapes[a.id]["solid"] ^ shapes[b.id]["solid"]).volume()
                if volume > _OVERLAP_MM3:
                    found.append(dict(bodies=[a.id, b.id], overlap_mm3=round(volume, 1)))
    return found


def _text(*values):
    return " ".join(f"{float(v) + 0.0:.10g}" for v in values)


def _metres(values):
    return _text(*(np.asarray(values, float) / 1000))


def _round(vector):
    return [round(float(v), 3) + 0.0 for v in vector]
