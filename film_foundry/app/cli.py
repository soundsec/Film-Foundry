"""Command-line entry point for Film Foundry.

This CLI is the terminal-oriented sibling of film_foundry/tools/run_darkroom.py.  It supports the
same three-stage workflow without asking users to edit Python variables:

    full      image -> developed negative/reversal-positive -> observed image
    develop   image -> .npz density master + transmissive medium materials
    expose    image -> undeveloped .darkroom_latent.npz
    reexpose  finished medium -> new independent .darkroom_latent.npz
    route     selectable image/latent/state/medium -> state/medium/image
    develop_latent  latent archive -> developed .npz medium
    scan      .npz/scanner raw/light-table raw -> observed image
    share-config  encode or decode a portable recipe-parameter share code
"""

from __future__ import annotations

import argparse
from pathlib import Path
import json
import signal
import sys

from film_foundry import __version__
from film_foundry.identity import APP_DISPLAY_NAME
from film_foundry.core.engine import (
    configure_scan_interpretation,
)
from film_foundry.core.execution import (
    processing_long_edge,
    resolve_execution_axes,
)
from film_foundry.core.atomic_io import strict_json_load
from film_foundry.core.io_utils import (
    assert_unique_output_stems,
    iter_images,
    output_target_is_file,
    probe_image_dimensions,
    save_image_bundle,
    scan_output_stem,
)
from film_foundry.core.resource_planning import (
    enforce_memory_budget,
    estimate_pipeline_memory,
    warn_outside_comfort_zone,
)
from film_foundry.core.sidecar import (
    final_positive_sidecar,
)
from film_foundry.contracts.config_share import decode_config_share
from film_foundry.contracts.data_kernel import CONFIG_SHARE_PREFIX
from film_foundry.model.config import (
    DarkroomConfig,
    merge_config_presets,
    normalize_scanner_color_curve_rgb,
    normalize_scanner_tone_curve,
)
from film_foundry.model.session import config_from_session
from film_foundry.app.workspace_jobs import numbered_photo_config
from film_foundry.app.source_seed import normalize_offsets, offset_for
from film_foundry.app import workflow as _workflow
from film_foundry.app.api import WorkflowError, WorkflowRequest, run_request
from film_foundry.app.control import CancelFlag, WorkflowCancelled, WorkflowControl
from film_foundry.app.resume import (
    complete_developed_archive,
    complete_image_file,
    complete_latent_archive,
    find_complete_latent_development,
)
from film_foundry.core.frame_identity import normalize_frame_identity
from film_foundry.core.accidents import (
    LIGHT_LEAK_CONFIG_TEMPLATE_KEYS,
    LIGHT_LEAK_MIX_KEYS,
    LIGHT_LEAK_SECONDARY_TEMPLATE_KEYS,
)


PRESET_DIR = _workflow.PRESET_DIR
FILM_PRESET_DIR = _workflow.FILM_PRESET_DIR
DEVELOP_PRESET_DIR = _workflow.DEVELOP_PRESET_DIR
SCANNER_PRESET_DIR = _workflow.SCANNER_PRESET_DIR
USER_PRESET_DIR = _workflow.USER_PRESET_DIR
USER_FILM_PRESET_DIR = _workflow.USER_FILM_PRESET_DIR
USER_DEVELOP_PRESET_DIR = _workflow.USER_DEVELOP_PRESET_DIR
USER_SCANNER_PRESET_DIR = _workflow.USER_SCANNER_PRESET_DIR
NEGATIVE_SUFFIX = _workflow.NEGATIVE_SUFFIX
POSITIVE_SUFFIX = _workflow.POSITIVE_SUFFIX
LATENT_SUFFIX = _workflow.LATENT_SUFFIX
_developed_path_for = _workflow.developed_path_for
_planned_developed_path = _workflow.planned_developed_path
_latent_path_for = _workflow.latent_path_for
_scanner_raw_path_for_negative = _workflow.scanner_raw_path_for_negative
_raw_path_for_medium = _workflow.transmission_raw_path_for_medium
_is_scanner_raw_tiff = _workflow.is_scanner_raw_tiff
_iter_negative_files = _workflow.iter_developed_medium_files
_iter_latent_files = _workflow.iter_latent_files
_rng_and_resolved_seed_for_develop = _workflow.rng_and_resolved_seed_for_develop
_load_negative = _workflow.load_developed_medium
_process_image_file = _workflow.process_image_file
_run_request = run_request


def _preset_path(value: str | None, kind: str | None = None) -> Path | None:
    if value is None:
        return None
    path = Path(value)
    if path.exists():
        return path
    if kind == "film":
        candidates = (USER_FILM_PRESET_DIR / f"{value}.json", FILM_PRESET_DIR / f"{value}.json")
    elif kind == "develop":
        candidates = (USER_DEVELOP_PRESET_DIR / f"{value}.json", DEVELOP_PRESET_DIR / f"{value}.json")
    elif kind == "scanner":
        candidates = (USER_SCANNER_PRESET_DIR / f"{value}.json", SCANNER_PRESET_DIR / f"{value}.json")
    else:
        candidates = (USER_PRESET_DIR / f"{value}.json", PRESET_DIR / f"{value}.json")
    for named in candidates:
        if named.exists():
            return named
    if kind in {"film", "scanner"}:
        from film_foundry.app.seasonal_collection import preset_path
        optional = preset_path(kind, value)
        if optional is not None:
            return optional
    raise FileNotFoundError(f"Preset not found: {value}")


def _clean_stem(path: Path) -> str:
    return scan_output_stem(path)


def _output_path_for(input_path: Path, output_root: Path, output_format: str) -> Path:
    suffix = "." + output_format.lower().lstrip(".")
    if output_target_is_file(output_root):
        return output_root
    return output_root / f"{_clean_stem(input_path)}_foundry{suffix}"


def _negative_path_for(input_path: Path, negative_root: Path) -> Path:
    if negative_root.suffix.lower() == ".npz":
        return negative_root
    return negative_root / f"{input_path.stem}{NEGATIVE_SUFFIX}"


def _ensure_batch_output_target(items: list[Path], output_root: Path, label: str) -> None:
    """批处理时禁止把多个结果写进同一个文件路径。"""
    if len(items) > 1 and output_target_is_file(output_root):
        raise ValueError(
            f"{label} output must be a folder when processing multiple files: {output_root}"
        )
    if len(items) > 1:
        assert_unique_output_stems(items, label)


def _add_frame_identity_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--roll-id",
        default=None,
        help="Optional roll identity. Required whenever a frame identity is given.",
    )
    parser.add_argument(
        "--frame-id",
        default=None,
        help="Optional frame identity string. Illegal when the input is a folder of multiple files.",
    )
    parser.add_argument(
        "--frame-index",
        type=int,
        default=None,
        help="Optional 1-based frame index. For a folder, this is the starting index (default 1).",
    )


def _cli_has_frame_identity_request(args: argparse.Namespace) -> bool:
    roll_id = str(getattr(args, "roll_id", None) or "").strip()
    frame_id = str(getattr(args, "frame_id", None) or "").strip()
    frame_index = getattr(args, "frame_index", None)
    return bool(roll_id or frame_id or frame_index is not None)


def _validate_cli_frame_identity(args: argparse.Namespace, item_count: int) -> None:
    if not _cli_has_frame_identity_request(args):
        return
    if not str(getattr(args, "roll_id", None) or "").strip():
        raise ValueError("frame_identity 必须包含 roll_id：请提供 --roll-id。")
    if str(getattr(args, "frame_id", None) or "").strip() and item_count > 1:
        raise ValueError(
            "批量输入不能共用 --frame-id；请省略它，并用 --frame-index 作为起始序号。"
        )
    start = getattr(args, "frame_index", None)
    if start is not None and int(start) < 1:
        raise ValueError("frame_identity.frame_index 必须是从 1 起的正整数。")


def _frame_identity_for_cli_item(
    args: argparse.Namespace,
    *,
    item_index: int,
    item_count: int,
) -> dict[str, str | int] | None:
    """Build one request identity. Omits the object when the user gave no flags."""
    if not _cli_has_frame_identity_request(args):
        return None
    roll_id = str(getattr(args, "roll_id", None) or "").strip()
    frame_id = str(getattr(args, "frame_id", None) or "").strip()
    start = getattr(args, "frame_index", None)
    identity: dict[str, str | int] = {"roll_id": roll_id}
    if item_count > 1:
        frame_index = (1 if start is None else int(start)) + int(item_index)
        identity["frame_index"] = frame_index
        identity["frame_id"] = f"{roll_id}:{frame_index}"
        return normalize_frame_identity(identity)
    if start is not None:
        identity["frame_index"] = int(start)
    if frame_id:
        identity["frame_id"] = frame_id
    elif "frame_index" in identity:
        identity["frame_id"] = f"{roll_id}:{identity['frame_index']}"
    else:
        identity["frame_index"] = 1
        identity["frame_id"] = f"{roll_id}:1"
    return normalize_frame_identity(identity)


def _cli_cancel_flag(args: argparse.Namespace) -> CancelFlag:
    flag = getattr(args, "cancel_flag", None)
    if not isinstance(flag, CancelFlag):
        flag = CancelFlag()
        setattr(args, "cancel_flag", flag)
    return flag


