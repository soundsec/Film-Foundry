"""Resolve a registered stock into reaction pools, layer response and bath compatibility."""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from film_foundry.contracts.photochemistry import EVIDENCE_MODEL
from film_foundry.core.base_optics import base_and_mask_density as _base_and_mask_density
from film_foundry.model.config import FilmStockConfig
from . import coatings
from .model import ReducedFilmMaterial
from .program_model import CompatibilityProfile


def _declared_couplers(film):
    profile = film.reaction_profile
    if profile and profile.get("model") == EVIDENCE_MODEL:
        return profile["composition"]["incorporated_couplers"]
    return None


def _is_monochrome_material(film: FilmStockConfig) -> bool:
    mono = film.effective_record_count == 1
    if mono and _declared_couplers(film) == "present":
        raise ValueError("A coupler-bearing film needs a chromogenic recording topology")
    return mono


def _material_degradation_state(
    film: FilmStockConfig,
) -> tuple[float, float, np.ndarray, np.ndarray]:
    """Return bounded ageing severity, speed, layer balance and fog RGB.

    The model intentionally collapses storage history, age and mishandling into
    one severity while leaving the stock-specific response editable. It follows
    the well-established reduced tendencies: speed loss, higher D-min/fog,
    colour-layer imbalance and greater granularity.
    """
    severity = float(np.clip(getattr(film, "material_degradation", 0.0), 0.0, 1.0))
    speed_loss_stops = float(
        np.clip(getattr(film, "degradation_speed_loss_stops", 0.65), 0.0, 4.0)
    )
    speed_factor = float(np.exp2(-severity * speed_loss_stops))
    target_balance = np.asarray(
        getattr(film, "degradation_layer_balance", (0.90, 0.95, 1.0)),
        dtype=np.float32,
    ).reshape(3)
    target_balance = np.clip(target_balance, 0.0, 2.0)
    layer_balance = 1.0 + severity * (target_balance - 1.0)
    fog_rgb = severity * np.clip(
        np.asarray(
            getattr(film, "degradation_fog_density_rgb", (0.10, 0.12, 0.14)),
            dtype=np.float32,
        ).reshape(3),
        0.0,
        1.0,
    )
    return (
        severity,
        speed_factor,
        layer_balance.astype(np.float32, copy=False),
        fog_rgb.astype(np.float32, copy=False),
    )


def _material_curve_vector(values: tuple[float, float, float], layer_count: int) -> tuple[float, ...]:
    vector = np.asarray(values, dtype=np.float32).reshape(3)
    if int(layer_count) == 1:
        return (float(np.mean(vector)),)
    if int(layer_count) != 3:
        raise ValueError(f"silver-halide material curve requires 1 or 3 layers, got {layer_count}")
    return tuple(float(value) for value in vector)


def _material_latent_curve_kwargs(
    film: FilmStockConfig,
    layer_count: int,
) -> dict[str, object]:
    density_range = np.maximum(
        np.asarray(film.density_max, dtype=np.float32)
        - np.asarray(film.density_min, dtype=np.float32),
        1e-6,
    )
    return {
        "latent_gamma": _material_curve_vector(film.hd_gamma, layer_count),
        "chemical_fog_susceptibility": film.chemical_fog_susceptibility,
        "time_response": film.time_response,
        "latent_density_range": _material_curve_vector(
            tuple(float(value) for value in density_range),
            layer_count,
        ),
        "latent_log_exposure_toe": _material_curve_vector(
            film.log_exposure_toe,
            layer_count,
        ),
        "latent_log_exposure_shoulder": _material_curve_vector(
            film.log_exposure_shoulder,
            layer_count,
        ),
        "latent_toe_width": float(film.hd_toe_width),
        "latent_shoulder_width": float(film.hd_shoulder_width),
        "latent_extreme_reversal_strength": float(
            film.extreme_exposure_reversal_strength
        ),
        "latent_extreme_reversal_start_loge": _material_curve_vector(
            film.extreme_exposure_reversal_start_loge,
            layer_count,
        ),
        "latent_extreme_reversal_width": float(
            film.extreme_exposure_reversal_width
        ),
    }


def _silver_material(film: FilmStockConfig, layer_count: int) -> ReducedFilmMaterial:
    layers = max(int(layer_count), 1)
    from film_foundry.contracts.coating_stack import has_masking_couplers
    if has_masking_couplers(film.coating_stack):
        return replace(_color_material(film, layers), color_system="silver_on_color_material")
    clear_support, mask_density = _base_and_mask_density(film)
    return ReducedFilmMaterial(
        key=str(film.name),
        layer_count=layers,
        halide_capacity=tuple([1.0] * layers),
        silver_density_per_layer=tuple([1.0 / layers] * layers),
        residual_halide_density_per_layer=tuple([0.12 / layers] * layers),
        base_density_rgb=tuple(float(value) for value in film.film_base_density_rgb),
        clear_support_density_rgb=clear_support,
        masking_coupler_density_rgb=mask_density,
        auxiliary_density_rgb=tuple(
            float(value) for value in film.auxiliary_layer_density_rgb
        ),
        medium_family=str(film.medium_family),
        color_system=("silver_bw" if _is_monochrome_material(film) else "silver_on_color_material"),
        retained_halide_density_rgb=tuple(
            float(value) for value in film.retained_halide_density_rgb
        ),
        **_material_latent_curve_kwargs(film, layers),
    )


