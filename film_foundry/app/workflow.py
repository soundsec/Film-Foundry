"""Headless main-console workflow helpers.

Path planning, preset catalogs, batch records, and medium-file observation live
here so CLI, the IDE script, and the Qt panel share one application layer.
Display strings and preview mosaics stay in the UI layer; CLI/IDE keep their
own output naming and scan third-value contracts.
"""

from __future__ import annotations

from film_foundry.app.user_locations import profile_root
import copy
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from time import perf_counter

from film_foundry.core.source_image import load_formation_image
from film_foundry.core.engine import expose_linear_to_latent
import numpy as np

from film_foundry.app.control import WorkflowControl
from film_foundry.core.engine import (
    apply_optical_observation_snapshot,
    configure_scan_interpretation,
    develop_negative,
    develop_negative_from_latent,
    expose_image_to_latent,
    process_array,
    process_file,
    scan_medium_output,
    scan_medium_direct,
    scan_scanner_raw_direct,
    save_developed_medium_at_path,
    seed_from_path,
)
from film_foundry.core.electronic_negative import (
    load_linear_rgb_tiff,
    split_scanner_raw_border,
)
from film_foundry.core.execution import (
    processing_long_edge,
    resolve_execution_axes,
)
from film_foundry.core.io_utils import (
    SUPPORTED_EXTENSIONS,
    assert_unique_output_stems,
    iter_images,
    load_image,
    load_image_with_color,
    output_target_is_file,
    save_image_bundle,
    scan_output_stem,
)
from film_foundry.core.negative_io import companion_capture_fields, load_developed_medium_for_scan
from film_foundry.core.latent_io import (
    LATENT_SUFFIX,
    latent_identity_from_film,
    load_exposed_latent,
    save_exposed_latent,
)
from film_foundry.core.incident_identity import bind_incident_frame
from film_foundry.core.source_image import bind_imprint_source
from film_foundry.core.frame_identity import (
    attach_frame_identity,
    frame_identity_from_mapping,
    normalize_frame_identity,
)
from film_foundry.core.preview import (
    negative_visual_preview,
    optical_density_visual_preview,
    resize_to_long_edge,
)
from film_foundry.core.sidecar import (
    final_positive_sidecar,
    load_scanner_raw_sidecar,
    scanner_raw_border_width_from_sidecar,
    scanner_raw_optical_observation_from_sidecar,
    scanner_raw_base_reference,
    transmission_raw_source_kind,
)
from film_foundry.core.states import DevelopedNegative
from film_foundry.contracts.config_share import decode_config_share, encode_config_share
from film_foundry.contracts.data_kernel import CONFIG_SHARE_FIELDS
from film_foundry.core.atomic_io import atomic_write_json
from film_foundry.model.config import SCAN_LOOK_FIELDS, DarkroomConfig, merge_config_presets, portable_film_parameters
from film_foundry.model.session import (
    load_session,
    preset_reference as _session_preset_reference,
    preset_value_from_reference,
    save_session,
    session_payload,
)
from film_foundry.app.paths import app_root, resource_root
from film_foundry.app.preset_catalog import (
    CORE_DEVELOP_PRESETS, CORE_FILM_PRESETS, CORE_SCANNER_PRESETS,
    SPECIAL_FILM_PRESETS, film_catalog_sort_key, is_internal_preset_name, public_builtin_preset_names,
)
from film_foundry.app.seasonal_collection import collection_ids, visible_builtin_names

PROJECT_ROOT = app_root()
RESOURCE_ROOT = resource_root()
APP_TITLE = "Film Foundry - Imaging Medium Workflow"
PRESET_DIR = RESOURCE_ROOT / "film_foundry" / "presets"
FILM_PRESET_DIR = PRESET_DIR / "film"
DEVELOP_PRESET_DIR = PRESET_DIR / "develop"
SCANNER_PRESET_DIR = PRESET_DIR / "scanner"
USER_PRESET_DIR = profile_root()
USER_FILM_PRESET_DIR = USER_PRESET_DIR / "film"
USER_DEVELOP_PRESET_DIR = USER_PRESET_DIR / "develop"
USER_SCANNER_PRESET_DIR = USER_PRESET_DIR / "scanner"
MAIN_GUI_BUILTIN_DEVELOP_PRESETS = CORE_DEVELOP_PRESETS
DEFAULT_INPUT_DIR = PROJECT_ROOT / "input_images"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "outputs"
DEFAULT_NEGATIVE_DIR = DEFAULT_OUTPUT_DIR / "negatives"
PREVIEW_PROCESS_LONG_EDGE = 900
PREVIEW_DISPLAY_LONG_EDGE = 520
NEGATIVE_SUFFIX = ".darkroom_negative.npz"
POSITIVE_SUFFIX = ".darkroom_positive.npz"
SEED_STRATEGY_KEYS = ("random", "fixed", "path")


def preset_reference(value, kind: str, user_dir: Path, builtin_dir: Path) -> dict:
    reference=_session_preset_reference(value,kind,user_dir,builtin_dir)
    if reference["source"]=="missing" and str(value) in collection_ids(kind):
        from film_foundry.app.seasonal_collection import preset_path
        reference.update(source="builtin",source_label="官方预设",path=str(preset_path(kind,str(value)).resolve()))
    return reference


def _workflow_stage(
    control: WorkflowControl | None,
    command: str,
    stage: str,
) -> None:
    if control is None:
        return
    control.report(command, stage)


def ensure_user_dirs() -> None:
    DEFAULT_INPUT_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_NEGATIVE_DIR.mkdir(parents=True, exist_ok=True)
    USER_FILM_PRESET_DIR.mkdir(parents=True, exist_ok=True)
    USER_DEVELOP_PRESET_DIR.mkdir(parents=True, exist_ok=True)
    USER_SCANNER_PRESET_DIR.mkdir(parents=True, exist_ok=True)


def safe_preset_stem(name: str) -> str:
    """Filesystem-safe user preset name. Empty if nothing usable remains."""
    stem: list[str] = []
    for char in name.strip().lower():
        if char.isalnum() or char in {"_", "-"}:
            stem.append(char)
        elif char.isspace():
            stem.append("_")
    return "".join(stem).strip("_-")


def film_preset_payload(config: DarkroomConfig) -> dict:
    return {
        "mode": str(config.mode),
        "medium": str(config.medium),
        "film": asdict(config.film),
    }


def scanner_preset_payload(config: DarkroomConfig) -> dict:
    look = {field_name: getattr(config.look, field_name) for field_name in SCAN_LOOK_FIELDS}
    scanner = asdict(config.scanner)
    scanner.pop("material_role", None)  # Source selection belongs to this work, never a scanner preset.
    return {
        "scanner": scanner,
        "look": look,
        "enable_subtractive": bool(config.enable_subtractive),
    }