def _cli_control(args: argparse.Namespace) -> tuple[CancelFlag, WorkflowControl]:
    flag = _cli_cancel_flag(args)

    def on_progress(progress) -> None:
        print(progress.terminal_line(), file=sys.stderr, flush=True)

    return flag, WorkflowControl(
        cancel_requested=flag.requested,
        on_progress=on_progress if bool(getattr(args, "progress", False)) else None,
    )


def _is_cancelled(exc: BaseException) -> bool:
    if isinstance(exc, WorkflowCancelled):
        return True
    return isinstance(exc, WorkflowError) and exc.code == "cancelled"


def _skip_remaining_after_cancel(
    flag: CancelFlag,
    *,
    started: bool,
    remaining: int,
    operation: str,
) -> bool:
    if not started or remaining <= 0 or not flag.requested():
        return False
    print(
        f"[{operation}:cancelled] {remaining} remaining item(s) not started.",
        file=sys.stderr,
    )
    return True


def _note_cancelled_remainder(operation: str, remaining: int) -> None:
    if remaining <= 0:
        return
    print(
        f"[{operation}:cancelled] {remaining} remaining item(s) not started.",
        file=sys.stderr,
    )


def _skip_complete_output(
    args: argparse.Namespace,
    *,
    operation: str,
    output_path: Path,
    kind: str,
) -> bool:
    if not bool(getattr(args, "resume", False)):
        return False
    if kind == "latent":
        complete = complete_latent_archive(output_path)
    elif kind == "developed":
        complete = complete_developed_archive(output_path)
    elif kind == "image":
        complete = complete_image_file(output_path)
    else:
        raise ValueError(f"Unsupported resume artifact kind: {kind!r}")
    if not complete:
        return False
    print(f"[{operation}:resume] skip complete {output_path}")
    return True


def _install_sigint_cancel(flag: CancelFlag):
    previous = signal.getsignal(signal.SIGINT)
    presses = {"count": 0}

    def handler(signum, frame):
        presses["count"] += 1
        flag.cancel()
        if presses["count"] == 1:
            print(
                "[cancel] requested; stopping at the next checkpoint.",
                file=sys.stderr,
            )
            return
        raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGINT, handler)
    except (ValueError, OSError):
        return lambda: None

    def restore() -> None:
        try:
            signal.signal(signal.SIGINT, previous)
        except (ValueError, OSError):
            pass

    return restore


def _scan_from_file(
    path: Path,
    config: DarkroomConfig,
    *,
    control: WorkflowControl | None = None,
    source_body_id: str | None = None,
):
    result = _run_request(
        WorkflowRequest(
            command="scan",
            input_path=path,
            output_path=path,
            config=config,
            source_body_id=source_body_id,
            control=control,
        )
    )
    return result.extra["scanned"], result.source_kind, result.source_path


def _add_common_config_args(
    parser: argparse.ArgumentParser,
    *,
    include_share: bool = True,
) -> None:
    parser.add_argument("--session", type=Path, help="GUI-exported Film Foundry session JSON; CLI options override it.")
    parser.add_argument("--preset", help="Full config example name or JSON path; overrides split preset loading.")
    if include_share:
        parser.add_argument(
            "--config-share",
            help=(
                "Portable FFC2 share code carrying recipe parameter values. "
                "Share the JSON file instead when the other side already has it."
            ),
        )
    parser.add_argument("--seed", type=int, help="Random seed.")
    parser.add_argument("--seed-strategy", choices=("random", "fixed", "path"), help="Random seed strategy.")
    parser.add_argument(
        "--progress",
        action="store_true",
        help="Print the current file stage and any reported progress to stderr.",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help=(
            "Skip items whose intended output already exists as a complete "
            "latent, developed medium, or output image. Incomplete files are retried."
        ),
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help="Enable reduced-order operators; may be combined with scaling and any quality tier.",
    )
    parser.add_argument(
        "--processing-mode",
        choices=("quality", "scaled_fast", "reduced_fast"),
        help="Compatibility shortcut for one execution axis; combine scaled_fast with --fast for scaled reduced-order processing.",
    )
    parser.add_argument("--quality-mode", choices=("draft", "standard", "high"), help="Internal processing quality preset.")
    parser.add_argument("--halation-work-long-edge", type=int, help="Work long edge for halation low-frequency spread; 0 disables resizing.")
    parser.add_argument("--grain-work-long-edge", type=int, help="Work long edge for density grain random field; 0 disables resizing.")
    parser.add_argument("--material-tile-rows", type=int, help="Exact large-frame material-pool tile rows; 0 disables tiling.")
    parser.add_argument("--material-tile-threshold-mp", type=float, help="Megapixel threshold for exact material-pool tiling.")
    parser.add_argument("--scan-tile-rows", type=int, help="Exact output-only scan tile rows; 0 disables scan tiling.")
    parser.add_argument("--scan-tile-threshold-mp", type=float, help="Megapixel threshold for output-only scan tiling.")
    parser.add_argument("--memory-budget-mb", type=float, help="Explicit estimated pipeline memory budget in MiB.")
    parser.add_argument("--memory-budget-policy", choices=("allow", "warn", "error"), help="Action when the conservative memory estimate exceeds the budget.")
    parser.add_argument("--comfort-zone-mp", type=float, help="Best-supported working-size boundary; larger jobs remain best-effort.")
    parser.add_argument("--format", choices=("png", "jpg", "jpeg", "tif", "tiff", "webp"), help="Output format.")
    parser.add_argument("--bit-depth", type=int, choices=(8, 16), help="Output bit depth.")
    parser.add_argument("--quality", type=int, help="JPEG/WebP quality.")
    parser.add_argument("--anti-banding", type=float, help="8-bit output anti-banding dither strength in [0, 1].")
    parser.add_argument("--encode-tile-rows", type=int, help="Bounded output quantization rows; 0 disables tiling.")
    parser.add_argument("--encode-tile-threshold-mp", type=float, help="Megapixel threshold for tiled output quantization.")
    parser.add_argument("--medium-npz-compression", choices=("compressed", "store"), help="Developed-medium archive: smaller compressed file or faster stored arrays.")
    parser.add_argument("--render-long-edge", type=int, help="Resize final render longest edge.")
    parser.add_argument(
        "--resize-long-edge",
        "--preview-long-edge",
        dest="preview_long_edge",
        type=int,
        help="Target longest edge for scaled_fast; --preview-long-edge is the legacy spelling.",
    )
    parser.add_argument("--debug-output", action="store_true", help="Save intermediate debug outputs.")
    parser.add_argument("--comparison-grid", action="store_true", help="Save comparison grid with debug output.")
    parser.add_argument("--no-sidecar", action="store_true", help="Do not save sidecar JSON.")
    parser.add_argument(
        "--input-icc",
        choices=("apply", "ignore"),
        help="Embedded ICC policy: convert to working sRGB, or ignore profiles and assume sRGB.",
    )


