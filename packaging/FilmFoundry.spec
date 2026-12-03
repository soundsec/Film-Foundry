# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
from importlib.metadata import PackageNotFoundError
from importlib.util import find_spec
import os
import sys

from PyInstaller.utils.hooks import (
    collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata,
)


project_root = Path(SPECPATH).resolve().parent
if not (project_root / "film_foundry").is_dir():
    project_root = project_root.parent
hiddenimports = collect_submodules("film_foundry", filter=lambda name: not name.startswith("film_foundry.tests"))
# Ultra HDR imports these two Cython extensions via the native module loader.
hiddenimports += [
    "rawpy._rawpy", "imagecodecs._ultrahdr",
    "imagecodecs._shared", "imagecodecs._shared_cython",
]
dependency_metadata = collect_data_files("imagecodecs", includes=["licenses/*"])
for package in ("numpy", "opencv-python", "Pillow", "tifffile", "python-lcms2", "PySide6-Essentials", "shiboken6", "rawpy", "imagecodecs"):
    dependency_metadata += copy_metadata(package)
try:
    dependency_metadata += copy_metadata("PySide6")
except PackageNotFoundError:
    pass  # The declared Essentials installation does not require the umbrella package.

# Conda installs both DLLs here, and dependency discovery can miss libssl
# even when _ssl.pyd and libcrypto are detected.
native_binaries = []
if sys.platform == "win32" and (Path(sys.base_prefix) / "DLLs/_ssl.pyd").is_file():
    for name in ("libssl-3-x64.dll", "libcrypto-3-x64.dll"):
        library = Path(sys.base_prefix) / "Library/bin" / name
        if library.is_file():
            native_binaries.append((str(library), "."))

gui_entry = str(project_root / "run_film_foundry_launcher.py")
cli_entry = str(project_root / "film_foundry/tools/run_foundry_cli.py")
a = Analysis(
    [gui_entry, cli_entry],
    pathex=[str(project_root)],
    binaries=native_binaries,
    datas=[
        (
            str(project_root / "film_foundry" / "presets"),
            "film_foundry/presets",
        ),
        (str(project_root / "film_foundry" / "assets"), "film_foundry/assets"),
        *dependency_metadata,
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "_tkinter", "cupy", "cupyx", "cupy_backends", "nvidia", "cuda"],
    noarchive=False,
    optimize=0,
)
# Qt's Windows build uses the OS ICU ABI (unversioned symbols). A foreign
# Poppler/Conda ICU found on PATH can share its name but exports another ABI.
# Leave this Windows system dependency to the OS, as in the source runtime.
if sys.platform == "win32":
    a.binaries = [entry for entry in a.binaries if Path(entry[0]).name.lower() != "icuuc.dll"]

pyz = PYZ(a.pure)

def executable(name, entry_point, *, console):
    # Both bootloaders need the runtime hooks, followed by only their entry point.
    entry_points = {Path(gui_entry).resolve(), Path(cli_entry).resolve()}
    runtime_hooks = [item for item in a.scripts if Path(item[1]).resolve() not in entry_points]
    entry = next(item for item in a.scripts if Path(item[1]).resolve() == Path(entry_point).resolve())
    return EXE(
        pyz,
        [*runtime_hooks, entry],
        [],
        exclude_binaries=True,
        name=name,
        icon=str(project_root / "film_foundry/assets/film_foundry.ico"),
        strip=False,
        upx=False,
        console=console,
    )


coll = COLLECT(
    executable("FilmFoundry", gui_entry, console=False),
    executable("FilmFoundryCLI", cli_entry, console=True),
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="FilmFoundry",
)

if os.environ.get("FILM_FOUNDRY_BUILD_CUDA_COMPONENT") == "1":
    sys.path.insert(0, str(project_root / "packaging"))
    from cuda_component import write_component

    cuda_modules = ["cupy", "cupy.testing", "graphlib"]
    for package in ("cupy._core", "cupy_backends.cuda", "cupy.cuda", "cuda.pathfinder"):
        cuda_modules += collect_submodules(package)
    cuda_data = collect_data_files("cupy", includes=[".data", "_core/include"])
    cuda_data += collect_data_files("nvidia.cuda_runtime", includes=["include"])
    for wheel in ("cupy-cuda12x", "cuda-pathfinder", "nvidia-cuda-runtime-cu12", "nvidia-cuda-nvrtc-cu12"):
        cuda_data += copy_metadata(wheel)
    cuda_bins = collect_dynamic_libs("nvidia.cuda_runtime", search_patterns=["cudart64_*.dll"])
    cuda_bins += collect_dynamic_libs("nvidia.cuda_nvrtc", search_patterns=["nvrtc64_*_0.dll", "nvrtc-builtins*.dll"])
    # Analyse CuPy with its native/dynamic imports, without adding it to either EXE.
    cuda = Analysis([find_spec("cupy").origin], pathex=[str(project_root)], hiddenimports=cuda_modules,
                    binaries=cuda_bins, datas=cuda_data, excludes=["tkinter", "_tkinter"])
    write_component(a, cuda, Path(DISTPATH) / "CUDA-Addon", workpath)