def save_user_film_preset(
    name: str,
    config: DarkroomConfig,
    *,
    overwrite: bool = False,
) -> Path:
    """Write the film section of a runtime config as a user material preset."""
    ensure_user_dirs()
    stem = safe_preset_stem(name)
    if not stem:
        raise ValueError("film preset filename cannot be empty.")
    path = USER_FILM_PRESET_DIR / f"{stem}.json"
    if path.exists() and not overwrite:
        raise FileExistsError(str(path))
    atomic_write_json(path, film_preset_payload(config))
    return path


def save_user_scanner_preset(
    name: str,
    config: DarkroomConfig,
    *,
    overwrite: bool = False,
) -> Path:
    """Write the scanner/observation section as a user scan preset."""
    ensure_user_dirs()
    stem = safe_preset_stem(name)
    if not stem:
        raise ValueError("scanner preset filename cannot be empty.")
    path = USER_SCANNER_PRESET_DIR / f"{stem}.json"
    if path.exists() and not overwrite:
        raise FileExistsError(str(path))
    atomic_write_json(path, scanner_preset_payload(config))
    return path


def output_path_for(
    input_path: Path,
    output_root: Path,
    output_format: str,
    *,
    run_suffix: str | None = None,
) -> Path:
    if output_target_is_file(output_root):
        return output_root
    suffix = "." + output_format.lower().lstrip(".")
    stem = f"{scan_output_stem(input_path)}_darkroom"
    if run_suffix:
        stem += f"_{run_suffix}"
    return output_root / f"{stem}{suffix}"


def run_timestamp(now: datetime | None = None) -> str:
    """Return a filesystem-safe local run timestamp."""
    return (now or datetime.now()).strftime("%Y-%m-%d_%H-%M-%S")


def create_run_directory(
    output_root: Path,
    mode: str,
    *,
    timestamp: str | None = None,
) -> tuple[Path, str]:
    """Atomically reserve a non-overwriting directory for one GUI run."""
    output_root = Path(output_root)
    if output_target_is_file(output_root):
        raise ValueError(f"运行输出位置必须是文件夹：{output_root}")
    output_root.mkdir(parents=True, exist_ok=True)
    base_id = f"{timestamp or run_timestamp()}_{mode}"
    for index in range(1, 10_000):
        run_id = base_id if index == 1 else f"{base_id}_{index:02d}"
        candidate = output_root / run_id
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        return candidate, run_id
    raise FileExistsError(f"无法创建唯一运行目录：{output_root / base_id}")


def default_scan_output_root(developed_source: Path) -> Path:
    """Place scan-only results one directory above the selected source folder."""
    source = Path(developed_source)
    if source.suffix.lower() in {".npz", ".tif", ".tiff"}:
        containing_folder = source.parent
        if containing_folder.name.lower() in {"negative", "negatives"}:
            return containing_folder.parent
        return containing_folder
    return source.parent


def unique_scan_run_id(
    output_root: Path,
    *,
    timestamp: str | None = None,
) -> str:
    """Choose a scan generation id without replacing a previous run manifest."""
    base_id = f"{timestamp or run_timestamp()}_scan"
    for index in range(1, 10_000):
        run_id = base_id if index == 1 else f"{base_id}_{index:02d}"
        if not (Path(output_root) / f"film_foundry_{run_id}.json").exists():
            return run_id
    raise FileExistsError(f"无法创建唯一扫描运行标识：{output_root / base_id}")


def batch_item_record(
    input_path: Path,
    output_path: Path | None,
    elapsed_seconds: float,
    error: BaseException | None = None,
) -> dict[str, object]:
    """Build one lightweight batch record without inspecting output files."""
    record: dict[str, object] = {
        "input": str(input_path),
        "output": str(output_path) if output_path is not None else None,
        "status": "failed" if error is not None else "completed",
        "elapsed_seconds": round(max(float(elapsed_seconds), 0.0), 6),
    }
    if error is not None:
        record["error"] = {
            "type": type(error).__name__,
            "message": str(error),
        }
    return record


def finalize_batch_run(
    payload: dict,
    *,
    operation: str,
    started_at: str,
    elapsed_seconds: float,
    items: list[dict[str, object]],
) -> None:
    """Attach one in-memory batch summary before the final manifest write."""
    completed = sum(item.get("status") == "completed" for item in items)
    failed = len(items) - completed
    status = "completed" if failed == 0 else ("failed" if completed == 0 else "completed_with_errors")
    finished_at = datetime.now().isoformat(timespec="seconds")
    payload["batch"] = {
        "version": 1,
        "operation": str(operation),
        "status": status,
        "started_at": str(started_at),
        "finished_at": finished_at,
        "elapsed_seconds": round(max(float(elapsed_seconds), 0.0), 6),
        "completed": int(completed),
        "failed": int(failed),
        "items": items,
        "recording_strategy": "memory_then_single_atomic_write",
    }
    run_record = payload.get("run")
    if isinstance(run_record, dict):
        run_record["status"] = status


def save_batch_run_record(
    path: Path,
    payload: dict,
    *,
    operation: str,
    started_at: str,
    started_counter: float,
    items: list[dict[str, object]],
) -> Exception | None:
    """Finalize and atomically save a batch record without failing image work."""
    finalize_batch_run(
        payload,
        operation=operation,
        started_at=started_at,
        elapsed_seconds=perf_counter() - float(started_counter),
        items=items,
    )
    try:
        save_session(path, payload)
    except Exception as exc:  # Recording must not invalidate completed outputs.
        return exc
    return None


def planned_developed_path(
    input_path: Path,
    output_root: Path,
    *,
    image_polarity: str,
) -> Path:
    """Destination for one developed archive before the medium exists."""
    if output_root.suffix.lower() == ".npz":
        return output_root
    suffix = POSITIVE_SUFFIX if str(image_polarity).lower() == "positive" else NEGATIVE_SUFFIX
    return output_root / f"{input_path.stem}{suffix}"


def developed_path_for(
    input_path: Path,
    output_root: Path,
    medium: DevelopedNegative,
) -> Path:
    return planned_developed_path(
        input_path,
        output_root,
        image_polarity=str(medium.image_polarity),
    )


def scanner_raw_path_for_negative(negative_path: Path) -> Path:
    return negative_path.with_suffix(".scanner_raw.tiff")


def transmission_raw_path_for_medium(medium_path: Path) -> Path:
    reflection_raw = medium_path.with_suffix(".reflection.scanner_raw.tiff")
    if reflection_raw.is_file():
        return reflection_raw
    if medium_path.name.lower().endswith(POSITIVE_SUFFIX):
        return medium_path.with_suffix(".light_table_raw.tiff")
    return scanner_raw_path_for_negative(medium_path)


def is_scanner_raw_tiff(path: Path) -> bool:
    return path.suffix.lower() in {".tif", ".tiff"} and any(
        token in path.stem.lower() for token in (".scanner_raw", ".light_table_raw")
    )


