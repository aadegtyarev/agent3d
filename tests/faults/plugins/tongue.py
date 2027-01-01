"""The tongue of a clip, the part of a `snaps` pair, is thick enough: params["least_mm"] in x."""
KIND = "snaps"


def check_pair(model, pair, known):
    least = pair.params.get("least_mm")
    x0, x1 = model.bodies[pair.part].bounds[:2]
    return [f"the tongue is {x1 - x0:g} mm thick, under {least:g}"] if least and x1 - x0 < least else []
