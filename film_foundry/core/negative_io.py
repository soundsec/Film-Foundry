"""已冲洗介质母版的安全/兼容读取工具。"""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from typing import Any
import json
import os
import zipfile

import numpy as np

from film_foundry.core.atomic_io import strict_json_load, strict_json_loads
from film_foundry.core.file_cache import FileRevisionCache
from film_foundry.core.frame_identity import FRAME_IDENTITY_KEY, normalize_frame_identity
from film_foundry.core.states import DevelopedNegative
from film_foundry.core.spectral_optics import load_spectral_medium
from film_foundry.model.config import DarkroomConfig


LEGACY_PICKLE_ENV = "FILM_FOUNDRY_ALLOW_LEGACY_PICKLE"
_observation_header_cache = FileRevisionCache(32, include_sidecar=True)
_scan_layout_cache = FileRevisionCache(32)


def probe_scan_archive_memory(path: str | Path, *, include_relief=False) -> tuple[int, int, int, int] | None:
    """Return dimensions and allocation sizes for the current archive revision."""
    return _scan_layout_cache.get(path, _read_scan_archive_memory)


def _read_scan_archive_memory(path: Path) -> tuple[int, int, int, int] | None:
    """Read NPY headers only; return width, height, resident and decode bytes.

    Count all bodies loaded by a material envelope. For film, include spectral
    components and conservatively reserve any silver surface control grids.
    Opaque legacy object archives return None and keep their opt-in loader.
    """
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        master = "optical_density_rgb" if "optical_density_rgb.npy" in names else "density_grain"
        selected = [master] if master == "optical_density_rgb" else ["density_cmy", "density_grain"]
        if "emulsion_geometry.npy" in names:
            selected.append("emulsion_geometry")
        selected += [key for key in ("spectral_component_amounts", "spectral_post_process_density_rgb", "spectral_emulsion_coverage", "spectral_covered_density_rgb") if key + ".npy" in names]
        product = "manifest.npy" in names
        if product:
            selected = [name[:-4] for name in names if name.startswith("body_") and name.endswith(".npy")]
            if not selected:
                return None
        elif "process_surface_surface_silver_mg_m2.npy" in names:
            selected += [name[:-4] for name in names if name.startswith("process_surface_") and name.endswith(".npy")]
        geometry = None
        resident = largest_decode = 0
        for key in selected:
            if key + ".npy" not in names:
                return None  # Canonical loader reports missing/legacy members.
            with archive.open(key + ".npy") as stream:
                version = np.lib.format.read_magic(stream)
                if version == (1, 0):
                    shape, _fortran, dtype = np.lib.format.read_array_header_1_0(stream)
                elif version == (2, 0):
                    shape, _fortran, dtype = np.lib.format.read_array_header_2_0(stream)
                else:
                    return None  # Leave other NPY versions to NumPy's loader.
                if dtype.hasobject:
                    return None
                surface = key.startswith("process_surface_")
                if product:
                    valid = len(shape) in (2, 3)
                elif key == "emulsion_geometry":
                    valid = len(shape) == 3 and shape[2] == 2
                elif surface or key == "spectral_emulsion_coverage":
                    valid = len(shape) == 2
                else:
                    valid = len(shape) == 3 and shape[2] == (9 if key == "spectral_component_amounts" else 3)
                if not valid or min(shape) <= 0:
                    raise ValueError(f"{path}: invalid scan field geometry for {key}: {shape}")
                if geometry is None or (product and shape[0] * shape[1] > geometry[0] * geometry[1]):
                    geometry = shape[:2]
                elif not (product or surface) and geometry != shape[:2]:
                    raise ValueError(f"{path}: scan fields have inconsistent geometry")
                count = int(shape[0]) * int(shape[1]) * (1 if len(shape) == 2 else int(shape[2]))
                encoded = count * dtype.itemsize
                if archive.getinfo(key + ".npy").file_size - stream.tell() != encoded:
                    raise ValueError(f"{path}: truncated or inconsistent NPY size for {key}")
                resident += count * 4
                largest_decode = max(largest_decode, encoded + count * 4)
        height, width = geometry
        if include_relief and not product and "emulsion_geometry" not in selected:
            pools = [archive.getinfo(k).file_size for k in names
                     if k.startswith("bath_dye_pool_") and k.endswith(".npy")]
            if pools:
                resident += width * height * 4
                largest_decode = max(largest_decode, max(pools) + width * height * 4)
        return width, height, resident, resident + largest_decode