def iter_developed_medium_files(path: Path) -> list[Path]:
    if path.is_file() and (path.suffix.lower() == ".npz" or path.suffix.lower() in SUPPORTED_EXTENSIONS):
        return [path]
    if path.is_dir():
        npz_paths = sorted(path.glob(f"*{NEGATIVE_SUFFIX}"))
        npz_paths += sorted(path.glob(f"*{POSITIVE_SUFFIX}"))
        raw_paths = sorted(item for item in path.glob("*.tif*") if is_scanner_raw_tiff(item))
        npz_raw_paths = {transmission_raw_path_for_medium(item).resolve() for item in npz_paths}
        return npz_paths + [item for item in raw_paths if item.resolve() not in npz_raw_paths]
    return []


# Backward-compatible name for sessions/tests created before positive masters.
iter_negative_files = iter_developed_medium_files


def scale_dye_selectivity(matrix, selectivity: float):
    """调节染料吸收矩阵的光谱选择性，而不是直接在 RGB 上拉饱和度。"""
    selectivity = max(0.0, float(selectivity))
    rows = []
    for row in matrix:
        neutral = sum(float(v) for v in row) / 3.0
        rows.append(tuple(max(0.0, neutral + (float(v) - neutral) * selectivity) for v in row))
    return tuple(rows)


def density_preview(density_cmy: np.ndarray, config: DarkroomConfig) -> np.ndarray:
    d_min = np.asarray(config.film.density_min, dtype=np.float32)
    d_max = np.asarray(config.film.density_max, dtype=np.float32)
    return np.clip((density_cmy - d_min) / np.maximum(d_max - d_min, 1e-6), 0.0, 1.0)


def gray_to_rgb(values: np.ndarray) -> np.ndarray:
    values = np.clip(np.asarray(values, dtype=np.float32), 0.0, 1.0)
    return np.repeat(values[..., None], 3, axis=-1)


def resolved_seed_for(path: Path, config: DarkroomConfig, *, path_seed_offset=None) -> int | None:
    from film_foundry.app.source_seed import source_seed_override
    override = source_seed_override(config, path_seed_offset)
    if override is not None:
        return override
    strategy = str(config.seed_strategy).lower()
    if strategy == "fixed":
        return 0 if config.random_seed is None else int(config.random_seed)
    if strategy == "path":
        return seed_from_path(path, 0 if config.random_seed is None else int(config.random_seed))
    return None


def rng_and_resolved_seed_for_develop(
    path: Path,
    config: DarkroomConfig,
    *, path_seed_offset=None,
) -> tuple[np.random.Generator, int]:
    seed = resolved_seed_for(path, config, path_seed_offset=path_seed_offset)
    if seed is None:
        seed = int(np.random.SeedSequence().generate_state(1, dtype=np.uint32)[0])
    return np.random.default_rng(seed), seed


def rng_for_develop(path: Path, config: DarkroomConfig, *, path_seed_offset=None) -> np.random.Generator:
    rng, _ = rng_and_resolved_seed_for_develop(path, config, path_seed_offset=path_seed_offset)
    return rng


def prepare_develop_runtime_config(
    config: DarkroomConfig,
    *,
    scaled_override: bool = False,
) -> tuple[DarkroomConfig, object]:
    """Freeze execution axes onto a private runtime copy for one develop job."""
    execution_axes = resolve_execution_axes(config, scaled_override=scaled_override)
    runtime_config = copy.deepcopy(config)
    runtime_config.processing.execution_mode = (
        "scaled_fast"
        if execution_axes.scaling_enabled
        else ("reduced_fast" if execution_axes.lower_order_enabled else "quality")
    )
    runtime_config.fast_mode = execution_axes.lower_order_enabled
    return runtime_config, execution_axes


def load_formal_photo(input_path, runtime_config, execution_axes, long_edge):
    """Load the same decoded pixels and colour encoding for all photo endpoints."""
    if execution_axes.scaling_enabled:
        image, input_color = load_formation_image(
            input_path,
            decode_long_edge=long_edge,
            input_icc_policy=runtime_config.input_icc_policy,
        )
    else:
        image, input_color = load_formation_image(
            input_path,
            input_icc_policy=runtime_config.input_icc_policy,
        )
    return resize_to_long_edge(image, long_edge), input_color


def develop_image_file(
    input_path: Path,
    developed_root: Path,
    config: DarkroomConfig,
    *,
    scaled_override: bool = False,
    source_loader=None,
    right_path: Path | None = None,
    frame_identity: dict | None = None,
    control: WorkflowControl | None = None,
    path_seed_offset: int | None = None,
) -> tuple[DevelopedNegative, Path, dict[str, str]]:
    """Develop one input image and write the polarity-aware medium bundle."""
    from .frame_batch import bind_stock_slot
    identity = normalize_frame_identity(frame_identity)
    config = bind_stock_slot(config, identity)
    config=bind_incident_frame(config, identity=identity, path=input_path, source_offset=path_seed_offset)
    config=bind_imprint_source(config,input_path,right_path=right_path)
    runtime_config, execution_axes = prepare_develop_runtime_config(
        config,
        scaled_override=scaled_override,
    )
    long_edge = processing_long_edge(config, scaled_override=scaled_override)
    _workflow_stage(control, "develop", "loading")
    loader = source_loader or load_formal_photo
    image, input_color = loader(input_path, runtime_config, execution_axes, long_edge)
    develop_rng, resolved_seed = rng_and_resolved_seed_for_develop(input_path, runtime_config, path_seed_offset=path_seed_offset)
    _workflow_stage(control, "develop", "developing")
    medium = develop_negative(image, runtime_config, rng=develop_rng, input_encoding=input_color["encoding"])
    medium.metadata["input_color"] = input_color
    attach_frame_identity(medium.metadata, identity)
    del image
    developed_path = developed_path_for(input_path, developed_root, medium)
    _workflow_stage(control, "develop", "saving")
    paths = save_developed_medium_at_path(
        input_path,
        developed_path,
        medium,
        runtime_config,
        resolved_seed=resolved_seed,
    )
    return medium, developed_path, paths


def latent_path_for(input_path: Path, output_root: Path) -> Path:
    if output_root.suffix.lower() == ".npz":
        return output_root
    return output_root / f"{input_path.stem}{LATENT_SUFFIX}"


def iter_latent_files(path: Path) -> list[Path]:
    if path.is_file() and path.name.lower().endswith(LATENT_SUFFIX):
        return [path]
    if path.is_dir():
        return sorted(path.glob(f"*{LATENT_SUFFIX}"))
    return []


