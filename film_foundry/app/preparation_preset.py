"""Reusable preparation settings, independent of source frames and workspace overrides."""
from copy import deepcopy
from dataclasses import asdict, fields, replace
from pathlib import Path

from film_foundry.contracts.roll_coating import ARTWORK, validate_halide_pattern
from film_foundry.core.atomic_io import atomic_write_json, strict_json_load
from film_foundry.core.film_border import validate_film_border_config
from film_foundry.model.config import FILM_PREPARATION_MODEL as MODEL, FilmBorderConfig

# A sequence number is a user setting. A physical batch slot, decoded orientation,
# sampled wear seed and metering data belong to the destination exposure instead.
_FRAME_FIELDS = frozenset(("strip_frame_index", "rebate_pattern_seed", "imprint_source_orientation",
                           "imprint_pair_gate", "frame_data"))
_SETTINGS = {f.name for f in fields(FilmBorderConfig)} - _FRAME_FIELDS
_IMPRINT = {name for name in _SETTINGS if name.startswith("imprint_")}
_PARTS = {"imprint": _IMPRINT, "border": _SETTINGS - _IMPRINT}


def _settings(border):
    data = asdict(validate_film_border_config(border))
    return {key: value for key, value in data.items() if key in _SETTINGS}


def normalize_preparation(value):
    """Normalize a file or an embedded session baseline without binding to a stock."""
    if isinstance(value, dict) and value.get("model") in (ARTWORK, "diagonal_halide_v1"):
        raise ValueError("单独的图案请在「特种制备」中载入 / Load artwork in the coating editor")
    if (not isinstance(value, dict) or value.get("model") != MODEL
            or set(value) != {"model", "name", "halide_pattern", "film_border"}):
        raise ValueError("请选择完整的片材制备预设 / Select a film preparation preset")
    name, border = value["name"], value["film_border"]
    if not isinstance(name, str) or not name.strip() or any(ch in name for ch in "\r\n/\\"):
        raise ValueError("无效制备预设名称 / Invalid preparation preset name")
    if not isinstance(border, dict) or not border or not border.keys() <= _SETTINGS:
        raise ValueError("片边或打印参数无效 / Invalid rebate or imprint settings")
    try:
        return dict(model=MODEL, name=name.strip(),
                    halide_pattern=validate_halide_pattern(value["halide_pattern"]),
                    film_border=_settings(FilmBorderConfig(**border)))
    except (TypeError, KeyError, OverflowError, AttributeError) as exc:
        raise ValueError("片材制备参数无效 / Invalid preparation parameters") from exc


def load_preparation(path):
    return normalize_preparation(strict_json_load(path))


def save_preparation(path, config):
    """Save the current effective design and return the new, detached baseline."""
    path = Path(path)
    value = normalize_preparation(dict(model=MODEL, name=path.stem,
                                       halide_pattern=config.film.halide_pattern,
                                       film_border=_settings(config.film_border)))
    atomic_write_json(path, value)
    return value


def overridden_parts(config, preset):
    """Compare only preparation settings, never EXIF, grain choices or frame offsets."""
    if preset is None:
        return set()
    current = _settings(config.film_border)
    result = {part for part, keys in _PARTS.items()
              if any(current[k] != preset["film_border"][k] for k in keys)}
    if config.film.halide_pattern != preset["halide_pattern"]:
        result.add("artwork")
    return result


def apply_preparation(config, preset, *, part=None):
    """Return a private replacement. Check layer IDs against the destination before publishing."""
    if part not in (None, "artwork", "imprint", "border"):
        raise ValueError("Unknown preparation part")
    baseline = normalize_preparation(preset)
    result = deepcopy(config)
    if part in (None, "artwork"):
        result.film = replace(result.film, halide_pattern=baseline["halide_pattern"])
    if part != "artwork":
        settings = baseline["film_border"]
        if part:
            settings = {k: settings[k] for k in _PARTS[part]}
        result.film_border = replace(result.film_border, **settings)
        validate_film_border_config(result.film_border)
    return result