def _material_layer_count(film: FilmStockConfig, exposed_latent=None) -> int:
    """Effective record count for stock optics and the bath's record coefficients."""
    if film.ordered_coatings and exposed_latent is not None:
        if exposed_latent.halide.shape[-1] != len(coatings.emulsions(film)):
            raise ValueError("Latent pools do not match the coating stack")
    if film.ordered_coatings or exposed_latent is None:
        return 1 if _is_monochrome_material(film) else 3
    layers = int(exposed_latent.halide.shape[-1])
    if layers not in {1, 3} or (layers == 1 and not _is_monochrome_material(film)):
        raise ValueError("latent layer topology does not match the material")
    return layers


def _exposure_material(film: FilmStockConfig) -> ReducedFilmMaterial:
    """Exposure preserves the stock's silver/coupler capacity, independent of baths."""
    if _is_monochrome_material(film):
        return _silver_material(film, 1)
    return _color_material(film)


def _compatibility_for_program(
    film: FilmStockConfig,
    program_key: str,
    layer_count: int,
    *,
    program=None,
) -> CompatibilityProfile:
    native_positive = str(film.image_polarity).strip().lower() == "positive"
    from film_foundry.contracts.film_time import validate_response as validate_time_response
    time_response=validate_time_response(film.time_response)
    from film_foundry.contracts.process_events import validate_process_response
    dye_attack=validate_process_response(film.process_response).get('dye_attack_l_mmol_s',.002)
    native_mono = _is_monochrome_material(film)
    if program is not None:
        program_positive = program.output_polarity == "positive"
        program_mono = not any(step.action.value == "develop_color" for step in program.steps)
    else:
        # Compatibility for older callers supplying only a built-in program key.
        program_positive = "reversal" in str(program_key).strip().lower()
        program_mono = str(program_key).strip().lower().startswith("bw_")
    mask_bleach = float(
        np.clip(getattr(film, "experimental_mask_bleach_susceptibility", 1.0), 0.0, 1.0)
    )
    mask_damage = float(
        np.clip(getattr(film, "experimental_mask_bleach_dye_damage", 0.16), 0.0, 1.0)
    )
    if native_positive == program_positive and native_mono == program_mono:
        return CompatibilityProfile(
            reaction_profile=film.reaction_profile,
            time_response=time_response,
            dye_attack_l_mmol_s=dye_attack,
            mask_bleach=mask_bleach,
            mask_bleach_dye_damage=mask_damage,
        )
    configured_balance = tuple(
        float(np.clip(value, 0.0, 2.0)) for value in film.cross_process_layer_balance
    )
    layer_balance = (
        (float(np.mean(configured_balance)),)
        if int(layer_count) == 1
        else configured_balance
    )
    return CompatibilityProfile(
        reaction_profile=film.reaction_profile,
        time_response=time_response,
        dye_attack_l_mmol_s=dye_attack,
        silver_development=float(np.clip(film.cross_process_silver_development, 0.0, 1.0)),
        dye_coupling=float(np.clip(film.cross_process_dye_coupling, 0.0, 2.0)),
        activation=float(np.clip(film.cross_process_activation, 0.0, 1.0)),
        silver_bleach=float(np.clip(film.cross_process_silver_bleach, 0.0, 1.0)),
        halide_fixing=float(np.clip(film.cross_process_halide_fixing, 0.0, 1.0)),
        silver_removal=float(np.clip(film.cross_process_silver_removal, 0.0, 1.0)),
        dye_stability=float(np.clip(film.cross_process_dye_stability, 0.0, 1.0)),
        auxiliary_removal=float(np.clip(film.cross_process_auxiliary_removal, 0.0, 1.0)),
        mask_bleach=mask_bleach,
        mask_bleach_dye_damage=mask_damage,
        layer_balance=layer_balance,
    )


def _color_material(film: FilmStockConfig, layer_count: int | None = None) -> ReducedFilmMaterial:
    """Build colour-bath optics for the stock's existing layer topology.

    Native colour stocks carry coupler capacity. A monochrome stock can still
    enter a colour program, but it keeps a zero coupler pool so C-41/E-6
    chemistry cannot invent dye that the material never had.
    """
    material_is_mono = _is_monochrome_material(film)
    layers = _material_layer_count(film) if layer_count is None else int(layer_count)
    if layers not in {1, 3} or (layers == 1 and not material_is_mono):
        raise ValueError("colour-program material topology does not match the stock")
    clear_support, mask_density = _base_and_mask_density(film)
    no_couplers = material_is_mono or _declared_couplers(film) == "absent"
    return ReducedFilmMaterial(
        key=str(film.name),
        layer_count=layers,
        halide_capacity=(1.0,) * layers,
        coupler_capacity=(0.0 if no_couplers else 1.0,) * layers,
        dye_absorption_matrix=tuple(
            tuple(float(value) for value in row) if layers == 3 else (0.0,)
            for row in film.dye_absorption_matrix
        ),
        silver_density_per_layer=(1.0 / layers,) * layers,
        residual_halide_density_per_layer=(0.12 / layers,) * layers,
        base_density_rgb=tuple(float(value) for value in film.film_base_density_rgb),
        clear_support_density_rgb=clear_support,
        masking_coupler_density_rgb=mask_density,
        auxiliary_density_rgb=tuple(
            float(value) for value in film.auxiliary_layer_density_rgb
        ),
        medium_family=str(film.medium_family),
        color_system=("silver_bw" if material_is_mono else "color_coupler"),
        retained_halide_density_rgb=tuple(
            float(value) for value in film.retained_halide_density_rgb
        ),
        **_material_latent_curve_kwargs(film, layers),
    )
