"""The 3D models of a board: where each file is and what solid it holds."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import ctypes
import http.client
import os
import pickle
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from hashlib import sha256
from pathlib import Path

import build123d as bd
from nanocct.BRepBuilderAPI import BRepBuilderAPI_Sewing

from agent3d import cad
from agent3d.build import _store
from agent3d.checks import triangles
from agent3d.part_key import installed_hash

LIBRARY = "https://gitlab.com/kicad/libraries/kicad-packages3D/-/raw/master/"
"""KiCad's own 3D models (CC-BY-SA 4.0, with an exception for designs that use them)"""
INSTALLED = Path("/usr/share/kicad/3dmodels")
KEPT = "kicad-library"
"""the folder of the project where models of the library are kept: not the cache,
so that a project can commit it and be checked without the net"""
_ABSENT = "; not in KiCad's library"
_VARIABLE = re.compile(r"\$[{(](KICAD\d*_3DMODEL_DIR|KISYS3DMOD)[})]/(.+)")


def cached(file, make):
    """make(), kept in the file."""
    try:
        return pickle.loads(file.read_bytes())
    except Exception:  # absent or unreadable: made again
        pass
    return _store(file, make())


class Finder:
    """The files of the model paths of a board, as KiCad wrote them."""

    def __init__(self, home, folders, project, library):
        """home: the folder of the board; folders: the developer's; project: where
        KEPT lies; library: may it be asked on the net."""
        self.home, self.project, self.library = home, project, library
        self.index, self.offline, self.notes = {}, "", {}
        for folder in folders:
            if not folder.is_dir():
                raise ValueError(f"models: there is no folder {folder}")
            for path in sorted(folder.rglob("*")):
                if path.suffix.lower() in (".step", ".stp", ".wrl"):
                    self.index.setdefault(path.name.lower(), path)

    def find(self, written):
        """The file, STEP before VRML, or None: the developer's folders, then an
        installed KiCad, then its library."""
        if written.startswith("kicad-embed:"):
            return None
        written = written.replace("\\", "/")
        of_kicad = _VARIABLE.fullmatch(written)
        expanded = os.path.expandvars(written.replace("${KIPRJMOD}", str(self.home)))
        name = expanded.rsplit("/", 1)[-1]
        if name in ("", ".", ".."):
            return None
        stem, _, suffix = name.rpartition(".")
        names = [f"{stem}.step", f"{stem}.stp", name] if suffix.lower() == "wrl" else [name]
        places = [(self.home / expanded).with_name(one) for one in names]
        places += [self.index[one.lower()] for one in names if one.lower() in self.index]
        if of_kicad:
            places += [(INSTALLED / of_kicad[2]).with_name(one) for one in names]
        found = next((path for path in places if path.is_file()), None)
        return found or (self._library(of_kicad[2]) if of_kicad else None)

    def _library(self, path):
        """The STEP of KiCad's library, kept in the project, or None."""
        key, path = path.rsplit(".", 1)[0], Path(path).with_suffix(".step")
        if path.is_absolute() or ".." in path.parts:
            return None
        kept = self.project / KEPT / path
        if not kept.is_file():
            if not self.library:
                self.notes[key] = "; KiCad's library has a place for it: library=True downloads it"
            elif key not in self.notes:  # asked once, whatever came of it
                self.notes[key] = self._download(path, kept)
        return kept if kept.is_file() else None

    def _download(self, path, kept):
        """Keeps the file of the library; "" or why there is none."""
        absent = kept.with_name(kept.name + ".absent")
        if absent.exists() or self.offline:
            return _ABSENT if absent.exists() else self.offline
        try:
            url = LIBRARY + urllib.parse.quote(path.as_posix())
            with urllib.request.urlopen(url, timeout=30) as answer:
                data = answer.read()
        except urllib.error.HTTPError as error:
            if error.code != 404:
                return f"; the download failed: HTTP {error.code}, run again later"
            absent.parent.mkdir(parents=True, exist_ok=True)  # renamed or removed
            absent.touch()
            return _ABSENT
        except http.client.HTTPException:
            return "; the download was cut short, run again"
        except OSError as error:
            self.offline = f"; KiCad's library was not reached: {error}"
            print(f"[kicad] KiCad's library is not reached: {error}", file=sys.stderr)
            return self.offline
        kept.parent.mkdir(parents=True, exist_ok=True)
        part = kept.with_name(kept.name + ".part")
        part.write_bytes(data)
        # an HTML page or half a file is no model, and is not kept
        if not data.startswith(b"ISO-10303-21") or _loaded(part) is None:
            part.unlink()
            return "; what came from KiCad's library is not a STEP model"
        os.replace(part, kept)
        return ""

    def why(self, written):
        """Why this path gave no file."""
        if written.startswith("kicad-embed:"):
            return "its model is embedded in the board file, which is not read"
        of_kicad = _VARIABLE.fullmatch(written.replace("\\", "/"))
        note = self.notes.get(of_kicad[2].rsplit(".", 1)[0], "") if of_kicad else ""
        return f"model file not found: {written}{note}"


