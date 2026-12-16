"""Expose the stock's records and freeze the resulting chemical state."""
from __future__ import annotations

from dataclasses import asdict

import numpy as np

from film_foundry.contracts.material_snapshot import MaterialSnapshot
from film_foundry.contracts.spectral_exposure import SpectralExposureProfile
from film_foundry.contracts.spectral_optics import SpectralMaterialProfile
from film_foundry.core.base_optics import spectral_mask_present
from film_foundry.core.sensitometry import rgb_exposure_to_layer_exposure
from film_foundry.core.spatial_fields import LAZY_LAYER_EXPOSURE_FIELD_TYPES, LayerExposureAdditionField
from film_foundry.model.config import FilmStockConfig, portable_film_parameters
from . import coatings
from .model import FilmProcessState, ReducedFilmMaterial
from .stock_material import _material_degradation_state


def stock_record_exposure(image_linear, film, count, latent_layer_exposure_addition, exposure_duration_seconds):
    """The effective stock input including ageing, local additions and time response."""
    layer_exposure = rgb_exposure_to_layer_exposure(image_linear, film)
    _, speed_factor, degradation_balance, _ = _material_degradation_state(film)
    # The exposure mapper returns a private material-layer field. Apply the
    # established left-to-right stock factors in place before handing
    # ownership to ``ReducedFilmMaterial.expose``.
    layer_exposure *= speed_factor
    layer_exposure *= degradation_balance.reshape(1, 1, 3)
    if count == 1:
        layer_exposure = layer_exposure.mean(axis=-1, keepdims=True)
    if latent_layer_exposure_addition is not None:
        expected_shape = (*layer_exposure.shape[:2], int(count))
        material_scale = (
            np.asarray(
                (speed_factor * float(np.mean(degradation_balance)),),
                dtype=np.float32,
            )
            if count == 1
            else (speed_factor * degradation_balance).astype(np.float32, copy=False)
        )
        if isinstance(latent_layer_exposure_addition, LAZY_LAYER_EXPOSURE_FIELD_TYPES):
            if latent_layer_exposure_addition.shape != expected_shape:
                raise ValueError(
                    "latent_layer_exposure_addition must match the formed layer "
                    f"exposure shape {expected_shape}, got "
                    f"{latent_layer_exposure_addition.shape}"
                )
            latent_layer_exposure_addition.add_scaled_to(
                layer_exposure,
                material_scale,
            )
            addition = None
        else:
            addition = np.asarray(latent_layer_exposure_addition, dtype=np.float32)
        if addition is not None:
            if addition.shape != expected_shape:
                raise ValueError(
                    "latent_layer_exposure_addition must match the formed layer "
                    f"exposure shape {expected_shape}, got {addition.shape}"
                )
            addition_minimum = float(np.min(addition))
            addition_maximum = float(np.max(addition))
            if not np.isfinite(addition_minimum) or not np.isfinite(addition_maximum):
                raise ValueError("latent_layer_exposure_addition must contain only finite values")
            if addition_minimum < 0.0:
                raise ValueError("latent_layer_exposure_addition must be non-negative")

            # The addition is already expressed in material-layer exposure
            # units, so it bypasses the scene RGB sensitivity matrix. It still
            # experiences the same stock ageing/speed response before the
            # material-only latent curve.
            layer_exposure += addition * material_scale.reshape(1, 1, -1)
    from film_foundry.core.film_process.reciprocity import layer_efficiency
    efficiency = layer_efficiency(film.reciprocity_response, exposure_duration_seconds, count)
    if efficiency is not None:
        layer_exposure *= efficiency
    from film_foundry.core.film_process.time_history import storage_response
    stored=storage_response(film,count)
    if stored is not None:layer_exposure*=stored[0]
    return layer_exposure, None if stored is None else stored[1]


def _stock_dose(image, film, material, side, addition, duration, coupler_pattern=None):
    if film.ordered_coatings:
        return coatings.coating_exposure(image, film, material, side, addition, duration, coupler_pattern)
    exposure, fog = stock_record_exposure(image, film, material.layer_count, addition, duration)
    return material, exposure, fog