def expose_photo_state(
    input_path: Path,
    config: DarkroomConfig,
    *,
    scaled_override: bool = False,
    source_loader=None,
    frame_identity: dict | None = None,
    control: WorkflowControl | None = None,
    path_seed_offset: int | None = None,
):
    """Form one latent state and its archive identity from a photo source."""
    from .frame_batch import bind_stock_slot
    identity_overlay = normalize_frame_identity(frame_identity)
    config = bind_stock_slot(config, identity_overlay)
    config=bind_incident_frame(config, identity=identity_overlay, path=input_path, source_offset=path_seed_offset)
    config=bind_imprint_source(config,input_path)
    runtime_config, execution_axes = prepare_develop_runtime_config(
        config,
        scaled_override=scaled_override,
    )
    long_edge = processing_long_edge(config, scaled_override=scaled_override)
    _workflow_stage(control, "expose", "loading")
    loader = source_loader or load_formal_photo
    image, input_color = loader(input_path, runtime_config, execution_axes, long_edge)
    expose_rng, _resolved_seed = rng_and_resolved_seed_for_develop(
        input_path, runtime_config, path_seed_offset=path_seed_offset
    )
    _workflow_stage(control, "expose", "exposing")
    expose = expose_linear_to_latent if input_color["encoding"] == "linear_rgb" else expose_image_to_latent
    state = expose(image, runtime_config, rng=expose_rng)
    identity = latent_identity_from_film(runtime_config.film)
    identity["input_color"] = input_color
    if runtime_config.chemistry.incident_identity_seed is not None:
        identity["capture_incident_identity"]={"model":"roll_batch_incident_identity_v1","seed":int(runtime_config.chemistry.incident_identity_seed)}
    attach_frame_identity(identity, identity_overlay)
    return state, identity


def expose_image_file(
    input_path: Path,
    latent_root: Path,
    config: DarkroomConfig,
    *,
    scaled_override: bool = False,
    frame_identity: dict | None = None,
    control: WorkflowControl | None = None,
    path_seed_offset: int | None = None,
) -> Path:
    """Expose one input image to an undeveloped latent archive."""
    state, identity = expose_photo_state(
        input_path, config, scaled_override=scaled_override, frame_identity=frame_identity,
        control=control, path_seed_offset=path_seed_offset,
    )
    latent_path = latent_path_for(input_path, latent_root)
    if latent_path.resolve() == Path(input_path).resolve():
        raise ValueError("Latent output path must not overwrite the source input file.")
    _workflow_stage(control, "expose", "saving")
    save_exposed_latent(latent_path, state, identity=identity)
    return latent_path


def develop_loaded_latent(
    input_path: Path,
    state,
    metadata: dict,
    runtime_config: DarkroomConfig,
    *,
    frame_identity: dict | None = None,
    control: WorkflowControl | None = None,
    path_seed_offset: int | None = None,
) -> tuple[DevelopedNegative, DarkroomConfig, int]:
    """Develop an owned latent working state with a prepared recipe."""
    override = normalize_frame_identity(frame_identity)
    inherited = frame_identity_from_mapping(metadata)
    runtime_config=bind_incident_frame(runtime_config, identity=override or inherited,
        stored_seed=state.incident_frame_seed, path=input_path, source_offset=path_seed_offset)
    develop_rng, resolved_seed = rng_and_resolved_seed_for_develop(
        input_path, runtime_config, path_seed_offset=path_seed_offset
    )
    _workflow_stage(control, "develop_latent", "developing")
    medium = develop_negative_from_latent(state, runtime_config, rng=develop_rng)
    if isinstance(metadata.get("input_color"), dict):
        medium.metadata["input_color"] = copy.deepcopy(metadata["input_color"])
    from film_foundry.contracts.optical_cascade import CASCADE_KEY, validate_cascade
    if CASCADE_KEY in metadata:
        medium.metadata['film_process_model'][CASCADE_KEY] = validate_cascade(metadata[CASCADE_KEY])
    if isinstance(metadata.get("capture_incident_identity"),dict):
        medium.metadata["film_process_model"]["capture_incident_identity"]=copy.deepcopy(metadata["capture_incident_identity"])
    attach_frame_identity(
        medium.metadata,
        override if override is not None else inherited,
    )
    return medium, runtime_config, resolved_seed


def develop_latent_file(
    input_path: Path,
    developed_root: Path,
    config: DarkroomConfig,
    *,
    scaled_override: bool = False,
    frame_identity: dict | None = None,
    control: WorkflowControl | None = None,
    path_seed_offset: int | None = None,
) -> tuple[DevelopedNegative, Path, dict[str, str]]:
    """Develop an owned in-memory working state and preserve the source archive."""
    runtime_config, _ = prepare_develop_runtime_config(config, scaled_override=scaled_override)
    _workflow_stage(control, "develop_latent", "loading")
    state, metadata = load_exposed_latent(input_path)
    medium, runtime_config, resolved_seed = develop_loaded_latent(
        input_path, state, metadata, runtime_config, frame_identity=frame_identity,
        control=control, path_seed_offset=path_seed_offset,
    )
    developed_path = developed_path_for(input_path, developed_root, medium)
    _workflow_stage(control, "develop_latent", "saving")
    paths = save_developed_medium_at_path(
        input_path,
        developed_path,
        medium,
        runtime_config,
        resolved_seed=resolved_seed,
    )
    return medium, developed_path, paths


def process_image_file(
    input_path: Path,
    output_path: Path,
    config: DarkroomConfig,
    *,
    scaled_override: bool = False,
    control: WorkflowControl | None = None,
    artifact_paths: dict[str,str] | None = None,
    path_seed_offset: int | None = None,
) -> Path:
    """Run the full develop-and-scan file pipeline through the application layer."""
    from contextlib import nullcontext
    from film_foundry.app.source_seed import source_seed_override
    from film_foundry.core.computation_control import cancellation_scope

    config=bind_incident_frame(config, path=input_path, source_offset=path_seed_offset)
    seed = source_seed_override(config, path_seed_offset)
    process_options = {'resolved_seed_override': seed} if seed is not None else {}
    scope = cancellation_scope(control.check_cancel) if control is not None else nullcontext()
    if control is not None:
        process_options['on_stage'] = lambda stage: control.report("full", stage)
    with scope:
        return process_file(input_path, output_path, config, preview=scaled_override,
                            artifact_paths=artifact_paths, **process_options)


def develop_preset_names(*, include_variants: bool = False) -> list[str]:
    # Keep the daily GUI concise. Specialized B&W recipes remain available in
    # the process editor and CLI, while user presets are always shown. The one
    # experimental clear-base reversal recipe is intentionally exposed because
    # it represents a distinct, user-selectable color-negative reversal path.
    names = public_builtin_preset_names(DEVELOP_PRESET_DIR, "develop")
    if not include_variants:
        names.intersection_update(CORE_DEVELOP_PRESETS)
    names.update(path.stem for path in USER_DEVELOP_PRESET_DIR.glob("*.json"))
    return sorted(names)


def develop_preset_path(name: str) -> Path:
    path = Path(name)
    if path.exists():
        return path
    user_path = USER_DEVELOP_PRESET_DIR / f"{name}.json"
    if user_path.exists():
        return user_path
    return DEVELOP_PRESET_DIR / f"{name}.json"


def film_preset_names(*, include_variants: bool = True) -> list[str]:
    names = visible_builtin_names(public_builtin_preset_names(FILM_PRESET_DIR, "film"), "film")
    if not include_variants:
        names.intersection_update(CORE_FILM_PRESETS | collection_ids("film"))
    names.update(path.stem for path in USER_FILM_PRESET_DIR.glob("*.json"))
    return sorted(names)


