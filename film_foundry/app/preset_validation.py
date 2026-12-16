"""Check imported desktop documents before a bank is split or a workspace is changed."""
from dataclasses import fields, is_dataclass
from functools import lru_cache
from math import isfinite
from pathlib import Path
from types import UnionType
from typing import Union, get_args, get_origin, get_type_hints

from film_foundry.model.config import DarkroomConfig


def text_file(path):
    with Path(path).open('rb') as stream:
        raw = stream.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError('预设超过大小上限 / Preset exceeds 16 MiB')
    return raw.decode('utf-8-sig')


def object_fields(value, path, known, required=()):
    if not isinstance(value, dict):
        raise ValueError(f'{path} 需要对象 / Expected an object')
    for label, keys in (('未知字段 / Unsupported field', value.keys() - set(known)),
                        ('缺少字段 / Missing field', set(required) - value.keys())):
        if keys:
            raise ValueError(f'{label}: {path}.{sorted(keys)[0]}')


def version(value, expected, path):
    if type(value) is not int or value != expected:
        raise ValueError(f'{path} 不支持的版本 / Unsupported version {value!r} (supported: {expected})')


@lru_cache(maxsize=None)
def field_types(cls):
    hints = get_type_hints(cls)
    return {field.name: hints[field.name] for field in fields(cls)}


def check_value(value, hint, path):
    origin, args = get_origin(hint), get_args(hint)
    if origin in (UnionType, Union):
        if value is None and type(None) in args:
            return
        choices = [t for t in args if t is not type(None)]
        if len(choices) == 1:
            return check_value(value, choices[0], path)
        for choice in choices:
            try:
                return check_value(value, choice, path)
            except ValueError:
                continue
        raise ValueError(f'{path} 字段类型或数值无效 / Invalid type or value')
    if hint is float:
        try:
            valid = type(value) in (float, int) and isfinite(value)
        except OverflowError:
            valid = False
    elif hint in (int, bool, str):
        valid = type(value) is hint
    elif origin is tuple:
        valid = isinstance(value, (tuple, list))
        if valid:
            variable = args[-1] is Ellipsis
            if not variable and len(value) != len(args):
                raise ValueError(f'{path} 需要 {len(args)} 项 / Expected {len(args)} entries')
            for index, item in enumerate(value):
                check_value(item, args[0] if variable else args[index], f'{path}[{index}]')
    elif origin in (list, dict) or hint is dict or is_dataclass(hint):
        valid = isinstance(value, (tuple, list) if origin is list else dict)
    else:
        return
    if not valid:
        raise ValueError(f'{path} 字段类型或数值无效 / Invalid type or value')


def full_settings(path, data):
    return (Path(path).name.lower() == 'settings.json'
            and isinstance(data, dict) and bool({'output', 'processing', 'seed_strategy'} & data.keys()))


def migrate_look_fields(data):
    # Older standalone recipes store these values at the root.
    legacy = ('exposure_ev', 'print_contrast', 'print_density', 'print_exposure_ev', 'grain_multiplier',
              'grain_strength_multiplier', 'grain_size_multiplier', 'look_strength')
    if not any(key in data for key in legacy):
        return data
    data = dict(data)
    look = data.get('look', {})
    if not isinstance(look, dict):
        raise ValueError('config.look 需要对象 / Expected an object')
    data['look'] = look = dict(look)
    for key in legacy:
        if key in data:
            canonical = {'print_density': 'print_contrast', 'grain_strength_multiplier': 'grain_multiplier'}.get(key, key)
            value = data.pop(key)
            check_value(value, float, f'config.{key}')
            if canonical in look and look[canonical] != value:
                raise ValueError(f'conflicting recipe fields: {key}, look.{canonical}')
            look.setdefault(canonical, value)
    return data


# 0.5.2 room/settings files carry no application version. A complete
# scanner or chemistry section predates the group or must contain it all.
_AFTER_052 = {
    'chemistry': {'form_emulsion_geometry', 'emulsion_dry_s'},
    'scanner': {
        'scan_fixed_range', 'base_reference_space', 'capture_geometry',
        'reflection_light_angle', 'reflection_view_angle', 'reflection_lighting',
        'reflection_light_ev', 'reflection_light_temperature_k', 'sensor_gain_ev',
        'material_role', 'stray_light_fraction', 'stray_light_radius_px', 'dark_signal',
        'readout_bits', 'film_optics', 'slab_refractive_index', 'slab_backing_reflectance',
        'transmission_cone_deg', 'slab_quadrature_order', 'emulsion_relief',
        'relief_height_um', 'relief_roughness', 'relief_azimuth_deg', 'reflection_lights',
    },
}