def shape_of(path, cache):
    """(the solids of a model file, whether its box stands for them), read once
    by its content; (None, False) if unreadable."""
    digest = sha256(path.read_bytes()).hexdigest()[:24] + installed_hash()[:8]
    return cached(cache / f"kicadmodel-{digest}.{path.suffix[1:].lower()}.pkl",
                  lambda: _usable(_loaded(path)))


def _usable(shape):
    """A model that the checks cannot take would make every answer about it
    `unknown`: its box, which is never smaller, stands for it."""
    if shape is None:
        return None, False
    try:
        triangles.mesh(shape)
        if all(solid.is_valid for solid in shape.solids()):
            return shape, False
    except Exception:  # not manifold, inside out, a surface alone
        pass
    return cad.box(*cad.bounds(shape)), True


def _loaded(path):
    """The solids of a model file, or None: it says little, the component is named."""
    sys.stdout.flush()
    answer = os.dup(1)
    os.dup2(2, 1)  # the kernel complains on stdout, which is for the answer
    try:
        if path.suffix.lower() == ".wrl":
            return _vrml(path)
        shape = bd.import_step(path)
        solids = shape.solids() or _sewn(shape.faces())
        return bd.Compound(solids) if solids else None
    except Exception:  # a broken file fails anywhere in here
        return None
    finally:
        ctypes.CDLL(None).fflush(None)  # or it comes out later, after the answer
        os.dup2(answer, 1)
        os.close(answer)


def _sewn(faces):
    """Solids of a model that holds surfaces only: its closed shells, and the
    boxes of the open ones."""
    sewing = BRepBuilderAPI_Sewing(0.01)
    for face in faces:
        sewing.Add(face.wrapped)
    sewing.Perform()
    solids = []
    for shell in bd.Shape.cast(sewing.SewedShape()).shells():
        try:
            solids.append(bd.Solid(shell))
        except Exception:  # not closed
            x0, x1, y0, y1, z0, z1 = bounds = cad.bounds(shell)
            if min(x1 - x0, y1 - y0, z1 - z0) > 1e-3:
                solids.append(cad.box(*bounds))
    return solids


def _moves(name, numbers):
    """True for a field of a VRML Transform that moves something."""
    if name == "rotation":  # axis and angle
        return numbers[3:4] != [0]
    return numbers[:3] != ([1, 1, 1] if name == "scale" else [0, 0, 0])


def _vrml(path):
    """The box of a VRML model, in its units of 0.1 inch; None if it moves its own parts."""
    text = re.sub(r"#[^\n]*", "", path.read_text(errors="replace"))  # comments
    if any(_moves(name, list(map(float, numbers.split()))) for name, numbers
           in re.findall(r"\b(translation|scale|rotation)\s+([-+.\deE \t]+)", text)):
        return None
    numbers = [float(v) for block in re.findall(r"\bpoint\s*\[([^\]]*)\]", text)
               for v in block.replace(",", " ").split()]
    if not numbers:
        return None
    ends = [(min(numbers[i::3]) * 2.54, max(numbers[i::3]) * 2.54) for i in range(3)]
    return cad.box(*ends[0], *ends[1], *ends[2])
