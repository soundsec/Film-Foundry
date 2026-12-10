"""Desktop source catalog. Annotations never modify images or material state.

Rating semantics match Android GalleryPreferences / GalleryQuery: 0 is unrated,
1..5 stars, a separate favorite flag, and any/gt/lt/ge/le comparisons. Storage
is desktop-local; this is not a phone SharedPreferences synchronization format.
"""
from film_foundry.app.user_locations import profile_root
from pathlib import Path
import os
import stat
import zipfile
from uuid import uuid4
from copy import deepcopy
from time import time

from film_foundry.core.atomic_io import atomic_write_json, strict_json_load

from film_foundry.core.io_utils import SUPPORTED_EXTENSIONS
from film_foundry.app.catalog_assets import path_key, record_assets, asset_descriptor, import_record, result_stack_key
IMAGE_SUFFIXES = SUPPORTED_EXTENSIONS


class DesktopCatalog:
    def __init__(self, path=None):
        self.path = Path(path or os.environ.get('FILM_FOUNDRY_CATALOG', profile_root()/'desktop_catalog.json'))
        self.entries = []
        self.results = []
        self.asset_annotations = {}
        self.hidden_paths = set()
        if self.path.exists():
            payload = strict_json_load(self.path)
            if payload.get('version') != 1 or not isinstance(payload.get('entries'), list):
                raise ValueError('Unsupported desktop catalog')
            for item in payload['entries']:
                if not isinstance(item.get('path'), str) or not isinstance(item.get('id'), str):
                    raise ValueError('Invalid catalog entry')
                if type(item.get('rating')) is not int or not 0 <= item['rating'] <= 5 or type(item.get('favorite')) is not bool:
                    raise ValueError('Invalid catalog annotation')
            self.entries = payload['entries']
            self.results = payload.get('results', [])
            self.asset_annotations = payload.get('asset_annotations', {})
            self.hidden_paths = set(payload.get('hidden_paths', []))
            for stack in self.results:
                for run in stack['runs']:
                    if 'assets' not in run:
                        try:run['assets']=record_assets(run,inspect=True)
                        except (OSError,ValueError,KeyError,zipfile.BadZipFile):run['assets']=record_assets(run)
            self._restore_source_stacks()
            self._merge_lineage()

    def save(self):
        atomic_write_json(self.path, {'version': 1, 'entries': self.entries, 'results':self.results,
                                    'asset_annotations':self.asset_annotations, 'hidden_paths':sorted(self.hidden_paths)})

    def remove_items(self, items):
        """Hide references only. Retain lineage/annotations and never unlink user files."""
        previous = set(self.hidden_paths)
        for item in items:
            if 'runs' in item:
                self.hidden_paths.update(path_key(a['path']) for a in self.assets(item))
            else:
                self.hidden_paths.add(path_key(item['path']))
        try:self.save()
        except Exception:self.hidden_paths = previous;raise

    def index_candidates(self, folders, excluded_folders=()):
        """Filesystem enumeration is run by the frontend's background worker."""
        paths = []
        seen = {path_key(e['path']) for e in self.entries} | self.hidden_paths
        excluded = {path_key(p) for p in excluded_folders}
        for stack in self.results:
            for run in stack['runs']:
                seen.update(path_key(p) for p in (run.get('medium'),run.get('cover'),*run.get('artifacts',{}).values()) if p)
        for folder in folders:
            for directory, children, files in os.walk(folder, followlinks=False):
                children[:] = [d for d in children if not d.startswith('.') and
                               d.lower() not in ('$recycle.bin','system volume information','__macosx','__pycache__')
                               and not d.lower().endswith(('.fffilm','.ffworkspace'))
                               and (not excluded or path_key(Path(directory)/d) not in excluded)]
                if 'result.json' in files:
                    try:
                        manifest = strict_json_load(Path(directory)/'result.json')
                    except (OSError,ValueError):
                        manifest = None
                    if isinstance(manifest,dict) and isinstance(manifest.get('medium'),str) and isinstance(manifest.get('artifacts'),dict):
                        # Moved result bundles can still contain absolute paths to the old directory.
                        result_path = manifest['artifacts'].get('result')
                        old_root = Path(result_path if isinstance(result_path,str) else manifest['medium']).parent
                        for member in (manifest['medium'],*manifest['artifacts'].values()):
                            if isinstance(member,str) and Path(member).parent==old_root:
                                seen.add(path_key(Path(directory)/Path(member).name))
                for name in files:
                    path = Path(directory)/name
                    if name.startswith(('.','~$')) or path.suffix.lower() not in IMAGE_SUFFIXES:
                        continue
                    key = path_key(path)
                    if key in seen:continue
                    try:
                        info=path.stat()
                    except OSError:
                        continue
                    if (info.st_size and stat.S_ISREG(info.st_mode) and not
                            getattr(info,'st_file_attributes',0) & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM)):
                        paths.append(str(path));seen.add(key)
        return paths

    def missing_sources(self, identities=None):
        """Only mark a missing file when its containing directory is reachable."""
        missing = []
        for entry in self.entries:
            if identities is not None and entry['id'] not in identities:
                continue
            path = Path(entry['path'])
            try:
                path.stat()
            except FileNotFoundError:
                if path.parent.is_dir():
                    missing.append(entry)
            except OSError:
                continue
        return missing

    def forget_missing_sources(self, identities):
        missing = {entry['id'] for entry in self.missing_sources(set(identities))}
        if missing:
            original = self.entries
            self.entries = [entry for entry in original if entry['id'] not in missing]
            try:
                self.save()
            except Exception:
                self.entries = original
                raise
        return len(missing)

    def _restore_source_stacks(self):
        """Repair stored grouping from each run's recorded source, preserving annotations."""
        restored=[]
        for stack in self.results:
            partitions={}
            needs_repair=False
            for run in stack['runs']:
                run.setdefault('key',stack['key'])
                key=result_stack_key(run)
                if key!=run['key']:needs_repair=True
                run['key']=key
                partitions.setdefault(key,[]).append(run)
            donor_count=sum(key.startswith('donor:') for key in partitions)
            if not needs_repair or (stack['key'] in partitions and donor_count<=1):
                restored.append(stack)
                continue
            # Keep the old card ID on its original source or displayed cover.
            retained=stack['key']
            if retained not in partitions:
                retained=next((r['key'] for r in stack['runs'] if r.get('cover')==stack.get('path')),
                              next(iter(partitions)))
            for key,runs in partitions.items():
                latest=runs[-1]
                cover=latest.get('cover') or latest['medium']
                shard={**stack,'key':key,'runs':runs,'path':cover,'label':latest.get('label',stack.get('label',''))}
                if cover!=stack.get('path'):
                    shard['bytes']=next((a.get('bytes',0) for a in latest.get('assets',[]) if a['path']==cover),0)
                if key!=retained:shard['id']=latest.get('result_id') or 'stack:'+latest['medium']
                restored.append(shard)
        self.results=restored

    def _merge_lineage(self):
        """Join actual parent files, even when children were imported first. No filename guessing."""
        changed=True
        while changed:
            changed=False
            owners={};donor_owners={}
            for group in self.results:
                for run in group['runs']:
                    if run['key'].startswith('donor:'):donor_owners.setdefault(run['key'],group)
                    for path in (run['medium'],*run.get('artifacts',{}).values()):
                        if path:owners.setdefault(path_key(path),group)
            for stack in list(self.results):
                parent=None
                for run in stack['runs']:
                    donor_group=donor_owners.get(run['key'])
                    if donor_group is not None and donor_group is not stack:
                        parent=donor_group
                        break
                    source_group=owners.get(path_key(run.get('source')))
                    if source_group is None or source_group is stack:continue
                    if run['key'].startswith('donor:') and any(r['key'].startswith('donor:') and
                            r['key']!=run['key'] for r in source_group['runs']):continue
                    parent=source_group
                    break
                if parent is None:continue
                for run in stack['runs']:
                    if stack['rating'] or stack['favorite']:
                        for asset in run.get('assets') or record_assets(run):
                            self.asset_annotations.setdefault(asset['id'],{'rating':stack['rating'],'favorite':stack['favorite']})
                    existing=next((r for r in parent['runs'] if path_key(r['medium'])==path_key(run['medium'])),None)
                    if existing is None:parent['runs'].append(run)
                if stack.get('time',0)>parent.get('time',0):
                    parent.update({k:stack[k] for k in ('path','time','bytes') if k in stack})
                self.results.remove(stack);changed=True;break

    def register_result(self, record):
        """One card per source/frame, with every run and its explicit artifacts."""
        previous=deepcopy(self.results);previous_annotations=deepcopy(self.asset_annotations)
        record=deepcopy(record)
        if record.get('command')=='scan':
            prior=next((r for s in self.results for r in s['runs'] if path_key(r['medium'])==path_key(record['medium'])),None)
            if prior is not None:
                record={**deepcopy(prior),'cover':record['cover'],'artifacts':{**prior.get('artifacts',{}),**record['artifacts']}}
        record['key']=result_stack_key(record)
        record['assets']=record_assets(record,inspect=True)
        record['family']=next((a['family'] for a in record['assets'] if path_key(a['path'])==path_key(record['medium'])),record.get('family','film'))
        stack=next((s for s in self.results if s['key']==record['key'] or any(
            (record['key'].startswith('donor:') and r['key']==record['key']) or path_key(r['medium'])==path_key(record['medium']) or
            bool(not record['key'].startswith('donor:') and not r['key'].startswith('donor:') and
                 record.get('source') and r.get('source') and path_key(r['source'])==path_key(record['source']))
            for r in s['runs'])),None)
        if stack is None:
            stack={'id':str(uuid4()),'key':record['key'],'rating':0,'favorite':False,'runs':[]}
            self.results.append(stack)
        run=next((r for r in stack['runs'] if r['medium']==record['medium'] or
            (record.get('result_id') is not None and r.get('result_id')==record['result_id'])),None)
        if run is None:stack['runs'].append(deepcopy(record))
        else:
            old_assets={a['role']:a for a in run.get('assets',[])}
            for asset in record['assets']:
                old=old_assets.get(asset['role'])
                if old and old['id']!=asset['id'] and old['id'] in self.asset_annotations:
                    self.asset_annotations.setdefault(asset['id'],deepcopy(self.asset_annotations[old['id']]))
            artifacts={**run.get('artifacts',{}),**record.get('artifacts',{})}
            run.update(deepcopy(record));run['artifacts']=deepcopy(artifacts)
            run['assets']=record_assets(run,inspect=True)
        cover=record.get('cover') or next((v for k,v in record['artifacts'].items() if 'visual_preview' in k),'')
        stack.update(label=record.get('label',Path(record['source']).name),path=cover,
                     time=time(),bytes=Path(cover).stat().st_size if cover and Path(cover).exists() else 0)
        self._merge_lineage()
        try:self.save()
        except Exception:self.results=previous;self.asset_annotations=previous_annotations;raise

    def import_paths(self, paths):
        """Per-item failures do not discard successful imports or modify source files."""
        failures=[]
        for path in paths:
            try:
                path=Path(path).resolve()
                if not path.exists():raise ValueError('File moved or missing')
                self.hidden_paths.discard(path_key(path))
                if path.suffix.lower() in IMAGE_SUFFIXES:
                    # Recognize only explicitly registered output members, not arbitrary neighboring images.
                    try:record=import_record(path)
                    except ValueError:record=None
                    if record is not None:self.register_result(record)
                    elif path.name.lower().endswith(('.scanner_raw.tiff','.light_table_raw.tiff')):
                        self.register_result({'key':'archive:'+path_key(path),'source':'','label':path.name,
                                              'medium':str(path),'family':'film','artifacts':{}})
                    else:self.add([path])
                else:self.register_result(import_record(path))
            except (OSError,ValueError,KeyError,zipfile.BadZipFile) as exc:failures.append({'path':str(path),'error':str(exc)})
        self.save()
        return failures

    def add(self, paths):
        seen = {os.path.normcase(str(Path(e['path']).resolve())) for e in self.entries}
        added = []
        for source in paths:
            path = Path(source).resolve()
            key = os.path.normcase(str(path))
            if key in seen or path.suffix.lower() not in IMAGE_SUFFIXES or not path.is_file():
                continue
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            added.append({'id':str(uuid4()), 'path':str(path), 'rating':0, 'favorite':False,
                          'time':stat.st_mtime, 'bytes':stat.st_size})
            seen.add(key)
        if added:
            previous = self.entries
            self.entries = [*previous, *added]
            try: self.save()
            except Exception:
                self.entries = previous
                raise
        return added

    def annotate(self, identity, *, rating=None, favorite=None):
        self.annotate_many([identity],rating=rating,favorite=favorite)

    def annotate_many(self, identities, *, rating=None, favorite=None):
        """Apply one gallery action to its entire selection in one atomic save."""
        if rating is not None and (type(rating) is not int or not 0 <= rating <= 5):
            raise ValueError('Rating must be 0..5')
        if favorite is not None and type(favorite) is not bool:
            raise ValueError('Favorite must be boolean')
        wanted=set(identities)
        if not wanted:return
        targets={item['id']:item for group in (self.entries,self.results) for item in group if item['id'] in wanted}
        asset_ids={key for key in wanted if key.startswith('asset:')}
        additions={}
        if asset_ids:
            sources={path_key(item['path']):item for item in self.entries}
            for key in asset_ids:
                source=sources.get(key[len('asset:'):])
                if source is not None:targets[key]=source
            remaining=asset_ids-targets.keys()
            if remaining:
                for asset in self.assets(_entries=sources):
                    key=asset['id']
                    if key not in remaining:continue
                    if key in self.asset_annotations:targets[key]=self.asset_annotations[key]
                    else:
                        additions[key]={'rating':asset['rating'],'favorite':asset['favorite']}
                        targets[key]=additions[key]
        if missing:=wanted-targets.keys():
            raise ValueError(f'Unknown catalog item: {min(missing)}')
        # An asset and its indexed source can refer to the same annotation.
        unique={id(item):item for item in targets.values()}
        if not additions and all((rating is None or item['rating']==rating)
                                 and (favorite is None or item['favorite']==favorite) for item in unique.values()):
            return
        previous=[(item,dict(item)) for item in unique.values()]
        for item in unique.values():
            if rating is not None:item['rating']=rating
            if favorite is not None:item['favorite']=favorite
        self.asset_annotations.update(additions)
        try:self.save()
        except Exception:
            for key in additions:del self.asset_annotations[key]
            for item,prior in previous:
                item.clear();item.update(prior)
            raise

    def assets(self, stack=None, *, _entries=None):
        entries={path_key(e['path']):e for e in self.entries} if _entries is None else _entries
        items={}
        for group in ([stack] if stack is not None else self.results):
            origin=next((r.get('source') for r in group['runs'] if r.get('source')), '')
            source_terms=' '.join([group.get('label',''),origin,*[r.get('source','') for r in group['runs']]])
            for run in group['runs']:
                for stored in run.get('assets') or record_assets(run):
                    asset=deepcopy(stored);identity=asset['id']
                    source_entry=entries.get(path_key(asset['path']))
                    annotation=source_entry or self.asset_annotations.get(identity) or group
                    asset.update(rating=annotation.get('rating',0),favorite=annotation.get('favorite',False),stack_id=group['id'],
                                 source=run.get('source',''),origin=origin,source_terms=source_terms,unexposed=bool(run.get('unexposed')),
                                 label=Path(asset['path']).name,run_medium=run['medium'])
                    # A saved material wins over a later run's generic source reference.
                    if identity not in items or items[identity]['role']=='source':items[identity]=asset
        if stack is None:
            for entry in self.entries:
                identity='asset:'+path_key(entry['path'])
                if identity in items:continue
                asset=asset_descriptor(entry['path'],'source')
                asset.update(rating=entry['rating'],favorite=entry['favorite'],label=Path(entry['path']).name,
                             source=entry['path'],origin=entry['path'],source_terms=entry['path'])
                items[identity]=asset
        return list(items.values())

    def query(self, *, text='', favorites=False, relation='any', rating=0, sort='time', results=False,
              collection=None, kind='', family='', source=''):
        search=text.casefold()
        source_term=source.casefold()
        def accepted(item):
            stars=item['rating']
            compare={'any':True,'eq':stars==rating,'gt':stars>rating,'lt':stars<rating,'ge':stars>=rating,'le':stars<=rating}
            return ((not self.hidden_paths or path_key(item['path']) not in self.hidden_paths) and (not favorites or item['favorite']) and compare[relation]
                    and (not search or search in (item.get('label',Path(item['path']).name)+' '+item.get('role','')).casefold())
                    and (not kind or kind in item.get('types',('source',)))
                    and (not family or family==item.get('family',''))
                    and (not source_term or source_term in item.get('source_terms',item['path']).casefold()))
        mode=collection or ('results' if results else 'sources')
        if mode=='assets':result=[a for a in self.assets() if accepted(a)]
        elif mode=='results':
            result=[]
            source_entries={path_key(e['path']):e for e in self.entries}
            for stack in self.results:
                matches=[a for a in self.assets(stack,_entries=source_entries) if accepted(a)]
                if matches:result.append(dict(stack,matched_assets=[a['id'] for a in matches]))
        else:result=[item for item in self.entries if accepted(item)]
        result.sort(key=lambda e:e['id'])
        result.sort(key=lambda e:Path(e['path']).name.casefold() if sort=='name' else e[sort], reverse=sort!='name')
        return result
