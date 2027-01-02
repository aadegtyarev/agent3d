"""Every fault case as a model: agent3d ready --project tests/faults --model lip_tight.bad"""
from functools import partial

from agent3d import Printer

import fault_ask
import fault_check
import fault_moved
import fault_other
import fault_ready
import fault_route
import fault_screws_wires

PRINTER = Printer(bed_mm=(50, 50, 50))
VARIANTS = {"taller": [dict(instance="battery", axis="+Z", grow_mm=1.1)]}
CASES = (fault_ask.CASES + fault_check.CASES + fault_screws_wires.CASES + fault_other.CASES
         + fault_moved.CASES + fault_route.CASES + fault_ready.CASES)
GROUPS = fault_ready.GROUPS
MODELS = {f"{case.name}.{side}": partial(case.make, getattr(case, side))
          for case in CASES for side in ("good", "bad")}
