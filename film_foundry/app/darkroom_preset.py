"""Portable starting settings for a desktop photo work."""
from dataclasses import asdict
from pathlib import Path

from film_foundry.app import workflow
from film_foundry.app.preset_validation import checked_config, object_fields, text_file
from film_foundry.core.atomic_io import strict_json_loads
from film_foundry.model.config import DarkroomConfig


MODEL = 'film_foundry_darkroom_preset_v1'
MODES = ('expose', 'develop', 'full', 'scan')


def library_directory():
    return workflow.USER_PRESET_DIR / 'darkroom'


def mask_attachment(room_path, name):
    if not name or Path(name).name != name or ':' in name:
        raise ValueError("Invalid mask name")
    return Path(room_path).with_suffix('.assets') / name


def keep_mask(room_path, mask):
    from film_foundry.core.atomic_io import atomic_copy2
    source = Path(mask)
    target = mask_attachment(room_path, source.name)
    if source.resolve() != target.resolve():
        atomic_copy2(source, target)


def _name(value):
    if not isinstance(value, str) or value in ('.', '..') or any(c in value for c in '/\\:\x00'):
        raise ValueError('Invalid preset resource name')
    return value


def from_work(config, mode, references, options):
    if mode not in MODES:
        raise ValueError('A darkroom preset needs a photo workflow')
    data = asdict(config)
    data['film_border'].pop('frame_data', None)
    mask = data['chemistry'].pop('light_leak_mask_path')
    names = {kind: _name(ref['name']) for kind, ref in references.items()
             if kind in ('film', 'develop', 'scanner') and ref.get('source') != 'missing'}
    return dict(model=MODEL, endpoint=mode, config=data, presets=names,
                mask=Path(mask).name if mask else '', options=dict(options))


def load(path, *, repairs=None):
    data = strict_json_loads(text_file(path))
    keys = {'model', 'endpoint', 'config', 'presets', 'mask', 'options'}
    object_fields(data, 'ffroom', keys, keys)
    if data['model'] != MODEL:
        raise ValueError(f"ffroom.model 不支持的格式 / Unsupported model {data['model']!r} (supported: {MODEL})")
    if data['endpoint'] not in MODES:
        raise ValueError('ffroom.endpoint 不支持的工序 / Unsupported endpoint')
    object_fields(data['presets'], 'ffroom.presets', {'film', 'develop', 'scanner'})
    for value in data['presets'].values():
        _name(value)
    _name(data['mask'])
    options = data['options']
    option_keys = {'interpretation', 'link_scanner', 'auto_develop', 'run_as_preview'}
    object_fields(options, 'ffroom.options', option_keys, option_keys)
    if options['interpretation'] not in ('manual', 'auto', 'negative', 'positive'):
        raise ValueError('ffroom.options.interpretation 不支持的观察方式 / Unsupported interpretation')
    for key in ('link_scanner', 'auto_develop', 'run_as_preview'):
        if type(options[key]) is not bool:
            raise ValueError(f'ffroom.options.{key} 需要布尔值 / Expected a boolean')
    values = data['config']
    if repairs is not None:
        repairs.config(values, complete='room')
    config = checked_config(values, complete='room')
    if config.chemistry.light_leak_mask_path:
        raise ValueError('ffroom.config.chemistry.light_leak_mask_path 需要本地蒙版 / Use a local mask')
    return data, config