def _as_density_array(value: Any, key: str, path: Path) -> np.ndarray:
    """把读取到的密度数据整理成 float32 HxWx3 数组。"""
    array = np.asarray(value)
    if array.dtype == object:
        if array.shape == ():
            array = np.asarray(array.item())
        if array.dtype == object:
            raise ValueError(f"{path} 中的 {key} 仍是 object 数据，无法安全解释为密度数组。")
    array = np.asarray(array, dtype=np.float32)
    if array.ndim != 3 or array.shape[-1] != 3 or array.shape[0] <= 0 or array.shape[1] <= 0:
        raise ValueError(f"{path} 中的 {key} 形状应为 HxWx3，实际为 {array.shape}。")
    minimum = float(np.min(array))
    maximum = float(np.max(array))
    if not np.isfinite(minimum) or not np.isfinite(maximum):
        raise ValueError(f"{path} 中的 {key} 包含 NaN 或 Infinity，不能作为介质密度读取。")
    if key == "optical_density_rgb" and minimum < 0:
        raise ValueError(f"{path} optical_density_rgb contains negative density")
    return array


def _validate_density_pair(
    density_cmy: np.ndarray,
    density_grain: np.ndarray,
    path: Path,
) -> tuple[np.ndarray, np.ndarray]:
    if density_cmy.shape != density_grain.shape:
        raise ValueError(
            f"{path} 中的 density_cmy 与 density_grain 形状不一致："
            f"{density_cmy.shape} != {density_grain.shape}。"
        )
    return density_cmy, density_grain


def _negative_from_object(value: Any, path: Path) -> tuple[np.ndarray, np.ndarray] | None:
    """兼容极早期可能把 DevelopedNegative/dict 直接塞进 npz 的实验文件。"""
    obj = np.asarray(value, dtype=object)
    if obj.shape == ():
        obj = obj.item()
    if isinstance(obj, DevelopedNegative):
        return (
            _as_density_array(obj.density_cmy, "density_cmy", path),
            _as_density_array(obj.density_grain, "density_grain", path),
        )
    if isinstance(obj, dict) and "density_cmy" in obj and "density_grain" in obj:
        return (
            _as_density_array(obj["density_cmy"], "density_cmy", path),
            _as_density_array(obj["density_grain"], "density_grain", path),
        )
    if hasattr(obj, "density_cmy") and hasattr(obj, "density_grain"):
        return (
            _as_density_array(getattr(obj, "density_cmy"), "density_cmy", path),
            _as_density_array(getattr(obj, "density_grain"), "density_grain", path),
        )
    return None