def film_preset_path(name: str) -> Path:
    path = Path(name)
    if path.exists():
        return path
    user_path = USER_FILM_PRESET_DIR / f"{name}.json"
    if user_path.exists():
        return user_path
    from film_foundry.app.seasonal_collection import preset_path
    optional=preset_path("film",name)
    if optional is not None:
        return optional
    return FILM_PRESET_DIR / f"{name}.json"


def material_polarity_category(config: DarkroomConfig) -> str:
    """Return the material's native result category used by the develop UI."""
    polarity = str(config.film.image_polarity).strip().lower()
    process = str(config.film.medium_process).strip().lower()
    return "positive" if polarity == "positive" or process in {"positive", "reversal", "slide"} else "negative"


def material_color_category(config: DarkroomConfig) -> str:
    color_process = str(config.film.color_process).strip().lower()
    return "monochrome" if color_process in {"bw", "black_white", "black-and-white", "monochrome"} else "color"


from film_foundry.core.file_cache import FileRevisionCache
_preset_summary_cache = FileRevisionCache(256)


def _preset_record(kind: str, key: str, path: Path) -> dict[str, str] | None:
    def describe(target):
        config = DarkroomConfig.from_json(target)
        if kind == 'film':
            color = material_color_category(config)
            return {'name': str(config.film.name).strip() or target.stem,
                    'polarity': material_polarity_category(config), 'color': color,
                    'group': 'special' if config.film.color_process == 'chromogenic_monochrome' else color}
        if kind == 'develop':
            return {'name': str(config.chemistry.developer_name).strip() or target.stem}
        return {'name': target.stem.replace('_', ' ').title(), 'polarity': scanner_preset_polarity(config)}
    try:
        record = _preset_summary_cache.get(path, describe, namespace=kind)
    except (OSError, ValueError, TypeError, KeyError):
        return None
    # Materialized hidden resources have numeric filenames, not display names.
    if kind == 'scanner':record['name'] = Path(key).stem.replace('_', ' ').title()
    return {'key': key, **record}


def film_preset_record(key: str, *, path: Path | None = None) -> dict[str, str] | None:
    path = film_preset_path(key) if path is None else path
    record = _preset_record('film', key, path)
    if record is not None:
        from film_foundry.app.seasonal_collection import preset_path
        if path.parent == FILM_PRESET_DIR and path.stem in SPECIAL_FILM_PRESETS:
            record["group"] = "special"
        elif path.parent != USER_FILM_PRESET_DIR and key in collection_ids("film") and path == preset_path("film", key):
            record["group"] = "special"
    return record


def film_preset_catalog(polarity: str | None = None, *, include_variants: bool = True) -> list[dict[str, str]]:
    records = [record for key in film_preset_names(include_variants=include_variants) if (record := film_preset_record(key)) is not None]
    if polarity is not None:
        records = [record for record in records if record["polarity"] == polarity]
    return sorted(records, key=film_catalog_sort_key)


def develop_preset_record(key: str) -> dict[str, str] | None:
    return _preset_record('develop', key, develop_preset_path(key))


def develop_preset_catalog(*, include_variants: bool = False) -> list[dict[str, str]]:
    return [record for key in develop_preset_names(include_variants=include_variants) if (record := develop_preset_record(key)) is not None]


def scanner_preset_polarity(config: DarkroomConfig) -> str:
    scanner = config.scanner
    return "positive" if str(scanner.interpreter_key).lower() == "positive_transparency_scan" or str(scanner.input_polarity).lower() == "positive" else "negative"


def scanner_preset_record(key: str) -> dict[str, str] | None:
    return _preset_record('scanner', key, scanner_preset_path(key))


def scanner_preset_catalog(polarity: str | None = None, *, include_variants: bool = True) -> list[dict[str, str]]:
    records = [record for key in scanner_preset_names(include_variants=include_variants) if (record := scanner_preset_record(key)) is not None]
    if polarity is not None:
        records = [record for record in records if record["polarity"] == polarity]
    return records


def scanner_preset_names(*, include_variants: bool = True) -> list[str]:
    names = visible_builtin_names(public_builtin_preset_names(SCANNER_PRESET_DIR, "scanner"), "scanner")
    if not include_variants:
        names.intersection_update(CORE_SCANNER_PRESETS)
    names.update(path.stem for path in USER_SCANNER_PRESET_DIR.glob("*.json"))
    return sorted(names)


def scanner_preset_path(name: str) -> Path:
    path = Path(name)
    if path.exists():
        return path
    user_path = USER_SCANNER_PRESET_DIR / f"{name}.json"
    if user_path.exists():
        return user_path
    from film_foundry.app.seasonal_collection import preset_path
    optional=preset_path("scanner",name)
    if optional is not None:
        return optional
    return SCANNER_PRESET_DIR / f"{name}.json"


_SHARE_PAYLOAD_SOURCES = {
    "film": "film",
    "exposure": "exposure",
    "develop": "chemistry",
    "scanner": "scanner",
    "look": "look",
    "film_border": "film_border",
    "mode": "mode",
    "medium": "medium",
    "enable_mtf": "enable_mtf",
    "enable_halation": "enable_halation",
    "enable_grain": "enable_grain",
    "enable_subtractive": "enable_subtractive",
    "process_control_mode": "process_control_mode",
}


def recipe_share_payload(config: DarkroomConfig) -> dict[str, object]:
    """Recipe fields carried by a share code. Runtime/output axes stay local."""
    process_control_mode = config.process_control_mode
    if config.process_control_mode=='principle':
        from film_foundry.core.process_controls import condition_driven_config
        config=condition_driven_config(config)
    data = asdict(config)
    data["process_control_mode"] = process_control_mode
    # Reusable settings never carry a frame's EXIF. Omit unused additions so
    # older readers can still accept recipes with the original rebate model.
    border = data["film_border"]
    border.pop("frame_data", None)
    for key in ("edge_design", "film_size_mm", "edge_optics", "imprint_optics"):
        if border.get(key) is None:
            border.pop(key, None)
    if config.chemistry.coating_program is None:
        data["chemistry"].pop("coating_program")
    if config.chemistry.exposure_occlusion_insect_size == 'normal':
        data['chemistry'].pop('exposure_occlusion_insect_size')
    if config.chemistry.exposure_occlusion_insect_shape is None:
        data['chemistry'].pop('exposure_occlusion_insect_shape')
    data["film"] = portable_film_parameters(data["film"])
    if data["film"].get("coating_stack") is not None:
        # Retain the FFC2 wire placement used by existing readers. The recipe
        # loader migrates these switches to processing, outside the material.
        stack = data["film"]["coating_stack"]
        stack["mode"] = "ordered" if config.processing.layered_response else "reduced"
        if config.processing.independent_coating_grain:
            stack["independent_grain"] = True
    payload: dict[str, object] = {}
    for field in CONFIG_SHARE_FIELDS:
        if field == "process_control_mode" and process_control_mode == "normal":
            continue
        # Older frontends reject unknown top-level sections. Do not introduce
        # a capture-clock extension into recipes that do not use it.
        if field == 'exposure':
            capture = data['exposure']
            if not config.exposure.invert_photo:
                capture.pop('invert_photo')
            if capture['rear_optics'] is None:
                capture.pop('rear_optics')
            if config.exposure.film_side == 'emulsion':
                capture.pop('film_side')
            if config.exposure.lens_filter is None:
                capture.pop('lens_filter')
                if config.exposure.duration_seconds is None and not capture.get('film_side') and 'rear_optics' not in capture and not config.exposure.invert_photo:
                    continue
        source = _SHARE_PAYLOAD_SOURCES[field]
        payload[field] = data[source]
    return payload


