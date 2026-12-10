"""Local desktop workspace policy. No image ownership or numerical defaults live here."""
from film_foundry.app.user_locations import profile_root
from copy import deepcopy
import os
from pathlib import Path
from time import time

from film_foundry.app.paths import app_root
from film_foundry.core.atomic_io import atomic_write_json, strict_json_load


def settings_path():
    return Path(os.environ.get('FILM_FOUNDRY_DESKTOP_SETTINGS',
        Path(os.environ.get('FILM_FOUNDRY_UI_SETTINGS', profile_root()/'desktop_ui.json')).with_name('desktop_workspace.json')))


def load_settings():
    defaults = dict(workspace=str(app_root()), source_folders=[], gallery_import_dir="", recent_work=[], last_interrupted_batch=None, leave_policy='ask',
                    import_selection='ask', material_preview_source='color24',
                    hover_help=True, gallery_layout='wall', gallery_wall_density='medium', gallery_grid_density='medium',
                    fast_mode=False, quality='standard', expert=False, expert_mode='expected',
                    resize=False, long_edge=1600, sidebar_items={}, hidden_folders=[],
                    compute_backend='cpu', compute_threads=0)
    path = settings_path()
    if path.is_file():
        value = strict_json_load(path)
        if not isinstance(value, dict):
            raise ValueError('Invalid desktop settings')
        defaults.update({k: v for k, v in value.items() if k in defaults})
    if defaults['import_selection'] not in ('ask', 'select', 'skip'):
        defaults['import_selection'] = 'ask'
    if defaults['material_preview_source'] == 'rgb4096':
        defaults['material_preview_source'] = 'rgb1024'
    if defaults['material_preview_source'] not in ('color24', 'rgb1024', 'photo'):
        defaults['material_preview_source'] = 'color24'
    if defaults['compute_backend'] not in ('cpu', 'auto', 'cuda', 'opencl'):
        defaults['compute_backend'] = 'cpu'
    if type(defaults['compute_threads']) is not int or defaults['compute_threads'] < 0:
        defaults['compute_threads'] = 0
    return defaults


def initialize_compute(values=None):
    """Install local startup policy. Explicit launcher/environment choices win."""
    from film_foundry.core.runtime_resources import configure_native_thread_limit
    from film_foundry.core.material_parallel import resolve_thread_count
    if values is None:
        values = load_settings()
    os.environ.setdefault('FILM_FOUNDRY_COMPUTE', values['compute_backend'])
    os.environ.setdefault('FILM_FOUNDRY_MATERIAL_THREADS', str(values['compute_threads']))
    cap = resolve_thread_count(values['compute_threads'])
    os.environ.setdefault('FILM_FOUNDRY_DESKTOP_THREAD_CAP', str(cap))
    configure_native_thread_limit(0)


def save_settings(value):
    if value.get('import_selection', 'ask') not in ('ask', 'select', 'skip'):
        raise ValueError('Unknown import selection preference')
    if value.get('material_preview_source', 'color24') not in ('color24', 'rgb1024', 'photo'):
        raise ValueError('Unknown material preview source')
    if value.get('compute_backend', 'cpu') not in ('cpu', 'auto', 'cuda', 'opencl'):
        raise ValueError('Unknown desktop compute backend')
    if type(value.get('compute_threads', 0)) is not int or value.get('compute_threads', 0) < 0:
        raise ValueError('Invalid desktop thread limit')
    if value['leave_policy'] not in ('ask', 'save', 'discard'):
        raise ValueError('Unknown work saving policy')
    if value['quality'] not in ('draft', 'standard', 'high') or value['expert_mode'] not in ('expected', 'principle'):
        raise ValueError('Unknown workspace default')
    if not 64 <= int(value['long_edge']) <= 65536:
        raise ValueError('Invalid formation edge')
    value = deepcopy(value)
    value['workspace'] = str(Path(value['workspace']).expanduser().resolve())
    value['source_folders'] = list(dict.fromkeys(str(Path(p).expanduser().resolve()) for p in value['source_folders']))
    active_folders = {sidebar_key('folder', p) for p in value['source_folders']}
    value['hidden_folders'] = [key for key in value.get('hidden_folders', []) if key not in active_folders]
    atomic_write_json(settings_path(), value)


def remember_work(path, kind, label=None):
    value = load_settings()
    path = str(Path(path).resolve())
    previous=next((r for r in value['recent_work'] if os.path.normcase(r['path'])==os.path.normcase(path)),{})
    recent = [r for r in value['recent_work'] if os.path.normcase(r['path']) != os.path.normcase(path)]
    value['recent_work'] = [dict(path=path, kind=kind, label=label or previous.get('label') or Path(path).stem, time=time()), *recent][:40]
    save_settings(value)


def work_directory():
    return Path(load_settings()['workspace'])/'sessions'


def sidebar_key(kind, path):
    return kind + ':' + os.path.normcase(str(Path(path).resolve()))


def sidebar_entry(kind, path, values=None):
    values = load_settings() if values is None else values
    return values['sidebar_items'].get(sidebar_key(kind, path), {})


def update_sidebar_entry(kind, path, *, label=None, locked=None, remove=False):
    """Manage navigation references and aliases, never rename or remove files."""
    if kind not in ('folder', 'work'):
        raise ValueError('Unknown sidebar entry')
    values = load_settings()
    key = sidebar_key(kind, path)
    entry = dict(values['sidebar_items'].get(key, {}))
    if entry.get('locked') and (label is not None or remove):
        raise ValueError('Unlock this sidebar entry first')
    if label is not None:
        label = label.strip()
        if not label:
            raise ValueError('A display name is required')
        entry['label'] = label
    if locked is not None:
        entry['locked'] = bool(locked)
    values['sidebar_items'][key] = entry
    if remove:
        if kind == 'folder':
            values['source_folders'] = [p for p in values['source_folders'] if sidebar_key(kind, p) != key]
            if key not in values['hidden_folders']:
                values['hidden_folders'].append(key)
        else:
            values['recent_work'] = [r for r in values['recent_work'] if sidebar_key(kind, r['path']) != key]
    save_settings(values)
