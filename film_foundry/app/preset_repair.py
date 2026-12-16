"""Prepare numeric corrections on a freshly decoded external document."""
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
import json
from typing import get_args

from film_foundry.contracts.bath_solution import DEFAULTS, FORMATION_DEFAULTS, FORMATION_RANGES, RANGES
from film_foundry.contracts.process_steps import CONDITION_RANGES
from film_foundry.core.accidents import EXPOSURE_OCCLUSION_AMOUNT_FIELDS
from film_foundry.model.config import DarkroomConfig


MISSING = object()


@dataclass(frozen=True)
class Correction:
    path: str
    before: object
    after: object


# Closed runtime bounds. For strictly positive floats there is no useful
# smallest positive setting, so offer the field's declared default instead.
BOUNDS = {
    'chemistry': {**CONDITION_RANGES, **dict.fromkeys(EXPOSURE_OCCLUSION_AMOUNT_FIELDS, (0, 1)),
                  **dict.fromkeys(('light_leak_center_x', 'light_leak_center_y', 'dir_process_effectiveness',
                                   'development_adjacency_strength'), (0, 1)),
                  'light_leak_identity_seed': (0, None), 'exposure_occlusion_identity_seed': (0, None)},
    'exposure': {'duration_seconds': (1e-9, 86400.)},
    'film': {'halation_strength': (0, None), 'extreme_exposure_reversal_strength': (0, 1),
             'chemical_fog_susceptibility': (0, 10),
             'emulsion_mtf_strength': (0, 1), 'digital_artifact_suppression': (0, 1),
             'silver_grain_clump_mix': (0, 1), 'silver_grain_strength': (0, None),
             'light_piping_strength': (0, None), 'emulsion_highlight_spread_strength': (0, None),
             'emulsion_highlight_spread_threshold': (0, None)},
    'scanner': {**dict.fromkeys(('scan_base_percentile', 'scan_black_percentile',
                                 'scan_white_percentile'), (0, 100)), 'straighten_degrees': (-45, 45)},
    'output': {'rotation_quarters': (0, 3), 'render_long_edge': (1, None), 'preview_long_edge': (1, None),
               'medium_preview_long_edge': (0, None), 'encode_tile_rows': (0, None)},
    'processing': {**dict.fromkeys(('material_tile_rows', 'scan_tile_rows', 'native_thread_limit'), (0, None)),
                   **dict.fromkeys(('adjacency_work_long_edge', 'dir_work_long_edge',
                                    'emulsion_spread_work_long_edge'), (1, None))},
}
POSITIVE = {
    'film': ('emulsion_highlight_spread_radius', 'emulsion_highlight_spread_softness', 'light_piping_depth',
             'dir_diffusion_radius', 'extreme_exposure_reversal_width', 'silver_grain_radius'),
    'chemistry': ('development_adjacency_radius',),
    'scanner': ('negative_backlight_temperature_k', 'light_table_temperature_k', 'print_gamma'),
    'processing': ('comfort_zone_megapixels', 'material_tile_threshold_megapixels', 'scan_tile_threshold_megapixels'),
    'output': ('encode_tile_threshold_megapixels',),
}


@lru_cache(maxsize=1)
def _defaults():
    return asdict(DarkroomConfig())


def _numeric_default(value):
    return type(value) in (int, float) or (
        isinstance(value, (tuple, list)) and bool(value) and all(_numeric_default(v) for v in value))


