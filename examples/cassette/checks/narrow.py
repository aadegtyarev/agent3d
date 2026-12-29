"""No body is narrower than LIMIT mm (default 1) in x, y or z."""


def check(model, limit="1"):
    return [{"what": f"{name} is {min(b1 - b0 for b0, b1 in zip(part.bounds[::2], part.bounds[1::2])):g} "
                     f"mm across, under {limit}", "at": [(a + b) / 2 for a, b in zip(part.bounds[::2], part.bounds[1::2])]}
            for name, part in model.bodies.items()
            if min(b1 - b0 for b0, b1 in zip(part.bounds[::2], part.bounds[1::2])) < float(limit)]
