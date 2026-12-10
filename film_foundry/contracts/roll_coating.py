"""Portable geometry, coating and pre-exposure parameters for a 135 strip."""
from math import isfinite


ARTWORK = "roll_artwork_v1"


def beam_settings(value=None):
    if value is None:
        return dict(profile="hard", spread_mm=1., aperture=False)
    if not isinstance(value, dict) or set(value) != {"profile", "spread_mm", "aperture"}:
        raise ValueError("Invalid factory beam settings")
    if value["profile"] not in ("hard", "diffuse", "gaussian") or type(value["aperture"]) is not bool:
        raise ValueError("Invalid factory beam profile or aperture")
    return dict(profile=value["profile"], spread_mm=number(value["spread_mm"], .01, 1000, "spread_mm"),
                aperture=value["aperture"])


def number(value, low, high, key):
    if type(value) not in (float, int) or not low <= value <= high:
        raise ValueError(f"{key} must be in [{low}, {high}]")
    return float(value)


def vector(value, size, low, high, key):
    if not isinstance(value, (list, tuple)) or len(value) != size:
        raise ValueError(f"{key} requires {size} numbers")
    return [number(v, low, high, key) for v in value]


def artwork_shape(kind="ellipse"):
    shape = dict(kind=kind, center_mm=[19., 12.], size_mm=[10., 8.], angle_deg=0.,
                 silver=None, coupler_cmy=None, dye_cmy=[0., 0., 0.], dose=0., light_rgb=[1., 1., 1.],
                 beam=beam_settings())
    if kind == "polygon":
        shape["points"] = [[0.5, 0.], [1., 1.], [0., 1.]]
    return shape


def validate_artwork(value):
    if set(value) != {"model", "repeat_mm", "stripe", "shapes"}:
        raise ValueError("Invalid roll artwork fields")
    repeat = number(value["repeat_mm"], 0, 400000, "repeat_mm")
    if 0 < repeat < .001:
        raise ValueError("Use a roll repeat of at least 0.001 mm, or zero for a single exposure")
    stripe = value["stripe"]
    if stripe is not None and (not isinstance(stripe, dict) or stripe.get("model") != "diagonal_halide_v1"):
        raise ValueError("Invalid base stripe")
    stripe = validate_halide_pattern(stripe)
    rows = value["shapes"]
    if not isinstance(rows, (list, tuple)) or len(rows) > 64:
        raise ValueError("Use at most 64 artwork shapes")
    shapes = []
    for row in rows:
        if not isinstance(row, dict) or row.get("kind") not in ("rectangle", "ellipse", "polygon"):
            raise ValueError("Unknown roll artwork shape")
        kind = row["kind"]
        if set(row) | {"beam"} != set(artwork_shape(kind)):
            raise ValueError("Invalid roll artwork shape fields")
        shape = dict(kind=kind, center_mm=vector(row["center_mm"], 2, -400000, 400000, "center_mm"),
                     size_mm=vector(row["size_mm"], 2, .01, 400000, "size_mm"),
                     angle_deg=number(row["angle_deg"], -360, 360, "angle_deg"),
                     silver=None if row["silver"] is None else number(row["silver"], 0, 4, "silver"),
                     coupler_cmy=None if row["coupler_cmy"] is None else vector(row["coupler_cmy"], 3, 0, 4, "coupler_cmy"),
                     dye_cmy=vector(row["dye_cmy"], 3, 0, 4, "dye_cmy"),
                     dose=number(row["dose"], 0, 16, "dose"),
                     light_rgb=vector(row["light_rgb"], 3, 0, 1, "light_rgb"), beam=beam_settings(row.get("beam")))
        if kind == "polygon":
            points = row["points"]
            if not isinstance(points, (list, tuple)) or not 3 <= len(points) <= 256:
                raise ValueError("Draw a polygon with 3 to 256 vertices")
            shape["points"] = [vector(p, 2, 0, 1, "polygon point") for p in points]
        shapes.append(shape)
    return dict(model=ARTWORK, repeat_mm=repeat, stripe=stripe, shapes=shapes)


def validate_halide_pattern(value):
    if value is None:
        return None
    if isinstance(value, dict) and value.get("model") == ARTWORK:
        return validate_artwork(value)
    fields = {"model", "period_mm", "slope", "minimum_fraction"}
    if not isinstance(value, dict) or set(value) != fields or value["model"] != "diagonal_halide_v1":
        raise ValueError("Invalid roll halide pattern")
    result = {"model": value["model"]}
    for key, low, high in (("period_mm", 0.1, 1000), ("slope", -16, 16), ("minimum_fraction", 0, 1)):
        number = value[key]
        if type(number) not in (float, int) or not isfinite(number) or not low <= number <= high:
            raise ValueError(f"halide_pattern.{key} must be in [{low}, {high}]")
        result[key] = float(number)
    return result
