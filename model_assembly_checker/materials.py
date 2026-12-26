"""The materials and tolerances reference.

The reference is data with a version and a source per value; the code here
only reads it. A model names a material and says what it knows itself; the
numbers that decide a clearance come from here.
"""
# Copyright (C) 2026 the model-assembly-checker authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
import json
from pathlib import Path

from .boxes import is_number

REFERENCE = json.loads((Path(__file__).parent / "materials.json").read_text(
    encoding="utf-8"))

DEFAULTS = REFERENCE["defaults"]
MATERIALS = REFERENCE["materials"]
PURCHASED = REFERENCE["purchased"]
ISO = REFERENCE["iso"]
ISO["it_grades"] = {int(key): value for key, value in ISO["it_grades"].items()}


def nonnegative(value, name):
    """A number of a project that only makes sense finite and not below zero."""
    if not is_number(value) or value < 0:
        raise ValueError(f"expected a finite nonnegative {name}: {value!r}")
    return float(value)


def entry(body):
    """The numbers of a body's material: the reference's with the project's
    own over them; None when there are neither."""
    known, own = MATERIALS.get(body.material), body.material_data
    return None if known is None and own is None else {**(known or {}), **(own or {})}


def elasticity(body):
    """(Young's modulus in MPa, Poisson's ratio), or None when not known: an
    unknown material is neither weak nor strong."""
    force = (entry(body) or {}).get("force") or {}
    youngs, poisson = force.get("youngs_mpa"), force.get("poisson")
    if not is_number(youngs) or not is_number(poisson):
        return None
    return float(youngs), float(poisson)


def it_tolerance_mm(size_mm, grade):
    """The ISO 286 standard tolerance of that size and grade, in millimetres.

    i = 0.45 * D^(1/3) + 0.001 * D in micrometres, D being the size itself
    (the standard takes the geometric mean of its size range); the grade is a
    multiple of i.
    """
    if not is_number(size_mm) or size_mm <= 0:
        raise ValueError("expected a positive size")
    factor = ISO["it_factor"]
    i = factor["a"] * size_mm ** (1 / 3) + factor["b"] * size_mm
    multiplier = ISO["it_grades"].get(int(grade))
    if multiplier is None:
        raise ValueError(f"unknown tolerance grade: {grade!r}")
    return multiplier * i / 1000.0


def iso2768_tolerance_mm(size_mm, cls):
    """The ISO 2768 general tolerance of that size and class, in millimetres."""
    if cls not in ("f", "m", "c"):
        raise ValueError(f"unknown general tolerance class: {cls!r}")
    for row in ISO["iso2768"]:
        if size_mm <= row["max"]:
            return float(row[cls])
    raise ValueError(f"size out of range: {size_mm}")


def unmeasured_mm(override=None):
    """The model's own uncertainty for a body that was never measured."""
    if override is not None:
        return nonnegative(override, "unmeasured_mm")
    return float(DEFAULTS["unmeasured_mm"])


def delta_t_k(override=None):
    """The service temperature minus the temperature of the model."""
    if override is not None:
        if not is_number(override):
            raise ValueError("expected a finite temperature difference")
        return float(override)
    return float(DEFAULTS["delta_t_k"])