class PresetRepairs:
    def __init__(self):
        self.changes = []

    def set_value(self, data, key, path, value):
        if isinstance(value, tuple):
            value = json.loads(json.dumps(value))
        self.changes.append(Correction(f'{path}.{key}', data.get(key, MISSING), value))
        data[key] = value

    def numbers(self, data, path, defaults, bounds, *, required=(), positive=(), types=None):
        if not isinstance(data, dict):
            return
        for key in sorted(set(required) | data.keys()):
            default = defaults.get(key)
            value = data.get(key, MISSING)
            hint = (types or {}).get(key)
            nullable = type(None) in get_args(hint)
            if _numeric_default(default) and (value is MISSING or (value is None and not nullable)):
                self.set_value(data, key, path, default)
                continue
            if type(value) not in (int, float):
                continue
            if type(value) is float and (hint is int or int in get_args(hint)):
                continue
            if key in positive and value <= 0 and type(default) in (int, float):
                self.set_value(data, key, path, default)
            elif key in bounds:
                low, high = bounds[key]
                bounded = max(low, value) if low is not None else value
                if high is not None:
                    bounded = min(high, bounded)
                if bounded != value:
                    self.set_value(data, key, path, bounded)

    def solution(self, data, path):
        if not isinstance(data, dict):
            return
        self.numbers(data, path, DEFAULTS, RANGES)
        self.numbers(data.get('secondary'), path + '.secondary', DEFAULTS, RANGES)
        self.numbers(data.get('formation_response'), path + '.formation_response', FORMATION_DEFAULTS, FORMATION_RANGES)

    def vector(self, values, path, limits):
        if not isinstance(values, list) or len(values) != len(limits):
            return
        for index, (value, (low, high)) in enumerate(zip(values, limits)):
            if type(value) in (int, float):
                proposed = max(low, value) if low is not None else value
                if high is not None:
                    proposed = min(high, proposed)
                if value != proposed:
                    self.changes.append(Correction(f'{path}[{index}]', value, proposed))
                    values[index] = proposed

    def film_profiles(self, section, prefix):
        from film_foundry.contracts import carbon_backing, emulsion_integrity, film_exposure, film_time
        for name, contract in (('carbon_backing', carbon_backing), ('emulsion_integrity', emulsion_integrity)):
            self.numbers(section.get(name), f'{prefix}.{name}', contract.DEFAULTS, contract.RANGES)
        for name, contract, ceiling in (('reciprocity_response', film_exposure, .95), ('time_response', film_time, 10.)):
            profile = section.get(name)
            if isinstance(profile, dict):
                path = f'{prefix}.{name}'
                self.numbers(profile, path, {k: v[0] for k, v in contract.SCALARS.items()},
                             {k: v[1:] for k, v in contract.SCALARS.items()})
                for key in contract.VECTORS:
                    self.vector(profile.get(key), f'{path}.{key}', ((0, ceiling),) * 3)

    def config(self, data, path='config', *, complete=None):
        from film_foundry.app.preset_validation import field_types, required_fields
        if not isinstance(data, dict):
            return
        count = len(self.changes)
        defaults = _defaults()
        types = field_types(DarkroomConfig)
        self.numbers(data, path, defaults, {}, required=defaults if complete else (), types=types)
        for raw_key, section in data.items():
            key = 'chemistry' if raw_key == 'develop' else raw_key
            template = defaults.get(key)
            if not isinstance(template, dict) or not isinstance(section, dict):
                continue
            prefix = f'{path}.{raw_key}'
            required = required_fields(key, template, complete, section) if complete else ()
            self.numbers(section, prefix, template, BOUNDS.get(key, {}), required=required,
                         positive=POSITIVE.get(key, ()), types=field_types(types[key]))
            if key == 'film':
                self.film_profiles(section, prefix)
            if key == 'output' and type(section.get('bit_depth')) is int and section['bit_depth'] not in (8, 16):
                self.set_value(section, 'bit_depth', prefix, template['bit_depth'])
            if key == 'scanner':
                for rect in ('crop_rect', 'base_sample_rect'):
                    self.vector(section.get(rect), f'{prefix}.{rect}', ((0, 1),) * 4)
                mixer = section.get('color_mixer')
                if isinstance(mixer, list) and len(mixer) == 8:
                    for index, row in enumerate(mixer):
                        self.vector(row, f'{prefix}.color_mixer[{index}]', ((-30, 30), (-100, 100), (-100, 100)))
            if key == 'chemistry':
                for group in ('process_steps', 'bath_overrides'):
                    rows = section.get(group)
                    if isinstance(rows, (list, tuple)):
                        for i, row in enumerate(rows):
                            if isinstance(row, dict):
                                item = f'{prefix}.{group}[{i}]'
                                self.numbers(row, item, {}, {**CONDITION_RANGES, 'strength': (0, 1)})
                                self.solution(row.get('solution'), item + '.solution')

        if len(self.changes) != count and complete != 'room':
            # Validate the entire proposed recipe before presenting any change.
            # Room imports check the endpoint after resolving the local leak mask.
            from film_foundry.app.preset_validation import checked_config, check_effective
            payload = {k: v for k, v in data.items() if k != 'preset'}
            config = checked_config(payload, complete=complete)
            if 'scanner' in payload and set(payload) <= {'scanner', 'look', 'enable_subtractive'}:
                endpoint = 'scan'
            else:
                endpoint = 'full'
            check_effective(config, endpoint)

    def material(self, values, cls):
        from film_foundry.contracts.numeric_range import NumericRangeError
        from film_foundry.app.preset_validation import check_value, field_types
        instance = cls()
        defaults = asdict(instance)
        types = field_types(cls)
        self.numbers(values, 'material', defaults, {}, required=defaults, types=types)
        for name, value in values.items():
            check_value(value, types[name], f'material.{name}')
        try:
            cls(**values)
            return
        except ValueError:
            pass
        # Only an independently invalid numeric field is eligible. A conflict
        # between otherwise legal fields is left to the complete validator.
        for key, value in values.items():
            if type(value) not in (int, float) or not _numeric_default(defaults.get(key)):
                continue
            try:
                replace(instance, **{key: value})
            except NumericRangeError as exc:
                self.set_value(values, key, 'material', max(exc.low, min(value, exc.high)))
            except ValueError:
                self.set_value(values, key, 'material', defaults[key])
        cls(**values)