def _add_develop_config_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--pre-exposure-lights", type=Path, help="Point, strip and projected lamp JSON for 135 stock.")
    parser.add_argument("--pre-exposure-ev", type=float, help="Factory lamp group exposure adjustment.")
    parser.add_argument("--pre-exposure-temperature-k", type=float, help="Default colour temperature of the factory lamps.")
    parser.add_argument("--pre-exposure-centre-mm", type=float, help="Factory lamp group centre along the strip.")
    parser.add_argument("--form-emulsion-geometry", action=argparse.BooleanOptionalAction, default=None,
                        help="Archive dry thickness and GGX roughness from the developed layer pools.")
    parser.add_argument("--emulsion-dry-s", type=float, help="Drying time in seconds for emulsion geometry.")
    parser.add_argument("--incident-seed",type=int,help="Shared roll/batch defect identity; keeps leak, gate dirt and bath defects stable while frame grain varies.")
    parser.add_argument("--film-preset", help="Film material preset name or JSON path.")
    parser.add_argument("--material-degradation", type=float, help="Film ageing / poor-storage severity in [0, 1].")
    parser.add_argument("--develop-preset", help="Darkroom process preset name or JSON path.")
    parser.add_argument("--exposure-ev", type=float, help="Input exposure proxy EV before negative formation.")
    parser.add_argument("--exposure-seconds", type=float, help="Explicit film exposure duration for material reciprocity; input dose is not multiplied again.")
    parser.add_argument("--film-side", choices=("emulsion", "base"), help="Film side facing the camera lens at exposure.")
    parser.add_argument("--rear-profile", choices=("generic", "harman_red_125"))
    parser.add_argument("--rear-mirror", choices=("horizontal", "vertical", "none"))
    parser.add_argument("--rear-f-number", type=float)
    parser.add_argument("--rear-thickness-um", type=float)
    parser.add_argument("--rear-index", type=float)
    parser.add_argument("--rear-focus-shift-um", type=float)
    parser.add_argument("--rear-auto-refocus", action=argparse.BooleanOptionalAction,default=None)
    from film_foundry.contracts.lens_filters import TRANSMISSION
    parser.add_argument("--lens-filter", choices=("none", *TRANSMISSION), help="Visible lens filter for new exposures")
    parser.add_argument("--filter-compensation", action=argparse.BooleanOptionalAction, default=None,
                        help="Compensate the filter's estimated neutral-light loss")
    parser.add_argument("--negative-contrast", type=float, help="H-D gamma multiplier.")
    parser.add_argument("--dye-selectivity", type=float, help="Film dye absorption selectivity multiplier.")
    parser.add_argument("--halation", type=float, help="Halation multiplier.")
    parser.add_argument("--halation-sensitivity", type=float, help="Temporary halation trigger sensitivity; positive lowers the effective threshold.")
    parser.add_argument("--grain", type=float, help="Grain multiplier.")
    parser.add_argument("--grain-size", type=float, help="Grain correlation size multiplier; base size is relative to image frame.")
    parser.add_argument("--developer-type", help="Developer response type, e.g. standard, fine_grain, compensating, push, monobath.")
    parser.add_argument("--fixer-type", help="Fixer or clearing type, e.g. standard, rapid, hardening, monobath.")
    parser.add_argument("--frame-size", help="Frame size for visible grain scaling, e.g. half_frame, 35mm, 6x6, 6x7, 4x5.")
    parser.add_argument("--develop-time", type=float, help="Development time in minutes.")
    parser.add_argument("--concentration", type=float, help="Developer concentration multiplier.")
    parser.add_argument("--agitation", type=float, help="Agitation intensity multiplier.")
    parser.add_argument("--process-mode", help="Process mode, e.g. normal_negative, bw_reversal, cross_process.")
    parser.add_argument("--compensation", type=float, help="Compensating development strength in [0, 1].")
    parser.add_argument("--push", type=float, help="Chemistry push stops.")
    parser.add_argument("--temperature", type=float, help="Chemistry temperature in Celsius.")
    parser.add_argument("--exhaustion", type=float, help="Developer exhaustion in [0, 1].")
    parser.add_argument("--fixer-exhaustion", type=float, help="Fixer exhaustion / clearing failure in [0, 1].")
    parser.add_argument("--silver-retention", type=float, help="Retained image silver / bleach-bypass strength in [0, 1].")
    parser.add_argument("--silver-plating", type=float, help="Surface metallic-silver deposition accident in [0, 1].")
    parser.add_argument("--light-leak", type=float, help="Intentional light leak accident strength in [0, 1].")
    parser.add_argument(
        "--light-leak-template",
        choices=LIGHT_LEAK_CONFIG_TEMPLATE_KEYS,
        help="Primary pre-latent light-leak coverage template.",
    )
    parser.add_argument(
        "--light-leak-secondary-template",
        choices=LIGHT_LEAK_SECONDARY_TEMPLATE_KEYS,
        help="Optional second light-leak template mixed with the primary.",
    )
    parser.add_argument(
        "--light-leak-mix",
        choices=LIGHT_LEAK_MIX_KEYS,
        help="How primary, secondary, and optional mask coverage are combined.",
    )
    parser.add_argument("--occlusion-dust", type=float, help="Pre-develop dust occlusion amount in [0, 1].")
    parser.add_argument("--occlusion-hair", type=float, help="Pre-develop hair occlusion amount in [0, 1].")
    parser.add_argument("--occlusion-insect", type=float, help="Pre-develop insect occlusion amount in [0, 1].")
    from film_foundry.contracts.insect_silhouette import INSECT_SIZES
    parser.add_argument("--occlusion-insect-size", choices=INSECT_SIZES, help="Film-gate insect size.")
    parser.add_argument("--occlusion-debris", type=float, help="Pre-develop debris occlusion amount in [0, 1].")
    parser.add_argument("--chemical-stain", type=float, help="Dirty chemistry / kelp-like stain accident strength in [0, 1].")
    parser.add_argument("--uneven-development", type=float, help="Uneven development mottling accident strength in [0, 1].")
    parser.add_argument("--process-variation", type=float, help="Per-run process variation strength in [0, 1].")
    parser.add_argument("--bw", action="store_true", help="Use black-and-white negative mode.")
    parser.add_argument("--no-mtf", action="store_true", help="Disable emulsion MTF.")
    parser.add_argument("--no-halation", action="store_true", help="Disable halation.")
    parser.add_argument("--no-grain", action="store_true", help="Disable grain.")


def _add_scan_config_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--capture-geometry", choices=("auto", "transmission", "reflection"))
    from film_foundry.core.scan_slab import MODELS
    parser.add_argument("--film-optics", choices=("effective", *MODELS),
                        help="Slab uses internal single-pass density. Fast slab tabulates diffuse reflection integrals.")
    parser.add_argument("--slab-refractive-index", type=float, help="Film/air index ratio (1 to 3).")
    parser.add_argument("--slab-backing-reflectance", type=float, help="Lambertian card reflectance (0 to 1).")
    parser.add_argument("--transmission-cone-deg", type=float, help="Transmission cone half-angle (0 to 90 degrees).")
    parser.add_argument("--slab-quadrature-order", type=int, help="Angular integration order (4 to 64).")
    parser.add_argument("--emulsion-relief", action=argparse.BooleanOptionalAction, default=None,
                        help="Include emulsion-side microfacet reflection in a backed dielectric slab scan.")
    parser.add_argument("--relief-height-um", type=float, help="Signed height in micrometres at three dye equivalents.")
    parser.add_argument("--relief-roughness", type=float, help="GGX slope parameter alpha (0.025 to 1).")
    parser.add_argument("--relief-azimuth-deg", type=float, help="Orientation of the light/view plane in degrees.")
    parser.add_argument("--transmission-light-ev", type=float)
    parser.add_argument("--transmission-light-temperature-k", type=float)
    parser.add_argument("--reflection-light-ev", type=float)
    parser.add_argument("--reflection-light-temperature-k", type=float)
    parser.add_argument("--reflection-lighting", choices=("directional", "diffuse", "free"))
    parser.add_argument("--reflection-lights", type=Path, help="Point, strip and projected lamp JSON for reflection.")
    parser.add_argument("--sensor-gain-ev", type=float, help="Sensor gain before clipping and digitisation.")
    parser.add_argument("--reflection-light-angle", type=float, help="Light direction in degrees from the surface normal.")
    parser.add_argument("--reflection-view-angle", type=float, help="Sensor direction in degrees from the surface normal.")
    parser.add_argument("--stray-light-fraction", type=float, help="Fraction of locally redistributed light (0 to 1).")
    parser.add_argument("--stray-light-radius-px", type=int, help="Scatter radius in scan pixels (1 to 512).")
    parser.add_argument("--dark-signal", type=float, help="Sensor dark offset as a fraction of full scale (0 to 1).")
    parser.add_argument("--readout-bits", type=int, help="Sensor bit depth (1 to 24, 0 for continuous readout).")
    parser.add_argument("--scanner-preset", help="Scanner/render preset name or JSON path.")
    parser.add_argument(
        "--interpretation",
        choices=("auto", "negative", "positive", "direct"),
        help="Interpretation mode. Default auto follows NPZ/raw medium identity.",
    )
    parser.add_argument("--print-contrast", type=float, help="Scan/render contrast multiplier.")
    parser.add_argument("--print-exposure-ev", type=float, help="Scan/render exposure EV.")
    parser.add_argument("--saturation", type=float, help="Scan/output saturation multiplier.")
    parser.add_argument(
        "--print-color-shift",
        nargs=3,
        type=float,
        metavar=("R", "G", "B"),
        help="Log-domain scan RGB filter shift. This is the current simple color adjustment, not a full scanner LUT.",
    )
    parser.add_argument(
        "--print-color-bias",
        nargs=3,
        type=float,
        metavar=("R", "G", "B"),
        help="Linear scan RGB gain. Simple observation adjustment, not a full scanner LUT.",
    )
    parser.add_argument(
        "--scanner-tone-curve",
        type=Path,
        help="JSON brightness curve applied to final encoded output after normalization.",
    )
    parser.add_argument(
        "--scanner-color-curve",
        type=Path,
        help="JSON file of three piecewise RGB channel curves applied after print-like mapping.",
    )
    parser.add_argument(
        "--scanner-device-response",
        type=Path,
        help="JSON file of three piecewise RGB 1D curves applied to scanner_raw after the response matrix.",
    )
    parser.add_argument("--no-subtractive", action="store_true", help="Disable subtractive scan/render.")
    levels = parser.add_mutually_exclusive_group()
    levels.add_argument("--no-scan-normalize", action="store_true", help="Disable scan black/white normalization.")
    levels.add_argument("--scan-fixed-range", nargs=2, type=float, metavar=("BLACK", "WHITE"),
                        help="Use the same linear luminance endpoints (0 to 1) for every frame.")
    levels.add_argument("--scan-auto-range", action="store_true", help="Measure endpoints separately per frame.")
    parser.add_argument("--scan-normalize-strength", type=float, help="Scan normalization blend strength.")


