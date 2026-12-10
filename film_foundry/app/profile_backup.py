"""Portable backup of personal settings and registered preset resource types."""
import json
import os
import shutil
import stat
from pathlib import Path, PureWindowsPath
from uuid import uuid4
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from film_foundry.core.atomic_io import atomic_output_directory, atomic_output_path

_INDEX = "film-foundry-backup.json"
_SETTINGS = {"desktop_camera.json", "desktop_workspace.json", "desktop_catalog.json", "desktop_ui.json",
             "settings.json", "desktop_ui_layout.json", "desktop_ui_selections.json", "seasonal_unlock.json"}
_JSON_DIRS = {"film", "develop", "scanner", "solution", "insects", "material_definitions",
              ".resources", "desktop_ui_languages", "capture", "look", "scene", "exposure"}
_IMAGES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
_LIMIT = 2 * 1024**3
_PREFIX = "ff-resource:/"


def _loose_recipe(path):
    from film_foundry.app.preset_validation import checked_config
    try:
        if path.stat().st_size > 16 * 1024**2:
            return False
        value = json.loads(path.read_bytes())
        if not isinstance(value, dict) or not value.keys() & {"film", "develop", "chemistry", "scanner", "exposure", "look"}:
            return False
        checked_config(value)
        return True
    except (OSError, ValueError, TypeError, RecursionError):
        return False


def _allowed(name):
    parts = name.split("/")
    if any(not p or p in (".", "..") or p.endswith((".", " ")) or PureWindowsPath(p).is_reserved()
           or any(ord(c) < 32 or c in '\\:<>"|?*' for c in p) for p in parts):
        return False
    ext = Path(parts[-1]).suffix.lower()
    return (len(parts) == 1 and ext == ".json" or len(parts) > 1 and
            ((parts[0] in _JSON_DIRS and ext == ".json") or
             (parts[0] == "masks" and ext in _IMAGES) or
             (parts[0] == "darkroom" and (ext == ".ffroom" or
              len(parts) == 3 and parts[1].endswith(".assets") and ext in _IMAGES))))


def _linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _resources(root):
    if not root.is_dir():
        return
    for entry in root.iterdir():
        if _linked(entry):
            continue
        if entry.is_file() and _allowed(entry.name) and (entry.name in _SETTINGS or _loose_recipe(entry)):
            yield entry
        elif entry.name in _JSON_DIRS | {"darkroom", "masks"} and entry.is_dir():
            for folder, dirs, files in os.walk(entry):
                dirs[:] = [n for n in dirs if not _linked(Path(folder) / n)]
                for name in files:
                    path = Path(folder) / name
                    if not _linked(path) and _allowed(path.relative_to(root).as_posix()):
                        yield path


def _references(node, remap):
    if isinstance(node, list):
        for child in node:
            _references(child, remap)
    elif isinstance(node, dict):
        for key, value in node.items():
            if key == "light_leak_mask_path" and isinstance(value, str) and value:
                node[key] = remap(value, "masks")
            else:
                _references(value, remap)


