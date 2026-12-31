"""`agent3d challenge`: doubt the clear and at_risk answers by a second calculation."""
# Copyright (C) 2026 the agent3d authors.
# SPDX-License-Identifier: AGPL-3.0-or-later (see the LICENSE file in the repository root).
from agent3d import project
from agent3d.answer import ANSWERED, DOUBTED
from agent3d.common import build, command_line, options, select

DOUBT = ("Only overlaps are challenged: not the measured gaps, not the required margin, "
         "not how a screw sits, not mated pairs. The exact solids are placed along the free paths in "
         "steps of step_mm where they are close: an overlap that lasts for less of the "
         "way can be missed. At most three faults are planted per path, on the nearest "
         "obstacles; assembled: requests and pairs of two boxes get none, and a request "
         "with faults 0 has no proof that an overlap there would be seen. cad.bounds "
         "and the CAD kernel are common to both calculations; apart: questions are not "
         "challenged. Sizes of parts and what "
         "model3d.py does not declare are not checked.")


def challenge(args):
    """The exit code says whether anything spoke against the answers."""
    module = project.open_project(args.project)
    from agent3d.checks import challenge as second
    scene, states, requests = build(module, args)
    chosen = {name: requests[name] for name in select(requests, args.request, "request")
              if "wire" not in requests[name] and "apart" not in requests[name]}
    out = second.challenge(scene, states, chosen, **options(args))
    problems = _doubts(out)
    without = sorted(name for name, one in out["challenged"].items() if not one["faults"])
    verdict = ("not_confirmed" if problems else
               "no_disagreement" if out["challenged"] else "nothing_challenged")
    answer = {**project.head(args, scene), "verdict": verdict,
              "summary": {"requests": len(chosen), "challenged": len(out["challenged"])},
              "problems": problems, "without_faults": without,
              "not_challenged": out["not_challenged"],
              **({"details": {key: value for key, value in out.items()
                              if key != "not_challenged"}} if args.request else {}),
              "not_checked": second.not_checked(scene, states, requests), "limitation": DOUBT}
    if problems and not args.request:
        answer["next"] = [command_line(args, "challenge", ("--request", problems[0]["request"]))]
    return answer, ANSWERED if verdict == "no_disagreement" else DOUBTED


def _doubts(out):
    """One row per thing the second calculation says against an answer."""
    return [dict(request=row["request"], result=result,
                 bodies=[row[key] for key in ("moving", "obstacle") if key in row],
                 at=row.get("operation"),
                 what={key: row[key] for key in ("overlap_mm3", "reason", "detail")
                       if key in row})
            for kind, result in (("disagreements", "disagreement"),
                                 ("missed_faults", "missed_fault"),
                                 ("not_verified", "not_verified"))
            for row in out[kind]]
