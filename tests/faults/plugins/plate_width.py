"""The plate is at least LIMIT mm wide in x (default 10)."""


def check(model, limit="10"):
    plate = model.bodies["plate"] if "plate" in model.bodies else None
    return [{"what": f"the plate is {plate.bounds[1] - plate.bounds[0]:g} mm wide, under {limit}",
             "at": [plate.bounds[0], 10, 5]}] if plate and plate.bounds[1] - plate.bounds[0] < float(limit) else []
