"""Synchronize the packed shared collection; preserve ordinary phone catalogs."""
from pathlib import Path
import json
import sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from film_foundry.app.finder_resources import unpack, pack
from phone_preset_fields import allowed, project_scanner
source=ROOT/'film_foundry/assets/finder_resources.bin'
data=source.read_bytes();payload=unpack(data)
assert len(payload['phone_catalog']['materials'])==len(payload['phone_catalog']['scanners'])==8
destination=ROOT/'android/app/src/main/assets/finder_resources.bin'
# The PC payload may intentionally retain historical phone snapshots; project the latest
# desktop definitions through supported mobile fields instead of copying that stale branch.
for group,section in [('materials','film'),('scanners','scanner')]:
    for entry in payload['phone_catalog'][group]:
        source=payload['desktop'][section][entry['id']][section]
        entry['recipe'][section]=project_scanner(source) if section=='scanner' else {k:v for k,v in source.items() if k in allowed[section]}
materials={e['id']:e['recipe']['film'] for e in payload['phone_catalog']['materials']}
polarities={entry['material_id']:entry['polarity'] for entry in payload['collection']['entries']}
scanners={}
for polarity, key in [('negative', 'neutral_scan'), ('positive', 'positive_transparency_scan')]:
    path=ROOT/'film_foundry/presets/scanner'/f'{key}.json'
    scanner=json.loads(path.read_text(encoding='utf-8'))['scanner']
    scanners[polarity]=project_scanner(scanner)
    scanners[polarity]['invert_transmission']=polarity=='negative'
for pair in payload['phone_pairings']['entries']:
    pair['recipe']['film']=materials[pair['material_id']]
    pair['recipe']['scanner']=scanners[polarities[pair['material_id']]]
    pair['summary_zh']=pair['summary_zh'].replace('专属扫描','中性扫描')
    pair['summary_en']=pair['summary_en'].replace('matching scan','neutral scan')
payload['phone_material_revision']='phone_reduced_materials_v4'
destination.write_bytes(pack(payload))
print('Synced the packed collection; ordinary catalogs and Smits resources untouched.')
