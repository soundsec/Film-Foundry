"""Portable substrate, coating and pre-exposure designs on rolls and sheets."""
import base64
from math import isfinite


ARTWORK = "roll_artwork_v1"
SPREAD_MM = (.01, 1000.)
STAMP_EDGE = 192


def imprint(width, height, rgba, *, layer="base"):
    """Portable straight-alpha sRGB artwork. Coordinates are in material millimetres."""
    return validate_imprint(dict(layer=layer, pixels=[width, height],
        rgba8=base64.b64encode(rgba).decode("ascii"), strength=1., angle_deg=0.,
        center_mm=[19., 12.], size_mm=[16.*width/max(width,height), 16.*height/max(width,height)],
        pitch_mm=[0., 0.]))


def validate_imprint(value):
    if not isinstance(value, dict) or set(value) != {
        "layer", "pixels", "rgba8", "strength", "angle_deg", "center_mm", "size_mm", "pitch_mm"
    } or value["layer"] not in ("base", "dye", "flash", "reserve"):
        raise ValueError("Invalid material imprint")
    dims, encoded = value["pixels"], value["rgba8"]
    if (not isinstance(dims, (tuple, list)) or len(dims) != 2 or
            any(type(n) is not int or not 1 <= n <= STAMP_EDGE for n in dims)):
        raise ValueError("Invalid imprint dimensions")
    length = 4*dims[0]*dims[1]
    if (not isinstance(encoded, str) or len(encoded) != 4*((length+2)//3) or
            len(base64.b64decode(encoded, validate=True)) != length):
        raise ValueError("Invalid imprint pixels")
    return dict(layer=value["layer"], pixels=list(dims), rgba8=encoded,
                strength=number(value["strength"], 0., 1. if value["layer"] == "reserve" else 16., "strength"),
                angle_deg=number(value["angle_deg"], -360., 360., "angle_deg"),
                center_mm=vector(value["center_mm"], 2, -400000., 400000., "center_mm"),
                size_mm=vector(value["size_mm"], 2, .01, 400000., "size_mm"),
                pitch_mm=vector(value["pitch_mm"], 2, 0., 400000., "pitch_mm"))


def edge_hardness(beam):
    """Fraction of the original sharp field retained before sensitometry."""
    return beam.get("edge_hardness", 0. if beam.get("profile") == "diffuse" else 1.)


def with_edge(beam, hardness, spread_mm):
    """Retain the original portable hard/diffuse endpoints where possible."""
    hardness = number(hardness, 0., 1., "edge_hardness")
    result = dict(beam, spread_mm=spread_mm)
    if result["profile"] != "gaussian":
        result["profile"] = "hard" if hardness == 1. else "diffuse"
    result.pop("edge_hardness", None)
    if hardness != edge_hardness(result):
        result["edge_hardness"] = hardness
    return beam_settings(result)


def beam_settings(value=None):
    if value is None:
        return dict(profile="hard", spread_mm=1., aperture=False)
    if not isinstance(value, dict) or set(value) - {"edge_hardness"} != {"profile", "spread_mm", "aperture"}:
        raise ValueError("Invalid factory beam settings")
    if value["profile"] not in ("hard", "diffuse", "gaussian") or type(value["aperture"]) is not bool:
        raise ValueError("Invalid factory beam profile or aperture")
    result = dict(profile=value["profile"], spread_mm=number(value["spread_mm"], *SPREAD_MM, "spread_mm"),
                  aperture=value["aperture"])
    if "edge_hardness" in value:
        result["edge_hardness"] = number(value["edge_hardness"], 0., 1., "edge_hardness")
    return result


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


def _layer_stock(value):
    if not isinstance(value, dict) or not value:
        raise ValueError("请选择至少一个乳剂层 / Select at least one emulsion layer")
    result = {}
    for key, stock in value.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("乳剂层 ID 不能为空 / A layer needs a non-empty ID")
        if not isinstance(stock, dict) or set(stock) != {"silver", "coupler"}:
            raise ValueError(f"乳剂层 {key!r} 需指定银盐和成色剂保留比例 / Specify both silver and coupler")
        result[key] = {name: number(stock[name], 0., 1., f"{key!r} {name}")
                       for name in ("silver", "coupler")}
    return result


def has_layer_stock(pattern):
    return bool(pattern and pattern.get("model") == ARTWORK
                and any("layer_stock" in row for row in pattern["shapes"]))


def validate_layer_stock(pattern, film):
    """Bind artwork to exact emulsion IDs, preserving spaces in a stock's identifiers."""
    if not has_layer_stock(pattern):
        return
    if film is None or film.medium_family not in ("", "film") or not film.coating_stack:
        raise ValueError("逐层库存需要带有具名乳剂层的胶片 / Select a film with named emulsion layers")
    layers = {row["id"] for row in film.coating_stack["layers"] if row["kind"] == "emulsion"}
    for row in pattern["shapes"]:
        if "layer_stock" not in row:
            continue
        for key, stock in _layer_stock(row["layer_stock"]).items():
            if key not in layers:
                raise ValueError(f"当前胶片没有乳剂层 {key!r} / No matching emulsion layer in this film")
            if film.effective_record_count == 1 and stock["coupler"] != 1.:
                raise ValueError(f"黑白乳剂层 {key!r} 无成色剂库存 / Leave coupler at 1 for silver-only film")
    if not film.supports_ordered_coatings:
        raise ValueError("当前胶片缺少独立分层响应 / Select a film with separate coating responses")


def validate_artwork(value):
    if set(value) - {"lighting", "imprint"} != {"model", "repeat_mm", "stripe", "shapes"}:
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
        if (set(row) - {"base_cmy", "reserve", "layer_stock"}) | {"beam"} != set(artwork_shape(kind)):
            raise ValueError("Invalid roll artwork shape fields")
        shape = dict(kind=kind, center_mm=vector(row["center_mm"], 2, -400000, 400000, "center_mm"),
                     size_mm=vector(row["size_mm"], 2, .01, 400000, "size_mm"),
                     angle_deg=number(row["angle_deg"], -360, 360, "angle_deg"),
                     silver=None if row["silver"] is None else number(row["silver"], 0, 4, "silver"),
                     coupler_cmy=None if row["coupler_cmy"] is None else vector(row["coupler_cmy"], 3, 0, 4, "coupler_cmy"),
                     dye_cmy=vector(row["dye_cmy"], 3, 0, 4, "dye_cmy"),
                     dose=number(row["dose"], 0, 16, "dose"),
                     light_rgb=vector(row["light_rgb"], 3, 0, 1, "light_rgb"), beam=beam_settings(row.get("beam")))
        if "base_cmy" in row:
            shape["base_cmy"] = vector(row["base_cmy"], 3, 0., 4., "base_cmy")
        if "reserve" in row:
            shape["reserve"] = number(row["reserve"], 0., 1., "reserve")
        if "layer_stock" in row:
            shape["layer_stock"] = _layer_stock(row["layer_stock"])
        if kind == "polygon":
            points = row["points"]
            if not isinstance(points, (list, tuple)) or not 3 <= len(points) <= 256:
                raise ValueError("Draw a polygon with 3 to 256 vertices")
            shape["points"] = [vector(p, 2, 0, 1, "polygon point") for p in points]
        shapes.append(shape)
    result = dict(model=ARTWORK, repeat_mm=repeat, stripe=stripe, shapes=shapes)
    if "imprint" in value:
        result["imprint"] = validate_imprint(value["imprint"])
    if "lighting" in value:
        from .light_layout import validate_factory_lighting
        result["lighting"] = validate_factory_lighting(value["lighting"])
    return result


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


def sheet_artwork(value):
    """A sheet supports an exposure stencil, but has no film coupling inventory."""
    result = validate_halide_pattern(value)
    if has_layer_stock(result):
        raise ValueError("单张材料不接受胶片逐层库存 / Remove film-only layer stock overrides")
    if result and result["model"] == ARTWORK and any(r["coupler_cmy"] is not None for r in result["shapes"]):
        raise ValueError("单张材料不接受胶卷成色剂库存 / Remove film-only coupler overrides")
    return result