def _rewrite(name, raw, remap):
    if not name.endswith((".json", ".ffroom")):
        return raw
    if name == "desktop_ui_selections.json":
        values = json.loads(raw)
        if not isinstance(values, dict):
            raise ValueError("Invalid preset selection file")
        for group in ("favorites", "recent"):
            records = values.get(group, [])
            if not isinstance(records, list):
                raise ValueError("Invalid preset selections")
            for i, record in enumerate(records):
                family, key = json.loads(record)
                if not isinstance(key, str) or not isinstance(family, str):
                    raise ValueError("Invalid preset identity")
                if key.startswith(_PREFIX) or Path(key).is_absolute() and Path(key).suffix.lower() == ".json":
                    key = remap(key, "material_definitions")
                    values[group][i] = json.dumps([family, key], ensure_ascii=False, separators=(",", ":"))
    elif ("/" not in name and name not in _SETTINGS) or name == "settings.json" or name.split("/")[0] in {"film", "develop", "darkroom", "solution", "material_definitions"}:
        values = json.loads(raw)
        _references(values, remap)
    else:
        return raw
    return json.dumps(values, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


def export_backup(root, destination):
    root = Path(root).resolve()
    files = {p.relative_to(root).as_posix(): p for p in _resources(root)}
    if not files:
        raise ValueError("没有可导出的个人资料 / No settings or presets to export")
    resources = {p.resolve(): name for name, p in files.items()}
    pending = list(files)
    skipped = set()

    def reference(value, kind):
        path = Path(value).expanduser().resolve()
        if not path.is_file():
            skipped.add(value)
            return value
        if kind == "masks" and path.suffix.lower() not in _IMAGES:
            raise ValueError(f"Unsupported mask: {path.name}")
        if not resources.get(path, "").startswith(kind + "/"):
            name = f"{kind}/{uuid4().hex}/{path.name}"
            if not _allowed(name):
                raise ValueError(f"Unsupported resource: {path.name}")
            resources[path] = name
            files[name] = path
            pending.append(name)
        return _PREFIX + resources[path]

    if Path(destination).resolve() in resources:
        raise ValueError("Choose a separate backup file")
    with atomic_output_path(destination) as tmp, ZipFile(tmp, "w", ZIP_DEFLATED) as archive:
        size = 0
        for name in pending:
            path = files[name]
            size += path.stat().st_size
            if size > _LIMIT:
                raise ValueError("Backup exceeds 2 GiB")
            if path.suffix.lower() in _IMAGES:
                archive.write(path, "profile/" + name)
            else:
                raw = _rewrite(name, path.read_bytes(), reference)
                if name.endswith(".ffroom"):
                    mask = json.loads(raw).get("mask")
                    if mask and not (path.with_suffix(".assets") / mask).is_file():
                        skipped.add(mask)
                archive.writestr("profile/" + name, raw)
        archive.writestr(_INDEX, json.dumps(dict(format="film-foundry-profile", version=1)))
    return len(files), sorted(skipped)


def restore_backup(source, target):
    target = Path(target).resolve()
    try:
        with ZipFile(source) as archive, atomic_output_directory(target, replace_existing=False) as stage:
            members = archive.infolist()
            if len(members) > 65536 or sum(i.file_size for i in members) > _LIMIT:
                raise ValueError("Backup exceeds size limit")
            if archive.getinfo(_INDEX).file_size > 1024 or json.loads(archive.read(_INDEX)) != dict(format="film-foundry-profile", version=1):
                raise ValueError("Unsupported Film Foundry backup")
            included = set()
            for info in members:
                if info.filename == _INDEX:
                    continue
                name = info.filename.removeprefix("profile/")
                if name == info.filename or not _allowed(name) or name.casefold() in included:
                    raise ValueError("Invalid or duplicate backup entry")
                included.add(name.casefold())
            if not included or sum(i.filename == _INDEX for i in members) != 1:
                raise ValueError("Invalid backup manifest")

            def reference(value, kind):
                if not value.startswith(_PREFIX):
                    return value
                name = value[len(_PREFIX):]
                if not _allowed(name) or name.casefold() not in included or not name.startswith(kind + "/"):
                    raise ValueError("Missing backup resource")
                return str(target / name)

            for info in members:
                if info.filename == _INDEX:
                    continue
                name = info.filename[len("profile/"):]
                path = stage / name
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.suffix.lower() in _IMAGES:
                    with archive.open(info) as src, path.open("xb") as dst:
                        shutil.copyfileobj(src, dst)
                else:
                    raw = archive.read(info)
                    document = json.loads(raw)
                    if name in _SETTINGS and not isinstance(document, dict):
                        raise ValueError(f"Invalid settings file: {name}")
                    if name == "desktop_catalog.json" and (document.get("version") != 1 or not isinstance(document.get("entries"), list)):
                        raise ValueError("Invalid gallery catalog")
                    path.write_bytes(_rewrite(name, raw, reference))
                    if "/" not in name and name not in _SETTINGS and not _loose_recipe(path):
                        raise ValueError(f"Unknown standalone preset: {name}")
    except (BadZipFile, KeyError, TypeError, RuntimeError) as exc:
        raise ValueError(f"Invalid settings backup: {exc}") from exc
    return len(included)
