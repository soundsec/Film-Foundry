"""Shared lamp geometry. Receiver-specific calibration belongs to the observation or stock."""
import math

from .roll_coating import SPREAD_MM, artwork_shape, number, validate_artwork, vector

REFERENCE_MM = 36.
MAX_LIGHTS = 32
STRIP_ORDERS = {16: 3, 32: 6, 64: 12}
LIMITS = dict(x_mm=(-2000., 2000.), y_mm=(-2000., 2000.), z_mm=(1., 2000.),
              ev=(-20., 20.), temperature_k=(2000., 12000.), length_mm=(.1, 2000.),
              width_mm=(.1, 2000.), angle_deg=(-180., 180.), tilt_deg=(-80., 80.), azimuth_deg=(-180., 180.))


def lamp(kind="point"):
    if kind == "beam":
        return dict(kind=kind, enabled=True, x_mm=0., y_mm=0., angle_deg=0., ev=0., tilt_deg=0.,
                    azimuth_deg=0., repeat_mm=0., footprint=dict(kind="ellipse", size_mm=[10., 8.],
                        dose=1., light_rgb=[1., 1., 1.], beam=artwork_shape()["beam"]))
    item = dict(kind=kind, x_mm=0., y_mm=0., z_mm=36., ev=0., temperature_k=0., enabled=True)
    if kind == "strip":
        item.update(length_mm=36., width_mm=3., angle_deg=0., tilt_deg=0., order=16)
    return item


def field_stop(entry):
    """An optional receiver-plane mask. The emitting surface remains unchanged."""
    if entry["kind"] == "strip":
        size = [entry["length_mm"], max(2.*entry["width_mm"], 8.)]
    else:
        size = [16., 16.]
    return dict(size_mm=size, edge_hardness=.5, spread_mm=2.)


def _validate_stop(value):
    if not isinstance(value, dict) or set(value) != {"size_mm", "edge_hardness", "spread_mm"}:
        raise ValueError("Invalid lamp field stop")
    return dict(size_mm=vector(value["size_mm"], 2, .01, 400000., "size_mm"),
                edge_hardness=number(value["edge_hardness"], 0., 1., "edge_hardness"),
                spread_mm=number(value["spread_mm"], *SPREAD_MM, "spread_mm"))


def lights(items):
    """Resolve optional fields and reject misspellings before observation."""
    if not isinstance(items, (list, tuple)) or not 1 <= len(items) <= MAX_LIGHTS:
        raise ValueError("自由布光需 1–32 盏灯 / Provide 1–32 lamps")
    result = []
    for item in items:
        if not isinstance(item, dict) or item.get("kind") not in ("point", "strip", "beam"):
            raise ValueError("Expected point, strip or projected beam")
        default = lamp(item["kind"])
        if item["kind"] != "beam" and "field_stop" in item:
            default["field_stop"] = None
        if item.keys() - default.keys():
            raise ValueError("Unknown lamp fields: " + str(item.keys() - default.keys()))
        entry = {**default, **item}
        if "field_stop" in entry:
            entry["field_stop"] = _validate_stop(entry["field_stop"])
        if type(entry["enabled"]) is not bool:
            raise ValueError("Invalid lamp switch")
        if entry["kind"] == "strip" and (type(entry["order"]) is not int or entry["order"] not in STRIP_ORDERS):
            raise ValueError("Strip integration order must be 16, 32 or 64")
        if entry["kind"] == "beam":
            entry["footprint"] = _footprint(entry["footprint"], entry["repeat_mm"])
        for key in entry.keys() & LIMITS.keys():
            low, high = LIMITS[key]
            if entry["kind"] == "beam" and key in ("x_mm", "y_mm"):
                low, high = -800000., 800000.
            v = entry[key]
            if type(v) not in (float, int) or not (low <= v <= high or (key == "temperature_k" and v == 0)):
                raise ValueError(f"Invalid lamp {key} ({low}–{high})")
        if entry["kind"] == "strip":
            reach = .5*entry["width_mm"]*abs(math.sin(math.radians(entry["tilt_deg"])))
            if entry["z_mm"] <= reach:
                raise ValueError("条灯边缘穿过片面，请提高灯位或减小倾角 / Strip crosses the film plane")
        result.append(entry)
    return result


def _footprint(value, repeat):
    """Only optical parameters may cross from the coating editor to a lamp."""
    if not isinstance(value, dict) or value.keys() - {"kind", "size_mm", "beam", "points", "dose", "light_rgb"}:
        raise ValueError("Invalid projected footprint")
    kind = value.get("kind")
    row = {**artwork_shape(kind), **value}
    if "dose" not in value or "size_mm" not in value:
        raise ValueError("Projected beam requires size and dose")
    from .roll_coating import ARTWORK
    result = validate_artwork(dict(model=ARTWORK, repeat_mm=repeat, stripe=None, shapes=[row]))["shapes"][0]
    return {key: result[key] for key in ("kind", "size_mm", "beam", "points", "dose", "light_rgb") if key in result}


def projected_lamp(row, repeat_mm=0., *, centre_u=19.):
    """Copy a stock beam to a frame centred at (centre_u, 12) in strip coordinates."""
    x, y = row["center_mm"]
    x -= centre_u
    if repeat_mm:
        x = (x+repeat_mm/2) % repeat_mm - repeat_mm/2
    footprint = {key: row[key] for key in ("kind", "size_mm", "beam", "points", "dose", "light_rgb") if key in row}
    angle = (row["angle_deg"] + 180.) % 360. - 180.
    return lights([dict(lamp("beam"), x_mm=x, y_mm=y-12., angle_deg=angle,
                        repeat_mm=repeat_mm, footprint=footprint)])[0]


def factory_lighting(items, *, centre_mm=19., ev=-4., temperature_k=5500., enabled=True):
    if type(enabled) is not bool:
        raise ValueError("Invalid pre-exposure lamp switch")
    return dict(lights=lights(items), enabled=enabled, centre_mm=number(centre_mm, -400000, 400000, "centre_mm"),
                ev=number(ev, -20., 20., "ev"), temperature_k=number(temperature_k, 2000., 12000., "temperature_k"))


def validate_factory_lighting(value):
    if (not isinstance(value, dict) or "lights" not in value or
            value.keys() - {"lights", "centre_mm", "ev", "temperature_k", "enabled"}):
        raise ValueError("Invalid factory lamp group")
    return factory_lighting(value["lights"], **{k: v for k, v in value.items() if k != "lights"})


def set_factory_lights(pattern, items=None, **settings):
    from .roll_coating import ARTWORK, validate_halide_pattern
    result = validate_halide_pattern(pattern)
    if not result or result["model"] != ARTWORK:
        result = dict(model=ARTWORK, stripe=result, repeat_mm=38., shapes=[])
    rig = {**result.get("lighting", {}), **settings}
    if items is not None:
        rig.update(lights=items, enabled=settings.get("enabled", True))
    result["lighting"] = validate_factory_lighting(rig)
    return result


def stock_lights(pattern):
    """Copy a centred optical layout, never the roll's chemistry, shutter or group EV."""
    from .roll_coating import ARTWORK, validate_halide_pattern
    pattern = validate_halide_pattern(pattern)
    if not pattern or pattern["model"] != ARTWORK:
        raise ValueError("没有卷材灯位 / No stock lighting")
    rig = pattern.get("lighting", {})
    result = list(rig.get("lights", ()))
    for row in pattern["shapes"]:
        if row["dose"] and any(row["light_rgb"]):
            result.append(projected_lamp(row, pattern["repeat_mm"], centre_u=rig.get("centre_mm", 19.)))
    return lights(result)
