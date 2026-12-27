"""Faults: screws, wires, routes and what moved."""
from .runner import suite

import fault_moved  # noqa: E402: runner puts the folder on the path
import fault_route  # noqa: E402
import fault_screws_wires  # noqa: E402

Faults = suite(fault_screws_wires.CASES + fault_moved.CASES
               + fault_route.CASES)