def _artwork_dose(image, film, material, side, addition, duration, window, row_start, factory_dose=None,
                  *, mask_layers):
    from ..roll_coating import has_field, sample_field
    pattern = film.halide_pattern
    dyed = has_field(pattern, "dye")
    printed_back = side == "base" and has_field(pattern, "base")
    flash = has_field(pattern, "flash")
    exposure = None
    dark = None
    for rows, u, v in window.blocks(row_start, len(image)):
        transmission = np.power(10., -window.dye_density(film, u, v)) if dyed else None
        scene = image[rows]
        if dyed and side == "emulsion":
            scene = scene * transmission
        if printed_back:
            scene = scene * np.power(10., -sample_field(u, v, pattern, "base"))
        extra = addition
        if extra is not None:
            extra = extra.slice_rows(rows.start, rows.stop) if hasattr(extra, "slice_rows") else extra[rows]
        ratios = coatings.mask_ratios(u, v, pattern, mask_layers) if mask_layers else None
        physical, part, fog = _stock_dose(scene, film, material, side, extra, duration, ratios)
        if flash:
            lamp = window.flash(pattern, u, v) if factory_dose is None else factory_dose[rows]
            active = np.any(lamp > 0, axis=-1)
            if active.any():
                if dyed:
                    if factory_dose is None:
                        lamp *= transmission
                    else:
                        lamp = lamp * transmission
                # Factory light reaches the front of the stock, independently of the camera shutter.
                _, light, _ = _stock_dose(lamp, film, material, "emulsion", None, None, ratios)
                if dark is None:
                    _, dark, _ = _stock_dose(np.zeros((1, 1, 3), np.float32), film, material, "emulsion", None, None)
                part += np.maximum(light-dark, 0.) * active[..., None]
        if rows.start == 0 and rows.stop == len(image):
            return physical, part, fog
        if exposure is None:
            exposure = np.empty((*image.shape[:2], part.shape[-1]), np.float32)
        exposure[rows] = part
    return physical, exposure, fog


def _material_latent_state(
    image_linear: np.ndarray,
    film: FilmStockConfig,
    material: ReducedFilmMaterial,
    *,
    latent_layer_exposure_addition: np.ndarray | LayerExposureAdditionField | None = None,
    film_side: str = "emulsion",
    exposure_duration_seconds: float | None = None,
    workers: int = 1,
    roll_window=None,
    row_start=0,
    factory_dose=None,
) -> FilmProcessState:
    """Freeze material-only latent activation before any process operator.

    Exposure mapping, stock sensitivity/curve fields, and material degradation
    are allowed here. Developer recipe values are deliberately absent; time,
    temperature, concentration, exhaustion, push/pull, and compensation enter
    only through the subsequently constructed process program.
    """
    if film.halide_pattern is not None and roll_window is None:
        from ..roll_coating import RollWindow
        from film_foundry.model.config import FilmBorderConfig
        roll_window = RollWindow.from_gate(FilmBorderConfig(), image_linear.shape)
    from ..roll_coating import has_field
    mask_layers = coatings.patterned_masks(film) if film.halide_pattern else None
    if film.halide_pattern and (has_field(film.halide_pattern, "flash") or has_field(film.halide_pattern, "dye")
                                or film_side == "base" and has_field(film.halide_pattern, "base")
                                or mask_layers):
        material, layer_exposure, fog = _artwork_dose(image_linear, film, material, film_side,
            latent_layer_exposure_addition, exposure_duration_seconds, roll_window, row_start, factory_dose,
            mask_layers=mask_layers)
    else:
        material, layer_exposure, fog = _stock_dose(image_linear, film, material, film_side,
            latent_layer_exposure_addition, exposure_duration_seconds)
    from ..formation_observer import observer, exposure_row
    sink = observer.get()
    if sink is not None:
        sink.exposure(material, layer_exposure, exposure_row.get())
    state = material.expose(
        layer_exposure,
        preserve_original_developability=False,
        consume_layer_exposure=True,
        workers=workers, roll_window=roll_window, halide_pattern=film.halide_pattern, row_start=row_start,
    )
    if roll_window is not None:
        roll_window.apply_coupler(state.coupler, film, row_start)
        if state.halide.shape[:2] == (roll_window.height, roll_window.width):
            state.roll_window = roll_window
    state.exposure_duration_seconds = exposure_duration_seconds
    if film.ordered_coatings:
        from .non_imaging import initial_pools, layer_definitions
        state.non_imaging_pools = initial_pools(layer_definitions(film.coating_stack))
        from film_foundry.contracts.coating_stack import preloaded_dye_inventory
        coatings.load_factory_dyes(state, preloaded_dye_inventory(film.coating_stack))
    state.auxiliary_remaining = float(np.clip(film.auxiliary_layer_amount, 0.0, 1.0))
    if material.masking_coupler_density_rgb is not None:
        state.masking_coupler_remaining = float(bool(material.masking_couplers) or any(material.masking_coupler_density_rgb)
                                                or spectral_mask_present(film.spectral_material_profile))
    if fog is not None:
        state.developability += (1.-state.developability)*fog
    if roll_window is not None:
        roll_window.coat_stock(state, film.halide_pattern, row_start, coating_ids=material.coating_ids)
    if not film.ordered_coatings and film.spectral_exposure_profile is not None:
        state.spectral_exposure_profile = SpectralExposureProfile.from_value(film.spectral_exposure_profile)
    if film.spectral_material_profile is not None:
        state.spectral_material_profile = SpectralMaterialProfile.from_value(film.spectral_material_profile)
    return state


