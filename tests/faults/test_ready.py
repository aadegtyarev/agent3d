"""Faults: the command of a line of `ready`."""
from .runner import suite

import fault_ready  # noqa: E402: runner puts the folder on the path

Faults = suite(fault_ready.CASES)
