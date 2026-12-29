"""Faults: the question commands."""
from .runner import suite

import fault_ask  # noqa: E402: runner puts the folder on the path

Faults = suite(fault_ask.CASES)
