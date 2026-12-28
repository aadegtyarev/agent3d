"""The version of where a body is: what the kept answers go by."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from hashlib import sha256


def print_of(part):
    """The version of where a body is and what it is in shape; None without one.
    Not how it is made: that changes no overlap, and a computed mass is not the
    same to the last digit in every run."""
    if part.shape is not None and part.geometry is None:
        return None
    return sha256(repr((part.geometry, [round(v, 6) for v in part.bounds])).encode()).hexdigest()[:16]
