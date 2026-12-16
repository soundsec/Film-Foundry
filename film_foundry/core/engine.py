"""单张画面的形成入口。

形成顺序在本文件的 `_develop_silver_halide_pipeline`。
观察快照和片基衔接在 `optical_observation.py`，扫描编排在 `scan_runtime.py`，
介质落盘在 `medium_export.py`。这三处的公开名字仍从这里再导出。
材料与观察的阶段边界见公开文档《统一胶片冲洗模型》。
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path

from film_foundry.core.source_image import load_formation_image
from .computation_control import checkpoint
from .formation_observer import begin_exposure, observe_tile_rows
import numpy as np

from film_foundry.core.accidents import (
    EXPOSURE_OCCLUSION_AMOUNT_FIELDS,
    LIGHT_LEAK_CONFIG_TEMPLATE_KEYS,
    LIGHT_LEAK_ENTRY_SIDE_KEYS,
    LIGHT_LEAK_MIX_KEYS,
    LIGHT_LEAK_PLACEMENT_KEYS,
    LIGHT_LEAK_SECONDARY_TEMPLATE_KEYS,
    apply_density_accident_components,
    apply_exposure_occlusion_to_linear,
    apply_light_leak_to_exposure,
    compose_density_accident_master,
    resolved_light_leak_template,
    resolve_light_leak_pattern,
    sample_light_leak_pattern,
    uneven_development_rate_field,
)
from film_foundry.core.atomic_io import atomic_path_set, atomic_savez, atomic_write_json
from film_foundry.core.color import linear_to_srgb, luminance, srgb_to_linear
from film_foundry.core.density_grain import apply_density_grain
from film_foundry.core.development import build_effective_development
from film_foundry.core.development_adjacency import (
    build_development_adjacency_field,
)
from film_foundry.core.dir_interimage import build_dir_material_response_field
from film_foundry.core.emulsion_spread import (
    COMPACT_EMULSION_HIGHLIGHT_SPREAD_PLAN,
    emulsion_highlight_spread_field,
)
from film_foundry.core.film_border import (
    apply_edge_imprint_to_linear,
    validate_film_border_config,
)
from film_foundry.core.incident_identity import incident_rng
from film_foundry.core.halation import apply_halation, halation_return_field, rear_filter_path
from film_foundry.core.implementation_plan import resolve_implementation_plan
from film_foundry.core.material_geometry import project_formation_config, resolve_material_geometry
from film_foundry.contracts.spectral_exposure import SpectralExposureProfile
from film_foundry.contracts.material_snapshot import MaterialSnapshot
from film_foundry.contracts.process_mechanisms import process_control_trace
from film_foundry.core.process_couplings import describe_process_couplings
from film_foundry.core.grain_optics import project_layer_grain, project_bath_dye_grain
from film_foundry.core.derived_cache import pseudoinverse_3x3
from film_foundry.contracts.data_kernel import MATERIAL_SNAPSHOT_MODEL
from film_foundry.contracts.data_kernel import SMITS_EXPOSURE_MODEL_ID
from film_foundry.core.spectral_exposure import exposure_sensitivity_matrix
from film_foundry.contracts.spectral_optics import (
    SpectralMaterialProfile, SPECTRAL_POST_PROCESS_MODEL, SPECTRAL_POST_PROCESS_ARRAY_KEY,
)
from film_foundry.core.spectral_optics import SpectralMedium, spectral_observation_density
from film_foundry.core.film_process.bath_dyes import spectral_sources
from film_foundry.core.spectral_grain import (
    SPECTRAL_GRAIN_MODEL,
    apply_spectral_silver_grain,
    conserve_spectral_grain_totals,
)
from film_foundry.core.io_utils import probe_image_dimensions, save_image
from film_foundry.core.light_piping import (
    LIGHT_PIPING_EDGE_MODES,
    REDUCED_LIGHT_PIPING_PLAN,
    light_piping_exposure_field,
)
from film_foundry.core.electronic_negative import (
    export_layer_pack,
    export_plate_set,
    export_transparent_plate_set,
    save_linear_rgb_tiff,
    scanner_raw_export_border_width,
    scanner_raw_with_reference_border,
    scanner_raw_with_clear_border,
)
from film_foundry.core.execution import (
    processing_long_edge,
    resolve_execution_axes,
    resolve_execution_mode,
    uses_reduced_implementation,
)
from film_foundry.core.execution_topology import reference_execution_enabled
from film_foundry.core.film_process.integration import (
    _exposure_material,
    develop_bw_negative_reduced,
    develop_bw_reversal_reduced,
    develop_color_negative_reduced,
    develop_color_reversal_reduced,
    freeze_material_latent_state,
    shape_positive_dye_chroma,
)
from film_foundry.core.film_process.model import FilmProcessState
from film_foundry.core.material_latent_grid import MaterialLatentSource
from film_foundry.core.film_process.recipe import (
    process_program_payload,
    program_from_develop_recipe,
    resolve_program_key,
)
from film_foundry.core.media import (
    config_medium_process,
    developed_medium_contract,
    nominal_medium_contract,
    is_monochrome_material,
    is_monochrome_process,
)
from film_foundry.core.media_registry import get_develop_pipeline, get_scan_pipeline, install_default_media_pipelines
from film_foundry.core.runtime_validate import (
    _resolved_process_program_key,
    _uses_reduced_bw_negative,
    _uses_reduced_bw_reversal,
    _uses_reduced_color_negative,
    _uses_reduced_color_reversal,
    _validate_developed_medium_arrays,
    _validate_developed_medium_state,
    _validate_develop_runtime,
    _validate_numeric_config_group,
    _validate_output_runtime,
    _validate_rgb_image_array,
    _validate_scan_runtime,
)
from film_foundry.core.mtf import apply_emulsion_mtf
from film_foundry.core.preview import (
    negative_visual_preview,
    optical_density_visual_preview,
    resize_to_long_edge,
)
from film_foundry.core.resource_planning import (
    enforce_memory_budget,
    estimate_pipeline_memory,
    exact_material_tiling_required,
    warn_outside_comfort_zone,
)
from film_foundry.core.runtime_resources import configure_native_thread_limit
from film_foundry.core.spatial_fields import (
    LAZY_LAYER_EXPOSURE_FIELD_TYPES,
    LayerExposureAdditionField,
    StepDevelopmentRateField,
    combine_layer_exposure_addition_fields,
)
from film_foundry.core.silver_grain import (
    SilverGrainPlan,
    apply_metallic_silver_grain,
)
from film_foundry.core.provenance import (
    apply_scanner_raw_border_watermark,
    payload_with_config,
    provenance_npz_array,
    provenance_payload,
)
from film_foundry.core.scanner import (
    apply_scan_normalization_range,
    balance_negative_base,
    capture_optical_density,
    estimate_negative_base_transmittance,
    invert_negative_image,
    negative_scanner_compensation_matrix,
    negative_total_density_rgb,
    normalize_scan_rgb,
    reconstruct_negative_channels,
    render_negative_image,
    render_positive_scan,
    render_positive_transparency_scan,
    render_transparency_image,
    scan_negative_raw,
    scanner_raw_to_positive_rgb,
    scan_normalization_range,
    transmission_illuminant_rgb,
)
from film_foundry.core.sensitometry import exposure_to_density
from film_foundry.core.sidecar import (
    developed_negative_sidecar,
    final_positive_sidecar,
    layer_pack_metadata,
    scanner_raw_sidecar,
    transmission_raw_source_kind,
)
from film_foundry.core.states import (
    DevelopedNegative,
    ScannedPositive,
    ScanOutput,
    developed_medium_metadata,
)
from film_foundry.core.subtractive import density_to_positive_rgb
from film_foundry.model.config import DarkroomConfig, MONO_LEGACY_EXPOSURE, portable_film_parameters


_RETAIN_FORMATION_LAYER_MASTERS: ContextVar[bool] = ContextVar(
    "film_foundry_retain_formation_layer_masters",
    default=True,
)


# 介质文件名定义在 medium_export，这里只再导出。
from film_foundry.core.medium_export import (
    NEGATIVE_MATERIAL_DIR_NAME,
    NEGATIVE_SUFFIX,
    POSITIVE_MATERIAL_DIR_NAME,
    POSITIVE_SUFFIX,
)



def seed_from_path(path: str | Path, base_seed: int = 0) -> int:
    """由文件路径派生稳定 seed：同图可复现，不同图不共用颗粒纹理。"""
    payload = str(Path(path)).encode("utf-8")
    digest = hashlib.blake2b(payload, digest_size=8).digest()
    return (int.from_bytes(digest, "little") + int(base_seed)) % (2**32)


def _rng_for_input(input_path: str | Path | None, config: DarkroomConfig) -> tuple[np.random.Generator, int | None]:
    strategy = str(config.seed_strategy).lower()
    if strategy == "fixed":
        seed = 0 if config.random_seed is None else int(config.random_seed)
        return np.random.default_rng(seed), seed
    if strategy == "path" and input_path is not None:
        seed = seed_from_path(input_path, 0 if config.random_seed is None else int(config.random_seed))
        return np.random.default_rng(seed), seed
    # Random remains different for every run, but material/accident fields
    # must still be auditable afterwards.  Persist the concrete entropy that
    # seeded this run instead of saving an irreproducible null marker.
    seed = int(np.random.SeedSequence().generate_state(1, dtype=np.uint32)[0])
    return np.random.default_rng(seed), seed


def _density_preview(density_cmy: np.ndarray, config: DarkroomConfig) -> np.ndarray:
    d_min = np.asarray(config.film.density_min, dtype=np.float32)
    d_max = np.asarray(config.film.density_max, dtype=np.float32)
    return np.clip((density_cmy - d_min) / np.maximum(d_max - d_min, 1e-6), 0.0, 1.0)


def _rgb_density_preview(density_rgb: np.ndarray) -> np.ndarray:
    return np.clip(np.asarray(density_rgb, dtype=np.float32) / 3.0, 0.0, 1.0)


def _scale_dye_selectivity(matrix, selectivity: float):
    """调节染料吸收矩阵的选择性，而不是在最终 RGB 上直接拉饱和。"""
    selectivity = max(0.0, float(selectivity))
    rows = []
    for row in matrix:
        neutral = sum(float(v) for v in row) / 3.0
        rows.append(tuple(max(0.0, neutral + (float(v) - neutral) * selectivity) for v in row))
    return tuple(rows)


def _apply_look_strength(config: DarkroomConfig) -> None:
    """把一个总控强度映射到明确物理参数，避免直接 RGB 混合。"""
    look = config.look
    strength = float(look.look_strength)
    if abs(strength - 1.0) >= 1e-6:
        config.film.halation_strength *= strength
        config.film.granularity_sigma = tuple(float(v) * strength for v in config.film.granularity_sigma)
        config.film.silver_grain_strength *= strength
        gamma_gain = 1.0 + (strength - 1.0) * 0.35
        config.film.hd_gamma = tuple(float(v) * gamma_gain for v in config.film.hd_gamma)

    config.film.hd_gamma = tuple(float(v) * float(look.negative_contrast) for v in config.film.hd_gamma)
    config.film.dye_absorption_matrix = _scale_dye_selectivity(
        config.film.dye_absorption_matrix,
        float(look.saturation_multiplier),
    )
    config.film.halation_strength *= float(look.halation_multiplier)
    sensitivity = float(np.clip(look.halation_sensitivity, -1.0, 1.0))
    config.film.halation_threshold = float(np.clip(config.film.halation_threshold - 0.22 * sensitivity, 0.05, 1.25))
    config.film.granularity_sigma = tuple(
        float(v) * float(look.grain_multiplier) for v in config.film.granularity_sigma
    )
    config.film.grain_density_correlation_radius *= max(float(look.grain_size_multiplier), 0.05)
    config.film.silver_grain_strength *= float(look.grain_multiplier)
    config.film.silver_grain_radius *= max(float(look.grain_size_multiplier), 0.05)

    if look.emulsion_mtf_strength is not None:
        config.film.emulsion_mtf_strength = float(look.emulsion_mtf_strength)
    if look.digital_artifact_suppression is not None:
        config.film.digital_artifact_suppression = float(look.digital_artifact_suppression)
    if look.halation_edge_compensation is not None:
        config.film.halation_gradient_suppression = float(look.halation_edge_compensation)


def _force_bw_negative(config: DarkroomConfig, *, include_scanner: bool = False) -> None:
    # Material normalization is part of development. Scanner neutralization is
    # opt-in and is only requested after a monochrome final medium is observed.
    """黑白负片模式：把三层参数同步成单一银盐密度响应，避免彩色染料色偏。"""
    if any("preloaded_dyes" in row for row in (config.film.coating_stack or {}).get("layers", ())):
        # A silver developer does not redefine the camera response or the stock's dye colours.
        return
    program_key = str(config.chemistry.program_key).strip().lower()
    legacy_bw_mode = program_key in {"", "auto"} and is_monochrome_process(config)
    material_is_mono = is_monochrome_material(config)
    if not material_is_mono and not legacy_bw_mode:
        return
    # Neutral silver density and incident-light sensitivity are independent.
    if not material_is_mono or (config.film.monochrome_exposure_model == MONO_LEGACY_EXPOSURE
                                and config.film.spectral_exposure_profile is None):
        lum = (0.2126, 0.7152, 0.0722)
        config.film.layer_sensitivity_matrix = (lum, lum, lum)
    config.film.dye_absorption_matrix = (
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    )
    config.film.hd_gamma = tuple([float(np.mean(config.film.hd_gamma))] * 3)
    config.film.density_min = tuple([float(np.mean(config.film.density_min))] * 3)
    config.film.density_max = tuple([float(np.mean(config.film.density_max))] * 3)
    config.film.log_exposure_toe = tuple([float(np.mean(config.film.log_exposure_toe))] * 3)
    config.film.log_exposure_shoulder = tuple([float(np.mean(config.film.log_exposure_shoulder))] * 3)
    config.film.granularity_sigma = tuple([float(np.mean(config.film.granularity_sigma))] * 3)
    if (material_is_mono and config.film.base_density_role is None
            and tuple(config.film.film_base_density_rgb) != tuple(config.film.clear_support_density_rgb)):
        config.film.film_base_density_rgb = tuple([float(np.mean(config.film.film_base_density_rgb))] * 3)
    if not include_scanner:
        return
    config.scanner.print_reference_density = tuple([float(np.mean(config.scanner.print_reference_density))] * 3)
    config.scanner.scanner_light_color = (1.0, 1.0, 1.0)
    config.scanner.scanner_response_matrix = (
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    )
    config.scanner.negative_channel_matrix = (
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    )
    config.scanner.negative_channel_gamma = (1.0, 1.0, 1.0)
    config.scanner.negative_channel_compensation_enabled = False
    config.scanner.print_color_shift = (0.0, 0.0, 0.0)
    config.scanner.print_color_bias = (1.0, 1.0, 1.0)
    config.scanner.highlight_color_bias = (1.0, 1.0, 1.0)
    config.scanner.color_curve_rgb = None
    config.scanner.tone_curve = None
    config.scanner.device_response_rgb = None
    config.scanner.scan_normalize_mode = "luma"


def _density_is_monochrome(density: np.ndarray, tolerance: float = 1e-5) -> bool:
    """识别由黑白负片流程保存的三通道等值密度母版。"""
    density = np.asarray(density, dtype=np.float32)
    if density.ndim != 3 or density.shape[-1] != 3:
        return False
    rg = float(np.max(np.abs(density[..., 0] - density[..., 1])))
    rb = float(np.max(np.abs(density[..., 0] - density[..., 2])))
    return max(rg, rb) <= float(tolerance)


def _developed_medium_is_monochrome(medium: DevelopedNegative) -> bool:
    """Use the final-medium contract, with a legacy layer-data fallback."""
    color_system = str(getattr(medium, "color_system", "")).strip().lower()
    if medium.base_type in {"tinted_support", "integral_mask", "orange_mask"}:
        return False
    if color_system in {"silver_bw", "silver_on_color_material", "monochrome"}:
        # Earlier archives could label a chromatic, mask-free support as clear.
        optics = _final_medium_observation_payload(medium) or {}
        support = optics.get("clear_support_density_rgb")
        if support is not None and np.shape(support) == (3,) and max(support) != min(support):
            return False
        return True
    if color_system in {
        "color_negative_dye",
        "positive_dye",
        "image_dye",
        "color_coupler",
    }:
        return False
    if medium.layer_masters_available:
        return _density_is_monochrome(medium.density_grain)
    if medium.optical_density_rgb is not None:
        return _density_is_monochrome(medium.optical_density_rgb)
    return False


def _legacy_final_medium_contract(
    density: np.ndarray,
    config: DarkroomConfig,
    medium_contract: dict[str, object],
) -> dict[str, object]:
    """Describe current density output through the new final-medium contract."""
    density = np.asarray(density, dtype=np.float32)
    if density.ndim != 3 or density.shape[-1] != 3:
        raise ValueError(f"legacy density must have HxWx3 shape, got {density.shape}")
    # This adapter represents an already-collapsed dye-density master. Building
    # zero-valued silver and halide images solely to ask for their contract used
    # to allocate multiple full frames. The contract is configuration-derived;
    # only the dye-presence boolean needs to inspect pixels.
    payload: dict[str, object] = {
        "material_key": str(config.film.name),
        "process_key": str(medium_contract["medium_process"]),
        "image_polarity": str(medium_contract["image_polarity"]),
        "view_mode": "transmissive",
        "compatible_interpreters": [
            str(value) for value in medium_contract["compatible_interpreters"]
        ],
        "components": {
            "metallic_silver": False,
            "dye": bool(float(np.max(density)) > 1e-6),
            "residual_halide": False,
            "bleached_halide": False,
            "auxiliary_remaining": 0.0,
        },
        "optical_observation": {
            "dye_absorption_matrix": [
                [float(value) for value in row]
                for row in config.film.dye_absorption_matrix
            ],
            "base_dye_interaction_strength": float(
                config.film.base_dye_interaction_strength
            ),
            "base_dye_interaction_matrix": [
                [float(value) for value in row]
                for row in config.film.base_dye_interaction_matrix
            ],
            "silver_density_per_layer": [0.0, 0.0, 0.0],
            "residual_halide_density_per_layer": [0.0, 0.0, 0.0],
            "retained_halide_density_rgb": [0.62, 0.82, 1.0],
            "base_density_rgb": [
                float(value) for value in config.film.film_base_density_rgb
            ],
            "auxiliary_density_rgb": [0.0, 0.0, 0.0],
            "auxiliary_remaining": 0.0,
        },
    }
    payload["representation"] = "legacy_density_adapter"
    observation = payload["optical_observation"]
    if isinstance(observation, dict):
        observation["density_min"] = [float(value) for value in config.film.density_min]
        observation["density_max"] = [float(value) for value in config.film.density_max]
        observation["color_process"] = str(config.film.color_process)
    payload["process_program"] = process_program_payload(
        program_from_develop_recipe(
            config.chemistry,
            mode=config.mode,
            material_process=config_medium_process(config),
        )
    )
    return payload


# 观察快照、解释器对齐和片基参考。扫描通过这些名字回调。
from film_foundry.core.optical_observation import (
    _align_interpreter_to_medium,
    _apply_final_medium_observation,
    _clear_base_optical_density_rgb,
    _clear_base_scanner_sample,
    _config_for_developed_medium_export,
    _config_from_developed_medium_identity,
    _final_medium_observation_payload,
    _medium_optical_density_rgb,
    _optical_density_with_optional_reference_border,
    _resolve_scan_interpretation_config,
    _validate_interpreter_compatibility,
    _with_scan_interpretation,
    apply_optical_observation_snapshot,
)


def _runtime_config(config: DarkroomConfig | None, prepared: bool = False) -> DarkroomConfig:
    # Prepared configurations are already private runtime snapshots. Returning
    # them directly avoids a second deepcopy at every registry dispatch while
    # preserving isolation for all public entry points.
    if prepared and config is not None:
        runtime = config
    else:
        runtime = copy.deepcopy(config or DarkroomConfig())
    if not prepared:
        runtime.film = runtime.formation_film()
        from film_foundry.contracts.process_events import validate_process_response
        runtime.film.process_response=validate_process_response(runtime.film.process_response)
        from film_foundry.contracts.carbon_backing import validate_carbon_backing
        runtime.film.carbon_backing=validate_carbon_backing(runtime.film.carbon_backing)
        from film_foundry.contracts.emulsion_integrity import validate_emulsion_integrity
        runtime.film.emulsion_integrity=validate_emulsion_integrity(runtime.film.emulsion_integrity)
        if runtime.process_control_mode not in ('normal','expected','principle'):
            raise ValueError('Unknown process_control_mode')
        if runtime.process_control_mode=='principle':
            from film_foundry.core.process_controls import condition_driven_config
            runtime=condition_driven_config(runtime)
        from film_foundry.contracts.effect_intent import validate_effect_intent
        intent=validate_effect_intent(runtime.chemistry.effect_intent)
        if intent is not None:
            for key in intent['amounts']:setattr(runtime.chemistry,key,0.)
        _force_bw_negative(runtime)
        _apply_look_strength(runtime)
    if str(runtime.scanner.interpretation_mode or "auto").strip().lower() in {
        "",
        "auto",
    }:
        legacy_positive = (
            str(runtime.scanner.interpreter_key).strip().lower()
            == "positive_transparency_scan"
        )
        runtime.scanner.remove_base_mask = not legacy_positive
        runtime.scanner.invert_transmission = not legacy_positive
    configure_native_thread_limit(runtime.processing.native_thread_limit)
    return runtime




def _clip01(value: float) -> float:
    return float(np.clip(float(value), 0.0, 1.0))


def _color_program_representation(*, material_is_mono: bool, positive: bool) -> str:
    if positive:
        return (
            "reduced_bw_material_color_reversal_pool_v1"
            if material_is_mono
            else "reduced_color_reversal_pool_v1"
        )
    return (
        "reduced_bw_material_color_coupler_pool_v1"
        if material_is_mono
        else "reduced_color_coupler_pool_v1"
    )


def _bw_material_color_program_cross_process() -> dict[str, object]:
    return {
        "material_color_system": "silver_bw",
        "program_color_system": "color_coupler",
        "dye_formed": False,
    }



def _attach_reduced_process_contract(
    payload: dict[str, object],
    process_result,
    representation: str,
    effective_development=None,
    compatibility=None,
    process_totals: dict[str, float] | None = None,
) -> None:
    material_contract = process_result.final_medium.contract()
    payload["representation"] = representation
    payload["components"] = material_contract["components"]
    payload["material_pool_optical_observation"] = material_contract["optical_observation"]
    payload["pool_totals"] = (
        dict(process_totals)
        if process_totals is not None
        else process_result.state.totals()
    )
    payload["process_trace"] = [
        {
            "label": report.label,
            **({"bath_dye_product": report.bath_dye_product} if report.bath_dye_product is not None else {}),
            "action": report.action,
            **({"material_response": report.material_response} if report.material_response is not None else {}),
            **({"pool_changes": report.pool_changes} if report.pool_changes is not None else {}),
            **({"fixer_balance": report.fixer_balance} if report.fixer_balance is not None else {}),
            **({"reversal_transfer": report.reversal_transfer} if report.reversal_transfer is not None else {}),
            "reacted_amount": float(report.reacted_amount),
            **({"reacted_amount_unit": "dissolved_silver_equivalents_washed_out"}
               if report.action == "wash_pore_liquor" else {}),
            **({"reacted_amount_unit": "normalized_coupler_amount"}
               if "colored_coupler_bleached" in (report.pool_changes or {}) else
               {"reacted_amount_unit": "whole_film_fraction"} if report.action == "remove_auxiliary" or
               (report.action == "bleach_mask_dye" and "masking_coupler_remaining" in (report.pool_changes or {})) else {}),
            "strength": float(report.strength),
            "developability_gamma": float(report.developability_gamma),
            "highlight_compensation": float(report.highlight_compensation),
            "dye_destruction_basis": str(report.dye_destruction_basis),
        }
        for report in process_result.trace
    ]
    if effective_development is not None:
        payload["effective_development"] = asdict(effective_development)
    if compatibility is not None:
        payload["compatibility_profile"] = asdict(compatibility)
        if compatibility.dye_records is None:
            payload["compatibility_profile"].pop("dye_records")
        if compatibility.reaction_profile is None:
            payload["compatibility_profile"].pop("reaction_profile", None)


def _apply_process_variation(config: DarkroomConfig, rng: np.random.Generator) -> dict[str, object]:
    strength = _clip01(getattr(config.chemistry, "process_variation", 0.0))
    if strength <= 0.0:
        return {"strength": 0.0, "applied": False}

    chem = config.chemistry
    rng = incident_rng(chem,rng,"process_variation")

    time_factor = float(np.clip(1.0 + rng.normal(0.0, 0.035 * strength), 0.75, 1.35))
    concentration_factor = float(np.clip(1.0 + rng.normal(0.0, 0.030 * strength), 0.80, 1.25))
    agitation_factor = float(np.clip(1.0 + rng.normal(0.0, 0.080 * strength), 0.65, 1.45))
    temperature_delta = float(np.clip(rng.normal(0.0, 0.55 * strength), -2.5, 2.5))
    exhaustion_delta = float(np.clip(rng.normal(0.0, 0.025 * strength), -0.08, 0.10))
    fixer_delta = float(np.clip(rng.normal(0.0, 0.018 * strength), -0.06, 0.08))
    # Accident controls are explicit tendencies, not hidden side effects of a
    # general bath-variation slider.  Preserve exact zero so process variation
    # cannot unpredictably allocate stain/uneven spatial fields; once enabled,
    # apply bounded multiplicative drift around the declared tendency.
    stain_relative_delta = float(
        np.clip(rng.normal(0.0, 0.12 * strength), -0.40, 0.50)
    )
    uneven_relative_delta = float(
        np.clip(rng.normal(0.0, 0.16 * strength), -0.45, 0.60)
    )
    original_reticulation = _clip01(float(chem.reticulation_strength))
    reticulation_relative_delta = (
        float(np.clip(rng.normal(0.0, 0.10 * strength), -0.35, 0.45))
        if original_reticulation > 0.0
        else 0.0
    )
    original_dye_damage = _clip01(float(chem.dye_damage_strength))
    dye_damage_relative_delta = (
        float(np.clip(rng.normal(0.0, 0.10 * strength), -0.35, 0.45))
        if original_dye_damage > 0.0
        else 0.0
    )
    occlusion_originals = {
        key: _clip01(float(getattr(chem, key)))
        for key in EXPOSURE_OCCLUSION_AMOUNT_FIELDS
    }
    occlusion_relative_deltas = {
        key: (
            float(np.clip(rng.normal(0.0, 0.10 * strength), -0.35, 0.45))
            # Identified gate obstructions belong to capture, not bath
            # variation. Preserve their on/off dose and geometry exactly.
            if original > 0.0 and chem.incident_identity_seed is None
            else 0.0
        )
        for key, original in occlusion_originals.items()
    }

    chem.time_min = float(np.clip(float(chem.time_min) * time_factor, 0.01, 240.0))
    chem.temperature_c = float(np.clip(float(chem.temperature_c) + temperature_delta, 0.0, 100.0))
    chem.concentration = float(np.clip(float(chem.concentration) * concentration_factor, 0.01, 10.0))
    chem.agitation = float(np.clip(float(chem.agitation) * agitation_factor, 0.0, 10.0))
    chem.developer_exhaustion = _clip01(float(chem.developer_exhaustion) + exhaustion_delta)
    chem.fixer_exhaustion = _clip01(float(chem.fixer_exhaustion) + fixer_delta)
    original_stain = _clip01(float(chem.chemical_stain))
    original_uneven = _clip01(float(chem.uneven_development))
    chem.chemical_stain = _clip01(
        original_stain * (1.0 + stain_relative_delta)
    )
    chem.uneven_development = _clip01(
        original_uneven * (1.0 + uneven_relative_delta)
    )
    chem.reticulation_strength = _clip01(
        original_reticulation * (1.0 + reticulation_relative_delta)
    )
    chem.dye_damage_strength = _clip01(
        original_dye_damage * (1.0 + dye_damage_relative_delta)
    )
    for key, original in occlusion_originals.items():
        setattr(
            chem,
            key,
            _clip01(original * (1.0 + occlusion_relative_deltas[key])),
        )
    stain_delta = float(chem.chemical_stain - original_stain)
    uneven_delta = float(chem.uneven_development - original_uneven)
    reticulation_delta = float(
        chem.reticulation_strength - original_reticulation
    )
    dye_damage_delta = float(chem.dye_damage_strength - original_dye_damage)

    return {
        "strength": strength,
        "applied": True,
        "time_factor": time_factor,
        "temperature_delta": temperature_delta,
        "concentration_factor": concentration_factor,
        "agitation_factor": agitation_factor,
        "developer_exhaustion_delta": exhaustion_delta,
        "fixer_exhaustion_delta": fixer_delta,
        "chemical_stain_delta": stain_delta,
        "uneven_development_delta": uneven_delta,
        "reticulation_strength_delta": reticulation_delta,
        "dye_damage_strength_delta": dye_damage_delta,
        "chemical_stain_relative_delta": stain_relative_delta,
        "uneven_development_relative_delta": uneven_relative_delta,
        "reticulation_strength_relative_delta": reticulation_relative_delta,
        "dye_damage_strength_relative_delta": dye_damage_relative_delta,
        **{
            f"{key}_delta": float(getattr(chem, key) - occlusion_originals[key])
            for key in EXPOSURE_OCCLUSION_AMOUNT_FIELDS
        },
        **{
            f"{key}_relative_delta": occlusion_relative_deltas[key]
            for key in EXPOSURE_OCCLUSION_AMOUNT_FIELDS
        },
    }



def _processing_work_long_edge(config: DarkroomConfig, module_name: str) -> int | None:
    """Resolve internal work size for low-frequency or stochastic modules."""
    quality = str(config.processing.quality_mode).strip().lower()
    configured = getattr(config.processing, f"{module_name}_work_long_edge", None)
    if configured is not None:
        edge: int | None = int(configured)
    elif quality in {"high", "full", "native"}:
        edge = None
    elif quality in {"draft", "preview"}:
        edge = 768
    else:
        edge = 1800

    if edge is not None and edge <= 0:
        edge = None
    if uses_reduced_implementation(config):
        # Reduced execution must remain reduced even when the internal detail
        # tier is ``high``.  Previously the early native return delegated this
        # cap to individual modules, which made the resolved plan misleading
        # and caused explicit smaller overrides to be ignored.  Keeping the
        # cap here makes one authoritative plan without changing the existing
        # 1600 px reduced-mode result.
        edge = 1600 if edge is None else min(edge, 1600)
    return edge


def _adjacency_work_long_edge(config: DarkroomConfig) -> int:
    """Resolve the bounded global grid for reduced adjacency kinetics."""
    configured = config.processing.adjacency_work_long_edge
    if configured is not None:
        edge = int(configured)
    else:
        quality = str(config.processing.quality_mode).strip().lower()
        if quality in {"draft", "preview"}:
            edge = 768
        elif quality in {"high", "full", "native"}:
            edge = 3200
        else:
            edge = 1800
    if uses_reduced_implementation(config):
        edge = min(edge, 1200)
    return max(1, edge)


def _dir_work_long_edge(config: DarkroomConfig) -> int:
    """Resolve the bounded global grid for reduced layer DIR kinetics."""
    configured = config.processing.dir_work_long_edge
    if configured is not None:
        edge = int(configured)
    else:
        quality = str(config.processing.quality_mode).strip().lower()
        if quality in {"draft", "preview"}:
            edge = 640
        elif quality in {"high", "full", "native"}:
            edge = 1800
        else:
            edge = 1400
    if uses_reduced_implementation(config):
        edge = min(edge, 900)
    return max(1, edge)


def _emulsion_spread_work_long_edge(config: DarkroomConfig) -> int:
    """Resolve the bounded optical-propagation grid for compact spread."""
    configured = config.processing.emulsion_spread_work_long_edge
    if configured is not None:
        edge = int(configured)
    else:
        quality = str(config.processing.quality_mode).strip().lower()
        if quality in {"draft", "preview"}:
            edge = 1024
        elif quality in {"high", "full", "native"}:
            edge = 3200
        else:
            edge = 2200
    if uses_reduced_implementation(config):
        edge = min(edge, 1400)
    return max(1, edge)


def _material_pool_tile_rows(
    config: DarkroomConfig,
    image: np.ndarray,
) -> int | None:
    """Resolve exact row tiling for large pointwise material transitions."""
    from film_foundry.contracts.bath_solution import has_finite_fixer
    if has_finite_fixer(config.chemistry):
        return None  # All regions draw on the same working solution.
    configured_rows = int(config.processing.material_tile_rows)
    if configured_rows <= 0:
        return None
    height, width = image.shape[:2]
    layer_factor = 1.
    if config.film.ordered_coatings:
        from .film_process.coatings import emulsions
        layer_factor = max(1., len(emulsions(config.film)) / (1 if is_monochrome_material(config) else 3))
    if not exact_material_tiling_required(
        width,
        height,
        threshold_megapixels=float(config.processing.material_tile_threshold_megapixels) / layer_factor,
        memory_budget_mb=(None if config.processing.memory_budget_mb is None else config.processing.memory_budget_mb / layer_factor),
    ):
        return None
    # Keep a tile near two megapixels even for unusually wide panoramas.
    rows_for_two_megapixels = max(1, int(2_000_000 / max(width, 1)))
    return max(1, min(int(min(configured_rows, rows_for_two_megapixels) / layer_factor), height))


def _merge_reduced_audit_payload(
    aggregate: dict[str, object] | None,
    tile: dict[str, object],
) -> dict[str, object]:
    """Merge pointwise tile audit data without retaining material-pool arrays."""
    if aggregate is None:
        return copy.deepcopy(tile)

    aggregate_components = aggregate.get("components")
    tile_components = tile.get("components")
    if isinstance(aggregate_components, dict) and isinstance(tile_components, dict):
        for key, value in tile_components.items():
            if isinstance(value, bool):
                aggregate_components[key] = bool(aggregate_components.get(key, False)) or value

    aggregate_totals = aggregate.get("pool_totals")
    tile_totals = tile.get("pool_totals")
    if isinstance(aggregate_totals, dict) and isinstance(tile_totals, dict):
        for key, value in tile_totals.items():
            if key in {"auxiliary_remaining", "masking_coupler_remaining"}:
                # Whole-material remaining fractions are not additive pools.
                continue
            aggregate_totals[key] = float(aggregate_totals.get(key, 0.0)) + float(value)

    aggregate_trace = aggregate.get("process_trace")
    tile_trace = tile.get("process_trace")
    if isinstance(aggregate_trace, list) and isinstance(tile_trace, list):
        if len(aggregate_trace) != len(tile_trace):
            raise RuntimeError("Material tile process traces do not share one program.")
        for aggregate_step, tile_step in zip(aggregate_trace, tile_trace):
            if not isinstance(aggregate_step, dict) or not isinstance(tile_step, dict):
                raise RuntimeError("Material tile process trace is malformed.")
            if (
                aggregate_step.get("action") != tile_step.get("action")
                or aggregate_step.get("label") != tile_step.get("label")
            ):
                raise RuntimeError("Material tile process traces are inconsistent.")
            if aggregate_step.get("reacted_amount_unit") != "whole_film_fraction":
                aggregate_step["reacted_amount"] = float(
                    aggregate_step.get("reacted_amount", 0.0)
                ) + float(tile_step.get("reacted_amount", 0.0))
            if "pool_changes" in tile_step:
                changes = aggregate_step["pool_changes"]
                for pool, amount in tile_step["pool_changes"].items():
                    if pool != "masking_coupler_remaining":
                        changes[pool] = changes.get(pool, 0.0) + amount
    return aggregate


def _silver_grain_plan(
    config: DarkroomConfig,
    rng: np.random.Generator,
    frame_shape: tuple[int, int],
    program_kind: str | None,
    *, effective_development=None, seed=None, local_response=None,
) -> SilverGrainPlan | None:
    """Resolve one dedicated, tile-independent silver-grain stream."""
    strength = float(getattr(config.film, "silver_grain_strength", 0.0))
    if (
        not config.enable_grain
        or program_kind is None
        or strength <= 0.0
    ):
        return None
    effective = effective_development or build_effective_development(config.chemistry)
    degradation = float(
        np.clip(getattr(config.film, "material_degradation", 0.0), 0.0, 1.0)
    )
    if seed is None:
        seed = int(rng.integers(0, np.iinfo(np.uint32).max, dtype=np.uint32))
    local_parameters=None
    if local_response is not None:
        from .silver_grain import local_silver_parameters
        local_parameters = local_silver_parameters(config.film, local_response)
    return SilverGrainPlan(
        full_shape=(int(frame_shape[0]), int(frame_shape[1])),
        seed=seed,
        strength=float(np.clip(
            strength * float(effective.grain_factor) * (1.0 + 0.35 * degradation),
            0.0,
            0.50,
        )),
        radius=float(np.clip(
            float(getattr(config.film, "silver_grain_radius", 0.0008))
            * float(effective.grain_radius_factor),
            1e-5,
            0.08,
        )),
        clump_mix=float(np.clip(
            float(getattr(config.film, "silver_grain_clump_mix", 0.22))
            * float(np.sqrt(effective.grain_clump_factor)),
            0.0,
            1.0,
        )),
        local_parameters=local_parameters,
    )


def _reduced_silver_density(reduced, film) -> np.ndarray:
    """Return the scalar neutral density already assigned to metallic silver."""
    if hasattr(reduced, "silver_density"):
        return np.asarray(reduced.silver_density, dtype=np.float32)
    if hasattr(reduced, "silver_density_rgb"):
        return np.asarray(reduced.silver_density_rgb[..., 0], dtype=np.float32)
    amount = np.mean(
        reduced.process_result.final_medium.metallic_silver,
        axis=-1,
        dtype=np.float32,
    )
    density_range = max(
        float(
            np.mean(
                np.asarray(film.density_max, dtype=np.float32)
                - np.asarray(film.density_min, dtype=np.float32)
            )
        ),
        1e-6,
    )
    return (
        amount * density_range * float(reduced.effective_development.d_max_factor)
    ).astype(np.float32, copy=False)


def _apply_reduced_silver_grain(
    reduced,
    film,
    plan: SilverGrainPlan | None,
    *,
    row_offset: int = 0,
    deferred_density: np.ndarray | None = None,
) -> bool:
    if plan is None:
        return False
    silver_density = _reduced_silver_density(reduced, film)
    if deferred_density is not None:
        deferred_density[row_offset:row_offset+silver_density.shape[0]] = silver_density
        return False
    try:
        return apply_metallic_silver_grain(
            reduced.optical_density_rgb,
            silver_density,
            plan,
            row_offset=row_offset,
        )
    finally:
        del silver_density


def _record_grain_support(target, final_medium, silver):
    if silver:
        np.any(final_medium.metallic_silver, axis=-1, out=target[..., 0])
    elif final_medium.dye is None:
        target.fill(False)
    else:
        np.greater(final_medium.dye, 0., out=target)


def _develop_reduced_material_tiled(
    image: np.ndarray,
    config: DarkroomConfig,
    program_kind: str,
    tile_rows: int,
    local_development_rate: object | None = None,
    latent_layer_exposure_addition: np.ndarray | LayerExposureAdditionField | None = None,
    silver_grain_plan: SilverGrainPlan | None = None,
    consume_input_as_density: bool = False,
    strip_holes=None, strip_vertical=False, strip_rows=(0, 0), roll_window=None, coating_output=None,
    spectral_component_output: np.ndarray | None = None,
    final_spectral_profile=None,
    spectral_base_output: list | None = None,
    deferred_silver_density: np.ndarray | None = None,
    grain_response_output=None,
    coating_grain=None,
    grain_support=None,
    non_imaging_output=None,
    colored_coupler_output=None,
    bath_dye_output=None,
    geometry_output=None,
    bath_dye_spectral_output=None,
) -> tuple[np.ndarray, np.ndarray | None, np.ndarray | None, dict[str, object]]:
    """Run the selected pointwise pool transitions in bounded row tiles."""
    implementation_plan = resolve_implementation_plan(config)
    image = np.asarray(image)
    height, width = image.shape[:2]
    if consume_input_as_density:
        if (
            image.shape != (height, width, 3)
            or image.dtype != np.float32
            or not image.flags.c_contiguous
            or not image.flags.writeable
        ):
            raise ValueError(
                "consumed tiled material input must be writable "
                "C-contiguous float32 RGB"
            )
        density = image
    else:
        density = np.empty((height, width, 3), dtype=np.float32)
    optical_density = np.empty((height, width, 3), dtype=np.float32)
    audit: dict[str, object] | None = None
    clear_base_optical_density_rgb: np.ndarray | None = None
    neutral_silver_sum = np.zeros(3, dtype=np.float64)
    neutral_halide_sum = np.zeros(3, dtype=np.float64)
    bleached_halide_sum = np.zeros(3, dtype=np.float64)
    neutral_pixels = 0
    retained_area = 0.0
    has_emulsion_area = False
    material_is_mono = is_monochrome_material(config)
    is_positive = str(nominal_medium_contract(config)["image_polarity"]) == "positive"
    silver_grain_applied = False
    if latent_layer_exposure_addition is not None:
        expected_layers = 1 if material_is_mono else 3
        expected_shape = (height, width, expected_layers)
        addition_shape = (
            latent_layer_exposure_addition.shape
            if isinstance(latent_layer_exposure_addition, LAZY_LAYER_EXPOSURE_FIELD_TYPES)
            else np.shape(latent_layer_exposure_addition)
        )
        if addition_shape != expected_shape:
            raise ValueError(
                "tiled latent_layer_exposure_addition must match the full "
                f"material layer shape {expected_shape}, got "
                f"{addition_shape}"
            )

    from film_foundry.core.material_parallel import ordered_results, thread_count
    from film_foundry.core.process_operations import BathContactRate
    from film_foundry.core.spatial_fields import (
        CompositeLayerExposureAdditionField,GlobalRateMultiplierField,GlobalLayerRateMultiplierField,
    )
    from film_foundry.core.runtime_resources import resolve_native_thread_limit
    from film_foundry.core.film_process.local_grain import LocalGrainCollector
    # Only frozen built-in fields are row independent. Incremental sessions
    # retain the serial bath clock and ownership; arbitrary callbacks do too.
    def independent_rate(field):
        if field is None or type(field) is np.ndarray:return True
        if type(field) is StepDevelopmentRateField:
            fields=(field.common_rate,field.first_step_rate,*(entry[2] for entry in field.step_rate_fields))
            return all(part is None or type(part) in (np.ndarray,GlobalRateMultiplierField,GlobalLayerRateMultiplierField) for part in fields)
        return False
    rate=local_development_rate
    safe_rate=independent_rate(rate)
    if type(rate) is BathContactRate:
        safe_rate=(rate.surface_session is None and rate.inhibitor_session is None
                   and independent_rate(rate.base))
    def independent_addition(field):
        if field is None or type(field) is np.ndarray:return True
        if type(field) is CompositeLayerExposureAdditionField:
            return all(independent_addition(part) for part in field.fields)
        return type(field) in LAZY_LAYER_EXPOSURE_FIELD_TYPES
    workers=min(thread_count(),resolve_native_thread_limit(config.processing.native_thread_limit))
    if (not safe_rate or not independent_addition(latent_layer_exposure_addition)
        or config.processing.memory_budget_mb is not None
        or reference_execution_enabled() or height*width<1048576
        or (grain_response_output is not None and type(grain_response_output) is not LocalGrainCollector)):
        workers=1
    use_private_collector=workers>1 and grain_response_output is not None
    def calculate_tile(span):
        checkpoint()
        start,stop=span
        collector=(LocalGrainCollector((stop-start,width),grain_response_output.products)
                   if use_private_collector else grain_response_output)
        collector_offset=0 if use_private_collector else start
        tile_image = image[start:stop]
        if local_development_rate is None:
            tile_rate = None
        elif callable(getattr(local_development_rate,'slice_rows',None)):
            tile_rate = local_development_rate.slice_rows(start, stop)
        else:
            tile_rate = np.asarray(local_development_rate[start:stop], dtype=np.float32)
        if latent_layer_exposure_addition is None:
            tile_layer_addition = None
        elif isinstance(latent_layer_exposure_addition, LAZY_LAYER_EXPOSURE_FIELD_TYPES):
            tile_layer_addition = latent_layer_exposure_addition.slice_rows(start, stop)
        else:
            tile_layer_addition = np.asarray(
                latent_layer_exposure_addition[start:stop],
                dtype=np.float32,
            )
        tile_latent = None
        punch_tile = strip_holes is not None and (strip_vertical or start < strip_rows[0] or stop > height-strip_rows[1])
        if punch_tile or roll_window is not None:
            # Only the pool arrays are consumed inside a tile. Avoid serializing a
            # complete stock snapshot for each block of the patterned emulsion.
            from .film_process.integration import _material_latent_state
            freeze = (_material_latent_state if roll_window is not None and not config.film.ordered_coatings
                      else freeze_material_latent_state)
            tile_latent = freeze(tile_image, config.film, _exposure_material(config.film),
                latent_layer_exposure_addition=tile_layer_addition, film_side=config.exposure.film_side,
                exposure_duration_seconds=config.exposure.duration_seconds, roll_window=roll_window, row_start=start)
            if punch_tile:
                from .native_film_strip import punch_latent
                punch_latent(tile_latent, strip_holes, start, height, vertical=strip_vertical, edge_rows=strip_rows)
            tile_image, tile_layer_addition = None, None
        if program_kind == "bw_negative":
            reduced = develop_bw_negative_reduced(
                tile_image,
                config.film,
                config.chemistry,
                local_development_rate=tile_rate,
                latent_layer_exposure_addition=tile_layer_addition,
                film_side=config.exposure.film_side, exposure_duration_seconds=config.exposure.duration_seconds,
                exposed_latent=tile_latent,
                retain_latent_fraction=False,
                retain_process_state=False,
                grain_response_output=collector,
                grain_response_row_offset=collector_offset,
                coupled_intervals=implementation_plan.coupled_intervals,
                retain_grain_moments=implementation_plan.local_grain_response_enabled,
            )
            tile_density = reduced.density_rgb
            representation = (
                "reduced_bw_silver_pool_v1"
                if material_is_mono
                else "reduced_color_material_bw_silver_pool_v1"
            )
        elif program_kind == "bw_reversal":
            reduced = develop_bw_reversal_reduced(
                tile_image,
                config.film,
                config.chemistry,
                local_development_rate=tile_rate,
                latent_layer_exposure_addition=tile_layer_addition,
                film_side=config.exposure.film_side, exposure_duration_seconds=config.exposure.duration_seconds,
                exposed_latent=tile_latent,
                retain_latent_fraction=False,
                retain_process_state=False,
                grain_response_output=collector,
                grain_response_row_offset=collector_offset,
                coupled_intervals=implementation_plan.coupled_intervals,
                retain_grain_moments=implementation_plan.local_grain_response_enabled,
            )
            tile_density = reduced.density_rgb
            representation = (
                "reduced_bw_reversal_pool_v1"
                if material_is_mono
                else "reduced_color_material_bw_reversal_pool_v1"
            )
        elif program_kind == "color_negative":
            reduced = develop_color_negative_reduced(
                tile_image,
                config.film,
                config.chemistry,
                local_development_rate=tile_rate,
                latent_layer_exposure_addition=tile_layer_addition,
                film_side=config.exposure.film_side, exposure_duration_seconds=config.exposure.duration_seconds,
                exposed_latent=tile_latent,
                retain_latent_fraction=False,
                retain_process_state=False,
                grain_response_output=collector,
                grain_response_row_offset=collector_offset,
                coupled_intervals=implementation_plan.coupled_intervals,
                retain_grain_moments=implementation_plan.local_grain_response_enabled,
            )
            tile_density = reduced.density_cmy
            representation = _color_program_representation(
                material_is_mono=material_is_mono,
                positive=False,
            )
        elif program_kind == "color_reversal":
            reduced = develop_color_reversal_reduced(
                tile_image,
                config.film,
                config.chemistry,
                local_development_rate=tile_rate,
                latent_layer_exposure_addition=tile_layer_addition,
                film_side=config.exposure.film_side, exposure_duration_seconds=config.exposure.duration_seconds,
                exposed_latent=tile_latent,
                retain_latent_fraction=False,
                retain_process_state=False,
                grain_response_output=collector,
                grain_response_row_offset=collector_offset,
                coupled_intervals=implementation_plan.coupled_intervals,
                retain_grain_moments=implementation_plan.local_grain_response_enabled,
            )
            tile_density = reduced.density_cmy
            representation = _color_program_representation(
                material_is_mono=material_is_mono,
                positive=True,
            )
        else:
            raise ValueError(f"Unsupported tiled material program: {program_kind}")

        return start,stop,reduced,tile_density,representation,collector if use_private_collector else None

    spans=((start,min(start+tile_rows,height)) for start in range(0,height,tile_rows))
    with ordered_results(spans,observe_tile_rows(calculate_tile),workers=workers) as (active_workers,results):
        for start,stop,reduced,tile_density,representation,tile_collector in results:
            if geometry_output is not None:
                geometry_output.capture(reduced.process_result.state, start)
            if colored_coupler_output is not None:
                colored_coupler_output[start:stop] = reduced.process_result.final_medium.colored_coupler_amounts
            if bath_dye_output is not None:
                for key, part in (reduced.process_result.state.bath_dyes or {}).items():
                    if key not in bath_dye_output:
                        bath_dye_output[key] = np.zeros((height, width, part.shape[-1]), np.float32)
                    bath_dye_output[key][start:stop] = part
            if non_imaging_output is not None:
                part = reduced.process_result.state.non_imaging_pools
                if not non_imaging_output:
                    non_imaging_output.append(part if part.shape[:2] == (1, 1) else
                                             np.empty((height, width, *part.shape[2:]), np.float32))
                combined = non_imaging_output[0]
                if combined.shape[:2] == (1, 1) and not np.array_equal(combined, part):
                    combined = np.broadcast_to(combined, (height, width, *part.shape[2:])).copy()
                    non_imaging_output[0] = combined
                if combined.shape[:2] != (1, 1):
                    combined[start:stop] = part
            if grain_support is not None:
                _record_grain_support(grain_support[start:stop], reduced.process_result.final_medium,
                                      grain_support.shape[-1] == 1)
            if coating_grain is not None:
                coating_grain.capture(reduced.process_result.state, start)
            if tile_collector is not None:grain_response_output.append_rows(tile_collector,row_offset=start)
            if spectral_component_output is not None:
                base, _, external = spectral_sources(reduced.process_result, config.film.spectral_material_profile,
                                                     spectral_component_output[start:stop], final_profile=final_spectral_profile)
                spectral_base_output[:] = base
                if external is not None and bath_dye_spectral_output is not None:
                    bath_dye_spectral_output[start:stop] = external
            silver_grain_applied = (
                _apply_reduced_silver_grain(
                    reduced,
                    config.film,
                    silver_grain_plan,
                    row_offset=start,
                    deferred_density=deferred_silver_density,
                )
                or silver_grain_applied
            )
            density[start:stop] = tile_density
            optical_density[start:stop] = reduced.optical_density_rgb
            if coating_output is not None:
                coating_output[start:stop] = reduced.process_result.final_medium.emulsion_coverage
            if clear_base_optical_density_rgb is None:
                clear_base_optical_density_rgb = np.asarray(
                    reduced.clear_base_optical_density_rgb,
                    dtype=np.float32,
                ).reshape(3)
            tile_audit: dict[str, object] = {}
            _attach_reduced_process_contract(
                tile_audit,
                reduced.process_result,
                representation,
                reduced.effective_development,
                reduced.compatibility,
                process_totals=getattr(reduced, "process_totals", None),
            )
            tile_totals = tile_audit["pool_totals"]
            has_emulsion_area = has_emulsion_area or "emulsion_retained_area" in tile_totals
            # Unaffected tiles legitimately keep implicit full coverage. They
            # still contribute their area when another tile has physical damage.
            retained_area += tile_totals.get("emulsion_retained_area", (stop-start)*width)
            audit = _merge_reduced_audit_payload(audit, tile_audit)
            if hasattr(reduced, "silver_density"):
                silver_sum = float(
                    np.sum(reduced.silver_density, dtype=np.float64)
                )
                neutral_silver_sum += silver_sum
                neutral_halide_sum += np.sum(
                    reduced.residual_halide_density_rgb, axis=(0, 1), dtype=np.float64
                )
                bleached_halide_sum += np.sum(
                    reduced.bleached_halide_density_rgb, axis=(0, 1), dtype=np.float64
                )
                neutral_pixels += (stop - start) * width
            del reduced, tile_density, tile_audit

    if audit is None:
        raise RuntimeError("Material tiling produced no process audit payload.")
    if has_emulsion_area:
        audit["pool_totals"]["emulsion_retained_area"] = retained_area
    if program_kind.startswith("bw_") and not material_is_mono:
        audit["cross_process"] = {
            "material_color_system": "color_coupler",
            "program_color_system": "silver_only",
            "dye_formed": False,
        }
    elif program_kind.startswith("color_") and material_is_mono:
        audit["cross_process"] = _bw_material_color_program_cross_process()
    elif program_kind.startswith("bw_"):
        audit["cross_process"] = None
    if neutral_pixels:
        audit["neutral_density_components"] = {
            "silver_rgb_mean": [
                float(value) for value in neutral_silver_sum / neutral_pixels
            ],
            "residual_halide_rgb_mean": [
                float(value) for value in neutral_halide_sum / neutral_pixels
            ],
            "bleached_halide_rgb_mean": [
                float(value) for value in bleached_halide_sum / neutral_pixels
            ],
        }
    audit["execution"] = {
        "material_pool_tiling": "exact_row_tiles_v1",
        "material_pool_workers": active_workers,
        "tile_rows": int(tile_rows),
        "tile_count": int((height + tile_rows - 1) // tile_rows),
        "independent_silver_grain_applied": bool(silver_grain_applied),
    }
    return density, optical_density, clear_base_optical_density_rgb, audit


def expose_image_to_latent(
    image_srgb: np.ndarray,
    config: DarkroomConfig | None = None,
    rng: np.random.Generator | None = None,
    *,
    _prepared_config: bool = False,
) -> FilmProcessState:
    """Run pre-latent optics and freeze material state before any process program.

    Recipe time, temperature, and process variation do not enter here. Those
    belong to ``develop_negative_from_latent``.
    """
    return _expose_to_latent(image_srgb, config, rng, _prepared_config=_prepared_config)


def expose_linear_to_latent(
    image_linear: np.ndarray,
    config: DarkroomConfig | None = None,
    rng: np.random.Generator | None = None,
    *,
    _prepared_config: bool = False,
) -> FilmProcessState:
    """Expose nonnegative relative linear RGB dose, including values above 1.

    Optical relays use this boundary directly, without a display transform.
    Material optics and latent formation are identical to the photo entry.
    """
    return _expose_to_latent(image_linear, config, rng, _prepared_config=_prepared_config, input_is_linear=True)


def _expose_to_latent(image_srgb, config, rng, *, _prepared_config=False, input_is_linear=False):
    image_srgb = _validate_rgb_image_array(image_srgb, 'linear exposure' if input_is_linear else 'input image',
                                           linear_exposure=input_is_linear)
    if config is not None and not _prepared_config:
        _validate_develop_runtime(config)
    runtime = _runtime_config(config, prepared=_prepared_config)
    _validate_develop_runtime(runtime)
    if rng is None:
        rng, _ = _rng_for_input(None, runtime)
    latent = _develop_silver_halide_pipeline(
        image_srgb,
        runtime,
        rng,
        True,
        return_exposed_latent=True,
        input_is_linear=input_is_linear,
    )
    if not isinstance(latent, FilmProcessState):
        raise RuntimeError("expose_image_to_latent did not return a latent state")
    return latent


def develop_negative_from_latent(
    latent_state: FilmProcessState,
    config: DarkroomConfig | None = None,
    rng: np.random.Generator | None = None,
    *,
    _prepared_config: bool = False,
    _allow_discarded_history: bool = False,
    process_run=None,
) -> DevelopedNegative:
    """Develop an owned latent working state through the existing process program.

    Material coefficients are frozen in its exposure snapshot, but the pool
    arrays are mutable and may be consumed in place. Pass ``latent_state.copy()``
    when retaining an in-memory source for another process branch. File-based
    workflows load a private working state and preserve the source archive.
    """
    latent_state.validate()
    if config is not None and not _prepared_config and latent_state.material_snapshot is None:
        _validate_develop_runtime(config)
    runtime = _runtime_config(config, prepared=_prepared_config)
    if runtime.chemistry.incident_pattern_scope == "frame" and runtime.chemistry.incident_frame_seed is None and latent_state.incident_frame_seed is not None:
        runtime = replace(runtime, chemistry=replace(runtime.chemistry, incident_frame_seed=latent_state.incident_frame_seed))
    if latent_state.material_snapshot is not None:
        # The source owns material coefficients; the caller owns baths and
        # output controls. Snapshot values are already exposure-time runtime
        # parameters, so do not apply look multipliers to them a second time.
        runtime = copy.deepcopy(runtime) if _prepared_config else runtime
        parameters = latent_state.material_snapshot.parameters()
        try:
            runtime.film = DarkroomConfig.from_dict({"film": parameters}).film
            frozen_mode = (parameters.get("coating_stack") or {}).get("mode", "ordered")
            runtime.film = runtime.formation_film(frozen_mode=frozen_mode)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Material snapshot cannot be used for this process: {exc}") from exc
    elif runtime.film.coating_stack is not None:
        runtime.film = runtime.formation_film(frozen_mode="reduced")
    runtime = replace(runtime, exposure=replace(runtime.exposure, duration_seconds=latent_state.exposure_duration_seconds,
                                                lens_filter=latent_state.lens_filter, film_side=latent_state.film_side,
                                                rear_optics=latent_state.rear_optics))
    _validate_develop_runtime(
        runtime,
        allow_discarded_history=_allow_discarded_history,
    )
    if rng is None:
        rng, _ = _rng_for_input(None, runtime)
    variation = _apply_process_variation(runtime, rng)
    negative = _develop_silver_halide_pipeline(
        None,
        runtime,
        rng,
        True,
        exposed_latent=latent_state,
        process_run=process_run,
    )
    if not isinstance(negative, DevelopedNegative):
        raise RuntimeError("develop_negative_from_latent did not return a developed medium")
    _validate_developed_medium_state(negative)
    negative.metadata["process_variation"] = variation
    negative.metadata["developed_from_latent"] = True
    negative.metadata["material_binding"] = {
        "source": "latent_snapshot" if latent_state.material_snapshot is not None else "caller_legacy",
        "model": MATERIAL_SNAPSHOT_MODEL,
        "unspecified_parameters": "receiver_model_defaults",
    }
    if latent_state.material_snapshot is not None:
        negative.metadata["material_binding"]["snapshot"] = latent_state.material_snapshot.as_dict()
    negative.metadata["film_process_model"]["material_binding"] = negative.metadata["material_binding"]
    return negative


def develop_negative(
    image_srgb: np.ndarray,
    config: DarkroomConfig | None = None,
    rng: np.random.Generator | None = None,
    *,
    _prepared_config: bool = False,
    _allow_discarded_history: bool = False,
    _consume_source: bool = False,
    input_encoding: str = "srgb",
) -> DevelopedNegative:
    """Dispatch development through the registered media pipeline."""
    image_srgb = _validate_rgb_image_array(image_srgb, linear_exposure=input_encoding == 'linear_rgb')
    if config is not None and not _prepared_config:
        _validate_develop_runtime(config)
    runtime = _runtime_config(config, prepared=_prepared_config)
    _validate_develop_runtime(
        runtime,
        allow_discarded_history=_allow_discarded_history,
    )
    if rng is None:
        rng, _ = _rng_for_input(None, runtime)
    variation = _apply_process_variation(runtime, rng)
    pipeline = get_develop_pipeline(runtime)
    if input_encoding not in {"srgb", "linear_rgb"}:
        raise ValueError("Input encoding must be srgb or linear_rgb")
    if input_encoding == "linear_rgb" and not pipeline.accepts_linear_input:
        raise ValueError("This material pipeline does not accept linear exposure")
    if _consume_source and pipeline.develop is _develop_silver_halide_pipeline:
        negative = pipeline.develop(image_srgb, runtime, rng, True, input_is_linear=input_encoding == "linear_rgb",
                                    consume_source=True)
    elif input_encoding == "linear_rgb":
        negative = pipeline.develop(image_srgb, runtime, rng, True, input_is_linear=True)
    else:
        negative = pipeline.develop(image_srgb, runtime, rng, True)
    _validate_developed_medium_state(negative)
    negative.metadata["process_variation"] = variation
    return negative


develop_medium = develop_negative


def _freeze_pre_process_latent(
    after_halation: np.ndarray,
    config: DarkroomConfig,
    tiled_program_kind: str | None,
    latent_layer_exposure_addition,
    workers,
    roll_window=None,
) -> FilmProcessState:
    """Freeze the material-pool latent after optics and before process operators."""
    if tiled_program_kind not in {"color_negative", "color_reversal", "bw_negative", "bw_reversal"}:
        raise ValueError(
            "expose_to_latent requires a reduced material-pool program, "
            f"got {tiled_program_kind!r}"
        )
    material = _exposure_material(config.film)
    begin_exposure(after_halation.shape)
    return freeze_material_latent_state(
        after_halation,
        config.film,
        material,
        latent_layer_exposure_addition=latent_layer_exposure_addition,
        film_side=config.exposure.film_side, exposure_duration_seconds=config.exposure.duration_seconds,
        workers=workers, roll_window=roll_window,
    )


def _develop_silver_halide_pipeline(
    image_srgb: np.ndarray | None,
    config: DarkroomConfig | None = None,
    rng: np.random.Generator | None = None,
    _prepared_config: bool = False,
    *,
    exposed_latent: FilmProcessState | None = None,
    return_exposed_latent: bool = False,
    input_is_linear: bool = False,
    consume_source: bool = False,
    process_run=None,
) -> DevelopedNegative | FilmProcessState:
    """银盐形成顺序：曝光、潜影前光学、材料池、冲洗后事故，最后组装介质。

    已冻结的潜影从材料池进入，不再重做曝光。各阶段的公式在对应模块。
    """
    if process_run is not None and (exposed_latent is None or return_exposed_latent):
        raise ValueError("Reaction continuation requires a frozen latent input")
    config = _runtime_config(config, prepared=_prepared_config)
    if exposed_latent is None and config.film.ordered_coatings:
        config.film.require_separated_coatings()
    implementation_plan = resolve_implementation_plan(config)
    requested_formation_config = config
    reduction_audit = None
    if implementation_plan.basic_formation_only and not return_exposed_latent:
        from .basic_formation import basic_formation_config
        config, reduction_audit = basic_formation_config(config)
    from .material_parallel import thread_count
    from .runtime_resources import resolve_native_thread_limit
    source_workers = (1 if config.processing.memory_budget_mb is not None else
                      min(thread_count(), resolve_native_thread_limit(config.processing.native_thread_limit)))
    frame_shape = (
        exposed_latent.developability.shape
        if exposed_latent is not None
        else image_srgb.shape if image_srgb is not None else (0, 0)
    )
    if exposed_latent is None and config.film_border.enabled:
        from .film_border import vertical_transport
        vertical = vertical_transport(config.film_border, frame_shape[1], frame_shape[0])
        config = replace(config, film_border=replace(config.film_border, transport_axis="vertical" if vertical else "horizontal"))
        if reduction_audit is not None:
            requested_formation_config = replace(requested_formation_config,film_border=config.film_border)
    strip_layout = None
    if exposed_latent is None and config.film_border.enabled and config.film_border.formation_mode != "attached":
        from .film_border import resolve_film_border_layout
        strip_layout = resolve_film_border_layout(config.film_border, frame_shape, strip_coordinates=True)
        width, height = strip_layout.canvas_size
        upper_margin = strip_layout.image_rect[1]
        lower_margin = height - upper_margin - strip_layout.image_rect[3]
        frame_shape = (width, height, 3) if vertical else (height, width, 3)
    roll_window = exposed_latent.roll_window if exposed_latent is not None else None
    if config.film.halide_pattern is not None and exposed_latent is None:
        from .roll_coating import RollWindow
        roll_window = RollWindow.from_gate(config.film_border, frame_shape,
                                          upper_margin if strip_layout else 0,
                                          rebate_bottom=lower_margin if strip_layout and config.film_border.edge_design else None,
                                          frame_size=config.chemistry.frame_size)
    intent_audit=None
    material_geometry = (
        exposed_latent.material_geometry
        if exposed_latent is not None
        else resolve_material_geometry(config.film, config.chemistry, frame_shape)
    )
    if material_geometry is not None and strip_layout is not None and config.film_border.formation_mode == "native":
        material_geometry = replace(material_geometry, frame_long_edge_mm=material_geometry.frame_long_edge_mm
                                    * max(frame_shape[:2])/max(image_srgb.shape[:2]))
    spectral_profile = (
        exposed_latent.spectral_exposure_profile
        if exposed_latent is not None
        else (SpectralExposureProfile.from_value(config.film.spectral_exposure_profile)
              if config.film.spectral_exposure_profile is not None else None)
    )
    material_spectrum = (
        exposed_latent.spectral_material_profile if exposed_latent is not None
        else (SpectralMaterialProfile.from_value(config.film.spectral_material_profile)
              if config.film.spectral_material_profile is not None else None)
    )
    if material_spectrum is not None or config.film.spectral_material_profile is not None:
        config = replace(config, film=replace(config.film, spectral_material_profile=material_spectrum))
    if not return_exposed_latent and config.chemistry.coating_program:
        from .film_process.substances import developed_spectrum
        material_spectrum = developed_spectrum(material_spectrum, config.chemistry.coating_program)
    if material_spectrum is not None and not return_exposed_latent:
        if not any(check(config) for check in (_uses_reduced_bw_negative, _uses_reduced_color_negative, _uses_reduced_bw_reversal, _uses_reduced_color_reversal)):
            raise ValueError("spectral material formation requires a unified material-pool program")
    if spectral_profile is not None or config.film.spectral_exposure_profile is not None:
        config = replace(config, film=replace(config.film, spectral_exposure_profile=spectral_profile))
    if exposed_latent is not None and material_geometry is None and (
        config.film.spatial_reference_short_edge_mm is not None or config.chemistry.frame_long_edge_mm is not None
    ):
        config = replace(
            config,
            film=replace(config.film, spatial_reference_short_edge_mm=None),
            chemistry=replace(config.chemistry, frame_long_edge_mm=None),
        )
    if material_geometry is not None:
        # The exposed frame owns its extent. A develop recipe cannot resize a
        # frozen latent. Keep a recipe snapshot in reference units for scan,
        # sidecars and replay; only formation sees the projected private copy.
        config = replace(
            config,
            film=replace(config.film, spatial_reference_short_edge_mm=material_geometry.reference_short_edge_mm),
            chemistry=replace(config.chemistry, frame_long_edge_mm=material_geometry.frame_long_edge_mm),
        )
    if not return_exposed_latent and config.chemistry.effect_intent is not None:
        from film_foundry.core.effect_intent import compile_effect_intent
        config,intent_audit=compile_effect_intent(config,frame_shape[:2])
    if not return_exposed_latent and config.chemistry.silver_plating > 0:
        from film_foundry.core.effect_intent import with_plating_bath
        config = with_plating_bath(config)
    material_runtime_config = requested_formation_config if reduction_audit is not None else config
    if reduction_audit is not None and (material_geometry is not None or exposed_latent is not None):
        # Keep the requested recipe, with the actual exposed frame's physical extent.
        material_runtime_config = replace(
            material_runtime_config,
            film=replace(material_runtime_config.film, spatial_reference_short_edge_mm=config.film.spatial_reference_short_edge_mm),
            chemistry=replace(material_runtime_config.chemistry, frame_long_edge_mm=config.chemistry.frame_long_edge_mm),
        )
    if material_geometry is not None:
        config = project_formation_config(config, material_geometry)
    if spectral_profile is not None and spectral_profile.model != SMITS_EXPOSURE_MODEL_ID:
        # Preintegrate before any source, tile or latent mapping. Formation
        # receives the small operator; the saved recipe retains the spectra.
        matrix = exposure_sensitivity_matrix(config.film)
        config = replace(config, film=replace(
            config.film,
            layer_sensitivity_matrix=tuple(tuple(float(v) for v in row) for row in matrix),
            spectral_exposure_profile=None,
        ))
    if rng is None:
        rng, _ = _rng_for_input(None, config)

    history_policy = str(config.processing.history_storage_policy).strip().lower()
    border=config.film_border
    if (exposed_latent is None and border.enabled
            and (border.sprocket_wear or border.rebate_glow or (border.edge_optics and border.edge_optics["hole_leak"]))
            and border.rebate_pattern_seed is None):
        # Sample a private copy so enabling a rebate never advances the image grain/bath stream.
        from copy import deepcopy
        seed=config.chemistry.incident_frame_seed
        if seed is None:
            seed=int(deepcopy(rng).integers(0,2**32,dtype=np.uint32))
        border=replace(border,rebate_pattern_seed=int(seed))
        config=replace(config,film_border=border)
        material_runtime_config=replace(material_runtime_config,film_border=border)
    discard_history = history_policy == "discard"
    cold_history = history_policy == "cold_fp16"
    history_dtype = np.float16 if cold_history else np.float32
    if exposed_latent is not None and return_exposed_latent:
        raise ValueError("cannot both consume and return an exposed latent")
    if exposed_latent is not None and image_srgb is not None:
        raise ValueError("develop from latent does not re-expose an image")

    # 曝光已经冻在潜影里时，跳过下面的曝光和潜影前光学。
    if exposed_latent is not None:
        # The develop-from-latent entry validated this owned state before
        # reading its frozen material and building the runtime configuration.
        linear_input = None
        after_mtf_history = None
        after_accidents = np.empty((0, 0, 3), dtype=np.float32)
        has_exposure_occlusion_map = False
        has_edge_imprint_map = False
        light_leak_pattern = None
        light_leak_secondary_pattern = None
        has_light_leak_map = False
        emulsion_spread_applied = False
        emulsion_spread_work_shape = None
        halation_return_model = str(config.film.halation_return_model).strip().lower()
        configured_layer_weights = (
            np.asarray(config.film.halation_layer_return_weights, dtype=np.float32).reshape(3)
            if halation_return_model == "layer_selective"
            else None
        )
        layer_halation_addition = None
        layer_light_piping_addition = None
        latent_layer_exposure_addition = None
        light_piping_applied = False
        light_piping_edge_weights = None
        tiled_program_kind: str | None = None
        if _uses_reduced_bw_negative(config):
            tiled_program_kind = "bw_negative"
        elif _uses_reduced_color_negative(config):
            tiled_program_kind = "color_negative"
        elif _uses_reduced_bw_reversal(config):
            tiled_program_kind = "bw_reversal"
        elif _uses_reduced_color_reversal(config):
            tiled_program_kind = "color_reversal"
        if tiled_program_kind is None:
            raise ValueError("develop_latent requires a reduced material-pool program")
    else:
        if image_srgb is None:
            raise ValueError("develop requires an input image")
        if config.exposure.invert_photo:
            from film_foundry.core.color import inverted_photo_exposure
            linear = inverted_photo_exposure(image_srgb, linear_input=input_is_linear)
        elif input_is_linear:
            if consume_source and image_srgb.dtype == np.float32 and image_srgb.flags.c_contiguous and image_srgb.flags.writeable:
                linear = image_srgb
            else:
                linear = np.array(image_srgb, dtype=np.float32, copy=True)
        else:
            linear = srgb_to_linear(image_srgb, consume_input=consume_source, workers=source_workers)
        if config.look.exposure_ev != 0.0:
            linear *= 2.0 ** float(config.look.exposure_ev)
        if config.exposure.lens_filter is not None:
            from .lens_filters import filter_gain
            linear *= filter_gain(material_runtime_config.film, config.exposure.lens_filter, config.exposure.film_side)
        if config.exposure.film_side == 'base':
            from .rear_exposure import expose_from_base
            linear = expose_from_base(linear, material_runtime_config, monochrome=is_monochrome_material(config),
                                      frame_config=requested_formation_config.chemistry)
        # A single silver layer still receives coloured light. Keep its RGB
        # source through the pre-latent optics and let the stock map the dose.
        # Only unprofiled historical mono recipes used display luminance here.
        if (spectral_profile is None and config.film.monochrome_exposure_model == MONO_LEGACY_EXPOSURE
                and is_monochrome_material(config)):
            needs_rgb = config.film.ordered_coatings and (
                config.film.physical_coating_optics or any(
                    "sensitivity_rgb" in row or len(set(row["density_rgb"])) > 1
                    for row in config.film.coating_stack["layers"]))
            if not needs_rgb:
                linear = np.repeat(luminance(linear)[..., None], 3, axis=-1)
        if strip_layout is not None and config.film_border.formation_mode == "native":
            if upper_margin or lower_margin:
                # Clockwise display rotation puts the lower strip on the left.
                pad = ((0,0),(lower_margin,upper_margin),(0,0)) if vertical else ((upper_margin,lower_margin),(0,0),(0,0))
                linear = np.pad(linear, pad)
        linear, exposure_occlusion_map = apply_exposure_occlusion_to_linear(
            linear,
            config.chemistry,
            rng=rng,
        )
        has_exposure_occlusion_map = exposure_occlusion_map is not None
        del exposure_occlusion_map
        # Only a developed medium can retain the input inspection image.
        linear_input = None if discard_history or return_exposed_latent else np.clip(linear, 0.0, 1.0)

        checkpoint()
        # 潜影前：乳剂 MTF，然后边字和漏光。
        if config.enable_mtf:
            # ``linear`` is a private formation buffer and has no consumer after
            # this call; the public MTF helper remains non-mutating by default.
            after_mtf = apply_emulsion_mtf(
                linear,
                config.film,
                consume_input=True,
                model=implementation_plan.emulsion_mtf_model,
                workers=source_workers,
                exposure_ceiling=None if input_is_linear else 4.0,
            )
        else:
            after_mtf = linear
        del linear

        # Date-back / lab-edge LEDs sit on the film plane. Apply them after MTF
        # so the flash stays sharp, and after scene occlusion so a back/side lamp
        # is not blocked by dust on the emulsion face.
        if strip_layout is None:
            from .film_border import picture_imprint_border
            # Spatial projection normalizes the chemistry gauge to 35mm.
            # The date back still follows the physical gate used for coating.
            after_mtf, edge_imprint_map = apply_edge_imprint_to_linear(after_mtf, picture_imprint_border(material_runtime_config))
        else:
            from .native_film_strip import expose_strip
            after_mtf, edge_imprint_map, strip_holes = expose_strip(after_mtf, config, strip_layout)
        has_edge_imprint_map = edge_imprint_map is not None
        del edge_imprint_map

        # A leak is additional exposure reaching the material, not a density frame
        # laid over the developed result. Put it before emulsion/base scattering so
        # it shares the same latent-state path while its directional generator keeps
        # it from becoming an artificial four-edge halo.
        light_leak_pattern = None
        light_leak_secondary_pattern = None
        if float(config.chemistry.light_leak_strength) > 1e-6:
            identity_seed = config.chemistry.light_leak_identity_seed
            leak_rng = (
                incident_rng(config.chemistry,rng,"light_leak")
                if identity_seed is None
                else np.random.default_rng(int(identity_seed))
            )
            # Default ``auto`` still consumes the frame RNG in the historical
            # local-edge order. A dedicated identity seed is the only exception.
            light_leak_pattern = sample_light_leak_pattern(
                leak_rng,
                template_key=resolved_light_leak_template(config.chemistry),
            )
            secondary_key = str(
                config.chemistry.light_leak_secondary_template
            ).strip().lower()
            if secondary_key not in {"", "none"}:
                light_leak_secondary_pattern = sample_light_leak_pattern(
                    leak_rng,
                    template_key=secondary_key,
                )
        checkpoint()
        edge_rgb = (np.zeros((2, after_mtf.shape[0 if vertical else 1], 3), np.float32)
                    if strip_layout is None and config.film_border.enabled and light_leak_pattern is not None else None)
        after_light_leak, light_leak_map = apply_light_leak_to_exposure(
            after_mtf,
            config.chemistry,
            rng=rng,
            pattern=light_leak_pattern,
            secondary_pattern=light_leak_secondary_pattern,
            exposure_ceiling=None if input_is_linear else 4.0,
            edge_rgb=edge_rgb, vertical_edge=bool(edge_rgb is not None and vertical),
        )
        if strip_layout is not None:
            from .native_film_strip import bands
            strip_view = np.rot90(after_light_leak) if vertical else after_light_leak
            for target, belt in bands(len(strip_view), strip_layout.edge_rows):
                strip_view[target][strip_holes[belt] >= 1.] = 0.
        material_layer_count = 1 if is_monochrome_material(config) else 3
        # 潜影前的层曝光：乳剂扩散、片基回返、片基光导，相加后一次进入材料。
        layer_emulsion_spread_addition = emulsion_highlight_spread_field(
            after_light_leak,
            config.film,
            layer_count=material_layer_count,
            work_long_edge=_emulsion_spread_work_long_edge(config),
        )
        emulsion_spread_applied = layer_emulsion_spread_addition is not None
        emulsion_spread_work_shape = (
            None
            if layer_emulsion_spread_addition is None
            else tuple(int(value) for value in layer_emulsion_spread_addition.work_shape[:2])
        )
        halation_return_model = str(config.film.halation_return_model).strip().lower()
        configured_layer_weights = (
            np.asarray(config.film.halation_layer_return_weights, dtype=np.float32).reshape(3)
            if halation_return_model == "layer_selective"
            else None
        )
        layer_halation_addition: LayerExposureAdditionField | None = None
        if halation_return_model == "layer_selective":
            if (
                config.enable_halation
                and float(config.film.halation_strength) > 0.0
                and configured_layer_weights is not None
                and float(configured_layer_weights.max(initial=0.0)) > 0.0
            ):
                spread = halation_return_field(
                    after_light_leak,
                    config.film,
                    fast=implementation_plan.lower_order_enabled,
                    work_long_edge=_processing_work_long_edge(config, "halation"),
                    spread_scale_weights=config.film.halation_spread_scale_weights,
                    film_side=config.exposure.film_side,
                    layer_addition=True,
                    allow_empty_none=True,
                    source_model=implementation_plan.halation_source_model,
                    source_workers=source_workers,
                )
                if spread is None:
                    layer_halation_addition = None
                else:
                    # filter2D may leave ~1e-17 negative round-off around an otherwise
                    # non-negative optical return. Layer exposure cannot be negative,
                    # so clamp only the material-layer branch; compatibility RGB keeps
                    # its historical pixels and hash.
                    np.maximum(spread, 0.0, out=spread)
                    layer_weights = (
                        (float(np.mean(configured_layer_weights)),)
                        if material_layer_count == 1
                        else tuple(float(value) for value in configured_layer_weights)
                    )
                    layer_halation_addition = LayerExposureAdditionField(
                        spread,
                        layer_weights,
                        strength=float(config.film.halation_strength),
                    )
                    del spread
            after_halation = after_light_leak
        elif config.enable_halation:
            after_halation = apply_halation(
                after_light_leak,
                config.film,
                film_side=config.exposure.film_side,
                fast=implementation_plan.lower_order_enabled,
                work_long_edge=_processing_work_long_edge(config, "halation"),
                source_model=implementation_plan.halation_source_model,
                source_workers=source_workers,
                exposure_ceiling=None if input_is_linear else 4.0,
                consume_input=discard_history or return_exposed_latent,
            )
        else:
            after_halation = after_light_leak
        layer_light_piping_addition = light_piping_exposure_field(
            after_halation.shape,
            config.film,
            layer_count=material_layer_count,
        )
        light_piping_applied = layer_light_piping_addition is not None
        light_piping_edge_weights = (
            None
            if layer_light_piping_addition is None
            else tuple(float(value) for value in layer_light_piping_addition.edge_weights)
        )
        latent_layer_exposure_addition = combine_layer_exposure_addition_fields(
            layer_emulsion_spread_addition,
            layer_halation_addition,
            layer_light_piping_addition,
        )
        del after_light_leak
        has_light_leak_map = light_leak_map is not None
        del light_leak_map

        tiled_program_kind: str | None = None
        if _uses_reduced_bw_negative(config):
            tiled_program_kind = "bw_negative"
        elif _uses_reduced_color_negative(config):
            tiled_program_kind = "color_negative"
        elif _uses_reduced_bw_reversal(config):
            tiled_program_kind = "bw_reversal"
        elif _uses_reduced_color_reversal(config):
            tiled_program_kind = "color_reversal"

        if roll_window is not None and tiled_program_kind is None:
            raise ValueError("Patterned stock requires a silver-halide material-pool process")
        if config.film.ordered_coatings and tiled_program_kind is None:
            raise ValueError("Ordered coatings require a material-pool process")
        if return_exposed_latent:
            latent = _freeze_pre_process_latent(
                after_halation,
                config,
                tiled_program_kind,
                latent_layer_exposure_addition,
                source_workers, roll_window,
            )
            if strip_layout is not None:
                from .native_film_strip import punch_latent
                punch_latent(latent, strip_holes, vertical=vertical, edge_rows=strip_layout.edge_rows)
            latent.material_geometry = material_geometry
            latent.spectral_exposure_profile = spectral_profile
            latent.spectral_material_profile = material_spectrum
            # Store reference units, not the private geometry-projected film.
            latent.material_snapshot = MaterialSnapshot(portable_film_parameters(asdict(material_runtime_config.film)))
            from .formed_film_border import border_snapshot
            latent.film_border_snapshot = border_snapshot(material_runtime_config.film_border, edge_rgb)
            latent.lens_filter = copy.deepcopy(config.exposure.lens_filter)
            latent.film_side = config.exposure.film_side
            if latent.film_side == 'base':
                from film_foundry.contracts.film_exposure import rear_optics
                latent.rear_optics = rear_optics(config.exposure.rear_optics)
            latent.incident_frame_seed = config.chemistry.incident_frame_seed
            return latent

        after_accidents = after_halation
        if cold_history:
            # Both arrays have completed their last formation-side read. Compact
            # them before the material pools are allocated, not after development.
            linear_input = np.asarray(linear_input, dtype=np.float16)
            after_mtf_history = np.asarray(after_mtf, dtype=np.float16)
        elif discard_history:
            after_mtf_history = None
        else:
            after_mtf_history = after_mtf
        del after_mtf
    # Local chemistry reads the same frozen material response in both workflows.
    local_image = after_halation if exposed_latent is None else None
    preparation=process_run.preparation if process_run is not None else None
    prepared_fields=preparation.lookup(config,frame_shape,tiled_program_kind,rng) if preparation is not None else None
    refresh_fields=preparation.rebuild_fields if preparation is not None else ()
    build_adjacency=prepared_fields is None or 'adjacency' in refresh_fields
    build_dir=prepared_fields is None or 'dir' in refresh_fields
    checkpoint()
    needs_adjacency_pools = implementation_plan.spatial_chemistry_enabled and tiled_program_kind is not None and build_adjacency and float(config.chemistry.development_adjacency_strength) > 0.0
    needs_dir_pools = (implementation_plan.spatial_chemistry_enabled and build_dir and tiled_program_kind in {"color_negative", "color_reversal"}
            and np.any(np.asarray(config.film.dir_material_response_matrix) > 0.0)
            and (config.chemistry.dir_process_effectiveness
                 if config.chemistry.dir_process_effectiveness is not None
                 else float(tiled_program_kind != "color_reversal")) > 0.0
    )
    needs_local_pools = needs_adjacency_pools or needs_dir_pools
    local_material_source = (MaterialLatentSource(config.film, image_linear=local_image,
        exposed_latent=exposed_latent, latent_layer_exposure_addition=latent_layer_exposure_addition,
        film_side=config.exposure.film_side, exposure_duration_seconds=config.exposure.duration_seconds,
        roll_window=roll_window)
        if needs_local_pools else None)
    if needs_adjacency_pools and needs_dir_pools and config.processing.memory_budget_mb is None:
        local_material_source.prepare_working_states(
            (_adjacency_work_long_edge(config),_dir_work_long_edge(config)),
            workers=source_workers)
    uneven_development_map = prepared_fields[0] if prepared_fields is not None else uneven_development_rate_field(
        local_image,
        config.chemistry,
        rng=rng,
        fast=implementation_plan.lower_order_enabled,
        work_long_edge=_processing_work_long_edge(config, "grain"),
        frame_shape=tuple(frame_shape[:2]),
    )
    from film_foundry.core.process_operations import events_for,BathContactRate,needs_printing_surface,needs_pore_wash_surface
    process_events=events_for(config)
    if process_events and tiled_program_kind is None:
        raise ValueError('Process operations require a material-pool program')
    incremental_surface=process_run is not None and process_run.include_surface
    incremental_inhibitor=process_run is not None and process_run.include_inhibitor
    track_wet_history=process_run is not None and process_run.track_wet_history
    ordered_contact=BathContactRate(config,frame_shape,incremental_surface=incremental_surface,
        incremental_inhibitor=incremental_inhibitor,track_wet_history=track_wet_history) if needs_printing_surface(config) or needs_pore_wash_surface(config) or (config.chemistry.process_events or {}).get('model') in ('film_process_events_v10','film_process_events_v11','film_process_events_v12','film_process_events_v13','film_process_events_v14','film_process_events_v15','film_process_events_v16') else None
    adjacency_rate_field = None
    adjacency_audit: dict[str, object] = {
        "enabled": False,
        "applied": False,
        "strength": float(config.chemistry.development_adjacency_strength),
    }
    if not implementation_plan.spatial_chemistry_enabled:
        adjacency_audit["skip_reason"]="reduced_profile_omission"
    elif not build_adjacency:
        adjacency_rate_field,adjacency_audit=prepared_fields[1:3]
    elif tiled_program_kind is not None:
        adjacency_rate_field, adjacency_audit = build_development_adjacency_field(
            local_image,
            config.film,
            config.chemistry,
            tiled_program_kind,
            latent_layer_exposure_addition=latent_layer_exposure_addition,
            exposed_latent=exposed_latent, material_source=local_material_source,
            work_long_edge=_adjacency_work_long_edge(config),
            process_contact=ordered_contact,
        )
    dir_rate_field = None
    configured_dir_matrix = np.asarray(
        config.film.dir_material_response_matrix,
        dtype=np.float64,
    )
    dir_audit: dict[str, object] = {
        "material_dir_present": bool(np.any(configured_dir_matrix > 0.0)),
        "enabled": False,
        "applied": False,
        "material_response_matrix": tuple(
            tuple(float(value) for value in row) for row in configured_dir_matrix
        ),
        "process_effectiveness": config.chemistry.dir_process_effectiveness,
    }
    if not implementation_plan.spatial_chemistry_enabled:
        dir_audit["skip_reason"]="reduced_profile_omission"
    elif not build_dir:
        dir_rate_field,dir_audit=prepared_fields[3:5]
    elif tiled_program_kind in {"color_negative", "color_reversal"}:
        dir_rate_field, dir_audit = build_dir_material_response_field(
            local_image,
            config.film,
            config.chemistry,
            tiled_program_kind,
            latent_layer_exposure_addition=latent_layer_exposure_addition,
            exposed_latent=exposed_latent, material_source=local_material_source,
            work_long_edge=_dir_work_long_edge(config),
            process_contact=ordered_contact,
        )
    if preparation is not None and (prepared_fields is None or refresh_fields):
        preparation.capture(rng,uneven_development_map,adjacency_rate_field,adjacency_audit,dir_rate_field,dir_audit)
    del prepared_fields,preparation
    step_rate_fields = ()
    if dir_rate_field is not None:
        step_rate_fields = (
            (
                str(dir_audit["color_development_step"]),
                str(dir_audit["color_development_action"]),
                dir_rate_field,
            ),
        )
    if adjacency_rate_field is not None or dir_rate_field is not None:
        first_step_label = (
            str(adjacency_audit["first_development_step"])
            if adjacency_rate_field is not None
            else str(dir_audit["color_development_step"])
        )
        development_rate_field: object | None = StepDevelopmentRateField(
            full_shape=tuple(frame_shape[:2]),
            first_step_label=first_step_label,
            common_rate=uneven_development_map,
            first_step_rate=adjacency_rate_field,
            step_rate_fields=step_rate_fields,
        )
    else:
        development_rate_field = uneven_development_map
    if ordered_contact is not None:
        ordered_contact.base=development_rate_field
        development_rate_field=ordered_contact
    elif process_events or incremental_surface or incremental_inhibitor:
        development_rate_field=BathContactRate(config,frame_shape,development_rate_field,incremental_surface=incremental_surface,incremental_inhibitor=incremental_inhibitor,track_wet_history=track_wet_history)
    del ordered_contact
    del local_material_source, local_image
    if exposed_latent is None:
        del after_halation
    reduced_bw = None
    reduced_color = None
    formed_optical_density_rgb: np.ndarray | None = None
    clear_base_optical_density_rgb: np.ndarray | None = None
    reduced_process_payload: dict[str, object] | None = None
    checkpoint()
    spectral_components = None if material_spectrum is None else np.empty(tuple(frame_shape[:2]) + (9,), dtype=np.float32)
    spectral_base: list[float] = []
    tile_rows = (
        None
        if exposed_latent is not None
        else _material_pool_tile_rows(config, after_accidents)
    )
    grain_shape = (
        tuple(int(value) for value in exposed_latent.developability.shape[:2])
        if exposed_latent is not None
        else after_accidents.shape[:2]
    )
    silver_grain_plan = _silver_grain_plan(
        config,
        rng,
        grain_shape,
        tiled_program_kind,
    )
    independent_silver_grain_applied = False

    from film_foundry.contracts.formation_history import enabled as bath_history_enabled
    use_bath_history = tiled_program_kind is not None and bath_history_enabled(config.chemistry)
    coating_grain = None
    if (config.enable_grain and config.film.ordered_coatings and tiled_program_kind
            and config.film.coating_stack.get("independent_grain")):
        from .coating_grain import CoatingGrain
        product = "silver" if is_monochrome_material(config) or tiled_program_kind.startswith("bw_") else "dye"
        coating_grain = CoatingGrain(grain_shape, config.film, product, silver_grain_plan is not None)
    deferred_silver_density = (np.empty(grain_shape, np.float32) if silver_grain_plan is not None
                               and (use_bath_history or coating_grain is not None) else None)
    grain_development = None
    from film_foundry.contracts.formation_history import local_enabled
    grain_response_output=None
    silver_product = is_monochrome_material(config) or (tiled_program_kind or "").startswith("bw_")
    from film_foundry.contracts.coating_stack import preloaded_dye_inventory
    from .roll_coating import has_field
    reserved_stock = roll_window is not None and has_field(config.film.halide_pattern, "reserve")
    stock_dyes = preloaded_dye_inventory(config.film.coating_stack)
    working_program = config.chemistry.coating_program
    bath_records = None
    if (config.enable_grain and working_program
            and not stock_dyes and not silver_product and not reserved_stock
            and tiled_program_kind and config.film.ordered_coatings):
        from .coating_grain import BathRecordGrain
        bath_program = program_from_develop_recipe(config.chemistry, mode=tiled_program_kind,
            material_process=config.film.medium_process,
            coupled_intervals=implementation_plan.coupled_intervals)
        bath_records = BathRecordGrain.for_program(config.film, bath_program)
        if coating_grain is not None:
            coating_grain.bath_response = bath_records
            bath_records = None
    grain_support = None
    grain_edge = _processing_work_long_edge(config, "grain")
    native_local_gain = (use_bath_history and local_enabled(config.chemistry)
                         and implementation_plan.local_grain_response_enabled
                         and (grain_edge is None or max(grain_shape) <= grain_edge))
    if (config.enable_grain and tiled_program_kind and coating_grain is None and bath_records is None
            and not config.chemistry.legacy_optical_artifacts and not native_local_gain
            and not (silver_grain_plan is not None and tiled_program_kind.startswith("bw_"))):
        grain_support = np.empty((*grain_shape, 1 if silver_product else 3), dtype=bool)
    if (use_bath_history and local_enabled(config.chemistry) and config.enable_grain
            and implementation_plan.local_grain_response_enabled
            and (bath_records is None or silver_grain_plan is not None)):
        from film_foundry.core.film_process.local_grain import LocalGrainCollector
        product='silver' if is_monochrome_material(config) or tiled_program_kind.startswith('bw_') else 'dye'
        grain_response_output=LocalGrainCollector(grain_shape,
            (product,'silver') if silver_grain_plan is not None else (product,))

    # Explicit legacy density mode retains its historical exposure-equivalent
    # unevenness. The unified material-pool path below sends the same field to
    # operator kinetics and never changes the frozen latent state.
    if tiled_program_kind is None and uneven_development_map is not None:
        after_accidents = np.clip(
            after_accidents * uneven_development_map[..., None],
            0.0,
            4.0,
        ).astype(np.float32, copy=False)

    processing_latent = exposed_latent
    if processing_latent is None and tiled_program_kind is not None and (strip_layout is not None or roll_window is not None) and tile_rows is None:
        processing_latent = _freeze_pre_process_latent(after_accidents, config, tiled_program_kind,
                                      latent_layer_exposure_addition, source_workers, roll_window)
        if strip_layout is not None:
            from .native_film_strip import punch_latent
            punch_latent(processing_latent, strip_holes, vertical=vertical, edge_rows=strip_layout.edge_rows)
    material_image = None if processing_latent is not None else after_accidents
    from .film_process.non_imaging import layer_definitions, optical_density as non_imaging_density
    passive_layers = layer_definitions(config.film.coating_stack)
    from .film_process.masking import layer_manifest
    colored_layers = layer_manifest(config.film.coating_stack)
    colored_coupler_amounts = None
    non_imaging_pools = None
    bath_products = working_program["objects"]["products"] if working_program else {}
    bath_dyes = {} if stock_dyes or working_program is not None else None
    geometry_output = None
    if config.chemistry.form_emulsion_geometry:
        from .emulsion_geometry import EmulsionGeometry
        geometry_output = EmulsionGeometry(frame_shape, config)
    rgb_bath_product = bool(stock_dyes) or any(not isinstance(spec, dict) for spec in bath_products.values())
    external_spectral = None
    if material_image is not None and tiled_program_kind is not None:
        begin_exposure(material_image.shape)
    material_addition = (
        None if processing_latent is not None else latent_layer_exposure_addition
    )
    # 材料池形成。分块只改变内存，不改变程序或随机流。
    coating_area = None
    if tile_rows is not None and tiled_program_kind is not None and processing_latent is None:
        if reserved_stock:
            coating_area = np.empty(frame_shape[:2], np.float32)
        if material_spectrum is not None and (colored_layers or rgb_bath_product):
            external_spectral = np.zeros(frame_shape, np.float32)
        if colored_layers:
            colored_coupler_amounts = np.empty((*frame_shape[:2], len(colored_layers)), np.float32)
        passive_tiles = [] if passive_layers else None
        (
            density_cmy,
            formed_optical_density_rgb,
            clear_base_optical_density_rgb,
            reduced_process_payload,
        ) = _develop_reduced_material_tiled(
            after_accidents,
            config,
            tiled_program_kind,
            tile_rows,
            local_development_rate=development_rate_field,
            latent_layer_exposure_addition=latent_layer_exposure_addition,
            silver_grain_plan=silver_grain_plan,
            spectral_component_output=spectral_components,
            final_spectral_profile=material_spectrum,
            spectral_base_output=spectral_base,
            deferred_silver_density=deferred_silver_density,
            grain_response_output=grain_response_output,
            coating_grain=coating_grain,
            grain_support=grain_support,
            non_imaging_output=passive_tiles,
            colored_coupler_output=colored_coupler_amounts,
            bath_dye_output=bath_dyes,
            geometry_output=geometry_output,
            bath_dye_spectral_output=external_spectral,
            strip_holes=strip_holes if strip_layout is not None else None,
            strip_rows=strip_layout.edge_rows if strip_layout is not None else (0, 0),
            strip_vertical=strip_layout is not None and vertical, roll_window=roll_window,
            coating_output=coating_area,
            consume_input_as_density=bool(
                discard_history and not reference_execution_enabled()
            ),
        )
        if passive_tiles:
            non_imaging_pools = passive_tiles[0]
        execution_payload = reduced_process_payload.get("execution")
        if isinstance(execution_payload, dict):
            independent_silver_grain_applied = bool(
                execution_payload.get("independent_silver_grain_applied", False)
            )
    elif _uses_reduced_bw_negative(config):
        reduced_bw = develop_bw_negative_reduced(
            material_image,
            config.film,
            config.chemistry,
            local_development_rate=development_rate_field,
            latent_layer_exposure_addition=material_addition,
            film_side=config.exposure.film_side, exposure_duration_seconds=config.exposure.duration_seconds,
            retain_latent_fraction=False,
            retain_process_state=False,
            exposed_latent=processing_latent,
            process_run=process_run,
            grain_response_output=grain_response_output,
            coupled_intervals=implementation_plan.coupled_intervals,
            retain_grain_moments=implementation_plan.local_grain_response_enabled,
        )
        independent_silver_grain_applied = _apply_reduced_silver_grain(
            reduced_bw,
            config.film,
            silver_grain_plan,
            deferred_density=deferred_silver_density,
        )
        density_cmy = reduced_bw.density_rgb
        formed_optical_density_rgb = reduced_bw.optical_density_rgb
        clear_base_optical_density_rgb = reduced_bw.clear_base_optical_density_rgb
    elif _uses_reduced_color_negative(config):
        reduced_color = develop_color_negative_reduced(
            material_image,
            config.film,
            config.chemistry,
            projection_workers=source_workers,
            local_development_rate=development_rate_field,
            latent_layer_exposure_addition=material_addition,
            film_side=config.exposure.film_side, exposure_duration_seconds=config.exposure.duration_seconds,
            retain_latent_fraction=False,
            retain_process_state=False,
            exposed_latent=processing_latent,
            process_run=process_run,
            grain_response_output=grain_response_output,
            coupled_intervals=implementation_plan.coupled_intervals,
            retain_grain_moments=implementation_plan.local_grain_response_enabled,
        )
        independent_silver_grain_applied = _apply_reduced_silver_grain(
            reduced_color,
            config.film,
            silver_grain_plan,
            deferred_density=deferred_silver_density,
        )
        density_cmy = reduced_color.density_cmy
        formed_optical_density_rgb = reduced_color.optical_density_rgb
        clear_base_optical_density_rgb = reduced_color.clear_base_optical_density_rgb
    elif _uses_reduced_bw_reversal(config):
        reduced_bw = develop_bw_reversal_reduced(
            material_image,
            config.film,
            config.chemistry,
            local_development_rate=development_rate_field,
            latent_layer_exposure_addition=material_addition,
            film_side=config.exposure.film_side, exposure_duration_seconds=config.exposure.duration_seconds,
            retain_latent_fraction=False,
            retain_process_state=False,
            exposed_latent=processing_latent,
            process_run=process_run,
            grain_response_output=grain_response_output,
            coupled_intervals=implementation_plan.coupled_intervals,
            retain_grain_moments=implementation_plan.local_grain_response_enabled,
        )
        independent_silver_grain_applied = _apply_reduced_silver_grain(
            reduced_bw,
            config.film,
            silver_grain_plan,
            deferred_density=deferred_silver_density,
        )
        density_cmy = reduced_bw.density_rgb
        formed_optical_density_rgb = reduced_bw.optical_density_rgb
        clear_base_optical_density_rgb = reduced_bw.clear_base_optical_density_rgb
    elif _uses_reduced_color_reversal(config):
        reduced_color = develop_color_reversal_reduced(
            material_image,
            config.film,
            config.chemistry,
            projection_workers=source_workers,
            local_development_rate=development_rate_field,
            latent_layer_exposure_addition=material_addition,
            film_side=config.exposure.film_side, exposure_duration_seconds=config.exposure.duration_seconds,
            retain_latent_fraction=False,
            retain_process_state=False,
            exposed_latent=processing_latent,
            process_run=process_run,
            grain_response_output=grain_response_output,
            coupled_intervals=implementation_plan.coupled_intervals,
            retain_grain_moments=implementation_plan.local_grain_response_enabled,
        )
        independent_silver_grain_applied = _apply_reduced_silver_grain(
            reduced_color,
            config.film,
            silver_grain_plan,
            deferred_density=deferred_silver_density,
        )
        density_cmy = reduced_color.density_cmy
        formed_optical_density_rgb = reduced_color.optical_density_rgb
        clear_base_optical_density_rgb = reduced_color.clear_base_optical_density_rgb
    else:
        density_cmy = exposure_to_density(after_accidents, config.film, config.chemistry)
        if str(nominal_medium_contract(config)["image_polarity"]) == "positive":
            density_cmy = _positive_transparency_density_from_negative_proxy(density_cmy, config)
    formed_density_cmy = density_cmy
    if geometry_output is not None and (reduced_bw is not None or reduced_color is not None):
        geometry_output.capture((reduced_bw or reduced_color).process_result.state, 0)
    if grain_support is not None and (reduced_bw is not None or reduced_color is not None):
        reduced = reduced_bw if reduced_bw is not None else reduced_color
        _record_grain_support(grain_support, reduced.process_result.final_medium, silver_product)
        del reduced
    if coating_grain is not None:
        source = reduced_bw if reduced_bw is not None else reduced_color
        if source is not None:
            coating_grain.capture(source.process_result.state, 0)
        del source
    if bath_dyes is not None and (reduced_color is not None or reduced_bw is not None):
        bath_dyes.update((reduced_color or reduced_bw).process_result.state.bath_dyes or {})
    if stock_dyes.keys() - (bath_dyes or {}).keys():
        raise ValueError("Preloaded dye inventory missing from the processed material")
    if colored_layers and colored_coupler_amounts is None:
        source = reduced_color or reduced_bw
        if source is None or source.process_result.final_medium.colored_coupler_amounts is None:
            raise ValueError("Layer-colored couplers require the material-pool process")
        colored_coupler_amounts = source.process_result.final_medium.colored_coupler_amounts
        del source
    if passive_layers and non_imaging_pools is None:
        source = reduced_bw if reduced_bw is not None else reduced_color
        if source is None or source.process_result.state.non_imaging_pools is None:
            raise ValueError("Non-imaging coatings require the material-pool process")
        non_imaging_pools = source.process_result.state.non_imaging_pools
        del source
    discard_formation_layer_masters = bool(
        not _RETAIN_FORMATION_LAYER_MASTERS.get()
        and formed_optical_density_rgb is not None
    )
    formed_density_has_material = bool(
        discard_formation_layer_masters
        and float(np.max(formed_density_cmy)) > 1e-6
    )
    after_halation_history = (
        None
        if discard_history or exposed_latent is not None
        else np.asarray(after_accidents, dtype=history_dtype)
    )
    del after_accidents, material_image, material_addition
    del layer_halation_addition, layer_light_piping_addition
    del latent_layer_exposure_addition
    transported_coverage=getattr(development_rate_field,'coverage_output',None)
    if reserved_stock and transported_coverage is None:
        if coating_area is None:
            coating_area = (reduced_bw or reduced_color).process_result.final_medium.emulsion_coverage
        if coating_area is None:
            raise ValueError("Missing patterned emulsion area")
        transported_coverage = coating_area
    del coating_area
    prepared_process_surface=(development_rate_field.finish_surface() if incremental_surface or incremental_inhibitor
        else getattr(development_rate_field,'prepared_surface',None))
    operation_program=getattr(development_rate_field,'program',None)
    inhibitor_audit=getattr(development_rate_field,'inhibitor_audit',None)
    fixing_audit=getattr(development_rate_field,'fixing_audit',None)
    del development_rate_field, adjacency_rate_field, dir_rate_field

    # Collapse the large transient pool result into its small audit payload
    # before density accidents and grain allocate their own full-frame fields.
    # The authoritative formed density has already been extracted above.
    if spectral_components is not None:
        reduced_source = reduced_bw if reduced_bw is not None else reduced_color
        if reduced_source is not None:
            base, _, external_spectral = spectral_sources(reduced_source.process_result, config.film.spectral_material_profile,
                                                          spectral_components, final_profile=material_spectrum)
            spectral_base[:] = base
        del reduced_source
    if reduced_bw is not None:
        reduced_process_payload = {}
        material_is_mono = is_monochrome_material(config)
        is_positive_program = str(nominal_medium_contract(config)["image_polarity"]) == "positive"
        if is_positive_program:
            representation = (
                "reduced_bw_reversal_pool_v1"
                if material_is_mono
                else "reduced_color_material_bw_reversal_pool_v1"
            )
        else:
            representation = (
                "reduced_bw_silver_pool_v1"
                if material_is_mono
                else "reduced_color_material_bw_silver_pool_v1"
            )
        _attach_reduced_process_contract(
            reduced_process_payload,
            reduced_bw.process_result,
            representation,
            reduced_bw.effective_development,
            reduced_bw.compatibility,
            process_totals=reduced_bw.process_totals,
        )
        reduced_process_payload["cross_process"] = (
            None
            if material_is_mono
            else {
                "material_color_system": "color_coupler",
                "program_color_system": "silver_only",
                "dye_formed": False,
            }
        )
        reduced_bw = None
    elif reduced_color is not None:
        reduced_process_payload = {}
        material_is_mono = is_monochrome_material(config)
        is_positive_program = str(nominal_medium_contract(config)["image_polarity"]) == "positive"
        _attach_reduced_process_contract(
            reduced_process_payload,
            reduced_color.process_result,
            _color_program_representation(
                material_is_mono=material_is_mono,
                positive=is_positive_program,
            ),
            reduced_color.effective_development,
            reduced_color.compatibility,
            process_totals=reduced_color.process_totals,
        )
        if material_is_mono:
            reduced_process_payload["cross_process"] = (
                _bw_material_color_program_cross_process()
            )
        reduced_process_payload["neutral_density_components"] = {
            "silver_rgb_mean": [
                float(value)
                for value in reduced_color.silver_density_rgb.mean(axis=(0, 1))
            ],
            "residual_halide_rgb_mean": [
                float(value)
                for value in reduced_color.residual_halide_density_rgb.mean(axis=(0, 1))
            ],
            "bleached_halide_rgb_mean": [
                float(value)
                for value in reduced_color.bleached_halide_density_rgb.mean(axis=(0, 1))
            ],
        }
        reduced_color = None

    if use_bath_history and reduced_process_payload is not None:
        from film_foundry.core.film_process.formation_history import retained_development, audit as formation_audit
        totals = reduced_process_payload['pool_totals']
        product = 'silver' if is_monochrome_material(config) or tiled_program_kind.startswith('bw_') else 'dye'
        grain_development = retained_development(config.chemistry, totals, product)
        if not implementation_plan.local_grain_response_enabled:
            from .film_process.formation_history import first_developer_response
            response_program=program_from_develop_recipe(config.chemistry,mode=tiled_program_kind,
                material_process=config.film.medium_process,coupled_intervals=implementation_plan.coupled_intervals)
            grain_development=first_developer_response(config.chemistry,response_program)
        reduced_process_payload['formation_history'] = formation_audit(totals,config.chemistry)
        if not implementation_plan.local_grain_response_enabled:
            reduced_process_payload['formation_history']['grain_resolution']='first_developer_global_fast_v1'
            reduced_process_payload['formation_history']['grain_factors']={k:getattr(grain_development,k) for k in ('grain_factor','grain_radius_factor','grain_clump_factor')}
            for product_name in ('silver','dye'):
                reduced_process_payload['formation_history'][product_name]=dict(reduced_process_payload['formation_history']['grain_factors'])
        if grain_response_output is not None:
            reduced_process_payload['formation_history']['local_fields']=[grain_response_output.response(p).descriptor()
                for p in grain_response_output.products]
        reduced_process_payload['effective_development'] = asdict(grain_development)
        if silver_grain_plan is not None:
            silver_grain_plan = _silver_grain_plan(config, rng, grain_shape, tiled_program_kind,
                effective_development=(retained_development(config.chemistry, totals, 'silver') if implementation_plan.local_grain_response_enabled else grain_development), seed=silver_grain_plan.seed,
                local_response=grain_response_output.response('silver') if grain_response_output is not None else None)
            if coating_grain is None:
                independent_silver_grain_applied = apply_metallic_silver_grain(
                    formed_optical_density_rgb, deferred_silver_density, silver_grain_plan, workers=source_workers)
    if coating_grain is not None and silver_grain_plan is not None:
        independent_silver_grain_applied = coating_grain.silver_grain(
            formed_optical_density_rgb, deferred_silver_density, silver_grain_plan)
    del deferred_silver_density

    has_uneven_development_map = uneven_development_map is not None
    # The local rate field has completed its only material-pool consumer.
    # Keep only its metadata identity before stain/plating/reticulation allocate
    # their own full-size maps; retaining those fields together wastes one scalar
    # frame without adding a diagnostic export.
    del uneven_development_map

    # 冲洗后事故写在已形成密度上，不回到曝光，也不改扫描解释。
    accident_components = apply_density_accident_components(
        density_cmy,
        config.chemistry,
        rng=rng,
        film=config.film,
        fast=implementation_plan.lower_order_enabled,
        work_long_edge=_processing_work_long_edge(config, "grain"),
        defer_compatibility_density=True,
    )
    processed_density_cmy = accident_components.density_cmy
    accident_density_deferred = bool(
        accident_components.compatibility_density_deferred
    )
    accident_stain_scale = accident_components.chemical_stain_layer_scale
    accident_plating_layer_scale = accident_components.surface_silver_layer_scale
    accident_reticulation_layer_scale = (
        accident_components.reticulation_layer_scale
    )
    accident_density_aliases_formed = np.shares_memory(
        processed_density_cmy,
        formed_density_cmy,
    )
    accident_maps = accident_components.maps
    accident_map_name_set = set(accident_maps)
    if has_uneven_development_map:
        # The rate field has completed its only material consumer.  Metadata
        # retains the accident identity, not the full spatial diagnostic map.
        accident_map_name_set.add("uneven_development")
    accident_map_names = tuple(sorted(accident_map_name_set))
    has_silver_plating_map = "silver_plating" in accident_maps
    independent_silver_only_grain = bool(
        silver_grain_plan is not None
        and tiled_program_kind is not None
        and (tiled_program_kind.startswith("bw_") or (coating_grain is not None and coating_grain.product == "silver"))
    )
    spectral_grain_totals = None
    spectral_silver_grain_applied = False
    if spectral_components is not None and config.enable_grain:
        spectral_grain_totals = np.sum(spectral_components[..., :4], axis=(0, 1), dtype=np.float64)
        if coating_grain is None:
            spectral_silver_grain_applied = apply_spectral_silver_grain(spectral_components, silver_grain_plan)
        else:
            silver = spectral_components[...,3]
            spectral_silver_grain_applied = coating_grain.silver_grain(silver, silver, silver_grain_plan)
        spectral_grain_range = np.maximum(
            np.asarray(config.film.density_max, dtype=np.float32)
            - np.asarray(config.film.density_min, dtype=np.float32),
            np.float32(1e-6),
        )
    consume_layer_density_for_deferred_accidents = False
    optical_layer_density_is_effective_delta = False
    if not bath_dyes:
        bath_records = None
    if bath_records is not None:
        # External developers leave the incorporated dye pool empty.
        # Use the retained products for both amplitude and support.
        bath_records.form(bath_dyes, config.chemistry, rng,
            fast=implementation_plan.lower_order_enabled, work_long_edge=grain_edge,
            image_polarity=str(nominal_medium_contract(config)["image_polarity"]),
            component_scope="emulsion", workers=source_workers,
            model=implementation_plan.emulsion_grain_model,
            spatial_scale_factor=1.0 if material_geometry is None else material_geometry.radius_factor)
    if config.enable_grain and not independent_silver_only_grain and bath_records is None:
        # Emulsion/dye-cloud grain is generated from the formed layer master.
        # Surface silver and chemical deposits are later optical components;
        # they must not retroactively change the emulsion-grain response.
        grain_function = apply_density_grain if coating_grain is None else coating_grain.emulsion_grain
        optical_layer_density = grain_function(
            formed_density_cmy,
            config.film,
            config.chemistry,
            rng=rng,
            fast=implementation_plan.lower_order_enabled,
            work_long_edge=_processing_work_long_edge(config, "grain"),
            image_polarity=str(nominal_medium_contract(config)["image_polarity"]),
            component_scope="emulsion",
            development_override=grain_development,
            workers=source_workers,
            local_response=grain_response_output.response(product) if grain_response_output is not None else None,
            product_support=grain_support,
            consume_input_as_effective_delta=discard_formation_layer_masters,
            model=implementation_plan.emulsion_grain_model,
            spatial_scale_factor=(1.0 if material_geometry is None else material_geometry.radius_factor),
        )
        del grain_function
        del grain_support
        optical_layer_density_is_effective_delta = (
            discard_formation_layer_masters
        )
        # Keep the portable compatibility master inclusive of both layer grain
        # and accidents without allocating a third full-resolution frame.  A
        # no-accident result deliberately aliases the formed master; never
        # merge into that alias or density_cmy ceases to mean "formed layers"
        # and the later RGB grain delta collapses to zero.
        if optical_layer_density_is_effective_delta:
            # ``formed_density_cmy`` was a private, final-output-only layer
            # master and now stores only the exact effective grain delta.
            # Accident deposits are observed independently below; no portable
            # compatibility master is needed on this retention contract.
            density_grain = optical_layer_density
            merge_layer_grain = False
        elif (
            accident_density_deferred
            and formed_optical_density_rgb is not None
            and not is_monochrome_material(config)
        ):
            # ``optical_layer_density`` is a private formed+grain buffer.  The
            # optical pass below first snapshots each tile's pure grain delta,
            # then rewrites this same buffer into the portable accident+grain
            # master in the historical addition order.  This avoids one full
            # RGB master at the post-grain peak.
            density_grain = optical_layer_density
            merge_layer_grain = False
            consume_layer_density_for_deferred_accidents = True
        elif accident_density_deferred:
            # Accident maps have already consumed their historical RNG slots,
            # but the compatibility master is allocated only after the much
            # larger grain workspace has been released.  Preserve the original
            # channel-addition order before merging the grain delta.
            density_grain = compose_density_accident_master(
                formed_density_cmy,
                accident_maps,
                chemical_stain_layer_scale=accident_stain_scale,
                surface_silver_layer_scale=accident_plating_layer_scale,
                reticulation_layer_scale=accident_reticulation_layer_scale,
            )
            merge_layer_grain = True
        elif accident_density_aliases_formed:
            density_grain = optical_layer_density
            merge_layer_grain = False
        else:
            density_grain = processed_density_cmy
            merge_layer_grain = True
        if merge_layer_grain:
            height, width = density_grain.shape[:2]
            merge_rows = max(1, min(height, int(2_000_000 / max(width, 1))))
            for start in range(0, height, merge_rows):
                stop = min(start + merge_rows, height)
                density_grain[start:stop] += (
                    optical_layer_density[start:stop] - formed_density_cmy[start:stop]
                )
            np.maximum(density_grain, 0.0, out=density_grain)
    else:
        density_grain = (
            compose_density_accident_master(
                formed_density_cmy,
                accident_maps,
                chemical_stain_layer_scale=accident_stain_scale,
                surface_silver_layer_scale=accident_plating_layer_scale,
                reticulation_layer_scale=accident_reticulation_layer_scale,
            )
            if accident_density_deferred
            else processed_density_cmy
        )
        optical_layer_density = formed_density_cmy
    # The local response is a formation-to-grain handoff, not a permanent
    # optical archive or scanner input. Its only image consumers have finished.
    grain_response_output=None
    per_coating_grain_applied = coating_grain is not None
    if not bath_dyes or coating_grain is not None and coating_grain.external_grain is None:
        coating_grain = None
    if silver_grain_plan is not None and silver_grain_plan.local_parameters is not None:
        silver_grain_plan=replace(silver_grain_plan,local_parameters=None)
    if is_monochrome_material(config) and not discard_formation_layer_masters:
        density_grain = np.repeat(density_grain.mean(axis=-1, keepdims=True), 3, axis=-1)

    spectral_post_process = project_layer_grain(
        formed_optical_density_rgb, optical_layer_density, formed_density_cmy, density_grain,
        accident_components, absorption_matrix=config.film.dye_absorption_matrix,
        monochrome=is_monochrome_material(config),
        optical_layer_density_is_effective_delta=optical_layer_density_is_effective_delta,
        write_compatibility_master=consume_layer_density_for_deferred_accidents,
        spectral_components=spectral_components, external_spectral=external_spectral,
        spectral_grain_range=(spectral_grain_range if spectral_grain_totals is not None
                              and not independent_silver_only_grain else None),
        independent_silver=silver_grain_plan is not None,
    )
    del accident_components
    if spectral_grain_totals is not None:
        conserve_spectral_grain_totals(spectral_components, spectral_grain_totals)
    if bath_records is not None or (coating_grain is not None and bath_dyes and coating_grain.external_grain is not None):
        density_grain = project_bath_dye_grain(
            bath_records or coating_grain, bath_dyes, bath_products, stock_dyes, formed_optical_density_rgb,
            density_grain, formed_density_cmy, absorption_matrix=config.film.dye_absorption_matrix,
            spectral_components=spectral_components, spectral_post_process=spectral_post_process,
            discard_formation_layer_masters=discard_formation_layer_masters,
        )
    if coating_grain is not None:
        bath_records = coating_grain.bath_response
    del coating_grain
    bath_factors = bath_records.factors if bath_records is not None else None
    del bath_records
    del processed_density_cmy
    del optical_layer_density
    optical_component_contract = {
        "formed_material": "FilmFinalMedium component densities",
        "layer_grain": "emulsion-only CMY/layer density delta -> dye absorption matrix",
        "chemical_stain": "separate deposit density -> RGB optical density",
        "surface_silver": "neutral broadband RGB optical density",
        "reticulation": (
            "gelatin/emulsion structural density -> neutral broadband RGB optical density"
        ),
        "retained_silver_grain": (
            "coordinate-stable neutral density -> RGB optical master"
            if silver_grain_plan is not None
            else "disabled; density component only"
        ),
    }
    del accident_maps

    medium_contract = developed_medium_contract(config, process_trace=(reduced_process_payload or {}).get("process_trace", ()))
    is_positive = str(medium_contract["image_polarity"]) == "positive"
    if discard_formation_layer_masters:
        # The private formed-layer buffer may already contain a grain delta.
        # The legacy adapter only inspects whether any density exists; retain
        # that frozen fact in a tiny proxy instead of keeping an image-sized
        # compatibility master alive for metadata construction.
        contract_density = np.full(
            (1, 1, 3),
            1.0 if formed_density_has_material else 0.0,
            dtype=np.float32,
        )
    else:
        contract_density = density_grain
    final_medium_contract = _legacy_final_medium_contract(
        contract_density,
        config,
        medium_contract,
    )
    del contract_density
    if config.film.optical_evidence is not None:
        from film_foundry.contracts.optical_evidence import evidence_report
        final_medium_contract["optical_evidence"] = evidence_report(config.film)
    if reduced_process_payload is not None:
        final_medium_contract.update(reduced_process_payload)
        pool_observation = final_medium_contract.get("material_pool_optical_observation")
        optical_observation = final_medium_contract.get("optical_observation")
        if isinstance(pool_observation, dict) and isinstance(optical_observation, dict):
            # The process result owns final base/mask state. Preserve legacy
            # density anchors while replacing only material-pool optics.
            optical_observation.update(pool_observation)
            if medium_contract["view_mode"] == "transmissive" and "masking_coupler_remaining" in pool_observation:
                from .base_optics import base_type
                medium_contract["base_type"] = base_type(config.film, pool_observation["masking_coupler_remaining"])
    if bath_dyes is not None:
        from .film_process.dye_archive import describe
        inventory = describe(config.film, config.chemistry, final_medium_contract.get("process_trace", ()))
        if inventory:
            final_medium_contract["bath_dye_inventory"] = inventory
            if stock_dyes:
                cross = final_medium_contract.get("cross_process")
                if cross is not None:
                    cross["material_color_system"] = "preloaded_image_dye"
                if final_medium_contract["components"].get("dye"):
                    medium_contract["color_system"] = {"positive": "positive_dye", "negative": "color_negative_dye"}.get(
                        medium_contract["image_polarity"], "image_dye")
            if final_medium_contract.get("cross_process") and is_monochrome_material(config):
                formed = any(any(spec["formed_by_layer"]) for spec in inventory["products"].values())
                final_medium_contract["cross_process"]["dye_formed"] = formed
                if final_medium_contract["components"].get("dye"):
                    medium_contract["color_system"] = "positive_dye" if is_positive else "color_negative_dye"
            for key in inventory["products"]:
                if key not in bath_dyes:
                    bath_dyes[key] = np.broadcast_to(np.float32(0), (*frame_shape[:2], len(inventory["layer_ids"])))
        else:
            bath_dyes = None
    if "material_polarity_response" in medium_contract:
        final_medium_contract["material_polarity_response"] = medium_contract["material_polarity_response"]
        final_medium_contract["program_reference_polarity"] = medium_contract["program_reference_polarity"]
    from film_foundry.contracts.relief_response import material_response
    final_medium_contract["relief_response"] = material_response(config.film)
    from film_foundry.contracts.film_time import record as time_history_record
    time_record=time_history_record(config)
    if colored_layers:
        final_medium_contract["colored_coupler_layers"] = colored_layers
    if time_record is not None:final_medium_contract['time_history']=time_record
    from film_foundry.core.film_process.reciprocity import exposure_record
    duration = (exposed_latent.exposure_duration_seconds if exposed_latent is not None
                else config.exposure.duration_seconds)
    capture_record = exposure_record(config.film, duration, 1 if is_monochrome_material(config) else 3)
    if capture_record is not None:
        final_medium_contract['exposure_conditions'] = capture_record
    captured_filter = exposed_latent.lens_filter if exposed_latent is not None else config.exposure.lens_filter
    if config.exposure.film_side == 'base':
        final_medium_contract['film_side'] = 'base'
        if exposed_latent is None or exposed_latent.rear_optics is not None:
            from film_foundry.contracts.film_exposure import rear_optics
            final_medium_contract['rear_optics'] = rear_optics(config.exposure.rear_optics)
    if config.film.ordered_coatings:
        final_medium_contract["coating_stack"] = config.film.coating_stack
    if roll_window is not None:
        final_medium_contract["roll_window"] = asdict(roll_window)
        final_medium_contract["halide_pattern"] = copy.deepcopy(config.film.halide_pattern)
    if captured_filter is not None:
        final_medium_contract['lens_filter'] = dict(captured_filter)
    final_medium_contract["development_adjacency"] = adjacency_audit
    final_medium_contract["dir_material_response"] = dir_audit
    if has_silver_plating_map:
        final_medium_contract["surface_deposits"] = {
            "metallic_silver": {
                "representation": "neutral_broadband_surface_density_v1",
                "control_strength": float(config.chemistry.silver_plating),
                "source": "rapid_or_monobath_processing_accident",
            }
        }
    if "reticulation" in accident_map_name_set:
        final_medium_contract["emulsion_damage"] = {
            "reticulation": {
                "stage": "post_process_emulsion_structure_density",
                "representation": "bounded_gelatin_structure_density_v1",
                "control_strength": float(
                    config.chemistry.reticulation_strength
                ),
                "spectral_model": "neutral_broadband",
                "clear_support_affected": False,
                "scanner_owned": False,
                "temperature_shock_inferred_from_single_bath": False,
            }
        }
    final_medium_contract["material_degradation"] = {
        "strength": float(np.clip(config.film.material_degradation, 0.0, 1.0)),
        "speed_loss_stops_at_full_strength": float(config.film.degradation_speed_loss_stops),
        "fog_density_rgb_at_full_strength": tuple(
            float(value) for value in config.film.degradation_fog_density_rgb
        ),
        "layer_balance_at_full_strength": tuple(
            float(value) for value in config.film.degradation_layer_balance
        ),
    }
    final_medium_contract["extreme_exposure_latent_tail"] = {
        "stage": "material_exposure_to_latent_state",
        "enabled": bool(config.film.extreme_exposure_reversal_strength > 0.0),
        "strength": float(config.film.extreme_exposure_reversal_strength),
        "start_loge": tuple(
            float(value)
            for value in config.film.extreme_exposure_reversal_start_loge
        ),
        "transition_width_loge": float(config.film.extreme_exposure_reversal_width),
        "curve_join": "c1_smoothstep_from_ordinary_shoulder",
        "scope": "research_only_exceptional_material",
        "ordinary_stock_default": "disabled_shoulder_to_dmax",
        "not_sabattier_reexposure": True,
        "scanner_owned": False,
    }
    final_medium_contract["halation_formation"] = {
        "stage": "pre_latent_exposure",
        "enabled": bool(config.enable_halation),
        "applied": bool(
            config.enable_halation
            and float(config.film.halation_strength) > 0.0
            and (
                halation_return_model == "compatibility_rgb"
                or (
                    configured_layer_weights is not None
                    and float(configured_layer_weights.max(initial=0.0)) > 0.0
                )
            )
        ),
        "return_model": halation_return_model,
        "source_model": implementation_plan.halation_source_model,
        "execution_mode": implementation_plan.execution_mode,
        "strength": float(config.film.halation_strength),
        "layer_return_weights": (
            tuple(float(value) for value in config.film.halation_layer_return_weights)
            if halation_return_model == "layer_selective"
            else None
        ),
        "spread_scale_weights": (
            tuple(float(value) for value in config.film.halation_spread_scale_weights)
            if halation_return_model == "layer_selective"
            else None
        ),
        "legacy_after_halation_history": (
            "pre_layer_rgb_exposure"
            if halation_return_model == "layer_selective"
            else "compatibility_rgb_exposure_with_return"
        ),
    }
    from film_foundry.core.carbon_backing import exposure_return
    backing_at_exposure = exposure_return(config.film.carbon_backing)
    filter_path = rear_filter_path(config.film, config.exposure.film_side,
                                   layer_addition=config.film.halation_return_model == "layer_selective")
    if filter_path is not None:
        final_medium_contract["halation_formation"]["rear_filter_path"] = filter_path
    if backing_at_exposure is not None:
        final_medium_contract["halation_formation"]["backing_at_exposure"] = {
            **backing_at_exposure,
            "evaluation": "already_frozen_in_latent" if exposed_latent is not None else "pre_latent",
        }
    final_medium_contract["emulsion_highlight_spread_formation"] = {
        **COMPACT_EMULSION_HIGHLIGHT_SPREAD_PLAN.as_dict(),
        "enabled": bool(config.film.emulsion_highlight_spread_strength > 0.0),
        "applied": bool(emulsion_spread_applied),
        "strength": float(config.film.emulsion_highlight_spread_strength),
        "radius_relative_to_short_edge": float(
            config.film.emulsion_highlight_spread_radius
        ),
        "highlight_threshold": float(
            config.film.emulsion_highlight_spread_threshold
        ),
        "highlight_softness": float(
            config.film.emulsion_highlight_spread_softness
        ),
        "layer_radius_scales": tuple(
            float(value)
            for value in config.film.emulsion_highlight_spread_layer_radius_scales
        ),
        "layer_strengths": tuple(
            float(value)
            for value in config.film.emulsion_highlight_spread_layer_strengths
        ),
        "work_shape": emulsion_spread_work_shape,
        "source_detection": "full_resolution_per_material_layer_before_work_grid",
        "destination": "material_layer_exposure_before_latent_curve",
        "support_or_backing_return": False,
        "scanner_owned": False,
    }
    final_medium_contract["silver_grain_formation"] = {
        "stage": "component_specific_optical_density",
        "enabled": bool(silver_grain_plan is not None),
        "applied": bool(independent_silver_grain_applied),
        "source_component": "FilmFinalMedium.metallic_silver",
        "destination": "derived_optical_density_rgb",
        "spectral_model": "neutral_broadband",
        "random_field": "global_coordinate_counter_v1",
        "tile_invariant": True,
        "strength": (
            None if silver_grain_plan is None else float(silver_grain_plan.strength)
        ),
        "radius": (
            None if silver_grain_plan is None else float(silver_grain_plan.radius)
        ),
        "clump_mix": (
            None if silver_grain_plan is None else float(silver_grain_plan.clump_mix)
        ),
        "legacy_density_grain_semantics": "compatibility_layer_master_only",
    }
    final_medium_contract["emulsion_grain_formation"] = {
        "stage": "material_layer_density",
        "enabled": bool(config.enable_grain and not independent_silver_only_grain),
        "applied": bool(config.enable_grain and not independent_silver_only_grain),
        "model": implementation_plan.emulsion_grain_model,
        "execution_mode": implementation_plan.execution_mode,
        "work_long_edge": _processing_work_long_edge(config, "grain"),
        "preserves_requested_output_shape": True,
        "source_component": "formed_material_layer_density",
        "scanner_owned": False,
    }
    if per_coating_grain_applied:
        for key in ("emulsion_grain_formation", "silver_grain_formation"):
            final_medium_contract[key]["random_field_scope"] = "per_emulsion_coating_v1"
    if use_bath_history and local_enabled(config.chemistry) and implementation_plan.local_grain_response_enabled:
        final_medium_contract['silver_grain_formation']['parameter_scope']='frame_summary_with_local_retained_response'
        final_medium_contract['emulsion_grain_formation']['response']='retained_mass_weighted_local_v2'
    if bath_factors is not None:
        final_medium_contract["emulsion_grain_formation"].update(
            source_component="retained_bath_dyes",
            random_field_scope="per_emulsion_coating_v1" if per_coating_grain_applied else "shared_bath_record_v1",
            bath_grain_factors={key: dict(zip(("grain_factor","grain_radius_factor","grain_clump_factor"), values))
                                for key, values in bath_factors.items()})
    final_medium_contract["execution_implementation"] = (
        implementation_plan.as_dict()
    )
    if reduction_audit is not None:
        final_medium_contract['execution_implementation']['omissions'] = reduction_audit
    final_medium_contract["light_piping_formation"] = {
        **REDUCED_LIGHT_PIPING_PLAN.as_dict(),
        "enabled": bool(
            float(config.film.light_piping_strength) > 0.0
            and str(config.film.light_piping_edge_mode).strip().lower() != "none"
        ),
        "applied": bool(light_piping_applied),
        "edge_mode": str(config.film.light_piping_edge_mode).strip().lower(),
        "resolved_edge_weights_top_right_bottom_left": light_piping_edge_weights,
        "strength": float(config.film.light_piping_strength),
        "depth_scale": float(config.film.light_piping_depth),
        "layer_weights": tuple(
            float(value) for value in config.film.light_piping_layer_weights
        ),
        "source_policy": "declared_frame_edges_only",
        "reads_scene_pixels": False,
        "scanner_owned": False,
    }
    native_polarity = str(config.film.image_polarity).strip().lower()
    final_polarity = str(medium_contract["image_polarity"]).strip().lower()
    existing_cross = final_medium_contract.get("cross_process")
    cross_payload = dict(existing_cross) if isinstance(existing_cross, dict) else {}
    coating_program = config.chemistry.coating_program
    if config.wet_light_requires_layers:
        from .base_optics import base_and_mask_density, spectral_mask_present
        _, uniform_mask = base_and_mask_density(config.film)
        if any(uniform_mask) or spectral_mask_present(config.film.spectral_material_profile):
            final_medium_contract["wet_exposure_mask_scope"] = "unlocated_integral_mask_omitted"
    if coating_program and not is_monochrome_material(config):
        baths = coating_program["objects"]["working_baths"]
        sources = {
            operation["bath"]: baths[operation["bath"]].get("coupling_model", "external_only")
            for operation in coating_program["sequence"]
            if "bath" in operation and "product" in baths[operation["bath"]]
        }
        composition = (config.film.reaction_profile or {}).get("composition", {})
        if sources and composition.get("incorporated_couplers") != "absent":
            cross_payload.update(material_color_system="color_coupler", bath_coupling_models=sources)
    if native_polarity != final_polarity or cross_payload:
        cross_payload.update(
            {
                "material_process": config_medium_process(config),
                "program_process": str(medium_contract["medium_process"]),
                "material_polarity": native_polarity,
                "final_polarity": final_polarity,
            }
        )
        final_medium_contract["cross_process"] = cross_payload

    # History arrays have completed all formation-side reads.  Clamp their
    # private buffers in place and transfer them instead of allocating a clip
    # result and then copying that result again through astype().  Disabled MTF
    # or halation may make two histories alias; preserve the public fields as
    # independently mutable snapshots in that case.
    if discard_history or exposed_latent is not None:
        # Output-only callers have no consumer for these already-completed
        # formation stages. Keep explicit, independently owned empty sentinels
        # so the state shape is unambiguous without retaining three image-sized
        # buffers. Persisted and diagnostic media never select this policy.
        # Develop-from-latent also has no stored pre-process history arrays.
        linear_input_output = np.empty((0, 0, 3), dtype=np.float32)
        after_mtf_output = np.empty((0, 0, 3), dtype=np.float32)
        after_halation_output = np.empty((0, 0, 3), dtype=np.float32)
    else:
        linear_input_output = np.asarray(linear_input, dtype=history_dtype)
        after_mtf_output = np.asarray(after_mtf_history, dtype=history_dtype)
        after_halation_output = np.asarray(after_halation_history, dtype=history_dtype)
        np.clip(linear_input_output, 0.0, 1.0, out=linear_input_output)
        np.clip(after_mtf_output, 0.0, 1.0, out=after_mtf_output)
        np.clip(after_halation_output, 0.0, 1.0, out=after_halation_output)
        if np.shares_memory(linear_input_output, after_mtf_output):
            after_mtf_output = after_mtf_output.copy()
        if np.shares_memory(linear_input_output, after_halation_output) or np.shares_memory(
            after_mtf_output,
            after_halation_output,
        ):
            after_halation_output = after_halation_output.copy()

    from film_foundry.core.process_operations import form_process_surface,surface_density_rows,prepare_surface_observer,source_bath_rows
    if prepared_process_surface is None:
        process_surface,surface_audit=form_process_surface(config,frame_shape,rng,program=operation_program)
    else:
        from film_foundry.core.process_operations import finish_process_surface_texture
        process_surface,surface_audit=prepared_process_surface
        finish_process_surface_texture(config,process_surface,rng)
    del prepared_process_surface
    if config.chemistry.silver_plating > 0 and not config.chemistry.legacy_optical_artifacts:
        balance = surface_audit["balance"] if surface_audit else {}
        final_medium_contract["surface_deposits"] = {"metallic_silver": {
            "representation": "surface_inventory_mg_m2", "control_strength": float(config.chemistry.silver_plating),
            "supplied_mg_m2": balance.get("silver_supplied_mg_m2", 0.),
            "remaining_mg_m2": balance.get("silver_deposited_mg_m2", 0.),
            "discharged_mg_m2": balance.get("silver_discharged_mg_m2", 0.),
        }}
    emulsion_coverage=None;covered_density=None
    if inhibitor_audit is not None:final_medium_contract['bath_inhibitor']=inhibitor_audit
    if fixing_audit is not None:final_medium_contract['premature_fixing']=fixing_audit
    if reserved_stock or process_surface is not None:
        if formed_optical_density_rgb is None:raise ValueError('Surface operations require an optical material master')
        if not discard_formation_layer_masters and np.shares_memory(density_grain,formed_density_cmy):density_grain=density_grain.copy()
        from film_foundry.core.emulsion_integrity import form_optical_ownership
        ownership = surface_audit if process_surface is not None else {}
        if reserved_stock:
            final_medium_contract["artwork_reserve"] = "uncoated_support_v1"
            ownership["stock_coverage"] = "uncoated_support_v1"
        emulsion_coverage,covered_density=form_optical_ownership(config,process_surface,ownership,formed_optical_density_rgb,
            density_grain,spectral_components,spectral_post_process,final_medium_contract,retain_layers=not discard_formation_layer_masters,coverage_override=transported_coverage)
        if reserved_stock and process_surface is None and "ownership" in ownership:
            final_medium_contract["coating_ownership"] = ownership["ownership"]
        if emulsion_coverage is not None:spectral_post_process=None
    if process_surface is not None:
        if ((bath_dyes or colored_layers) and "emulsion_coverage" in process_surface and transported_coverage is None
                and surface_audit.get("primary_emulsion_model") != "ordered_pool_removal_v1"):
            from .process_operations import sample_control_rows
            coverage_field = process_surface["emulsion_coverage"]
            if colored_layers and not colored_coupler_amounts.flags.writeable:
                colored_coupler_amounts = colored_coupler_amounts.copy()
            for start in range(0, frame_shape[0], max(1, 500000 // frame_shape[1])):
                stop = min(frame_shape[0], start + max(1, 500000 // frame_shape[1]))
                coverage = sample_control_rows(coverage_field, frame_shape[:2], start, stop)
                if colored_layers:
                    colored_coupler_amounts[start:stop] *= coverage[..., None]
                for pool in (bath_dyes or {}).values():
                    if pool.flags.writeable:
                        pool[start:stop] *= coverage[..., None]
        if spectral_components is not None and spectral_post_process is None:spectral_post_process=np.zeros_like(formed_optical_density_rgb)
        inverse=pseudoinverse_3x3(config.film.dye_absorption_matrix)
        h,w=frame_shape[:2];rows=max(1,min(h,500000//max(w,1)))
        surface_observer=prepare_surface_observer(process_surface)
        for start in range(0,h,rows):
            stop=min(h,start+rows);delta=surface_density_rows(process_surface,surface_audit,frame_shape,start,stop,prepared=surface_observer)
            formed_optical_density_rgb[start:stop]+=delta
            np.maximum(formed_optical_density_rgb[start:stop],0.,out=formed_optical_density_rgb[start:stop])
            if spectral_post_process is not None:spectral_post_process[start:stop]+=delta
            if not discard_formation_layer_masters:
                proxy=delta.mean(axis=-1,keepdims=True) if is_monochrome_material(config) else np.einsum('...r,lr->...l',delta,inverse)
                density_grain[start:stop]+=proxy
                np.maximum(density_grain[start:stop],0.,out=density_grain[start:stop])
        del surface_observer
        final_medium_contract['process_surface']=surface_audit
    if passive_layers:
        final_medium_contract["non_imaging_layers"] = list(passive_layers)
        clear_base_optical_density_rgb = clear_base_optical_density_rgb + np.sum(
            [s["permanent_density_rgb"] for s in passive_layers], axis=0, dtype=np.float32)
        if spectral_components is not None and spectral_post_process is None:
            spectral_post_process = np.zeros_like(formed_optical_density_rgb)
        if not discard_formation_layer_masters:
            if np.shares_memory(density_grain, formed_density_cmy):
                density_grain = density_grain.copy()
            inverse = pseudoinverse_3x3(config.film.dye_absorption_matrix)
        rows = max(1, min(frame_shape[0], 500000 // frame_shape[1]))
        for start in range(0, frame_shape[0], rows):
            target = slice(start, start + rows)
            block = non_imaging_pools if non_imaging_pools.shape[:2] == (1, 1) else non_imaging_pools[target]
            delta = non_imaging_density(block, passive_layers)
            formed_optical_density_rgb[target] += delta
            if spectral_post_process is not None:
                spectral_post_process[target] += delta
            if not discard_formation_layer_masters:
                proxy = delta.mean(axis=-1, keepdims=True) if is_monochrome_material(config) else np.einsum("...r,lr->...l", delta, inverse)
                np.maximum(density_grain[target] + proxy, 0., out=density_grain[target])
    if process_events:
        final_medium_contract['process_operations']={'model':config.chemistry.process_events['model'],'events':process_events,'scanner_owned':False}
    if discard_formation_layer_masters:
        # Immediate output has already transferred every layer/material
        # contribution into the authoritative RGB optical master. Do not
        # recreate two full compatibility masters solely for the caller to
        # discard at the next boundary.
        formed_density_cmy = np.empty((0, 0, 3), dtype=np.float32)
        density_grain = np.empty((0, 0, 3), dtype=np.float32)

    # All resident masters were allocated inside this formation call, so transfer
    # their existing float32 buffers into the returned state.  The historical
    # unconditional astype() calls copied up to two extra full RGB frames at
    # the return boundary.  Preserve the public mutation isolation contract if
    # a disabled-effect path legitimately aliases the formed/composite master,
    # and guard against the read-only optical snapshot sharing either buffer.
    formed_density_output = np.asarray(formed_density_cmy, dtype=np.float32)
    density_grain_output = np.asarray(density_grain, dtype=np.float32)
    optical_density_output = (
        None
        if formed_optical_density_rgb is None
        else np.asarray(formed_optical_density_rgb, dtype=np.float32)
    )
    if np.shares_memory(formed_density_output, density_grain_output):
        density_grain_output = density_grain_output.copy()
    if optical_density_output is not None:
        if np.shares_memory(optical_density_output, formed_density_output):
            formed_density_output = formed_density_output.copy()
        if np.shares_memory(optical_density_output, density_grain_output):
            density_grain_output = density_grain_output.copy()

    dye_artwork = roll_window is not None and has_field(config.film.halide_pattern, "dye")
    base_artwork = roll_window is not None and has_field(config.film.halide_pattern, "base")
    if dye_artwork or base_artwork:
        from .roll_coating import sample_field
        if spectral_components is not None and spectral_post_process is None:
            spectral_post_process = np.zeros_like(optical_density_output)
        for rows, u, v in roll_window.blocks(0, roll_window.height):
            dye_density = roll_window.dye_density(config.film, u, v) if dye_artwork else 0.
            if base_artwork:
                dye_density = dye_density + sample_field(u, v, config.film.halide_pattern, "base")
            optical_density_output[rows] += dye_density
            if spectral_post_process is not None:
                spectral_post_process[rows] += dye_density
        if dye_artwork:
            final_medium_contract["artwork_dye"] = "fixed_front_coat_cmy_v1"
        if base_artwork:
            final_medium_contract["artwork_base"] = "printed_support_v1"
    if material_geometry is not None:
        final_medium_contract["material_geometry"] = material_geometry.as_dict()
        final_medium_contract["emulsion_grain_formation"]["spatial_scale_factor"] = material_geometry.radius_factor
    if spectral_profile is not None:
        final_medium_contract["spectral_exposure_profile"] = spectral_profile.as_dict()
        final_medium_contract["execution_implementation"]["component_models"]["exposure_mapping"] = spectral_profile.model
    if material_spectrum is not None:
        final_medium_contract["execution_implementation"]["component_models"]["spectral_material"] = material_spectrum.model
        final_medium_contract["spectral_grain_formation"] = {
            "model": SPECTRAL_GRAIN_MODEL,
            "enabled": bool(config.enable_grain),
            "emulsion_field_model": implementation_plan.emulsion_grain_model,
            "independent_silver_applied": bool(spectral_silver_grain_applied),
            "destination": "spectral_medium.component_amounts",
            "conserved_components": ["dye_c", "dye_m", "dye_y", "metallic_silver"],
            "normalization_scope": "full_frame_per_component",
            "scanner_owned": False,
        }
        if spectral_post_process is not None:
            final_medium_contract["spectral_post_process_formation"] = {
                "model": SPECTRAL_POST_PROCESS_MODEL,
                "source_components": sorted((set(accident_map_names) & {"chemical_stain", "silver_plating", "reticulation"})
                    | ({"process_surface"} if process_surface is not None else set())
                    | ({"bath_supplied_dye"} if rgb_bath_product else set())
                    | ({"colored_masking_coupler"} if colored_layers else set())
                    | ({"artwork_dye"} if dye_artwork else set())
                    | ({"artwork_base"} if base_artwork else set())),
                "stage": "final_medium_optical_overlay",
                "destination": SPECTRAL_POST_PROCESS_ARRAY_KEY,
                "scanner_owned": False,
            }
    if config.chemistry.incident_identity_seed is not None:
        final_medium_contract["incident_identity"]={
            "model":"roll_batch_incident_identity_v1",
            "seed":int(config.chemistry.incident_identity_seed),
            "gate_reference_long_edge":900,
            "grain_scope":"frame_rng",
            "gate_source":"frozen_latent" if exposed_latent is not None else "current_exposure",
        }

    if config.chemistry.incident_frame_seed is not None:
        final_medium_contract["incident_frame_seed"] = config.chemistry.incident_frame_seed

    # 组装最终介质。扫描只读这份结果。
    if colored_layers:
        from .base_optics import base_type
        medium_contract["base_type"] = base_type(config.film, np.any(colored_coupler_amounts))
        # A negative's unexposed reference retains the layer mask that survived
        # processing. Compute that contribution once, outside the image tiles.
        # A spatially treated strip has no single authoritative rebate sample.
        reference_mode = "base_without_layer_mask"
        if (medium_contract["image_polarity"] == "negative" and medium_contract["view_mode"] == "transmissive"
                and clear_base_optical_density_rgb is not None and not config.film.halide_pattern
                and not (config.chemistry.process_events or {}).get("events")
                and config.film.spectral_material_profile is None):
            develop_reference = develop_bw_negative_reduced if _uses_reduced_bw_negative(config) else develop_color_negative_reduced
            coupon = develop_reference(np.zeros((1, 1, 3), np.float32), config.film, config.chemistry,
                                       coupled_intervals=implementation_plan.coupled_intervals,
                                       retain_latent_fraction=False, retain_grain_moments=False,
                                       exposure_duration_seconds=config.exposure.duration_seconds)
            clear_base_optical_density_rgb = (clear_base_optical_density_rgb
                                              + coupon.process_result.final_medium.colored_coupler_density_rgb[0, 0])
            reference_mode = "nominal_unexposed_layer_mask"
        final_medium_contract["scan_reference_layer_mask"] = reference_mode
    from film_foundry.contracts.coating_stack import support_reflectance
    reflector = support_reflectance(config.film.coating_stack)
    if reflector is not None:
        from .optical_relay import support_density
        floor = support_density(reflector)
        np.maximum(optical_density_output, 0., out=optical_density_output)
        optical_density_output *= 2.
        optical_density_output += floor
        if clear_base_optical_density_rgb is not None:
            clear_base_optical_density_rgb = np.maximum(clear_base_optical_density_rgb, 0.) * 2. + floor
        medium_contract.update(view_mode="reflective", base_type="opaque_reflecting_support")
        final_medium_contract.update(view_mode="reflective", support_reflectance_rgb=reflector)
    negative = DevelopedNegative(
        process_surface=process_surface,
        non_imaging_pools=non_imaging_pools,
        colored_coupler_amounts=colored_coupler_amounts,
        bath_dyes=bath_dyes,
        spectral_medium=(None if material_spectrum is None else SpectralMedium(
            material_spectrum, spectral_components, tuple(spectral_base), spectral_post_process,
            emulsion_coverage=emulsion_coverage,covered_density_rgb=covered_density)),
        linear_input=linear_input_output,
        after_mtf=after_mtf_output,
        after_halation=after_halation_output,
        density_cmy=formed_density_output,
        density_grain=density_grain_output,
        optical_density_rgb=optical_density_output,
        clear_base_optical_density_rgb=(
            None
            if clear_base_optical_density_rgb is None
            else tuple(float(value) for value in clear_base_optical_density_rgb)
        ),
        medium_family=str(medium_contract["medium_family"]),
        medium_process=str(medium_contract["medium_process"]),
        image_polarity=str(medium_contract["image_polarity"]),
        view_mode=str(medium_contract["view_mode"]),
        base_type=str(medium_contract["base_type"]),
        color_system=str(medium_contract["color_system"]),
        compatible_interpreters=tuple(str(v) for v in medium_contract["compatible_interpreters"]),
        metadata={
            "runtime_config": material_runtime_config,
            "stage": "developed_reflection_print" if reflector is not None else {"positive": "developed_positive_transparency", "negative": "developed_negative",
                      "undetermined": "developed_transmissive"}.get(medium_contract["image_polarity"], "developed_medium"),
            "medium": config.medium,
            "medium_family": str(medium_contract["medium_family"]),
            "medium_process": str(medium_contract["medium_process"]),
            "image_polarity": str(medium_contract["image_polarity"]),
            "view_mode": str(medium_contract["view_mode"]),
            "base_type": str(medium_contract["base_type"]),
            "color_system": str(medium_contract["color_system"]),
            "compatible_interpreters": tuple(str(v) for v in medium_contract["compatible_interpreters"]),
            "film_process_model": final_medium_contract,
            "density_formation": str(final_medium_contract["representation"]),
            "light_leak_strength": float(config.chemistry.light_leak_strength),
            "light_leak_template": str(config.chemistry.light_leak_template),
            "light_leak_secondary_template": str(
                config.chemistry.light_leak_secondary_template
            ),
            "light_leak_mix": str(config.chemistry.light_leak_mix),
            "light_leak_mask_path": str(config.chemistry.light_leak_mask_path),
            "light_leak_placement": str(config.chemistry.light_leak_placement),
            "light_leak_pattern": (
                None
                if light_leak_pattern is None
                else asdict(
                    resolve_light_leak_pattern(
                        light_leak_pattern,
                        config.chemistry,
                    )
                )
            ),
            "light_leak_secondary_pattern": (
                None
                if light_leak_secondary_pattern is None
                else asdict(light_leak_secondary_pattern)
            ),
            "chemical_stain": float(config.chemistry.chemical_stain),
            "process_control": {**process_control_trace(config,resolved_baths=source_bath_rows(config,operation_program)),'effect_intent':intent_audit,'couplings':describe_process_couplings(config)},
            "silver_plating": float(config.chemistry.silver_plating),
            "uneven_development": float(config.chemistry.uneven_development),
            "reticulation_strength": float(
                config.chemistry.reticulation_strength
            ),
            "dye_damage_strength": float(config.chemistry.dye_damage_strength),
            "exposure_occlusion_dust": float(config.chemistry.exposure_occlusion_dust),
            "exposure_occlusion_hair": float(config.chemistry.exposure_occlusion_hair),
            "exposure_occlusion_insect": float(config.chemistry.exposure_occlusion_insect),
            "exposure_occlusion_debris": float(config.chemistry.exposure_occlusion_debris),
            "exposure_occlusion_identity_seed": config.chemistry.exposure_occlusion_identity_seed,
            "incident_identity_seed": config.chemistry.incident_identity_seed,
            "has_exposure_occlusion_map": has_exposure_occlusion_map,
            "imprint_style": str(config.film_border.imprint_style),
            "imprint_side": str(config.film_border.imprint_side),
            "has_edge_imprint_map": has_edge_imprint_map,
            "development_adjacency_strength": float(
                config.chemistry.development_adjacency_strength
            ),
            "development_adjacency": adjacency_audit,
            "dir_material_response": dir_audit,
            "has_light_leak_map": has_light_leak_map,
            "accident_maps": accident_map_names,
            "accident_stages": {
                "exposure_occlusion": "pre_latent_exposure",
                "edge_imprint": "pre_latent_exposure",
                "light_leak": "pre_latent_exposure",
                "uneven_development": "development_formation",
                "chemical_stain": "post_process_component_density",
                "silver_plating": "post_process_surface_silver_density",
                "reticulation": "post_process_emulsion_structure_density",
                "dye_damage": "process_operator_material_dye_pool",
            },
            "optical_master_role": "derived_immutable_scanner_input",
            "optical_master_components": optical_component_contract,
            **(
                {
                    "stage_storage": {
                        "profile": "scan_optical_only_v1",
                        "layer_masters": "discarded_during_optical_compose",
                        "optical_master": "resident_authoritative",
                        "reversible_full_path": (
                            "retain_layer_masters=True or reference topology"
                        ),
                    }
                }
                if discard_formation_layer_masters
                else {}
            ),
            **(
                {
                    "prototype": "unified_silver_halide_pool_v1",
                    "positive_density_contrast": float(config.film.positive_density_contrast),
                    "positive_density_bias": float(config.film.positive_density_bias),
                    "positive_latitude_compression": float(config.film.positive_latitude_compression),
                    "positive_dye_saturation": float(config.film.positive_dye_saturation),
                    "positive_midtone_density": float(config.film.positive_midtone_density),
                    "positive_shadow_toe": float(config.film.positive_shadow_toe),
                    "positive_shadow_toe_width": float(config.film.positive_shadow_toe_width),
                    "positive_highlight_shoulder": float(config.film.positive_highlight_shoulder),
                    "positive_highlight_shoulder_width": float(config.film.positive_highlight_shoulder_width),
                    "positive_highlight_chroma_retention": float(config.film.positive_highlight_chroma_retention),
                    "positive_shadow_chroma_retention": float(config.film.positive_shadow_chroma_retention),
                    "mask_bleach_completion": float(config.chemistry.mask_bleach_completion),
                }
                if is_positive
                else {}
            ),
        },
    )
    if exposed_latent is not None:
        storage = dict(negative.metadata.get("stage_storage") or {})
        storage["history"] = "unavailable"
        storage["source"] = "developed_from_latent"
        negative.metadata["stage_storage"] = storage
    from .formed_film_border import border_snapshot, form_film_border
    frozen_border = (exposed_latent.film_border_snapshot if exposed_latent is not None
                     else border_snapshot(material_runtime_config.film_border, edge_rgb))
    film = form_film_border(negative, material_runtime_config, frozen_border, tiled_program_kind,
                            exposed_holes=strip_holes if strip_layout is not None else None)
    if geometry_output is not None:
        film = geometry_output.finish(film, surface_audit, operation_program)
    return film


def _positive_transparency_density_from_negative_proxy(
    negative_density: np.ndarray,
    config: DarkroomConfig,
) -> np.ndarray:
    """Convert the shared H-D exposure proxy into a slide-like positive density."""
    d_min = np.asarray(config.film.density_min, dtype=np.float32).reshape(1, 1, 3)
    d_max = np.asarray(config.film.density_max, dtype=np.float32).reshape(1, 1, 3)
    density_range = np.maximum(d_max - d_min, 1e-6)

    negative_norm = np.clip((np.asarray(negative_density, dtype=np.float32) - d_min) / density_range, 0.0, 1.0)
    positive_norm = 1.0 - negative_norm

    contrast = max(float(getattr(config.film, "positive_density_contrast", 1.0)), 0.01)
    positive_norm = (positive_norm - 0.5) * contrast + 0.5
    positive_norm = positive_norm + float(getattr(config.film, "positive_density_bias", 0.0))

    latitude = float(np.clip(getattr(config.film, "positive_latitude_compression", 0.0), 0.0, 1.0))
    if latitude > 0.0:
        smooth = positive_norm * positive_norm * (3.0 - 2.0 * positive_norm)
        positive_norm = positive_norm * (1.0 - latitude) + smooth * latitude

    midtone_density = float(np.clip(getattr(config.film, "positive_midtone_density", 0.0), 0.0, 1.0))
    if midtone_density > 0.0:
        midtone_weight = 1.0 - np.clip(np.abs(positive_norm - 0.5) / 0.5, 0.0, 1.0)
        midtone_weight = midtone_weight * midtone_weight * (3.0 - 2.0 * midtone_weight)
        positive_norm = positive_norm + midtone_density * 0.20 * midtone_weight

    shadow_toe = float(np.clip(getattr(config.film, "positive_shadow_toe", 0.0), 0.0, 1.0))
    shadow_toe_width = float(np.clip(getattr(config.film, "positive_shadow_toe_width", 0.22), 0.02, 0.80))
    if shadow_toe > 0.0:
        dense_zone = np.clip((positive_norm - (1.0 - shadow_toe_width)) / shadow_toe_width, 0.0, 1.0)
        dense_zone = dense_zone * dense_zone * (3.0 - 2.0 * dense_zone)
        density_relief = shadow_toe * shadow_toe_width * 0.45 * dense_zone
        positive_norm = positive_norm - density_relief

    shoulder = float(np.clip(getattr(config.film, "positive_highlight_shoulder", 0.0), 0.0, 1.0))
    shoulder_width = float(np.clip(getattr(config.film, "positive_highlight_shoulder_width", 0.18), 0.02, 0.80))
    if shoulder > 0.0:
        thin_zone = 1.0 - np.clip(positive_norm / shoulder_width, 0.0, 1.0)
        thin_zone = thin_zone * thin_zone * (3.0 - 2.0 * thin_zone)
        density_lift = shoulder * shoulder_width * 0.55 * thin_zone
        positive_norm = positive_norm + density_lift

    positive_norm = shape_positive_dye_chroma(
        np.clip(positive_norm, 0.0, 1.0),
        config.film,
    )
    density_cmy = d_min + positive_norm * density_range
    return np.clip(density_cmy, d_min, d_max).astype(np.float32, copy=False)



from film_foundry.core.scan_runtime import (
    _normalize_encode_output_tiled,
    _scan_medium_output_only,
    _scan_negative_output_only,
    _scan_negative_output_tiled,
    _scan_negative_pipeline,
    _scan_output_tile_rows,
    _scan_positive_output_only,
    _scan_positive_output_tiled,
    _scan_positive_transparency_pipeline,
    _scan_scanner_raw_array,
    configure_scan_interpretation,
    scan_medium,
    scan_medium_direct,
    scan_medium_output,
    scan_negative,
    scan_scanner_raw,
    scan_scanner_raw_direct,
)
import film_foundry.core.scan_runtime as _scan_runtime


class _ForwardEngineName:
    def __init__(self, name: str) -> None:
        self.name = name

    def __call__(self, *args, **kwargs):
        return globals()[self.name](*args, **kwargs)


_scan_runtime._bind_engine_services({
    name: _ForwardEngineName(name) for name in _scan_runtime._ENGINE_SERVICE_NAMES
})

develop_medium = develop_negative
scan_medium = scan_negative


def _process_array_with_runtime(
    image_srgb: np.ndarray,
    config: DarkroomConfig | None = None,
    rng: np.random.Generator | None = None,
    *, input_encoding: str = "srgb",
    _stage_observer: Callable[[str], None] | None = None,
    readings=None,
) -> tuple[np.ndarray, dict[str, np.ndarray], DarkroomConfig, DevelopedNegative]:
    """处理数组并返回关键中间结果，供 debug 输出使用。"""
    config = _runtime_config(config)
    config.processing.history_storage_policy = "full"
    if rng is None:
        rng, _ = _rng_for_input(None, config)
    negative = develop_negative(image_srgb, config, rng=rng, _prepared_config=True, input_encoding=input_encoding)
    runtime_config = negative.metadata.get("runtime_config", config)
    if not isinstance(runtime_config, DarkroomConfig):
        runtime_config = config
    interpretation_mode = str(config.scanner.interpretation_mode).strip().lower()
    if _stage_observer is not None:
        _stage_observer("after_develop")
    if interpretation_mode in {"", "auto"}:
        # Auto full workflow follows the newly formed medium contract.
        scanned = scan_negative(negative)
    else:
        # Manual full workflow changes observation only; the developed medium
        # and its saved polarity/chemistry remain untouched.
        scanned = scan_medium_direct(negative, runtime_config, interpretation_mode)
    if readings is not None:
        readings.update({k: v for k, v in scanned.metadata.items() if k != "runtime_config"})
    scanned_runtime = scanned.metadata.get("runtime_config")
    if isinstance(scanned_runtime, DarkroomConfig):
        runtime_config = scanned_runtime
    stages: dict[str, np.ndarray] = {
        "01_linear_input": negative.linear_input,
        "02_after_mtf": negative.after_mtf,
        "03_after_halation": negative.after_halation,
        "04_density_cmy": negative.density_cmy,
        "04_positive_no_grain": scanned.positive_no_grain,
        "05_density_grain": negative.density_grain,
        "06_negative_total_density": scanned.negative_total_density,
        "07_negative_linear": scanned.negative_linear,
        "08_negative_base_balanced": scanned.negative_base_balanced,
        "09_positive_raw": scanned.positive_raw,
        "09b_negative_channel_reconstructed": scanned.negative_channel_reconstructed,
        "10_positive_linear": scanned.positive_linear,
        "11_output_srgb": scanned.output_srgb,
    }
    return scanned.output_srgb, stages, runtime_config, negative


def _process_output_with_runtime(
    image_srgb: np.ndarray,
    config: DarkroomConfig | None = None,
    rng: np.random.Generator | None = None,
    *,
    input_encoding: str = "srgb",
    retain_development_stages: bool = False,
    retain_cold_history: bool = True,
    retain_layer_masters: bool = True,
    _consume_source: bool = False,
    _stage_observer: Callable[[str], None] | None = None,
    readings=None,
) -> tuple[np.ndarray, DarkroomConfig, DevelopedNegative]:
    """Production path: form the full medium, retain only the observed output."""
    config = _runtime_config(config)
    if retain_development_stages:
        config.processing.history_storage_policy = "full"
    elif retain_cold_history:
        config.processing.history_storage_policy = "cold_fp16"
    else:
        config.processing.history_storage_policy = "discard"
    if rng is None:
        rng, _ = _rng_for_input(None, config)
    retain_layers_during_formation = bool(
        retain_development_stages
        or retain_layer_masters
        or reference_execution_enabled()
    )
    retention_token = _RETAIN_FORMATION_LAYER_MASTERS.set(
        retain_layers_during_formation
    )
    try:
        medium = develop_negative(
            image_srgb,
            config,
            rng=rng,
            _prepared_config=True,
            _allow_discarded_history=not retain_cold_history,
            _consume_source=_consume_source,
            input_encoding=input_encoding,
        )
    finally:
        _RETAIN_FORMATION_LAYER_MASTERS.reset(retention_token)
    runtime_config = medium.metadata.get("runtime_config", config)
    if not isinstance(runtime_config, DarkroomConfig):
        runtime_config = config
    if not retain_development_stages and retain_cold_history:
        # These three arrays describe already-consumed historical stages. They
        # are not read by scanning or by the default medium/transparent export.
        # Keeping cold copies in FP16 halves their resident size while both
        # authoritative density masters and every active calculation remain
        # FP32. Diagnostic and plate/layer-pack paths retain the original FP32.
        # The formation pipeline already compacted these histories immediately
        # after their last active consumer. Keep a defensive dtype assertion at
        # this public boundary without creating another full-frame copy.
        medium.linear_input = np.asarray(medium.linear_input, dtype=np.float16)
        medium.after_mtf = np.asarray(medium.after_mtf, dtype=np.float16)
        medium.after_halation = np.asarray(medium.after_halation, dtype=np.float16)
        medium.metadata["stage_storage"] = {
            "policy": "production_mixed_precision_v1",
            "cold_history_dtype": "float16",
            "authoritative_density_dtype": "float32",
            "cold_history_consumers": [],
        }
    elif not retain_development_stages:
        # Registered media pipelines may implement the discard policy at
        # formation time (the unified silver-halide pipeline does) or return
        # ordinary histories for this shared boundary to release. This keeps
        # the registry contract extensible without weakening the output-only
        # retention guarantee.
        medium.linear_input = np.empty((0, 0, 3), dtype=np.float32)
        medium.after_mtf = np.empty((0, 0, 3), dtype=np.float32)
        medium.after_halation = np.empty((0, 0, 3), dtype=np.float32)
        medium.metadata["stage_storage"] = {
            "policy": "output_only_discarded_history_v1",
            "cold_history_dtype": None,
            "authoritative_density_dtype": "float32",
            "discarded_histories": [
                "linear_input",
                "after_mtf",
                "after_halation",
            ],
        }
    if _stage_observer is not None:
        _stage_observer("after_develop")
    if (
        not retain_development_stages
        and not retain_layer_masters
        and medium.optical_density_rgb is not None
    ):
        # Immediate array output has no layer-export, resave, or Inspector
        # consumer. The authoritative optical master is already immutable, so
        # releasing the two compatibility layers changes only residency. File
        # processing and the default internal API keep them unless the caller
        # opts into this explicit ownership transfer.
        discarded_during_formation = not medium.layer_masters_available
        medium.density_cmy = np.empty((0, 0, 3), dtype=np.float32)
        medium.density_grain = np.empty((0, 0, 3), dtype=np.float32)
        storage = dict(medium.metadata.get("stage_storage", {}))
        storage.update({
            "profile": "scan_optical_only_v1",
            "layer_masters": (
                "discarded_during_optical_compose"
                if discarded_during_formation
                else "discarded_after_optical_compose"
            ),
            "optical_master": "resident_authoritative",
            "reversible_full_path": "retain_layer_masters=True",
        })
        medium.metadata["stage_storage"] = storage
    output, scan_runtime = _scan_medium_output_only(
        medium,
        runtime_config,
        str(config.scanner.interpretation_mode),
        readings=readings,
    )
    if _stage_observer is not None:
        _stage_observer("after_scan")
    return output, scan_runtime, medium


def process_array_with_stages(
    image_srgb: np.ndarray,
    config: DarkroomConfig | None = None,
    rng: np.random.Generator | None = None,
    *, input_encoding: str = "srgb",
) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """处理数组并返回关键中间结果，供 debug 输出使用。"""
    output, stages, _, _ = _process_array_with_runtime(image_srgb, config, rng, input_encoding=input_encoding)
    return output, stages


def process_array(
    image_srgb: np.ndarray,
    config: DarkroomConfig | None = None,
    rng: np.random.Generator | None = None,
    *, input_encoding: str = "srgb",
) -> np.ndarray:
    """Process display sRGB, or explicit nonnegative linear_rgb exposure."""
    output, _, _ = _process_output_with_runtime(
        image_srgb,
        config,
        rng=rng,
        input_encoding=input_encoding,
        retain_cold_history=False,
        retain_layer_masters=False,
    )
    return output


# 已形成介质的写出。process_file 仍在下面调用这些名字。
from film_foundry.core.medium_export import (
    _assert_output_set_safe,
    _developed_medium_bundle_targets,
    _developed_medium_path,
    _is_positive_developed_medium,
    _save_debug_outputs,
    _save_full_developed_medium_materials,
    _save_full_negative_materials,
    _save_sidecar,
    save_developed_medium_at_path,
    save_developed_medium_materials,
)


def _render_file_frame(input_path, config, preview, resolved_seed_override, on_stage=None, readings=None):
    """The common formation and observation path up to output encoding."""
    from .incident_identity import bind_incident_frame
    config = bind_incident_frame(config or DarkroomConfig(), path=input_path)
    from .source_image import bind_imprint_source
    config=bind_imprint_source(config,input_path)
    execution_axes = resolve_execution_axes(config, scaled_override=preview)
    # Persist a backward-compatible representation of the orthogonal axes in
    # runtime metadata while leaving the caller's reusable configuration
    # untouched. ``scaled_fast + fast_mode=True`` represents the combined run.
    stored_execution_mode = (
        "scaled_fast"
        if execution_axes.scaling_enabled
        else ("reduced_fast" if execution_axes.lower_order_enabled else "quality")
    )
    if (
        str(config.processing.execution_mode).strip().lower()
        != stored_execution_mode
        or bool(config.fast_mode) != execution_axes.lower_order_enabled
    ):
        config = copy.deepcopy(config)
        config.processing.execution_mode = stored_execution_mode
        config.fast_mode = execution_axes.lower_order_enabled
    _validate_output_runtime(config)
    input_path = Path(input_path)
    long_edge = processing_long_edge(config)
    if on_stage is not None:
        on_stage("loading")
    source_width, source_height = probe_image_dimensions(input_path)
    retain_development_stages = bool(
        config.output.export_plate_set or config.output.export_layer_pack
    )
    memory_estimate = estimate_pipeline_memory(
        source_width,
        source_height,
        film_border=config.film_border,
        long_edge=long_edge,
        diagnostic=bool(config.debug_output),
        retain_development_stages=retain_development_stages,
        comfort_zone_megapixels=config.processing.comfort_zone_megapixels,
        decoder_reduced=(
            execution_axes.scaling_enabled
            and input_path.suffix.lower() in {".jpg", ".jpeg"}
        ),
    )
    warn_outside_comfort_zone(memory_estimate)
    enforce_memory_budget(
        memory_estimate,
        config.processing.memory_budget_mb,
        config.processing.memory_budget_policy,
    )
    if execution_axes.scaling_enabled:
        image, input_color = load_formation_image(
            input_path,
            decode_long_edge=long_edge,
            input_icc_policy=config.input_icc_policy,
        )
    else:
        image, input_color = load_formation_image(
            input_path,
            input_icc_policy=config.input_icc_policy,
        )
    image = resize_to_long_edge(image, long_edge)
    if resolved_seed_override is None:
        rng, resolved_seed = _rng_for_input(input_path, config)
    else:
        if type(resolved_seed_override) is not int or not 0 <= resolved_seed_override < 2**32:
            raise ValueError('Resolved development seed must be an unsigned 32-bit integer')
        resolved_seed = resolved_seed_override
        rng = np.random.default_rng(resolved_seed)
    def report_observation(boundary):
        if boundary == "after_develop":
            on_stage("scanning")

    observer = None
    if on_stage is not None:
        on_stage("developing")
        observer = report_observation
    if config.debug_output:
        result, stages, runtime_config, negative = _process_array_with_runtime(
            image,
            config,
            rng=rng,
            input_encoding=input_color["encoding"],
            _stage_observer=observer,
            readings=readings if config.save_sidecar else None,
        )
    else:
        result, runtime_config, negative = _process_output_with_runtime(
            image,
            config,
            rng=rng,
            input_encoding=input_color["encoding"],
            retain_development_stages=retain_development_stages,
            retain_cold_history=reference_execution_enabled(),
            # The file decoder produced this private frame. With no inspection
            # histories, it can become the working exposure and material buffer.
            _consume_source=not retain_development_stages and not reference_execution_enabled(),
            _stage_observer=observer,
            readings=readings if config.save_sidecar else None,
        )
        stages = None
        if not retain_development_stages and not reference_execution_enabled():
            # File export consumes final masters only. The three exposure
            # history frames are not present in its ordinary NPZ or images.
            # Keep the internal discard policy out of the reusable recipe;
            # residency is described independently by the existing sentinel.
            negative.metadata['stage_storage']['history'] = 'unavailable'
            for owned_config in (runtime_config, negative.metadata.get('runtime_config')):
                if isinstance(owned_config, DarkroomConfig):
                    owned_config.processing.history_storage_policy = str(config.processing.history_storage_policy)
        # The source working image has no remaining consumer once formation
        # and observation complete. Release it before output encoding and the
        # developed-medium export allocate their own buffers.
        image = None
    negative.metadata["input_color"] = input_color
    return result, runtime_config, negative, resolved_seed, execution_axes, stages, image


def render_file_pixels(input_path, config, *, scaled_override=False, resolved_seed=None):
    """Render the formal file image before output encoding and quarter-turn rotation."""
    from .observation_reuse import observation_reuse_scope
    budget = 0 if config.processing.memory_budget_mb is not None else 512*1024*1024
    with observation_reuse_scope(budget):
        return _render_file_frame(input_path, config, scaled_override, resolved_seed)[0]


def _process_file_impl(
    input_path: str | Path,
    output_path: str | Path,
    config: DarkroomConfig | None = None,
    preview: bool = False,
    *, artifact_paths: dict[str,str] | None = None,
    resolved_seed_override: int | None = None,
    on_stage: Callable[[str], None] | None = None,
) -> Path:
    """读取、处理并保存一张图像文件。

    ``preview=True`` 是旧兼容入口；它开启按目标长边缩放，而不是专门生成
    某种 GUI 预览产品。缩放不会关闭独立的处理质量或低阶算子开关。
    """
    input_path, output_path = Path(input_path), Path(output_path)
    if input_path.resolve() == output_path.resolve():
        raise ValueError("Final output path must not overwrite the source input image.")
    readings = {}
    result, runtime_config, negative, resolved_seed, execution_axes, stages, image = _render_file_frame(
        input_path, config, preview, resolved_seed_override, on_stage, readings)
    developed_path = _developed_medium_path(input_path, output_path, negative)
    transaction_targets = [
        output_path,
        *_developed_medium_bundle_targets(developed_path),
    ]
    if runtime_config.debug_output:
        debug_base = output_path.with_suffix("")
        transaction_targets.append(debug_base.parent / f"{debug_base.name}_debug")
    if runtime_config.save_sidecar:
        transaction_targets.append(output_path.with_suffix(output_path.suffix + ".json"))
    transaction_tuple = tuple(transaction_targets)
    _assert_output_set_safe(input_path, transaction_tuple)

    if on_stage is not None:
        on_stage("saving")
    with atomic_path_set(transaction_tuple):
        from .runtime_resources import output_worker_limit
        save_image(result, output_path, runtime_config.output,
                   workers=output_worker_limit(runtime_config.processing),apply_orientation=True)
        del result
        saved_paths = _save_full_developed_medium_materials(
            input_path,
            output_path,
            negative,
            runtime_config,
            resolved_seed,
            developed_path=developed_path,
            _transactional=False,
        )

        if runtime_config.debug_output:
            if stages is None:
                raise RuntimeError("Debug output requires retained diagnostic stages.")
            _save_debug_outputs(output_path, image, stages, runtime_config)
        if runtime_config.save_sidecar:
            _save_sidecar(
                input_path,
                output_path,
                runtime_config,
                resolved_seed,
                execution_axes.scaling_enabled,
                readings=readings,
            )
    if artifact_paths is not None:
        artifact_paths.update(saved_paths)
        artifact_paths['scan:full']=str(output_path)
        if runtime_config.save_sidecar:artifact_paths['scan_metadata:full']=str(output_path.with_suffix(output_path.suffix+'.json'))
        if runtime_config.debug_output:artifact_paths['debug_directory']=str(output_path.with_suffix('').parent/(output_path.stem+'_debug'))
    return output_path


def process_file(input_path: str | Path, output_path: str | Path,
                 config: DarkroomConfig | None = None, preview: bool = False, *, artifact_paths: dict[str,str] | None = None,
                 resolved_seed_override: int | None = None, on_stage: Callable[[str], None] | None = None) -> Path:
    """Read, form, observe and export one file, reusing only this job's optics."""
    from .observation_reuse import observation_reuse_scope
    # Explicit memory budgets take precedence over optional observation reuse.
    budget = 0 if config is not None and config.processing.memory_budget_mb is not None else 512*1024*1024
    with observation_reuse_scope(budget):
        return _process_file_impl(input_path, output_path, config, preview,artifact_paths=artifact_paths,
                                  resolved_seed_override=resolved_seed_override, on_stage=on_stage)


install_default_media_pipelines(
    negative_develop=_develop_silver_halide_pipeline,
    negative_scan=_scan_negative_pipeline,
    positive_transparency_develop=_develop_silver_halide_pipeline,
    positive_transparency_scan=_scan_positive_transparency_pipeline,
)
