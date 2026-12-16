"""Independent sides of the strip in transport coordinates, before rotation."""
from copy import deepcopy
from math import isfinite

LIMITS = {"margin": (0., .8), "intrusion": (0., .35), "width": (.05, 1.),
          "height": (.05, 1.), "offset": (0., 1.), "phase": (-.5, .5)}


def normalize_design(value):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"top", "bottom"}:
        raise ValueError("Specify both edges of the film strip")
    result = {}
    for side, row in value.items():
        if not isinstance(row, dict) or set(row) != set(LIMITS) | {"count"}:
            raise ValueError(f"Invalid film edge design ({side})")
        # A full factory pitch can contain two 64-hole half gates.
        if type(row["count"]) is not int or not 0 <= row["count"] <= 128:
            raise ValueError("Invalid perforation count")
        result[side] = {"count": row["count"]}
        for name, (low, high) in LIMITS.items():
            n = row[name]
            if type(n) not in (int, float) or not isfinite(n) or not low <= n <= high:
                raise ValueError(f"Invalid film edge {side}.{name}")
            result[side][name] = float(n)
    return result


def _side(count=8, margin=.23, intrusion=0., **overrides):
    return dict(dict(margin=margin, intrusion=intrusion, count=count,
                     width=.48, height=.50, offset=.63, phase=0.), **overrides)


def reference_designs():
    return {
        "classic": dict(top=_side(), bottom=_side()),
        "plain": dict(top=_side(0,.10), bottom=_side(0,.10)),
        "single": dict(top=_side(), bottom=_side(0,.12)),
        "invasive": dict(top=_side(8,.04,.19), bottom=_side(0,.14)),
        "panorama": dict(top=_side(8,0.,.16), bottom=_side(8,0.,.16)),
        "asymmetric": dict(top=_side(8,.16,.04), bottom=_side(4,.26,width=.26,phase=.25)),
    }


def from_border(config):
    if config.edge_design is not None:
        return deepcopy(config.edge_design)
    gauge = config.format_key
    count = config.sprocket_count
    if count is None:
        count = {"135":8, "half_frame":4, "110":1}.get(gauge, 0)
    rows = config.sprocket_rows
    if gauge == "110" and rows == "both" and config.sprocket_count is None:
        rows = "bottom"
    outer, inner = config.rebate_height_ratio, 0.
    if config.formation_mode == "sprocket_panorama":
        outer, inner = 0., outer / (1 + 2*outer)
    return {side: _side(count if rows in ("both", side) else 0, outer, inner,
                         **({"width":.075, "phase":.44} if gauge=="110" and count==1 else {}))
            for side in ("top", "bottom")}


def double_pitch(design):
    if not design:
        return None
    return {side: dict(row, count=2*row["count"]) for side,row in design.items()}