def encode_recipe_share(config: DarkroomConfig) -> str:
    if config.chemistry.light_leak_mask_path:
        raise ValueError('FFC2 does not embed external leak-mask images. Use a built-in mask or share the configuration and mask files separately.')
    return encode_config_share(recipe_share_payload(config))


def config_from_share_code(text: str) -> DarkroomConfig:
    """Rebuild a recipe from parameter values in the share code."""
    from film_foundry.app.preset_validation import checked_config
    data = decode_config_share(text)
    if "develop" not in data:
        # A stage-only share supplies no bath. Match applying it to a fresh
        # workspace. An explicit, unversioned bath still follows legacy rules.
        data["develop"] = {"formation_history_model": DarkroomConfig().chemistry.formation_history_model}
    return checked_config(data)


def recommended_standard_develop_preset(config: DarkroomConfig) -> str:
    positive = material_polarity_category(config) == "positive"
    monochrome = material_color_category(config) == "monochrome"
    stack = config.film.coating_stack or {}
    composition = (config.film.reaction_profile or {}).get("composition", {})
    preferred = config.film.recommended_develop_preset
    if monochrome and not positive and preferred in ("d76_stock", "microphen_stock"):
        return preferred
    if positive and preferred == "p30_dye_bleach" and any(
            row.get("preloaded_dyes") for row in stack.get("layers", ())):
        return preferred
    if (positive and not monochrome and composition.get("incorporated_couplers") == "absent"
            and stack.get("exposure_basis", "physical") == "physical"
            and {row["record"] for row in stack.get("layers", ()) if row["kind"] == "emulsion"} == set("RGB")
            and config.film.spectral_material_profile is None):
        from film_foundry.app.preset_catalog import EXTERNAL_REVERSAL_PROCESSES
        if isinstance(preferred, str) and preferred in EXTERNAL_REVERSAL_PROCESSES:
            return preferred
        return "k14_like_color_reversal"
    if positive:
        return "standard_bw_reversal" if monochrome else "standard_color_reversal"
    return "standard_bw_negative" if monochrome else "standard_color_negative"


def save_developed_medium(
    negative: DevelopedNegative,
    path: Path,
    input_path: Path,
    config: DarkroomConfig,
    save_sidecar: bool,
    *,
    resolved_seed: int | None = None,
) -> None:
    """Save through the shared polarity-aware medium exporter."""
    config.save_sidecar = bool(save_sidecar)
    save_developed_medium_at_path(
        input_path,
        path,
        negative,
        config,
        resolved_seed=(
            resolved_seed_for(input_path, config)
            if resolved_seed is None
            else int(resolved_seed)
        ),
    )


def scan_uses_relief(scanner) -> bool:
    """Only a reflective scan of transmissive film needs legacy dye-height data."""
    return scanner.emulsion_relief and scanner.capture_geometry == "reflection"


def load_developed_medium(path: Path, *, include_relief=False) -> DevelopedNegative:
    return load_developed_medium_for_scan(path, include_process_surface=None, include_relief=include_relief)


# Compatibility aliases for the older electronic-negative-only GUI API.
save_negative = save_developed_medium
load_negative = load_developed_medium


def _transmission_inputs(path, config, raw_sidecar, source_kind, collect, include_preview, edge, alternate_edge, inverse=None):
    scanner_raw = load_linear_rgb_tiff(path)
    if inverse is not None:
        from film_foundry.core.scan_measurement import decode_device_rgb
        scanner_raw = decode_device_rgb(scanner_raw, inverse)
    border_width = scanner_raw_border_width_from_sidecar(raw_sidecar, scanner_raw.shape)
    if border_width is not None:
        inner, border_samples = split_scanner_raw_border(
            scanner_raw,
            border_width_px=border_width,collect_samples=collect,
        )
    elif source_kind != "scanner_raw_tiff":
        # Only the historical electronic negative assumes a border without a record.
        inner, border_samples = scanner_raw, None
    else:
        inner, border_samples = split_scanner_raw_border(
            scanner_raw,
            border_percent=config.output.scanner_raw_border_percent,
            border_min_px=config.output.scanner_raw_border_min_px,collect_samples=collect,
        )
    def view(long_edge):
        frame = resize_to_long_edge(inner, long_edge)
        preview = None
        if include_preview:
            preview = frame if inner is scanner_raw else resize_to_long_edge(scanner_raw, long_edge)
        if long_edge and frame is inner and preview is not scanner_raw and inner is not scanner_raw and np.shares_memory(inner, scanner_raw):
            frame = frame.copy()
        return frame, border_samples, preview
    return view(edge), view(alternate_edge) if alternate_edge else None


