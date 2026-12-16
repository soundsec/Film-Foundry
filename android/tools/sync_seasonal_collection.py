"""Synchronize the packed shared collection; preserve ordinary phone catalogs."""
from pathlib import Path
import json
import sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from film_foundry.app.finder_resources import unpack, pack
from phone_preset_fields import allowed, project_scanner

SOURCE = ROOT / 'film_foundry/assets/finder_resources.bin'
DESTINATION = ROOT / 'android/app/src/main/assets/finder_resources.bin'
# Both are read at exposure by the phone grain and emulsion models.
FILM_FIELDS = allowed['film'] | {'granularity_sigma', 'relief_response'}


def project_collection(payload):
    """Refresh the embedded phone view of a freshly unpacked resource."""
    catalog = payload['phone_catalog']
    pairs = payload['phone_pairings']['entries']
    polarities = {e['material_id']: e['polarity'] for e in payload['collection']['entries']}
    for rows, key in ((catalog['materials'], 'id'), (pairs, 'material_id')):
        if len(rows) != 8 or {row[key] for row in rows} != polarities.keys():
            raise ValueError('Incomplete seasonal materials or pairings')
    materials = {}
    for entry in catalog['materials']:
        key = entry['id']
        film = payload['desktop']['film'][key]['film']
        materials[key] = {k: v for k, v in film.items() if k in FILM_FIELDS}
        entry['recipe']['film'] = materials[key]

    # Dedicated scanners remain addressable by historical recipes only.
    legacy = payload['desktop']['scanner']
    if len(catalog['scanners']) != 8 or {row['id'] for row in catalog['scanners']} != legacy.keys():
        raise ValueError('Incomplete legacy scanner catalog')
    for entry in catalog['scanners']:
        entry['recipe']['scanner'] = project_scanner(legacy[entry['id']]['scanner'])

    scanners = {}
    for polarity, key in [('negative', 'neutral_scan'), ('positive', 'positive_transparency_scan')]:
        path = ROOT / 'film_foundry/presets/scanner' / f'{key}.json'
        scanner = json.loads(path.read_text(encoding='utf-8'))['scanner']
        scanners[polarity] = project_scanner(scanner)
        scanners[polarity]['invert_transmission'] = polarity == 'negative'
    for pair in pairs:
        key = pair['material_id']
        pair['recipe']['film'] = materials[key]
        pair['recipe']['scanner'] = scanners[polarities[key]]
        pair['summary_zh'] = pair['summary_zh'].replace('专属扫描', '中性扫描')
        pair['summary_en'] = pair['summary_en'].replace('matching scan', 'neutral scan')
    payload['phone_material_revision'] = 'phone_reduced_materials_v5'
    return payload


if __name__ == '__main__':
    from film_foundry.core.atomic_io import atomic_output_path
    data = pack(project_collection(unpack(SOURCE.read_bytes())))
    with atomic_output_path(DESTINATION) as pending:
        pending.write_bytes(data)
    print('Synced the packed collection; ordinary catalogs and Smits resources untouched.')
