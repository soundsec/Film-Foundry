"""Per-user desktop storage. Pin both locations for the lifetime of each process."""
import os
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryFile

from film_foundry.app.paths import app_root
from film_foundry.core.atomic_io import atomic_write_json, strict_json_load


def home():
    override = os.environ.get("FILM_FOUNDRY_PROFILE_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "FilmFoundry"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "FilmFoundry"


def configured_locations():
    base = home()
    pointer = base / "locations.json"
    if pointer.is_file():
        value = strict_json_load(pointer)
        if (not isinstance(value, dict) or value.get("version") != 1 or
                any(not isinstance(value.get(k), str) or not Path(value[k]).is_absolute() for k in ("profile", "cache"))):
            raise ValueError("Unsupported Film Foundry storage settings")
        return tuple(Path(value[key]) for key in ("profile", "cache"))
    return base / "user_presets", base / "cache"


@lru_cache(maxsize=1)
def active_locations():
    return configured_locations()


def profile_root():
    return active_locations()[0]


def cache_root():
    return active_locations()[1]


def save_locations(profile, cache):
    locations = [Path(p).expanduser().resolve() for p in (profile, cache)]
    profile, cache = locations
    for path in locations:
        if path == Path(path.anchor) or path in (app_root(), home()):
            raise ValueError("请选择专用子目录 / Choose a dedicated subfolder")
        path.mkdir(parents=True, exist_ok=True)
        with TemporaryFile(dir=path):
            pass
    if tuple(locations) != configured_locations():
        atomic_write_json(home() / "locations.json", dict(version=1, profile=str(profile), cache=str(cache)))