def _observe_transmission_raw(
    path: Path, config: DarkroomConfig, interpretation: str, preview_long_edge: int | None = None,
    *, raw_sidecar, reference, include_preview=True, preview_session=None, alternate_edge=None, revision=None,
    medium_polarity=None,
):
    apply_optical_observation_snapshot(config, scanner_raw_optical_observation_from_sidecar(raw_sidecar))
    source_kind = transmission_raw_source_kind(path, raw_sidecar)
    if medium_polarity is None and raw_sidecar:
        recorded = raw_sidecar.get('developed_medium')
        if isinstance(recorded, dict):
            medium_polarity = recorded.get('image_polarity')
    from film_foundry.core.scan_measurement import CaptureMeter, decode_device_rgb, inverse_device_curves
    from film_foundry.core.scanner import scanner_color_curve_is_active
    sidecar = raw_sidecar or {}
    capture_config = (sidecar.get("config") or {}).get("scanner")
    curves = capture_config.get("device_response_rgb") if isinstance(capture_config, dict) else None
    curved = scanner_color_curve_is_active(curves)
    inverse = inverse_device_curves(curves) if curved else None
    known_linear = isinstance(capture_config, dict) or sidecar.get("encoding") == "16-bit linear RGB TIFF, no sRGB gamma"
    measurable = known_linear and (not curved or inverse is not None)
    original = sidecar.get("linear_capture") or {}
    if not isinstance(original, dict) or not isinstance(original.get("capture_measurement", {}), dict):
        raise ValueError("Invalid linear capture record in scanner RAW sidecar")
    if measurable and original.get("balance_anchor_linear_rgb") is not None:
        reference = original["balance_anchor_linear_rgb"]
    elif inverse is not None and reference is not None:
        reference = decode_device_rgb(reference, inverse)
    collect = reference is None or config.scanner.include_clear_base_border or (measurable and not original)
    def load(edge, other):
        return _transmission_inputs(path, config, raw_sidecar, source_kind, collect, include_preview, edge, other, inverse)
    if preview_session is None:
        inputs, _ = load(preview_long_edge, None)
    else:
        settings = ('raw', collect, include_preview, config.output.scanner_raw_border_percent, config.output.scanner_raw_border_min_px)
        inputs = preview_session.scan_raster(path, preview_long_edge, settings, load,
                                             alternate_edge=alternate_edge, revision=revision)
    inner, border_samples, preview = inputs
    scanned = scan_scanner_raw_direct(
        inner,
        config,
        interpretation,
        base_samples=border_samples,
        known_base_transmittance_rgb=reference,
        captured_border_rgb=(np.median(border_samples,axis=0) if reference is not None
                             and config.scanner.include_clear_base_border and border_samples is not None else None),
        source_path=path,
        raw_source_kind=source_kind,
        medium_polarity=medium_polarity,
        recorded_device_curves=curves if inverse is not None else None,
    )
    if reference is not None and scanned.metadata.get('base_balance_source')=='known_base_transmittance':
        scanned.metadata['base_balance_source']='recorded_clear_base'
    if raw_sidecar and raw_sidecar.get("capture_model"):
        scanned.metadata["capture_model"] = raw_sidecar["capture_model"]
        if raw_sidecar.get("scanner_light_exposure"):
            scanned.metadata["scanner_light_exposure"] = raw_sidecar["scanner_light_exposure"]
    metadata = scanned.metadata
    if sidecar.get("capture_sensor"):
        metadata["capture_sensor"] = sidecar["capture_sensor"]
    if original:
        metadata["original_capture"] = original
    if measurable:
        meter = CaptureMeter()
        meter.observe(scanned.negative_linear)
        source = metadata.get("base_balance_source")
        blank = metadata.get("base_anchor_rgb")
        exposure = "same_capture"
        if source not in ("selected_region_median", "eyedropper_rgb"):
            if border_samples is not None:
                blank = np.median(border_samples, axis=0)
                meaning = str((sidecar.get("border") or {}).get("meaning", ""))
                source = "derived_reference_margin" if meaning.startswith("derived ") else "captured_border"
            elif original.get("capture_measurement", {}).get("reference_rgb") is not None:
                blank = original["capture_measurement"]["reference_rgb"]
                source = "recorded_same_capture_blank"
            elif reference is not None:
                blank, source, exposure = reference, "recorded_clear_base", "nominal_lamp"
        elif source == "eyedropper_rgb":
            exposure = "user_supplied"
        metadata.update(meter.record(blank, source, domain="linearized_tiff" if curved else "linear_tiff", exposure=exposure))
        if metadata.get("base_anchor_rgb") is not None:
            balance_source = metadata.get("base_balance_source")
            metadata["capture_measurement"]["balance_exposure"] = (
                "nominal_lamp" if balance_source == "recorded_clear_base" else
                "user_supplied" if balance_source == "eyedropper_rgb" else "same_capture")
        metadata["endpoint_scope"] = "decoded_tiff"
    else:
        metadata["capture_measurement"] = {"domain": "unavailable", "reason":
            "noninvertible_device_curve" if curved else "unknown_capture_encoding"}
        metadata["interpretation_signal"] = "recorded_rgb"
        for key in ("scanner_saturation_fraction", "scanner_floor_fraction", "base_saturated_channels"):
            metadata.pop(key, None)
    if "scanner_saturation_fraction" in original and "scanner_floor_fraction" in original:
        for key in ("scanner_saturation_fraction", "scanner_floor_fraction"):
            metadata[key] = original[key]
        metadata["endpoint_scope"] = "original_picture_before_encoding"
    return scanned, source_kind, path, preview


def _companion_matches_capture(sidecar, scanner, reflected):
    if not sidecar:
        return False
    stored = (sidecar.get("config") or {}).get("scanner")
    if not isinstance(stored, dict) or stored.get("spectral_observation_profile") is not None:
        return False
    # A sibling TIFF quantizes the slab signal. Recompute it from the selected
    # master, including when switching back to effective-density observation.
    if scanner.film_optics != "effective" or stored.get("film_optics", "effective") != "effective":
        return False
    # Preserve pre-encoding sensor values, including any lost to TIFF quantization.
    from film_foundry.core.scanner import scanner_color_curve_is_active
    if scanner_color_curve_is_active(stored.get("device_response_rgb")):
        return False
    # Older angle-reflective TIFFs can carry the transmission lamp settings.
    # Use the master to relight these even when the requested RGB curves match.
    if reflected != (sidecar.get("kind") == "ReflectionRaw"):
        return False
    if reflected and (sidecar.get("developed_medium") or {}).get("view_mode") != "reflective":
        return False
    from film_foundry.core.scanner import reflection_light_record, transmission_illuminant_rgb
    device = DarkroomConfig.from_dict({"scanner": stored}).scanner
    from film_foundry.core.scan_sensor import sensor_record
    if sensor_record(device) != sensor_record(scanner):
        return False
    if reflected:
        requested = reflection_light_record(scanner, "normal_reflection_capture_v1", backed=False)
        if requested != sidecar.get("scanner_light_exposure"):
            return False
    elif not np.array_equal(transmission_illuminant_rgb(scanner), transmission_illuminant_rgb(device)):
        return False
    return (np.array_equal(scanner.scanner_light_color, device.scanner_light_color)
            and np.array_equal(scanner.scanner_response_matrix, device.scanner_response_matrix)
            and np.array_equal(scanner.device_response_rgb, device.device_response_rgb))


def _check_scan_budget(path, config, preview_long_edge, retain_stages):
    if config.processing.memory_budget_mb is None:
        return
    from film_foundry.core.negative_io import probe_scan_archive_memory
    from film_foundry.core.resource_planning import estimate_scan_memory, enforce_memory_budget
    layout = probe_scan_archive_memory(path, include_relief=scan_uses_relief(config.scanner))
    if layout is not None:
        width, height, resident, decode_peak = layout
        estimate = estimate_scan_memory(
            width, height, resident_bytes=resident, decode_peak_bytes=decode_peak,
            preview_long_edge=preview_long_edge, retain_stages=retain_stages,
        )
        enforce_memory_budget(estimate, config.processing.memory_budget_mb, config.processing.memory_budget_policy)


