"""Transport and rebate exposure settings, independent of the scanner."""
from math import isfinite

MODEL = "transport_v1"
LIMITS = {"passes": (1, 24), "hole_leak": (0., 1.), "mark_halo": (0., 1.), "radius_mm": (.03, .6)}
DEFAULTS = dict(model=MODEL, passes=2, hole_leak=.12, mark_halo=.16, radius_mm=.14)


def normalize_edge_optics(value):
    if value is None:
        return None
    if not isinstance(value, dict) or value.keys() != DEFAULTS.keys() or value["model"] != MODEL:
        raise ValueError("Invalid transport optics settings")
    result = {"model": MODEL}
    for key, (low, high) in LIMITS.items():
        n = value[key]
        if (type(n) not in (int, float) or (key == "passes" and type(n) is not int)
                or not isfinite(n) or not low <= n <= high):
            raise ValueError(f"Invalid film_border.edge_optics.{key}")
        result[key] = n if key == "passes" else float(n)
    return result
