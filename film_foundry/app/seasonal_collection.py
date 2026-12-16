"""Local catalog entitlement and a small offline puzzle, outside recipe codecs.

The XOR notation is an Easter egg, not encryption or a licensing mechanism.
An unlocked catalog stays unlocked when the puzzle phrase is replaced.
"""
from __future__ import annotations

from film_foundry.app.user_locations import profile_root
import json
import os
import re
import secrets
from collections import OrderedDict
from threading import RLock
from pathlib import Path

from film_foundry.core.atomic_io import atomic_write_json
from film_foundry.app.finder_resources import payload, resource_path
from film_foundry.core.file_cache import FileRevisionCache, file_revision

_SEAL_KEY = b"FilmFoundry:edge"


def definition() -> dict:
    return payload()["collection"]


def seal_phrase(phrase: str) -> str:
    raw = phrase.encode("utf-8")
    if not raw or len(raw) > 256 or phrase != phrase.strip() or any(ord(c) < 32 for c in phrase):
        raise ValueError("Use 1–256 UTF-8 bytes without surrounding whitespace or control characters.")
    return bytes(b ^ _SEAL_KEY[i % len(_SEAL_KEY)] for i, b in enumerate(raw)).hex().upper()


def _phrase_bytes() -> bytes:
    sealed = bytes.fromhex(definition()["sealed_phrase"])
    return bytes(b ^ _SEAL_KEY[i % len(_SEAL_KEY)] for i, b in enumerate(sealed))


def puzzle_cipher(identity: str) -> str:
    if re.fullmatch(r"[0-9A-F]{12}", identity) is None:
        raise ValueError("Invalid installation ID")
    key = identity.encode("ascii")
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(_phrase_bytes())).hex().upper()


def state_path() -> Path:
    override = os.environ.get("FILM_FOUNDRY_SEASONAL_STATE")
    return Path(override) if override else profile_root() / "seasonal_unlock.json"


_state_cache = FileRevisionCache(8)


def _read_state() -> dict:
    try:
        data = _state_cache.get(state_path(), lambda p: json.loads(p.read_text(encoding="utf-8")))
        if data.get("model") == "seasonal_unlock_v1" and re.fullmatch(r"[0-9A-F]{12}", data.get("identity", "")):
            return data
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return {}


def installation_state() -> dict:
    data = _read_state()
    if not data:
        data = {"model": "seasonal_unlock_v1", "identity": secrets.token_hex(6).upper(), "unlocked": False}
        atomic_write_json(state_path(), data)
    return data


def is_unlocked() -> bool:
    return _read_state().get("unlocked") is True


def try_unlock(text: str) -> bool:
    # UI dispatches here before its ordinary FFC2 parser. No recipe is mutated.
    if not text or len(text) > 256:
        return False
    try:
        matches = seal_phrase(text.strip()) == definition()["sealed_phrase"]
    except ValueError:
        return False
    if not matches:
        return False
    data = installation_state()
    data["unlocked"] = True
    atomic_write_json(state_path(), data)
    return True


def collection_ids(kind: str) -> frozenset[str]:
    field = {"film": "material_id", "scanner": "scanner_id"}.get(kind)
    return frozenset(item[field] for item in definition()["entries"]) if field else frozenset()


def visible_builtin_names(names: set[str], kind: str) -> set[str]:
    hidden=collection_ids(kind)
    return (names | hidden) if kind == 'film' and is_unlocked() else names - hidden


_materialized = OrderedDict()
_materialize_lock = RLock()


def _materialize(kind: str, key: str, state_file: str) -> Path:
    entries=definition()["entries"]
    field={"film":"material_id","scanner":"scanner_id"}[kind]
    index=next(i for i,e in enumerate(entries) if e[field]==key)
    # Compatibility paths for existing editors and explicit recipe references.
    # Only requested definitions are materialized, outside all preset catalogs.
    path=Path(state_file).parent/".resources"/"finder"/kind/f"{index:02d}.json"
    identity = (kind, key, str(path.resolve()))
    with _materialize_lock:
        resource_revision = file_revision(resource_path())
        try: current = file_revision(path)
        except OSError: current = None
        if _materialized.get(identity) != (resource_revision, current):
            expected = payload()["desktop"][kind][key]
            try: unchanged = current is not None and json.loads(path.read_text(encoding='utf-8')) == expected
            except (OSError, ValueError): unchanged = False
            if not unchanged:atomic_write_json(path,expected)
            _materialized[identity] = (resource_revision, file_revision(path))
        _materialized.move_to_end(identity)
        while len(_materialized) > 64:
            _materialized.popitem(last=False)
    return path


def preset_path(kind: str, key: str) -> Path | None:
    return _materialize(kind,key,str(state_path())) if key in collection_ids(kind) else None


def matching_scanner(material_key: str) -> str | None:
    return next((e["scanner_id"] for e in definition()["entries"] if e["material_id"] == material_key), None)


def localized_description(kind: str, key: str, language: str) -> str:
    if key not in collection_ids(kind):return ''
    season = key.split('_')[1]
    if kind == 'scanner':
        return ('Legacy scan for saved recipes.' if language.startswith('en') else '供旧配方继续使用的扫描样式。')
    descriptions = {
        'spring': ('淡樱色高光、浅绿与细颗粒，亮部有一圈柔雾。', 'Rose highlights, soft greens and fine grain with a broad, gentle glow.'),
        'summer': ('日光偏金黄，叶色鲜明，亮边带一层窄琥珀光晕。', 'Golden sunlight and fresh greens with a narrow amber halo along bright edges.'),
        'autumn': ('朱红和橙黄突出，暗部浓，颗粒感更明显。', 'Vermilion and amber stand out against deep shadows and pronounced grain.'),
        'winter': ('阴影偏霜蓝，亮部清透，细颗粒和微弱光晕保留轮廓。', 'Frost-blue shadows and clear highlights. Fine grain and restrained halation preserve contours.'),
    }
    zh, en = descriptions[season]
    if key.endswith('_reversal'):
        zh += ' 默认使用中性灯台。'
        en += ' Uses a neutral light table by default.'
    else:
        zh += ' 默认使用中性反相。'
        en += ' Uses neutral inversion by default.'
    return en if language.startswith('en') else zh


def localized_name(kind: str, key: str, language: str) -> str | None:
    field = {"film": "material_id", "scanner": "scanner_id"}.get(kind)
    if not field:
        return None
    entry = next((e for e in definition()["entries"] if e[field] == key), None)
    if entry is None:
        return None
    prefix = "scanner_label_" if kind == "scanner" else "label_"
    return entry[prefix + ("zh" if language.startswith("zh") else "en")]
