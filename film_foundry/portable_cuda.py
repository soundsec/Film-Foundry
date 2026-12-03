"""Locate the matched CUDA component for the frozen Windows applications."""
import json
import os
from pathlib import Path
import sys
import sysconfig

from film_foundry import __version__


FOLDER = "FilmFoundry-CUDA"
_dll_handles = []


def compatibility():
    from numpy import __version__ as numpy_version
    return {"format": 1, "film_foundry": __version__, "platform": sysconfig.get_platform(),
            "python": sys.implementation.cache_tag, "numpy": numpy_version}


def component_status():
    """Return source, missing, incompatible or installed without probing a GPU."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return "source"
    folder = Path(sys.executable).parent / FOLDER
    try:
        if not folder.is_dir():
            return "missing"
        manifest = json.loads((folder / "component.json").read_text(encoding="utf-8"))
        if manifest == compatibility() and (folder / "runtime/cupy/__init__.pyc").is_file():
            return "installed"
    except (OSError, ValueError):
        pass
    return "incompatible"


def activate():
    """Make the optional runtime visible only when CUDA is actually requested."""
    status = component_status()
    if status == "source":
        return
    if status != "installed":
        raise ImportError(f"{FOLDER} component {status}. Place the matching folder beside the EXE and restart.")
    runtime = Path(sys.executable).parent / FOLDER / "runtime"
    if str(runtime) not in sys.path:
        import site
        for directory in (runtime, runtime / "nvidia/cuda_runtime/bin", runtime / "nvidia/cuda_nvrtc/bin"):
            if directory.is_dir():
                _dll_handles.append(os.add_dll_directory(str(directory)))
        # On Windows cuda-pathfinder locates wheel DLLs and headers through
        # site.getsitepackages(), independently of Python's import search path.
        site.PREFIXES.append(str(runtime))
        sys.path.append(str(runtime))