def _apply_common_config(args: argparse.Namespace) -> DarkroomConfig:
    session_path = getattr(args, "session", None)
    from film_foundry.model.session import load_session
    preset = _preset_path(getattr(args, "preset", None))
    share_text = getattr(args, "config_share", None)
    film_value = getattr(args, "film_preset", None)
    develop_value = getattr(args, "develop_preset", None)
    scanner_value = getattr(args, "scanner_preset", None)
    if share_text and (preset is not None or session_path is not None):
        raise ValueError("--config-share cannot be combined with --preset or --session.")
    if share_text and (film_value or develop_value or scanner_value):
        raise ValueError(
            "--config-share already carries parameter values; "
            "do not combine it with preset files. Share the JSON file instead."
        )
    args.path_seed_offsets = normalize_offsets(load_session(session_path).get('path_seed_offsets')) if session_path else {}
    if preset is not None:
        config = DarkroomConfig.from_json(preset)
    elif session_path is not None:
        config = config_from_session(session_path)
    elif share_text:
        shared = _workflow.config_from_share_code(share_text)
        if str(getattr(args, "command", "full")) == "scan":
            config = merge_config_presets(None, shared, develop_config=None)
        else:
            config = shared
    else:
        command = str(getattr(args, "command", "full"))
        if film_value is None and command in {"full", "develop", "movie-expose"}:
            film_value = "clear_modern_negative"
        if develop_value is None and command in {"full", "develop", "movie-develop"}:
            develop_value = "standard_color_negative"
        if scanner_value is None and command in {"full", "scan", "movie-observe"}:
            scanner_value = "neutral_scan"
        film_preset = _preset_path(film_value, "film")
        develop_preset = _preset_path(develop_value, "develop")
        scanner_preset = _preset_path(scanner_value, "scanner")
        film_config = DarkroomConfig.from_json(film_preset) if film_preset is not None else None
        develop_config = DarkroomConfig.from_json(develop_preset) if develop_preset is not None else None
        scanner_config = DarkroomConfig.from_json(scanner_preset) if scanner_preset is not None else None
        config = merge_config_presets(film_config, scanner_config, develop_config=develop_config)

    if getattr(args, "seed", None) is not None:
        config.random_seed = args.seed
    if getattr(args, "seed_strategy", None) is not None:
        config.seed_strategy = args.seed_strategy
    requested_processing_mode = getattr(args, "processing_mode", None)
    if requested_processing_mode is not None:
        config.processing.execution_mode = str(requested_processing_mode)
        config.fast_mode = requested_processing_mode == "reduced_fast"
    if getattr(args, "fast", False):
        config.fast_mode = True
        if requested_processing_mode is None:
            config.processing.execution_mode = "reduced_fast"
    if getattr(args, "quality_mode", None) is not None:
        config.processing.quality_mode = args.quality_mode
    if getattr(args, "halation_work_long_edge", None) is not None:
        value = int(args.halation_work_long_edge)
        config.processing.halation_work_long_edge = None if value <= 0 else value
    if getattr(args, "grain_work_long_edge", None) is not None:
        value = int(args.grain_work_long_edge)
        config.processing.grain_work_long_edge = None if value <= 0 else value
    if getattr(args, "material_tile_rows", None) is not None:
        config.processing.material_tile_rows = int(args.material_tile_rows)
    if getattr(args, "material_tile_threshold_mp", None) is not None:
        config.processing.material_tile_threshold_megapixels = float(
            args.material_tile_threshold_mp
        )
    if getattr(args, "scan_tile_rows", None) is not None:
        config.processing.scan_tile_rows = int(args.scan_tile_rows)
    if getattr(args, "scan_tile_threshold_mp", None) is not None:
        config.processing.scan_tile_threshold_megapixels = float(
            args.scan_tile_threshold_mp
        )
    if getattr(args, "memory_budget_mb", None) is not None:
        config.processing.memory_budget_mb = float(args.memory_budget_mb)
    if getattr(args, "memory_budget_policy", None) is not None:
        config.processing.memory_budget_policy = str(args.memory_budget_policy)
    if getattr(args, "comfort_zone_mp", None) is not None:
        config.processing.comfort_zone_megapixels = float(args.comfort_zone_mp)
    if getattr(args, "format", None) is not None:
        config.output.format = args.format
    if getattr(args, "bit_depth", None) is not None:
        config.output.bit_depth = args.bit_depth
    if getattr(args, "quality", None) is not None:
        config.output.quality = args.quality
    if getattr(args, "anti_banding", None) is not None:
        config.output.anti_banding_strength = args.anti_banding
    if getattr(args, "encode_tile_rows", None) is not None:
        config.output.encode_tile_rows = int(args.encode_tile_rows)
    if getattr(args, "encode_tile_threshold_mp", None) is not None:
        config.output.encode_tile_threshold_megapixels = float(
            args.encode_tile_threshold_mp
        )
    if getattr(args, "medium_npz_compression", None) is not None:
        config.output.medium_npz_compression = str(args.medium_npz_compression)
    if getattr(args, "render_long_edge", None) is not None:
        config.output.render_long_edge = args.render_long_edge
    if getattr(args, "preview_long_edge", None) is not None:
        config.output.preview_long_edge = args.preview_long_edge
    if getattr(args, "exposure_ev", None) is not None:
        config.look.exposure_ev = args.exposure_ev
    if getattr(args, "exposure_seconds", None) is not None:
        config.exposure.duration_seconds = args.exposure_seconds
    if getattr(args, "film_side", None) is not None:
        config.exposure.film_side = args.film_side
    rear = {key: getattr(args, "rear_" + key) for key in
            ("profile","mirror","f_number","thickness_um","index","focus_shift_um","auto_refocus")
            if getattr(args, "rear_" + key, None) is not None}
    if rear:
        from film_foundry.contracts.film_exposure import rear_optics
        if config.exposure.film_side != "base":
            raise ValueError("Reverse optics require --film-side base or a base-first recipe")
        config.exposure.rear_optics = rear_optics({**(config.exposure.rear_optics or {}), **rear})
    if getattr(args, "lens_filter", None) is not None or getattr(args, "filter_compensation", None) is not None:
        from film_foundry.contracts.lens_filters import lens_filter
        current = config.exposure.lens_filter or {}
        key = args.lens_filter or current.get("key", "none")
        compensate = args.filter_compensation if args.filter_compensation is not None else current.get("compensate", False)
        config.exposure.lens_filter = None if key == "none" else lens_filter(
            key, compensate, current.get("transmission") if key == "custom" else None)
    if getattr(args, "material_degradation", None) is not None:
        config.film.material_degradation = args.material_degradation
    if getattr(args, "negative_contrast", None) is not None:
        config.look.negative_contrast = args.negative_contrast
    if getattr(args, "print_contrast", None) is not None:
        config.look.print_contrast = args.print_contrast
    if getattr(args, "print_exposure_ev", None) is not None:
        config.look.print_exposure_ev = args.print_exposure_ev
    if getattr(args, "saturation", None) is not None:
        config.scanner.scan_saturation = args.saturation
    if getattr(args, "print_color_shift", None) is not None:
        config.scanner.print_color_shift = tuple(float(value) for value in args.print_color_shift)
    if getattr(args, "print_color_bias", None) is not None:
        config.scanner.print_color_bias = tuple(float(value) for value in args.print_color_bias)
    if getattr(args, "scanner_tone_curve", None) is not None:
        config.scanner.tone_curve = normalize_scanner_tone_curve(strict_json_load(args.scanner_tone_curve))
    if getattr(args, "scanner_color_curve", None) is not None:
        config.scanner.color_curve_rgb = normalize_scanner_color_curve_rgb(
            strict_json_load(args.scanner_color_curve)
        )
    if getattr(args, "scanner_device_response", None) is not None:
        config.scanner.device_response_rgb = normalize_scanner_color_curve_rgb(
            strict_json_load(args.scanner_device_response),
            field_name="scanner.device_response_rgb",
        )
    if getattr(args, "interpretation", None) is not None:
        configure_scan_interpretation(config, args.interpretation)
    if getattr(args, "dye_selectivity", None) is not None:
        config.look.saturation_multiplier = args.dye_selectivity
    if getattr(args, "halation", None) is not None:
        config.look.halation_multiplier = args.halation
    if getattr(args, "halation_sensitivity", None) is not None:
        config.look.halation_sensitivity = args.halation_sensitivity
    if getattr(args, "grain", None) is not None:
        config.look.grain_multiplier = args.grain
    if getattr(args, "grain_size", None) is not None:
        config.look.grain_size_multiplier = args.grain_size
    if getattr(args, "developer_type", None) is not None:
        config.chemistry.developer_type = args.developer_type
        config.chemistry.developer_name = str(args.developer_type).replace("_", " ").title()
    if getattr(args, "fixer_type", None) is not None:
        config.chemistry.fixer_type = args.fixer_type
        config.chemistry.fixer_name = str(args.fixer_type).replace("_", " ").title()
    if getattr(args, "frame_size", None) is not None:
        config.chemistry.frame_size = args.frame_size
    if getattr(args, "develop_time", None) is not None:
        config.chemistry.time_min = args.develop_time
    if getattr(args, "form_emulsion_geometry", None) is not None:
        config.chemistry.form_emulsion_geometry = args.form_emulsion_geometry
    if getattr(args, "emulsion_dry_s", None) is not None:
        config.chemistry.emulsion_dry_s = args.emulsion_dry_s
    factory_path = getattr(args, "pre_exposure_lights", None)
    overrides = {key: getattr(args, "pre_exposure_" + key) for key in ("ev", "temperature_k", "centre_mm")
                 if getattr(args, "pre_exposure_" + key, None) is not None}
    if factory_path is not None or overrides:
        from film_foundry.contracts.light_layout import set_factory_lights
        config.film.halide_pattern = set_factory_lights(config.film.halide_pattern,
            strict_json_load(factory_path) if factory_path is not None else None, **overrides)
    if getattr(args, "reflection_lights", None) is not None:
        from film_foundry.contracts.light_layout import lights
        config.scanner.reflection_lights = lights(strict_json_load(args.reflection_lights))
        config.scanner.reflection_lighting = "free"
    if getattr(args, "concentration", None) is not None:
        config.chemistry.concentration = args.concentration
    if getattr(args, "agitation", None) is not None:
        config.chemistry.agitation = args.agitation
    if getattr(args, "process_mode", None) is not None:
        config.chemistry.process_mode = args.process_mode
    if getattr(args, "compensation", None) is not None:
        config.chemistry.compensation = args.compensation
    if getattr(args, "push", None) is not None:
        config.chemistry.push_stops = args.push
    if getattr(args, "temperature", None) is not None:
        config.chemistry.temperature_c = args.temperature
    if getattr(args, "exhaustion", None) is not None:
        config.chemistry.developer_exhaustion = args.exhaustion
    if getattr(args, "fixer_exhaustion", None) is not None:
        config.chemistry.fixer_exhaustion = args.fixer_exhaustion
    if getattr(args, "silver_retention", None) is not None:
        config.chemistry.silver_retention = args.silver_retention
    if getattr(args, "silver_plating", None) is not None:
        config.chemistry.silver_plating = args.silver_plating
    if getattr(args, "light_leak", None) is not None:
        config.chemistry.light_leak_strength = args.light_leak
    if getattr(args,"incident_seed",None) is not None:
        config.chemistry.incident_identity_seed=args.incident_seed
    if getattr(args, "light_leak_template", None) is not None:
        config.chemistry.light_leak_template = str(args.light_leak_template)
    if getattr(args, "light_leak_secondary_template", None) is not None:
        config.chemistry.light_leak_secondary_template = str(args.light_leak_secondary_template)
    if getattr(args, "light_leak_mix", None) is not None:
        config.chemistry.light_leak_mix = str(args.light_leak_mix)
    if getattr(args, "occlusion_dust", None) is not None:
        config.chemistry.exposure_occlusion_dust = args.occlusion_dust
    if getattr(args, "occlusion_hair", None) is not None:
        config.chemistry.exposure_occlusion_hair = args.occlusion_hair
    if getattr(args, "occlusion_insect", None) is not None:
        config.chemistry.exposure_occlusion_insect = args.occlusion_insect
    if getattr(args, "occlusion_insect_size", None) is not None:
        config.chemistry.exposure_occlusion_insect_size = args.occlusion_insect_size
    if getattr(args, "occlusion_debris", None) is not None:
        config.chemistry.exposure_occlusion_debris = args.occlusion_debris
    if getattr(args, "chemical_stain", None) is not None:
        config.chemistry.chemical_stain = args.chemical_stain
    if getattr(args, "uneven_development", None) is not None:
        config.chemistry.uneven_development = args.uneven_development
    if getattr(args, "process_variation", None) is not None:
        config.chemistry.process_variation = args.process_variation
    if getattr(args, "bw", False):
        config.mode = "bw_negative"
    if getattr(args, "no_mtf", False):
        config.enable_mtf = False
    if getattr(args, "no_halation", False):
        config.enable_halation = False
    if getattr(args, "no_grain", False):
        config.enable_grain = False
    if getattr(args, "no_subtractive", False):
        config.enable_subtractive = False
    if getattr(args, "no_scan_normalize", False):
        config.scanner.scan_normalize = False
    if getattr(args, "scan_fixed_range", None) is not None or getattr(args, "scan_auto_range", False):
        config.scanner.scan_normalize = True
        config.scanner.scan_fixed_range = tuple(args.scan_fixed_range) if args.scan_fixed_range else None
    for key in ("capture_geometry", "reflection_light_angle", "reflection_view_angle",
                "film_optics", "slab_refractive_index", "slab_backing_reflectance",
                "transmission_cone_deg", "slab_quadrature_order",
                "emulsion_relief", "relief_height_um", "relief_roughness", "relief_azimuth_deg",
                "transmission_light_ev", "transmission_light_temperature_k",
                "reflection_light_ev", "reflection_light_temperature_k", "reflection_lighting", "sensor_gain_ev",
                "stray_light_fraction", "stray_light_radius_px", "dark_signal", "readout_bits"):
        if getattr(args, key, None) is not None:
            setattr(config.scanner, key, getattr(args, key))
    if getattr(args, "scan_normalize_strength", None) is not None:
        config.scanner.scan_normalize_strength = args.scan_normalize_strength
    if getattr(args, "debug_output", False):
        config.debug_output = True
    if getattr(args, "comparison_grid", False):
        config.comparison_grid = True
    if getattr(args, "no_sidecar", False):
        config.save_sidecar = False
    if getattr(args, "input_icc", None) is not None:
        config.input_icc_policy = str(args.input_icc)
    return config