def freeze_material_latent_state(image_linear, film, material, *, latent_layer_exposure_addition=None, exposure_duration_seconds=None, film_side="emulsion", workers=1, roll_window=None, row_start=0):
    """Public freeze boundary; private work-grid estimates do not need a snapshot."""
    state = _material_latent_state(image_linear, film, material,
        latent_layer_exposure_addition=latent_layer_exposure_addition, film_side=film_side, exposure_duration_seconds=exposure_duration_seconds, workers=workers,
        roll_window=roll_window, row_start=row_start)
    state.film_side = film_side
    state.material_snapshot = MaterialSnapshot(portable_film_parameters(asdict(film)))
    if film.ordered_coatings:
        state.spectral_exposure_profile = film.spectral_exposure_profile
        state.spectral_material_profile = film.spectral_material_profile
    return state


def _resolve_latent_state(
    image_linear: np.ndarray | None,
    film: FilmStockConfig,
    material: ReducedFilmMaterial,
    *,
    exposed_latent: FilmProcessState | None = None,
    latent_layer_exposure_addition: np.ndarray | LayerExposureAdditionField | None = None,
    film_side: str = "emulsion",
    exposure_duration_seconds: float | None = None,
) -> FilmProcessState:
    """Return a frozen exposed state; do not re-expose when one is supplied."""
    if exposed_latent is not None:
        if image_linear is not None:
            raise ValueError("pass either an image or an exposed latent state, not both")
        if latent_layer_exposure_addition is not None:
            raise ValueError(
                "latent_layer_exposure_addition is already frozen into the exposed latent"
            )
        exposed_latent.validate()
        actual = int(np.asarray(exposed_latent.developability).shape[-1])
        expected = len(coatings.emulsions(film)) if film.ordered_coatings else int(material.layer_count)
        if actual != expected:
            raise ValueError(
                f"exposed latent layer_count {actual} does not match material {expected}"
            )
        return exposed_latent
    if image_linear is None:
        raise ValueError("develop requires an image or an exposed latent state")
    return _material_latent_state(
        image_linear,
        film,
        material,
        latent_layer_exposure_addition=latent_layer_exposure_addition,
        film_side=film_side, exposure_duration_seconds=exposure_duration_seconds,
    )
