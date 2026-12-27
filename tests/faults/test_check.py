"""Faults: check."""
from .runner import suite

import fault_check  # noqa: E402: runner puts the folder on the path

Faults = suite(fault_check.CASES)
