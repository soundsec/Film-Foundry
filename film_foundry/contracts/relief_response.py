"""Film-owned dry surface response. No viewer or scanner parameters."""
MODEL = "emulsion_relief_response_v1"

# Design priors, not measurements. The originating stock, not the polarity
# achieved by cross-processing it, owns the relief response.
_DEFAULTS = dict(layer_um=2., roughness=.08, drying_tau_s=120.)
_RANGES = dict(layer_um=(.05, 50.), roughness=(.025, 1.),
               drying_tau_s=(1., 86400.), retention=(0., 1.))


def validate_response(raw):
    if not isinstance(raw, dict) or raw.get("model") != MODEL or "retention" not in raw:
        raise ValueError("Expected emulsion_relief_response_v1 with retention")
    if raw.keys() - _RANGES.keys() - {"model"}:
        raise ValueError("Unknown film.relief_response field")
    result = {**_DEFAULTS, **raw}
    for key, (lo, hi) in _RANGES.items():
        value = result[key]
        if type(value) not in (float, int) or not lo <= value <= hi:
            raise ValueError(f"film.relief_response.{key} must be between {lo} and {hi}")
    return result


def material_response(film):
    if film.relief_response is not None:
        return validate_response(film.relief_response)
    slide = film.medium_process in ("positive", "reversal", "slide")
    return dict(model=MODEL, retention=.20 if slide else .04, **_DEFAULTS)
