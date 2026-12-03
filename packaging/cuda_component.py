"""Write the CUDA-only part of a Windows PyInstaller analysis beside the base app."""
import json
from pathlib import Path
import py_compile
import shutil
from film_foundry.core.atomic_io import atomic_output_directory
from film_foundry.portable_cuda import FOLDER, compatibility


def write_component(base, accelerated, dist_dir, work_dir):
    target = Path(dist_dir) / FOLDER
    base_files = {Path(name) for name, _, _ in [*base.binaries, *base.datas]}
    base_modules = {name for name, _, _ in base.pure}
    native = []
    with atomic_output_directory(target, replace_existing=False) as component:
        runtime = component / "runtime"
        for name, source, kind in [*accelerated.binaries, *accelerated.datas]:
            if Path(name) in base_files or Path(name).name.lower() == "icuuc.dll":
                continue
            if kind not in ("DATA", "EXTENSION", "BINARY"):
                raise ValueError(f"Unsupported CUDA component entry: {kind} {name}")
            output = runtime / name
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, output)
            if kind in ("BINARY", "EXTENSION"):
                native.append((name, source, kind))
        # Ship only imports absent from the base interpreter. Sourceless .pyc files
        # use normal Python import rules and need no writable __pycache__ on launch.
        for name, source, _ in accelerated.pure:
            if name in base_modules or source in (None, "-"):
                continue
            relative = Path(*name.split("."))
            if Path(source).stem == "__init__":
                relative /= "__init__"
            output = runtime / relative.with_suffix(".pyc")
            output.parent.mkdir(parents=True, exist_ok=True)
            py_compile.compile(source, str(output), dfile=relative.as_posix() + ".py", doraise=True, optimize=0)
        (component / "component.json").write_text(json.dumps(compatibility(), indent=2) + "\n", encoding="utf-8")
        if not (runtime / "cupy/__init__.pyc").is_file():
            raise RuntimeError("CUDA component is missing CuPy")
        (Path(work_dir) / "cuda-native.toc").write_text(repr(native), encoding="utf-8")