def observe_medium_file(
    path: Path,
    config: DarkroomConfig,
    *,
    retain_stages: bool = False,
    include_preview: bool = True,
    control: WorkflowControl | None = None,
    preview_long_edge: int | None = None,
    preview_session=None,
    alternate_edge=None,
    source_body_id=None,
):
    """Observe a film or material product, scanner raw or an ordinary captured image.

    Returns ``(scanned, source_kind, source_path, preview)``. CLI uses
    ``source_path`` for sidecars and overwrite protection; the GUI inspector
    uses ``preview`` (raw pixels or a density visual).
    ``retain_stages=True`` requests Inspector stages for NPZ observations;
    the default keeps only the final output. Transmission raw retains its
    existing full-stage result contract in either mode.
    An explicit preview_long_edge observes an approximate private reduced
    copy. It never rewrites the archive or changes ordinary/full-size calls.
    """
    _workflow_stage(control, "scan", "loading")
    config = copy.deepcopy(config)
    if preview_session is not None and preview_long_edge is not None and config.processing.memory_budget_mb is not None:
        preview_session.clear()
        preview_session = None
    if preview_long_edge is None:
        preview_session = None
    interpretation = str(config.scanner.interpretation_mode or "auto")
    if (path.suffix.lower() == ".npz" and not path.name.lower().endswith((NEGATIVE_SUFFIX, POSITIVE_SUFFIX))
            and path.is_file()):
        from film_foundry.app.material_scan import is_material_archive, scan_material_file
        if is_material_archive(path):
            # Registered observers form the full optical image before preview resizing.
            _check_scan_budget(path, config, preview_long_edge=None, retain_stages=True)
            _workflow_stage(control, "scan", "scanning")
            return scan_material_file(path, config, body_id=source_body_id, include_preview=include_preview,
                                      edge=preview_long_edge, preview_session=preview_session, alternate_edge=alternate_edge)
    if source_body_id is not None:
        raise ValueError("A body ID requires a finished material archive")
    if is_scanner_raw_tiff(path):
        if config.scanner.spectral_observation_profile is not None:
            raise ValueError("Spectral observation requires a material NPZ, not an already captured RGB TIFF.")
        _workflow_stage(control, "scan", "scanning")
        revision, sidecar = preview_session.scan_sidecar(path) if preview_session else (None, load_scanner_raw_sidecar(path))
        return _observe_transmission_raw(path,config,interpretation,preview_long_edge,
                                      raw_sidecar=sidecar,reference=scanner_raw_base_reference(sidecar),include_preview=include_preview,
                                      preview_session=preview_session,alternate_edge=alternate_edge,revision=revision)
    if path.suffix.lower() in SUPPORTED_EXTENSIONS:
        from film_foundry.core.color import srgb_to_linear, linear_to_srgb
        def decode(edge, other):
            # Each JPEG draft size is independently decoded for its exact native sampling.
            return load_formation_image(path, decode_long_edge=edge, input_icc_policy=config.input_icc_policy), None
        if preview_session is None:
            (pixels, input_color), _ = decode(preview_long_edge, None)
        else:
            pixels, input_color = preview_session.scan_raster(path, preview_long_edge, ('photo', config.input_icc_policy),
                                                              decode, alternate_edge=alternate_edge)
        linear = pixels if input_color['encoding']=='linear_rgb' else srgb_to_linear(pixels)
        if interpretation in ('auto',''):
            explicit_base = config.scanner.remove_base_mask and (config.scanner.base_reference_rgb is not None or config.scanner.base_sample_rect is not None)
            interpretation = 'manual' if explicit_base else 'direct'
            config.scanner.invert_transmission = False
        _workflow_stage(control, 'scan', 'scanning')
        scanned=scan_scanner_raw_direct(linear,config,interpretation,source_path=path,raw_source_kind='image_rgb')
        scanned.metadata['input_color']=copy.deepcopy(input_color) if preview_session else input_color
        if not include_preview:
            return scanned,'image_rgb',path,None
        preview=linear_to_srgb(pixels) if input_color['encoding']=='linear_rgb' else pixels
        return scanned,'image_rgb',path,preview
    scanner_raw_path = transmission_raw_path_for_medium(path)
    use_companion = (scanner_raw_path.exists() and config.scanner.spectral_observation_profile is None
                     and (not path.is_file() or config.scanner.capture_geometry == "auto"))
    medium_polarity = None
    reflected_companion = scanner_raw_path.name.lower().endswith(".reflection.scanner_raw.tiff")
    if use_companion and path.suffix.lower() == ".npz" and path.is_file():
        # Auto follows the selected master even if an older sibling TIFF used a different path.
        formed_rebate, medium_polarity, opaque = companion_capture_fields(path)
        use_companion = not formed_rebate and reflected_companion == opaque
    if use_companion:
        revision, sidecar = preview_session.scan_sidecar(scanner_raw_path) if preview_session else (None, load_scanner_raw_sidecar(scanner_raw_path))
        reference=scanner_raw_base_reference(sidecar)
        # A bare companion TIFF cannot supply the selected archive's known
        # material base. Observe the archive directly when calibration needs it.
        if not path.is_file() or (_companion_matches_capture(sidecar, config.scanner, reflected_companion)
                                  and (reference is not None or not config.scanner.remove_base_mask)):
            _workflow_stage(control,"scan","scanning")
            return _observe_transmission_raw(scanner_raw_path,config,interpretation,preview_long_edge,
                                             raw_sidecar=sidecar,reference=reference,include_preview=include_preview,
                                             preview_session=preview_session,alternate_edge=alternate_edge,revision=revision,
                                             medium_polarity=medium_polarity)
    if path.suffix.lower() != ".npz":
        raise ValueError(
            f"不支持的扫描来源：{path}。请选择介质 .npz 或受支持的图像文件，不要选择 sidecar .json。"
        )
    _check_scan_budget(path, config, preview_long_edge, retain_stages)
    relief = scan_uses_relief(config.scanner)
    extra = {"include_relief": True} if relief else {}
    if preview_long_edge is None:
        negative = load_developed_medium(path, **extra)
    elif preview_session is not None:
        negative = preview_session.scan_medium(path, preview_long_edge, alternate_edge=alternate_edge, **extra)
    else:
        from film_foundry.app.preview_inputs import preview_medium
        negative = preview_medium(load_developed_medium(path, **extra), preview_long_edge)
    from film_foundry.core.formation_observer import observer
    if observer.get() is not None:
        observer.get().medium(negative)
    scan = scan_medium_direct if retain_stages else scan_medium_output
    _workflow_stage(control, "scan", "scanning")
    scanned = scan(negative, config, interpretation)
    if not include_preview:
        return scanned, "density_npz", path, None
    runtime_config = scanned.metadata.get("runtime_config")
    preview_film = runtime_config.film if isinstance(runtime_config, DarkroomConfig) else config.film
    if negative.optical_density_rgb is not None:
        preview = optical_density_visual_preview(negative.optical_density_rgb)
    else:
        preview = negative_visual_preview(negative.density_grain, preview_film)
    return scanned, "density_npz", path, preview


def scan_from_file(path: Path, config: DarkroomConfig, *, retain_stages: bool = False, preview_long_edge: int | None = None,
                   preview_session=None, alternate_edge=None):
    options = {} if preview_long_edge is None else {"preview_long_edge": preview_long_edge}
    if preview_session is not None:options.update(preview_session=preview_session,alternate_edge=alternate_edge)
    scanned, source_kind, _source_path, preview = observe_medium_file(path, config, retain_stages=retain_stages, **options)
    return scanned, source_kind, preview

