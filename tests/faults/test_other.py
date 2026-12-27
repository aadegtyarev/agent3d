"""Faults: the other commands."""
from .runner import suite

import fault_other  # noqa: E402: runner puts the folder on the path

Faults = suite(fault_other.CASES)