def legacy_fields(key, section):
    if key == 'film_border':
        # Border options were introduced independently. Frame metadata is
        # bound by the destination, never reconstructed from preset defaults.
        return {'edge_design', 'film_size_mm', 'edge_optics', 'imprint_optics'} - section.keys()
    added = _AFTER_052.get(key)
    return added if added and added.isdisjoint(section) else set()


def required_fields(key, names, complete, section):
    required = set(names)
    required -= legacy_fields(key, section)
    if key == 'chemistry':
        if complete == 'room':
            required.discard('light_leak_mask_path')
        else:
            required.discard('legacy_optical_artifacts')
    # Complete 0.5.1 files predate these optional material and bath fields.
    if key == 'film':
        required -= {'base_density_role', 'halide_pattern', 'optical_evidence', 'relief_response',
                     'reaction_profile', 'recommended_develop_preset', 'recommended_ei',
                     'stored_speed_remaining'}
    elif key == 'chemistry':
        required -= {'plating_silver_mg_l', 'plating_reducer_mmol_l', 'coating_program'}
    elif key == 'film_border':
        required.discard('frame_data')
    return required


def checked_config(data, *, complete=None):
    root = 'config'
    if not complete:
        data = migrate_look_fields(data)
    types = field_types(DarkroomConfig)
    object_fields(data, root, {*types, 'develop', 'medium_type'})
    if 'chemistry' in data and 'develop' in data:
        raise ValueError('config.chemistry / config.develop 重复 / Duplicate sections')
    if 'medium' in data and 'medium_type' in data:
        raise ValueError('config.medium / config.medium_type 重复 / Duplicate fields')
    data = dict(data)
    for alias, key in (('develop', 'chemistry'), ('medium_type', 'medium')):
        if alias in data:
            data[key] = data.pop(alias)
    if complete:
        object_fields(data, root, types, types)
    for key, raw in data.items():
        hint = types[key]
        path = f'{root}.{key}'
        if not is_dataclass(hint):
            check_value(raw, hint, path)
            continue
        names = field_types(hint)
        if not isinstance(raw, dict):
            raise ValueError(f'{path} 需要对象 / Expected an object')
        if complete:
            object_fields(raw, path, names, required_fields(key, names, complete, raw))
        # Legacy sparse aliases are migrated by from_dict; it rejects unknown
        # constructor fields after migration. Do not invent a second alias list.
        for name in raw.keys() & names.keys():
            check_value(raw[name], names[name], f'{path}.{name}')
    border = data.get('film_border', {})
    if border.get('factory_composition') is not None:
        from film_foundry.contracts.edge_composition import normalize_composition
        normalize_composition(border['factory_composition'])
    try:
        return DarkroomConfig.from_dict(data)
    except (TypeError, KeyError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f'配方字段不兼容 / Incompatible recipe field: {exc}') from exc


def check_effective(config, endpoint):
    """Check the merged settings for the stages the recipient will execute."""
    from film_foundry.core.runtime_validate import (
        _validate_develop_runtime, _validate_output_runtime, _validate_scan_runtime,
    )
    try:
        if endpoint in ('expose', 'develop', 'develop_latent', 'full'):
            _validate_develop_runtime(config)
        if endpoint in ('scan', 'full'):
            _validate_scan_runtime(config)
        _validate_output_runtime(config)
    except (KeyError, AttributeError, TypeError, IndexError, OverflowError) as exc:
        raise ValueError(f'工序参数无效 / Invalid stage parameters: {exc}') from exc


def material_file(path, family, *, repairs=None):
    from film_foundry.app.material_lab_session import FAMILIES
    from film_foundry.contracts.json_text import strict_json_loads
    data = strict_json_loads(text_file(path))
    keys = {'model', 'family', 'material'}
    object_fields(data, 'definition', keys, keys)
    if data['model'] != 'material_definition_v1' or data['family'] != family:
        raise ValueError(f"材料格式或类别不匹配 / Expected material_definition_v1 ({family}), got {data['model']!r} ({data['family']!r})")
    if family not in FAMILIES:
        raise ValueError(f'不支持的材料类别 / Unsupported material family: {family}')
    types = field_types(FAMILIES[family][1])
    material = data['material']
    if isinstance(material, dict):
        material.setdefault('artwork', None)
    if repairs is not None:
        object_fields(material, 'material', types)
        repairs.material(material, FAMILIES[family][1])
    object_fields(material, 'material', types, types)
    for name, value in material.items():
        check_value(value, types[name], f'material.{name}')
    return data