# Existing external callers can still request the legacy master commands
# explicitly. The desktop CLI and its help list only still workflows.
_MASTER_COMMANDS = {
    "movie-expose": "Import video into a timestamped latent material master.",
    "movie-develop": "Develop a latent material master into a separate optical master.",
    "movie-observe": "Observe one optical-master frame.",
    "movie-export": "Export a complete material master ZIP for interchange.",
}


def build_parser(*, master_command: str | None = None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=Path(sys.executable).name if getattr(sys, "frozen", False) else "film-foundry",
        description=f"{APP_DISPLAY_NAME} command-line workflow.",
    )
    parser.add_argument("--version", action="version", version=f"{APP_DISPLAY_NAME} {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    from film_foundry.app.api_cli import add_parser as add_api_parser
    add_api_parser(subparsers)
    from film_foundry.app.film_workspace_cli import add_parser as add_film_work_parser
    add_film_work_parser(subparsers)
    from film_foundry.app.material_batch_cli import add_parser as add_material_batch_parser
    add_material_batch_parser(subparsers)
    from film_foundry.app.film_process_cli import add_parser as add_film_process_parser
    add_film_process_parser(subparsers)

    separation = subparsers.add_parser("separations", help="Register three monochrome scans into one RGB observation.")
    separation.add_argument("sources", type=Path, nargs="+", help="One photo or three developed NPZs, in R G B order.")
    separation.add_argument("--output", type=Path, required=True, help="New output folder.")
    separation.add_argument("--preset", type=Path, help="Full darkroom configuration JSON.")
    separation.add_argument("--seed", type=int, help="Repeatable exposure seed.")
    separation.add_argument("--compensate", action=argparse.BooleanOptionalAction, default=True)
    for channel in ("red", "green", "blue"):
        separation.add_argument("--" + channel + "-offset", type=int, nargs=2, default=(0, 0), metavar=("X", "Y"))
    separation.add_argument("--channel-ev", type=float, nargs=3, default=(0., 0., 0.), metavar=("R", "G", "B"))

    if master_command in _MASTER_COMMANDS:
        name = master_command
        command = subparsers.add_parser(name, help=_MASTER_COMMANDS[name])
        command.add_argument('input',type=Path)
        command.add_argument('output',type=Path)
        if name == 'movie-observe':
            command.add_argument('--frame',type=int,default=1,help='One-based material frame index.')
        _add_common_config_args(command)
        if name in {'movie-expose','movie-develop'}:
            _add_develop_config_args(command)
        elif name == 'movie-observe':
            _add_scan_config_args(command)

    full = subparsers.add_parser("full", help="Input image(s) -> final scanned positive.")
    full.add_argument("input", type=Path, help="Input image file or folder.")
    full.add_argument("output", type=Path, help="Output image file or folder.")
    full.add_argument("--preview", action="store_true", help="Legacy switch: use the scaled long-edge target for processing.")
    _add_common_config_args(full)
    _add_develop_config_args(full)
    _add_scan_config_args(full)

    develop = subparsers.add_parser("develop", help="Input image(s) -> reusable negative/material masters.")
    develop.add_argument("input", type=Path, help="Input image file or folder.")
    develop.add_argument("negative_output", type=Path, help="Output .npz file or folder for developed media.")
    develop.add_argument("--preview", action="store_true", help="Legacy switch: use the scaled long-edge target for developing.")
    develop.add_argument("--no-scanner-raw", action="store_true", help="Do not save scanner_raw.tiff.")
    develop.add_argument("--scanner-raw-border", type=float, help="Scanner raw clear-base border percent, e.g. 0.04.")
    develop.add_argument("--scanner-raw-border-min-px", type=int, help="Minimum scanner raw border width.")
    develop.add_argument("--layer-pack", action="store_true", help="Export full layer material pack.")
    develop.add_argument("--no-transparent-plate", action="store_true", help="Disable transparent negative export.")
    develop.add_argument("--plate-set", action="store_true", help="Export CMY/density/grain/halation plate layers.")
    develop.add_argument("--no-plate-set", action="store_true", help="Disable CMY/grain/halation plate export.")
    _add_common_config_args(develop)
    _add_develop_config_args(develop)
    _add_frame_identity_args(develop)

    expose = subparsers.add_parser(
        "expose",
        help="Input image(s) -> undeveloped .darkroom_latent.npz.",
    )
    expose.add_argument("input", type=Path, help="Input image file or folder.")
    expose.add_argument("latent_output", type=Path, help="Output .darkroom_latent.npz file or folder.")
    expose.add_argument("--preview", action="store_true", help="Legacy switch: use the scaled long-edge target for exposing.")
    _add_common_config_args(expose)
    _add_develop_config_args(expose)
    _add_frame_identity_args(expose)

    info = subparsers.add_parser('material-info', help='Describe material operations, parameters, products and current limits as JSON.')
    from film_foundry.app.material_families import registered_families
    info.add_argument('family',choices=registered_families())
    info_source=info.add_mutually_exclusive_group()
    info_source.add_argument('--state',type=Path,help='Query an existing process state without advancing it.')
    info_source.add_argument('--material',type=Path,help='Material definition JSON for a new workflow.')
    info.add_argument('--exposure-available',action='store_true',help='Declare that an exposure image is available to the caller.')

    replay = subparsers.add_parser('material-replay', help='Replay a saved independent-material recipe on an image.')
    replay.add_argument('input',type=Path)
    replay.add_argument('recipe',type=Path)
    replay.add_argument('output',type=Path)
    replay.add_argument('--stop',choices=('state','medium','image'),default='medium')
    replay.add_argument('--work-long-edge',type=int,default=0,help='Formation size; 0 keeps original dimensions.')
    replay.add_argument('--bit-depth',type=int,choices=(8,16),default=8)
    replay.add_argument('--body-role',help='Required for a multi-body image output, e.g. receiver.')
    replay.add_argument('--progress',action='store_true')

    route = subparsers.add_parser('route', help='Select a material route start, receiver and endpoint.')
    route.add_argument('input',type=Path)
    route.add_argument('output',type=Path)
    route.add_argument('--start',required=True,choices=('image','latent','state','medium'))
    route.add_argument('--stop',required=True,choices=('state','medium','image'))
    from film_foundry.app.material_families import registered_families
    route.add_argument('--receiver',choices=('film',*registered_families()),help='New receiver for image/medium starts; omit to continue a frozen state or observe a medium.')
    route.add_argument('--material',type=Path,help='New family material parameters JSON.')
    route.add_argument('--operations',type=Path,help='Ordered family operations JSON array; film baths use the develop config.')
    route.add_argument('--relay',type=Path,help='OpticalRelay JSON for medium-to-material exposure.')
    route.add_argument('--source-body-id')
    route.add_argument('--result-body-id')
    route.add_argument('--result-body-role',help='Select e.g. receiver or donor_residue before a new group has body IDs.')
    _add_common_config_args(route)
    _add_develop_config_args(route)
    for runtime_parser in (replay,route):
        runtime_parser.add_argument('--compute',choices=('cpu','cuda','opencl','auto'))
        runtime_parser.add_argument('--material-threads',type=int,help='Independent-material CPU row workers; 0 selects automatically.')

    reexpose = subparsers.add_parser('reexpose', help='Finished medium -> independent optical re-exposure latent.')
    reexpose.add_argument('input', type=Path, help='Developed film NPZ or saved .ffmaterial.npz products.')
    reexpose.add_argument('output', type=Path, help='New .darkroom_latent.npz file.')
    reexpose.add_argument('--relay', type=Path, help='OpticalRelay JSON; relative linear RGB dose, no scanner processing.')
    reexpose.add_argument('--body-id', help='Required selection for a product group with multiple bodies.')
    reexpose.add_argument('--relay-mode', choices=('transmission', 'reflection'))
    reexpose.add_argument('--seconds', type=float, help='Relative exposure time; not calibrated lux seconds.')
    reexpose.add_argument('--relay-ev', type=float)
    reexpose.add_argument('--light-rgb', nargs=3, type=float)
    reexpose.add_argument('--filter-density-rgb', nargs=3, type=float)
    reexpose.add_argument('--output-size', nargs=2, type=int, metavar=('WIDTH', 'HEIGHT'), help='Same field extent, new sample grid; no magnification loss simulation.')
    _add_common_config_args(reexpose)
    _add_develop_config_args(reexpose)
    _add_frame_identity_args(reexpose)

    develop_latent = subparsers.add_parser(
        "develop_latent",
        help="Undeveloped latent archive(s) -> reusable negative/material masters.",
    )
    develop_latent.add_argument("input", type=Path, help="Input .darkroom_latent.npz file or folder.")
    develop_latent.add_argument("negative_output", type=Path, help="Output .npz file or folder for developed media.")
    develop_latent.add_argument("--preview", action="store_true", help="Legacy switch: use the scaled long-edge target for developing.")
    develop_latent.add_argument("--no-scanner-raw", action="store_true", help="Do not save scanner_raw.tiff.")
    develop_latent.add_argument("--scanner-raw-border", type=float, help="Scanner raw clear-base border percent, e.g. 0.04.")
    develop_latent.add_argument("--scanner-raw-border-min-px", type=int, help="Minimum scanner raw border width.")
    develop_latent.add_argument("--layer-pack", action="store_true", help="Export full layer material pack.")
    develop_latent.add_argument("--no-transparent-plate", action="store_true", help="Disable transparent negative export.")
    develop_latent.add_argument("--plate-set", action="store_true", help="Export CMY/density/grain/halation plate layers.")
    develop_latent.add_argument("--no-plate-set", action="store_true", help="Disable CMY/grain/halation plate export.")
    _add_common_config_args(develop_latent)
    _add_develop_config_args(develop_latent)
    _add_frame_identity_args(develop_latent)

    scan = subparsers.add_parser("scan", help="Observe a developed medium, finished material product or scanner raw.")
    scan.add_argument("negative", type=Path, help="Film, .ffmaterial.npz or scanner raw file, or a film folder.")
    scan.add_argument("--body-id", help="Select one finished body in a multi-body .ffmaterial.npz.")
    scan.add_argument("output", type=Path, help="Output image file or folder.")
    scan.add_argument("--scanner-raw-border", type=float, help="Scanner raw clear-base border percent.")
    scan.add_argument("--scanner-raw-border-min-px", type=int, help="Minimum scanner raw border width.")
    _add_common_config_args(scan)
    _add_scan_config_args(scan)

    share = subparsers.add_parser(
        "share-config",
        help="Encode or decode a portable recipe-parameter share code.",
    )
    share_sub = share.add_subparsers(dest="share_action", required=True)
    shorten = share_sub.add_parser("shorten", help="Convert an FFC2 recipe or collection to ASCII FFS2 text.")
    shorten.add_argument("code_or_file", help="Share code or UTF-8 share file.")
    shorten.add_argument("--stage", choices=("film", "develop", "scanner"), help="Select one independently importable stage.")
    expand = share_sub.add_parser("expand", help="Restore a complete FFC2 code for an older client.")
    expand.add_argument("code_or_file", help="Share code or UTF-8 share file.")
    encode = share_sub.add_parser(
        "encode",
        help="Print a recipe share code up to 400 characters, or save a complete FFC2 file.",
    )
    encode.add_argument(
        "json_file",
        nargs="?",
        type=Path,
        help="Custom config JSON to encode. If you already share this file, skip the code.",
    )
    for command in (shorten, expand, encode):
        command.add_argument("--save-ffc2", type=Path, help="Save the complete selection as an FFC2 file.")
    _add_common_config_args(encode, include_share=False)
    _add_develop_config_args(encode)
    _add_scan_config_args(encode)
    decode = share_sub.add_parser(
        "decode",
        help="Print the recipe JSON carried by a share code.",
    )
    decode.add_argument("code", help="Recipe share code starting with FFC2:, FFS2: or FFS1:.")
    return parser


def _run_share_config(args: argparse.Namespace) -> int:
    from film_foundry.contracts.config_share import full_share_code, share_text, SOCIAL_LIMIT
    from film_foundry.core.atomic_io import atomic_write_bytes

    def emit(full: str, code: str | None) -> int:
        if args.save_ffc2:
            atomic_write_bytes(args.save_ffc2, full.encode("utf-8"))
        elif not code or len(code) > SOCIAL_LIMIT:
            raise ValueError("Over 400 characters. Use --save-ffc2 PATH to share the complete file.")
        else:
            print(code)
        return 0

    if args.share_action in ("shorten", "expand"):
        value = args.code_or_file.strip()
        if not value.startswith(("FFC2:", "FFS1:", "FFS2:")):
            with Path(value).open(encoding="utf-8-sig") as stream:
                value = stream.read(524289)
        if args.share_action == "expand" or (args.save_ffc2 and not args.stage):
            full = full_share_code(value)
            return emit(full, full)
        from film_foundry.app.preset_exchange import social_shares
        parts = social_shares(value, stages_only=bool(args.stage))
        stage = args.stage or "all"
        selected = next((part for part in parts if part.stage == stage), None)
        if selected is None:
            raise ValueError(f"No {stage} parameters in this recipe.")
        return emit(selected.full, selected.short)
    if args.share_action == "encode":
        json_file = getattr(args, "json_file", None)
        if json_file is not None:
            token = "".join(str(json_file).split()).lstrip("\ufeff")
            if token.startswith(CONFIG_SHARE_PREFIX) or token.startswith("FFC1:"):
                raise ValueError("that looks like a share code; use share-config decode")
            if getattr(args, "preset", None):
                raise ValueError("pass either a JSON file or --preset, not both")
            args.preset = str(json_file)
        args.command = "full"
        config = _apply_common_config(args)
        full = _workflow.encode_recipe_share(config)
        return emit(full, full if args.save_ffc2 or len(full) <= SOCIAL_LIMIT else share_text(full))
    if args.share_action == "decode":
        payload = decode_config_share(args.code)
        json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
        print()
        return 0
    raise ValueError(f"Unknown share-config action: {args.share_action}")


def _run_full(args: argparse.Namespace, config: DarkroomConfig) -> int:
    inputs = iter_images(args.input)
    if not inputs:
        raise FileNotFoundError(f"No supported images found in {args.input}")
    _ensure_batch_output_target(inputs, args.output, "Final image")
    flag, control = _cli_control(args)
    failures: list[tuple[Path, Exception]] = []
    completed = 0
    for item_index, input_path in enumerate(inputs):
        if _skip_remaining_after_cancel(
            flag,
            started=completed + len(failures) > 0,
            remaining=len(inputs) - item_index,
            operation="full",
        ):
            break
        output_path = _output_path_for(input_path, args.output, config.output.format)
        if _skip_complete_output(
            args,
            operation="full",
            output_path=output_path,
            kind="image",
        ):
            completed += 1
            continue
        try:
            _run_request(
                WorkflowRequest(
                    command="full",
                    input_path=input_path,
                    path_seed_offset=offset_for(input_path, getattr(args, 'path_seed_offsets', None)),
                    output_path=output_path,
                    config=numbered_photo_config(config,item_index+1),
                    scaled_override=bool(args.preview),
                    control=control,
                )
            )
            print(f"[full] {input_path} -> {output_path}")
            completed += 1
        except Exception as exc:
            failures.append((input_path, exc))
            print(f"[full:error] {input_path}: {exc}", file=sys.stderr)
            if _is_cancelled(exc):
                _note_cancelled_remainder("full", len(inputs) - item_index - 1)
                break
    _raise_batch_failures("full", completed, failures)
    return completed


def _run_develop(args: argparse.Namespace, config: DarkroomConfig) -> int:
    config.output.save_scanner_raw = not bool(args.no_scanner_raw)
    if args.scanner_raw_border is not None:
        config.output.scanner_raw_border_percent = args.scanner_raw_border
    if args.scanner_raw_border_min_px is not None:
        config.output.scanner_raw_border_min_px = args.scanner_raw_border_min_px
    if args.layer_pack:
        config.output.export_layer_pack = True
    if args.no_transparent_plate:
        config.output.export_transparent_plate = False
    if args.plate_set:
        config.output.export_plate_set = True
    if args.no_plate_set:
        config.output.export_plate_set = False

    inputs = iter_images(args.input)
    if not inputs:
        raise FileNotFoundError(f"No supported images found in {args.input}")
    _ensure_batch_output_target(inputs, args.negative_output, "Developed negative")
    _validate_cli_frame_identity(args, len(inputs))
    flag, control = _cli_control(args)
    failures: list[tuple[Path, Exception]] = []
    completed = 0
    for item_index, input_path in enumerate(inputs):
        if _skip_remaining_after_cancel(
            flag,
            started=completed + len(failures) > 0,
            remaining=len(inputs) - item_index,
            operation="develop",
        ):
            break
        planned = _planned_developed_path(
            input_path,
            args.negative_output,
            image_polarity=str(config.film.image_polarity),
        )
        if _skip_complete_output(
            args,
            operation="develop",
            output_path=planned,
            kind="developed",
        ):
            completed += 1
            continue
        try:
            long_edge = processing_long_edge(config, scaled_override=bool(args.preview))
            width, height = probe_image_dimensions(input_path)
            estimate = estimate_pipeline_memory(
                width,
                height,
                film_border=config.film_border,
                long_edge=long_edge,
                retain_development_stages=True,
                comfort_zone_megapixels=config.processing.comfort_zone_megapixels,
                decoder_reduced=(
                    resolve_execution_axes(
                        config,
                        scaled_override=bool(args.preview),
                    ).scaling_enabled
                    and input_path.suffix.lower() in {".jpg", ".jpeg"}
                ),
            )
            warn_outside_comfort_zone(estimate)
            enforce_memory_budget(
                estimate,
                config.processing.memory_budget_mb,
                config.processing.memory_budget_policy,
            )
            result = _run_request(
                WorkflowRequest(
                    command="develop",
                    input_path=input_path,
                    path_seed_offset=offset_for(input_path, getattr(args, 'path_seed_offsets', None)),
                    output_path=args.negative_output,
                    config=numbered_photo_config(config,item_index+1),
                    scaled_override=bool(args.preview),
                    control=control,
                    frame_identity=_frame_identity_for_cli_item(
                        args,
                        item_index=item_index,
                        item_count=len(inputs),
                    ),
                )
            )
            negative_path = result.output_path
            paths = result.extra.get("paths")
            if not isinstance(paths, dict):
                paths = {}
            print(f"[develop] {input_path} -> {negative_path}")
            if "scanner_raw_path" in paths:
                print(f"          scanner raw: {paths['scanner_raw_path']}")
            completed += 1
        except Exception as exc:
            failures.append((input_path, exc))
            print(f"[develop:error] {input_path}: {exc}", file=sys.stderr)
            if _is_cancelled(exc):
                _note_cancelled_remainder("develop", len(inputs) - item_index - 1)
                break
    _raise_batch_failures("develop", completed, failures)
    return completed


def _run_expose(args: argparse.Namespace, config: DarkroomConfig) -> int:
    inputs = iter_images(args.input)
    if not inputs:
        raise FileNotFoundError(f"No supported images found in {args.input}")
    _ensure_batch_output_target(inputs, args.latent_output, "Exposed latent")
    _validate_cli_frame_identity(args, len(inputs))
    flag, control = _cli_control(args)
    failures: list[tuple[Path, Exception]] = []
    completed = 0
    for item_index, input_path in enumerate(inputs):
        if _skip_remaining_after_cancel(
            flag,
            started=completed + len(failures) > 0,
            remaining=len(inputs) - item_index,
            operation="expose",
        ):
            break
        planned = _latent_path_for(input_path, args.latent_output)
        if _skip_complete_output(
            args,
            operation="expose",
            output_path=planned,
            kind="latent",
        ):
            completed += 1
            continue
        try:
            result = _run_request(
                WorkflowRequest(
                    command="expose",
                    input_path=input_path,
                    path_seed_offset=offset_for(input_path, getattr(args, 'path_seed_offsets', None)),
                    output_path=args.latent_output,
                    config=numbered_photo_config(config,item_index+1),
                    scaled_override=bool(args.preview),
                    control=control,
                    frame_identity=_frame_identity_for_cli_item(
                        args,
                        item_index=item_index,
                        item_count=len(inputs),
                    ),
                )
            )
            print(f"[expose] {input_path} -> {result.output_path}")
            completed += 1
        except Exception as exc:
            failures.append((input_path, exc))
            print(f"[expose:error] {input_path}: {exc}", file=sys.stderr)
            if _is_cancelled(exc):
                _note_cancelled_remainder("expose", len(inputs) - item_index - 1)
                break
    _raise_batch_failures("expose", completed, failures)
    return completed


def _run_develop_latent(args: argparse.Namespace, config: DarkroomConfig) -> int:
    config.output.save_scanner_raw = not bool(args.no_scanner_raw)
    if args.scanner_raw_border is not None:
        config.output.scanner_raw_border_percent = args.scanner_raw_border
    if args.scanner_raw_border_min_px is not None:
        config.output.scanner_raw_border_min_px = args.scanner_raw_border_min_px
    if args.layer_pack:
        config.output.export_layer_pack = True
    if args.no_transparent_plate:
        config.output.export_transparent_plate = False
    if args.plate_set:
        config.output.export_plate_set = True
    if args.no_plate_set:
        config.output.export_plate_set = False

    inputs = _iter_latent_files(args.input)
    if not inputs:
        raise FileNotFoundError(f"No latent archives found in {args.input}")
    _ensure_batch_output_target(inputs, args.negative_output, "Developed negative")
    _validate_cli_frame_identity(args, len(inputs))
    flag, control = _cli_control(args)
    failures: list[tuple[Path, Exception]] = []
    completed = 0
    for item_index, input_path in enumerate(inputs):
        if _skip_remaining_after_cancel(
            flag,
            started=completed + len(failures) > 0,
            remaining=len(inputs) - item_index,
            operation="develop_latent",
        ):
            break
        planned = _planned_developed_path(
            input_path,
            args.negative_output,
            image_polarity=str(config.film.image_polarity),
        )
        if bool(getattr(args, "resume", False)):
            complete = find_complete_latent_development(input_path, args.negative_output, planned)
            if complete is not None:
                print(f"[develop_latent:resume] skip complete {complete}")
                completed += 1
                continue
        try:
            result = _run_request(
                WorkflowRequest(
                    command="develop_latent",
                    input_path=input_path,
                    path_seed_offset=offset_for(input_path, getattr(args, 'path_seed_offsets', None)),
                    output_path=args.negative_output,
                    config=config,
                    scaled_override=bool(args.preview),
                    control=control,
                    frame_identity=_frame_identity_for_cli_item(
                        args,
                        item_index=item_index,
                        item_count=len(inputs),
                    ),
                )
            )
            negative_path = result.output_path
            paths = result.extra.get("paths")
            if not isinstance(paths, dict):
                paths = {}
            print(f"[develop_latent] {input_path} -> {negative_path}")
            if "scanner_raw_path" in paths:
                print(f"          scanner raw: {paths['scanner_raw_path']}")
            completed += 1
        except Exception as exc:
            failures.append((input_path, exc))
            print(f"[develop_latent:error] {input_path}: {exc}", file=sys.stderr)
            if _is_cancelled(exc):
                _note_cancelled_remainder("develop_latent", len(inputs) - item_index - 1)
                break
    _raise_batch_failures("develop_latent", completed, failures)
    return completed


def _run_scan(args: argparse.Namespace, config: DarkroomConfig) -> int:
    if args.scanner_raw_border is not None:
        config.output.scanner_raw_border_percent = args.scanner_raw_border
    if args.scanner_raw_border_min_px is not None:
        config.output.scanner_raw_border_min_px = args.scanner_raw_border_min_px

    negatives = _iter_negative_files(args.negative)
    if not negatives:
        raise FileNotFoundError(f"No developed .npz, scanner raw, or light-table raw found in {args.negative}")
    _ensure_batch_output_target(negatives, args.output, "Scanned image")
    flag, control = _cli_control(args)
    failures: list[tuple[Path, Exception]] = []
    completed = 0
    for item_index, negative_path in enumerate(negatives):
        if _skip_remaining_after_cancel(
            flag,
            started=completed + len(failures) > 0,
            remaining=len(negatives) - item_index,
            operation="scan",
        ):
            break
        output_path = _output_path_for(negative_path, args.output, config.output.format)
        if _skip_complete_output(
            args,
            operation="scan",
            output_path=output_path,
            kind="image",
        ):
            completed += 1
            continue
        try:
            scanned, scan_source, source_path = _scan_from_file(
                negative_path,
                config,
                control=control.before_export(),
                source_body_id=args.body_id,
            )
            control.report('scan', 'saving')
            sidecar = (
                final_positive_sidecar(
                        negative_path=negative_path,
                        scan_source=scan_source,
                        scan_source_path=source_path,
                        output_path=output_path,
                        config=config,
                        scanned=scanned,
                    )
                if config.save_sidecar
                else None
            )
            save_image_bundle(
                scanned.output_srgb,
                output_path,
                config.output,
                sidecar,
                protected_paths=(negative_path, source_path),
            )
            control.output_saved('scan')
            print(f"[scan:{scan_source}] {negative_path} -> {output_path}")
            completed += 1
        except Exception as exc:
            failures.append((negative_path, exc))
            print(f"[scan:error] {negative_path}: {exc}", file=sys.stderr)
            if _is_cancelled(exc):
                _note_cancelled_remainder("scan", len(negatives) - item_index - 1)
                break
    _raise_batch_failures("scan", completed, failures)
    return completed


def _raise_batch_failures(
    operation: str,
    completed: int,
    failures: list[tuple[Path, Exception]],
) -> None:
    """Raise after a batch if any item failed.

    Ordinary item failures continue later files. Cooperative cancel stops the
    loop so remaining files are not started. ``--resume`` may skip already
    complete outputs before a request starts.
    """
    if not failures:
        return
    first_path, first_error = failures[0]
    raise RuntimeError(
        f"{operation} batch completed {completed} item(s) with {len(failures)} failure(s); "
        f"first failure: {first_path}: {first_error}"
    )


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    parser = build_parser(master_command=argv[0] if argv else None)
    if argv and argv[0] not in {
        "full",
        "develop",
        "expose",
        "reexpose",
        "route",
        "material-replay",
        "material-info",
        "film-work",
        "material-batch",
        "film-process",
        "separations",
        "develop_latent",
        "scan",
        "share-config",
        "api",
        *_MASTER_COMMANDS,
        "-h",
        "--help",
        "--version",
    }:
        argv = ["full", *argv]
    args = parser.parse_args(argv)
    if args.command == "api":
        from film_foundry.app.api_cli import execute

        flag, control = _cli_control(args)
        restore_sigint = _install_sigint_cancel(flag)
        try:
            return execute(args, control)
        finally:
            restore_sigint()
    if args.command == "separations":
        from film_foundry.app.separations import export_separations, separation_config
        import secrets
        try:
            config = DarkroomConfig.from_json(args.preset) if args.preset else separation_config(DarkroomConfig())
            seed = args.seed if args.seed is not None else config.random_seed
            path = export_separations(args.output, args.sources, config, seed=secrets.randbits(63) if seed is None else seed,
                                      compensate=args.compensate, offsets=[args.red_offset, args.green_offset, args.blue_offset],
                                      gains=args.channel_ev)
            print(path)
            return 0
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    if args.command == 'film-process':
        from film_foundry.app.film_process_cli import execute
        try:return execute(args)
        except (OSError,ValueError,RuntimeError) as exc:
            print(f'Error: {exc}',file=sys.stderr);return 1
    if args.command == 'material-batch':
        from film_foundry.app.material_batch_cli import execute
        try:return execute(args)
        except (OSError,ValueError,RuntimeError) as exc:
            print(f'Error: {exc}',file=sys.stderr);return 1
    if args.command == 'film-work':
        from film_foundry.app.film_workspace_cli import execute
        try: return execute(args)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f'Error: {exc}', file=sys.stderr)
            return 1
    if args.command=='material-info':
        from film_foundry.app.material_capabilities import describe_family
        from film_foundry.app.material_families import load
        try:
            result=describe_family(args.family,state=load(args.state) if args.state else None,
                material=strict_json_load(args.material) if args.material else None,
                exposure_available=args.exposure_available)
            print(json.dumps(result,ensure_ascii=False,indent=2))
            return 0
        except (OSError,ValueError,TypeError) as exc:
            print(f'Error: {exc}',file=sys.stderr)
            return 1
    if args.command in ('material-replay','route'):
        from film_foundry.core.material_parallel import configure
        try:configure(backend=args.compute,threads=args.material_threads)
        except ValueError as exc:parser.error(str(exc))
    if args.command == "share-config":
        try:
            return _run_share_config(args)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    config = None if args.command=='material-replay' else _apply_common_config(args)
    if args.command not in ('scan','material-replay') and not args.command.startswith('movie-'):
        from film_foundry.app.incident_batch import prepare_incident_config
        config=prepare_incident_config(config,roll_id=getattr(args,"roll_id",None),source=args.input)
    _cli_cancel_flag(args)
    restore_sigint = _install_sigint_cancel(args.cancel_flag)

    try:
        if args.command == 'material-replay':
            from film_foundry.app.material_recipes import run_recipe_file
            _,control=_cli_control(args)
            paths=run_recipe_file(args.input,args.recipe,args.output,stop=args.stop,long_edge=args.work_long_edge,
                                  bit_depth=args.bit_depth,body_role=args.body_role,control=control)
            print('[material-replay] '+paths['output_path'])
            if paths['medium_path']:print('[material-replay:medium] '+paths['medium_path'])
            count=1
        elif args.command == 'route':
            if args.resume:
                raise ValueError('Resume a route from its saved state using --start latent/state, not --resume.')
            from film_foundry.app.material_route import run_material_route_file
            _,control=_cli_control(args)
            _,route_seed=_rng_and_resolved_seed_for_develop(args.input,config)
            paths=run_material_route_file(args.input,args.output,start=args.start,stop=args.stop,receiver=args.receiver,
                config=config,material_parameters=strict_json_load(args.material) if args.material else None,
                operations=strict_json_load(args.operations) if args.operations else (),
                relay=strict_json_load(args.relay) if args.relay else None,
                source_body_id=args.source_body_id,result_body_id=args.result_body_id,result_body_role=args.result_body_role,
                seed=route_seed,control=control)
            print('[route] '+str(paths['output_path']))
            if paths['medium_path']:print('[route:medium] '+str(paths['medium_path']))
            count=1
        elif args.command == 'reexpose':
            if args.resume:
                raise ValueError('Re-exposure is a new independent exposure; --resume is not supported.')
            from film_foundry.contracts.optical_cascade import OpticalRelay
            relay = strict_json_load(args.relay) if args.relay else {}
            relay = OpticalRelay.from_value(relay).as_dict()
            for argument, key in (('relay_mode', 'mode'), ('seconds', 'exposure_seconds'), ('relay_ev', 'exposure_ev'),
                                  ('light_rgb', 'illuminant_rgb'), ('filter_density_rgb', 'filter_density_rgb')):
                if getattr(args, argument) is not None:
                    relay[key] = getattr(args, argument)
            if args.output_size:
                relay['output_shape'] = list(reversed(args.output_size))
            _, control = _cli_control(args)
            _validate_cli_frame_identity(args, 1)
            result = _run_request(WorkflowRequest('reexpose', args.input, args.output, config,
                optical_relay=OpticalRelay.from_value(relay).as_dict(), source_body_id=args.body_id,
                frame_identity=_frame_identity_for_cli_item(args, item_index=0, item_count=1), control=control))
            print(f'[reexpose] {args.input} -> {result.output_path}')
            count = 1
        elif args.command.startswith('movie-'):
            if args.resume:
                raise ValueError('Material masters currently commit as complete new directories; --resume is not supported.')
            from film_foundry.app.movie_master import import_video_master, develop_movie_master, observe_master_frame
            _, control = _cli_control(args)
            if args.command == 'movie-expose':
                written = import_video_master(args.input,args.output,config,control=control)
            elif args.command == 'movie-develop':
                written = develop_movie_master(args.input,args.output,config,control=control)
            elif args.command == 'movie-export':
                from film_foundry.app.movie_zip import export_master_zip
                written = export_master_zip(args.input,args.output,control=control)
            else:
                from film_foundry.core.io_utils import save_image
                control.check_cancel()
                scanned = observe_master_frame(args.input,args.frame,config)
                control.check_cancel()
                written = save_image(scanned.output_srgb,args.output,config.output,apply_orientation=True)
            print(f'Material master: {written}')
            count = 1
        elif args.command == "full":
            count = _run_full(args, config)
        elif args.command == "develop":
            count = _run_develop(args, config)
        elif args.command == "expose":
            count = _run_expose(args, config)
        elif args.command == "develop_latent":
            count = _run_develop_latent(args, config)
        elif args.command == "scan":
            count = _run_scan(args, config)
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2
    except WorkflowCancelled:
        print('[cancel] material master not committed.',file=sys.stderr)
        return 130
    except KeyboardInterrupt:
        print("[cancel] interrupted.", file=sys.stderr)
        return 130
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        restore_sigint()

    print(f"Done. Processed {count} item(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