def _allow_legacy_pickle(value: bool | None) -> bool:
    if value is not None:
        return bool(value)
    return os.environ.get(LEGACY_PICKLE_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def _read_developed_medium_metadata_from_npz(path: Path, archive=None) -> dict[str, Any]:
    try:
        with (np.load(path, allow_pickle=False) if archive is None else nullcontext(archive)) as data:
            if "developed_medium_metadata" not in data.files:
                return {}
            raw = data["developed_medium_metadata"]
            if raw.shape != ():
                raise ValueError(
                    f"{path} 中的 developed_medium_metadata 必须是单个 JSON 字符串。"
                )
            payload = strict_json_loads(str(raw.item()))
            if not isinstance(payload, dict):
                raise ValueError(f"{path} 中的 developed_medium_metadata 根节点必须是对象。")
            return payload
    except (OSError, EOFError, zipfile.BadZipFile) as exc:
        raise ValueError(f"无法读取介质 metadata；NPZ 可能已截断或损坏：{path}") from exc
    except (json.JSONDecodeError, UnicodeError, ValueError, TypeError) as exc:
        if isinstance(exc, ValueError) and str(path) in str(exc):
            raise
        raise ValueError(f"{path} 中的 developed_medium_metadata 不是有效 JSON：{exc}") from exc


def has_formed_film_rebate(path: Path) -> bool:
    """Check the selected archive's gate geometry without loading its pixels."""
    return companion_observation_fields(path)[0]


def companion_observation_fields(path: Path) -> tuple[bool, str | None]:
    """Read gate presence and recorded polarity once per selected archive revision."""
    return companion_capture_fields(path)[:2]


def companion_capture_fields(path: Path) -> tuple[bool, str | None, bool]:
    """Read the master's gate, polarity and reflection requirement without its pixels."""
    return _observation_header_cache.get(path, _read_companion_observation_fields)


def _read_companion_observation_fields(path: Path) -> tuple[bool, str | None, bool]:
    from film_foundry.contracts.data_kernel import FORMED_FILM_REBATE_KEY
    from .media import reflection_only

    descriptor = _read_developed_medium_metadata_from_npz(path)
    if not descriptor and path.with_suffix(path.suffix + ".json").is_file():
        # Legacy archives can carry their entire material descriptor in the sidecar.
        _, descriptor, _ = _load_medium_metadata(path)
    opaque = reflection_only(descriptor.get("view_mode"), descriptor.get("base_type"))
    return bool(descriptor.get(FORMED_FILM_REBATE_KEY)), descriptor.get("image_polarity"), opaque


def _metadata_kwargs(payload: dict[str, Any], path: Path) -> dict[str, Any]:
    keys = {
        "medium_family",
        "medium_process",
        "image_polarity",
        "view_mode",
        "base_type",
        "color_system",
        "compatible_interpreters",
    }
    kwargs = {key: payload[key] for key in keys if key in payload}
    if "compatible_interpreters" in kwargs:
        interpreters = kwargs["compatible_interpreters"]
        if not isinstance(interpreters, (list, tuple)) or isinstance(interpreters, str):
            raise ValueError(f"{path} 中的 compatible_interpreters 必须是字符串列表。")
        normalized = tuple(str(value).strip() for value in interpreters)
        if not normalized or any(not value for value in normalized):
            raise ValueError(f"{path} 中的 compatible_interpreters 不能为空。")
        kwargs["compatible_interpreters"] = normalized
    for key, value in list(kwargs.items()):
        if key != "compatible_interpreters":
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{path} 中的介质 metadata 字段 '{key}' 必须是非空字符串。")
            kwargs[key] = str(value)
    polarity = str(kwargs.get("image_polarity", "")).lower()
    compatible = tuple(kwargs.get("compatible_interpreters", ()))
    if not polarity:
        if "positive_transparency_scan" in compatible or "reflective_scan" in compatible:
            polarity = "positive"
            kwargs["image_polarity"] = polarity
        elif "negative_scan" in compatible:
            polarity = "negative"
            kwargs["image_polarity"] = polarity
    if polarity == "undetermined":
        backed = kwargs.get("base_type") == "opaque_reflecting_support" and kwargs.get("view_mode") == "reflective"
        if compatible != ("transmission_scan",) or (kwargs.get("view_mode") != "transmissive" and not backed):
            raise ValueError(f"{path}: undetermined film polarity requires a direct density reading")
    elif polarity and polarity not in {"negative", "positive"}:
        raise ValueError(f"{path}: unsupported developed image polarity {polarity!r}")
    if polarity == "positive":
        kwargs.setdefault("medium_family", "film")
        kwargs.setdefault("medium_process", "slide")
        kwargs.setdefault("view_mode", "transmissive")
        kwargs.setdefault("base_type", "clear_base")
        kwargs.setdefault("color_system", "positive_dye")
        if kwargs["view_mode"] == "reflective":
            # Older layered prints recorded the transparency interpreter for their positive polarity.
            if not compatible or "positive_transparency_scan" in compatible:
                kwargs["compatible_interpreters"] = ("reflective_scan",)
        kwargs.setdefault("compatible_interpreters", ("positive_transparency_scan",))
        compatible = tuple(kwargs["compatible_interpreters"])
    elif polarity == "negative":
        kwargs.setdefault("medium_family", "film")
        kwargs.setdefault("medium_process", "negative")
        kwargs.setdefault("view_mode", "transmissive")
        kwargs.setdefault("base_type", "orange_mask")
        kwargs.setdefault("color_system", "color_negative_dye")
        kwargs.setdefault("compatible_interpreters", ("negative_scan",))
        compatible = tuple(kwargs["compatible_interpreters"])
    if polarity == "positive" and compatible:
        expected = "reflective_scan" if kwargs["view_mode"] == "reflective" else "positive_transparency_scan"
        if expected not in compatible:
            raise ValueError(f"{path} 的正片 metadata 没有兼容的 {expected} 解释器。")
    if polarity == "negative" and compatible and "negative_scan" not in compatible:
        raise ValueError(f"{path} 的负片 metadata 没有兼容的 negative_scan 解释器。")
    return kwargs


def _unavailable_rgb_field() -> np.ndarray:
    """Return an explicit zero-allocation sentinel for an unavailable RGB field."""
    return np.empty((0, 0, 3), dtype=np.float32)


def _load_medium_metadata(
    path: Path, archive=None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Load portable identity/runtime metadata shared by full and scan-only loads."""
    metadata: dict[str, Any] = {"negative_path": str(path)}
    medium_payload = _read_developed_medium_metadata_from_npz(path, archive)
    sidecar_path = path.with_suffix(path.suffix + ".json")
    if sidecar_path.exists():
        try:
            sidecar = strict_json_load(sidecar_path)
            if not isinstance(sidecar, dict):
                raise ValueError("sidecar root must be a JSON object")
            if "config" in sidecar:
                stored_config = sidecar["config"]
                if not isinstance(stored_config, dict):
                    raise ValueError("sidecar config must be a JSON object")
                metadata["runtime_config"] = DarkroomConfig.from_dict(stored_config)
                metadata["sidecar_path"] = str(sidecar_path)
            if "developed_medium" in sidecar:
                sidecar_medium = sidecar["developed_medium"]
                if not isinstance(sidecar_medium, dict):
                    raise ValueError("sidecar developed_medium must be a JSON object")
                if not medium_payload:
                    medium_payload = sidecar_medium
        except Exception as exc:
            raise ValueError(f"Invalid developed-medium sidecar '{sidecar_path}': {exc}") from exc
    if not medium_payload and ".darkroom_positive" in path.stem.lower():
        medium_payload = {
            "medium_family": "film",
            "medium_process": "slide",
            "image_polarity": "positive",
            "view_mode": "transmissive",
            "base_type": "clear_base",
            "color_system": "positive_dye",
            "compatible_interpreters": ["positive_transparency_scan"],
        }
        metadata["medium_identity_source"] = "filename_fallback"
    if medium_payload:
        metadata["developed_medium"] = medium_payload
        if isinstance(medium_payload.get('input_color'), dict):
            metadata['input_color'] = medium_payload['input_color']
        if isinstance(medium_payload.get('process_control'),dict):metadata['process_control']=medium_payload['process_control']
        if isinstance(medium_payload.get('film_process_continuation'),dict):metadata['film_process_continuation']=medium_payload['film_process_continuation']
        if isinstance(medium_payload.get("film_process_model"), dict):
            process = medium_payload["film_process_model"]
            # Phone optical archives carry the frozen stock alongside the process record.
            if "material_binding" not in process and isinstance(medium_payload.get("material_binding"), dict):
                process = {**process, "material_binding": medium_payload["material_binding"]}
            metadata["film_process_model"] = process
        if FRAME_IDENTITY_KEY in medium_payload:
            metadata[FRAME_IDENTITY_KEY] = normalize_frame_identity(
                medium_payload.get(FRAME_IDENTITY_KEY),
                path=path,
            )
            if metadata[FRAME_IDENTITY_KEY] is None:
                metadata.pop(FRAME_IDENTITY_KEY)
    return metadata, medium_payload, _metadata_kwargs(medium_payload, path)


def load_negative_density_arrays(
    path: str | Path,
    *,
    allow_legacy_pickle: bool | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """读取 .npz 电子负片，只返回 density_cmy 和 density_grain。

    默认只用 allow_pickle=False 的安全路径读取。旧实验文件如果混入 object/pickle
    数据，必须显式启用 allow_legacy_pickle 或设置 FILM_FOUNDRY_ALLOW_LEGACY_PICKLE=1。
    即便启用兼容读取，也只接受可转换为数值数组的密度数据。
    """
    path = Path(path)
    if not path.is_file() or path.stat().st_size <= 0:
        raise ValueError(f"Developed-medium NPZ does not exist or is empty: {path}")
    if not zipfile.is_zipfile(path):
        raise ValueError(f"Developed-medium NPZ is truncated or not a valid ZIP/NPZ archive: {path}")
    legacy_reason: str | None = None
    try:
        with np.load(path, allow_pickle=False) as data:
            density_cmy = _as_density_array(data["density_cmy"], "density_cmy", path)
            density_grain = _as_density_array(data["density_grain"], "density_grain", path)
            return _validate_density_pair(
                density_cmy,
                density_grain,
                path,
            )
    except KeyError as exc:
        # 旧实验文件可能把整个 DevelopedNegative/dict 存在单个 object key 里。
        legacy_reason = f"missing density key: {exc}"
    except ValueError as exc:
        message = str(exc)
        object_pickle_error = "Object arrays cannot be loaded" in message or "pickled" in message
        if not object_pickle_error:
            raise
        legacy_reason = message

    if not _allow_legacy_pickle(allow_legacy_pickle):
        raise ValueError(
            f"{path} looks like a legacy object/pickled negative file ({legacy_reason}). "
            "For safety, Film Foundry does not load pickled .npz data by default. "
            f"If this file was created by your own old experiment and you trust it, set "
            f"{LEGACY_PICKLE_ENV}=1 or call load_negative_density_arrays(..., allow_legacy_pickle=True)."
        )

    with np.load(path, allow_pickle=True) as data:
        files = set(data.files)
        if "density_cmy" in files and "density_grain" in files:
            return _validate_density_pair(
                _as_density_array(data["density_cmy"], "density_cmy", path),
                _as_density_array(data["density_grain"], "density_grain", path),
                path,
            )
        for key in data.files:
            negative = _negative_from_object(data[key], path)
            if negative is not None:
                return _validate_density_pair(*negative, path)
    raise ValueError(f"{path} 不是可识别的电子负片 .npz，缺少 density_cmy / density_grain。")


def load_developed_negative_npz(
    path: str | Path,
    *,
    allow_legacy_pickle: bool | None = None,
) -> DevelopedNegative:
    """从 .npz 母版读取 DevelopedNegative 状态对象。"""
    path = Path(path)
    density_cmy, density_grain = load_negative_density_arrays(
        path,
        allow_legacy_pickle=allow_legacy_pickle,
    )
    optical_density_rgb: np.ndarray | None = None
    clear_base_optical_density_rgb: tuple[float, float, float] | None = None
    with np.load(path, allow_pickle=False) as data:
        if "optical_density_rgb" in data.files:
            optical_density_rgb = _as_density_array(
                data["optical_density_rgb"],
                "optical_density_rgb",
                path,
            )
            if optical_density_rgb.shape != density_grain.shape:
                raise ValueError(
                    f"{path} optical_density_rgb shape does not match density_grain: "
                    f"{optical_density_rgb.shape} != {density_grain.shape}"
                )
        if "clear_base_optical_density_rgb" in data.files:
            clear = np.asarray(data["clear_base_optical_density_rgb"], dtype=np.float32)
            if clear.shape != (3,) or not np.all(np.isfinite(clear)) or np.any(clear < 0.0):
                raise ValueError(
                    f"{path} clear_base_optical_density_rgb must contain three finite nonnegative values"
                )
            clear_base_optical_density_rgb = tuple(float(value) for value in clear)
        metadata, medium_payload, identity_kwargs = _load_medium_metadata(path, data)
        spectral_medium = load_spectral_medium(data, medium_payload, density_grain.shape)
        from film_foundry.core.process_operations import load_surface_fields
        process_surface=load_surface_fields(data,metadata)
        from .film_process.dye_archive import read as read_dyes
        bath_dyes = read_dyes(data, metadata, load=True)
        from .emulsion_geometry import read_geometry
        geometry = read_geometry(data, metadata)
        from .film_process.masking import read as read_mask
        colored_coupler_amounts = read_mask(data, metadata, load=True)
        non_imaging_pools = _archived_non_imaging(data, metadata, load=True)
    metadata["stage_storage"] = {
        "profile": "portable_layers_without_history_v1",
        "history": "unavailable",
        "layer_masters": "resident",
        "optical_master": "resident" if optical_density_rgb is not None else "derived_on_scan",
    }
    return DevelopedNegative(
        linear_input=_unavailable_rgb_field(),
        after_mtf=_unavailable_rgb_field(),
        after_halation=_unavailable_rgb_field(),
        density_cmy=density_cmy,
        spectral_medium=spectral_medium,
        process_surface=process_surface,
        non_imaging_pools=non_imaging_pools,
        bath_dyes=bath_dyes,
        emulsion_geometry=geometry,
        colored_coupler_amounts=colored_coupler_amounts,
        density_grain=density_grain,
        optical_density_rgb=optical_density_rgb,
        clear_base_optical_density_rgb=clear_base_optical_density_rgb,
        **identity_kwargs,
        metadata=metadata,
    )


def _archived_non_imaging(data, metadata, *, load):
    specs = metadata.get("film_process_model", {}).get("non_imaging_layers")
    present = "non_imaging_pools" in data.files
    if bool(specs) != present:
        raise ValueError("Non-imaging coating inventory and material declaration differ")
    if present:
        from film_foundry.contracts.coating_stack import validate_non_imaging
        ids = set()
        if not isinstance(specs, list):
            raise ValueError("Expected an ordered list of non-imaging coating declarations")
        for spec in specs:
            key = spec.get("id") if isinstance(spec, dict) else None
            if not isinstance(key, str) or not key.strip() or key in ids:
                raise ValueError("Invalid or repeated non-imaging coating ID")
            ids.add(key)
            validate_non_imaging({name: value for name, value in spec.items() if name != "id"})
    return data["non_imaging_pools"] if load and present else None


def load_developed_medium_for_scan(
    path: str | Path,
    *,
    allow_legacy_pickle: bool | None = None,
    include_process_surface: bool | None = False,
    include_relief: bool = False,
) -> DevelopedNegative:
    """Load the smallest exact medium representation required by a scanner.

    Modern archives carry an authoritative ``optical_density_rgb`` master. In
    that case the layer compatibility masters remain safely stored in the NPZ
    but are not decompressed into RAM. Older archives transparently fall back
    to :func:`load_developed_negative_npz`, preserving the complete legacy
    reconstruction path. No saved data or scan formula is changed.
    ``include_process_surface`` additionally loads the small frozen surface
    fields for reflection observers. None selects only registered silver optics.
    """
    path = Path(path)
    if not path.is_file() or path.stat().st_size <= 0:
        raise ValueError(f"Developed-medium NPZ does not exist or is empty: {path}")
    if not zipfile.is_zipfile(path):
        raise ValueError(
            f"Developed-medium NPZ is truncated or not a valid ZIP/NPZ archive: {path}"
        )

    optical_density_rgb: np.ndarray | None = None
    clear_base_optical_density_rgb: tuple[float, float, float] | None = None
    try:
        with np.load(path, allow_pickle=False) as data:
            if "optical_density_rgb" in data.files:
                optical_density_rgb = _as_density_array(
                    data["optical_density_rgb"],
                    "optical_density_rgb",
                    path,
                )
                if "clear_base_optical_density_rgb" in data.files:
                    clear = np.asarray(
                        data["clear_base_optical_density_rgb"],
                        dtype=np.float32,
                    )
                    if (
                        clear.shape != (3,)
                        or not np.all(np.isfinite(clear))
                        or np.any(clear < 0.0)
                    ):
                        raise ValueError(
                            f"{path} clear_base_optical_density_rgb must contain three "
                            "finite nonnegative values"
                        )
                    clear_base_optical_density_rgb = tuple(float(value) for value in clear)
                metadata, _medium_payload, identity_kwargs = _load_medium_metadata(path, data)
                spectral_medium = load_spectral_medium(data, _medium_payload, optical_density_rgb.shape)
                from film_foundry.core.process_operations import surface_archive_header
                surface_header=surface_archive_header(data,metadata)
                from .film_process.dye_archive import read as read_dyes
                read_dyes(data, metadata, load=False)
                relief_dye_load = None
                from .emulsion_geometry import read_geometry
                geometry = read_geometry(data, metadata)
                if include_relief and geometry is None:
                    from .film_relief import read_dye_load
                    relief_dye_load = read_dye_load(data, metadata, optical_density_rgb.shape[:2])
                from .film_process.masking import read as read_mask
                read_mask(data, metadata, load=False)
                _archived_non_imaging(data, metadata, load=False)
                from .film_surface_optics import MODEL as silver_model
                if include_process_surface or (include_process_surface is None and
                                                (surface_header or {}).get("observation") == silver_model):
                    from film_foundry.core.process_operations import load_surface_fields
                    process_surface=load_surface_fields(data,metadata)
                else:process_surface=None
    except (OSError, EOFError, zipfile.BadZipFile) as exc:
        raise ValueError(
            f"Unable to read developed-medium optical master; NPZ may be truncated or corrupt: {path}"
        ) from exc

    if optical_density_rgb is None:
        return load_developed_negative_npz(
            path,
            allow_legacy_pickle=allow_legacy_pickle,
        )

    metadata["stage_storage"] = {
        "profile": "scan_optical_only_v1",
        "history": "unavailable",
        "layer_masters": "stored_not_loaded",
        "process_surface": "resident_readonly" if process_surface is not None else "stored_not_loaded" if surface_header is not None else "absent",
        "optical_master": "resident_authoritative",
        "reversible_full_loader": "load_developed_negative_npz",
    }
    return DevelopedNegative(
        linear_input=_unavailable_rgb_field(),
        after_mtf=_unavailable_rgb_field(),
        after_halation=_unavailable_rgb_field(),
        density_cmy=_unavailable_rgb_field(),
        density_grain=_unavailable_rgb_field(),
        optical_density_rgb=optical_density_rgb,
        clear_base_optical_density_rgb=clear_base_optical_density_rgb,
        **identity_kwargs,
        metadata=metadata,
        spectral_medium=spectral_medium,
        process_surface=process_surface,
        relief_dye_load=relief_dye_load,
        emulsion_geometry=geometry,
    )
