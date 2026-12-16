"""观察侧对已形成介质的只读衔接。

这里恢复材料光学快照、拼扫描解释，并准备片基参考。
不形成潜影，不写回介质。公开名字仍挂在 engine 上，扫描编排按那些名字调用。
材料与观察的阶段边界见公开文档《统一胶片冲洗模型》。
"""

from __future__ import annotations

import copy

import numpy as np

from film_foundry.core.electronic_negative import scanner_raw_export_border_width
from film_foundry.core.scanner import (
    is_transmission_capture,
    negative_total_density_rgb,
    medium_scan_illuminant, scan_capture_model,
)
from film_foundry.core.scan_lighting import reflected_density, reflection_paths, surface_return
from film_foundry.core import scan_slab
from film_foundry.core.scan_perforations import aperture_fraction
from film_foundry.core.spectral_optics import spectral_observation_density
from film_foundry.core.states import DevelopedNegative
from film_foundry.model.config import DarkroomConfig


def _final_medium_observation_payload(medium: DevelopedNegative) -> dict[str, object] | None:
    metadata = medium.metadata if isinstance(medium.metadata, dict) else {}
    process_model = metadata.get("film_process_model")
    if process_model is None and isinstance(metadata.get("developed_medium"), dict):
        process_model = metadata["developed_medium"].get("film_process_model")
    if not isinstance(process_model, dict):
        return None
    observation = process_model.get("optical_observation")
    return observation if isinstance(observation, dict) else None


def apply_optical_observation_snapshot(
    config: DarkroomConfig,
    observation: dict[str, object] | None,
) -> bool:
    """Restore immutable material optics from a developed-medium snapshot."""
    if not isinstance(observation, dict):
        return False
    restored = False

    def finite_array(key: str, shape: tuple[int, ...]) -> np.ndarray | None:
        value = observation.get(key)
        if value is None:
            return None
        try:
            array = np.asarray(value, dtype=np.float64)
        except (TypeError, ValueError):
            return None
        if array.shape != shape or not np.isfinite(array).all():
            return None
        return array

    matrix = finite_array("dye_absorption_matrix", (3, 3))
    if matrix is not None:
        config.film.dye_absorption_matrix = tuple(
            tuple(float(value) for value in row) for row in matrix
        )
        restored = True
    base_interaction_matrix = finite_array("base_dye_interaction_matrix", (3, 3))
    if base_interaction_matrix is not None:
        config.film.base_dye_interaction_matrix = tuple(
            tuple(float(value) for value in row) for row in base_interaction_matrix
        )
        restored = True
    base_interaction_strength = observation.get("base_dye_interaction_strength")
    if isinstance(base_interaction_strength, (int, float, np.number)) and np.isfinite(
        float(base_interaction_strength)
    ):
        config.film.base_dye_interaction_strength = float(base_interaction_strength)
        restored = True
    base = finite_array("base_density_rgb", (3,))
    if base is not None:
        config.film.film_base_density_rgb = tuple(float(value) for value in base)
        restored = True
    density_min = finite_array("density_min", (3,))
    if density_min is not None:
        config.film.density_min = tuple(float(value) for value in density_min)
        restored = True
    density_max = finite_array("density_max", (3,))
    if density_max is not None:
        config.film.density_max = tuple(float(value) for value in density_max)
        restored = True
    color_process = observation.get("color_process")
    if isinstance(color_process, str) and color_process.strip():
        config.film.color_process = str(color_process)
        restored = True
    return restored


def _apply_final_medium_observation(config: DarkroomConfig, medium: DevelopedNegative) -> bool:
    """Restore immutable material optics without accepting them from a scanner preset."""
    from film_foundry.core import engine as _host
    apply_optical_observation_snapshot = _host.apply_optical_observation_snapshot
    return apply_optical_observation_snapshot(
        config,
        _final_medium_observation_payload(medium),
    )


def _clear_base_scanner_sample(
    config: DarkroomConfig,
    medium: DevelopedNegative | None = None,
) -> np.ndarray:
    """Return the known clear-base scanner sample for generated negatives."""
    from film_foundry.core import engine as _host
    capture_optical_density = _host.capture_optical_density
    _clear_base_optical_density_rgb = _host._clear_base_optical_density_rgb
    clear_density = _clear_base_optical_density_rgb(config, medium).reshape(1, 1, 3)
    return capture_optical_density(
        clear_density,
        config.scanner,
        # A nominal-exposure reference removes support density, without also
        # dividing away the user's lamp exposure change.
        illuminant_rgb=medium_scan_illuminant(config.scanner, medium, nominal=True),
    ).reshape(1, 1, 3)


def _clear_base_optical_density_rgb(
    config: DarkroomConfig,
    medium: DevelopedNegative | None = None,
) -> np.ndarray:
    model = scan_capture_model(config.scanner, medium)
    if config.scanner.spectral_observation_profile is not None:
        return _spectral_density(medium, config.scanner, model, clear_base=True).reshape(3)
    if medium is not None and medium.clear_base_optical_density_rgb is not None:
        base = np.asarray(medium.clear_base_optical_density_rgb, dtype=np.float32).reshape(3)
    else:
        layers = np.asarray(config.film.density_min, dtype=np.float32).reshape(1, 1, 3)
        base = negative_total_density_rgb(layers, config.film).reshape(3)
    return _observe_density(base, medium, config.scanner, model)


def _surface_port(density, medium, scanner, slab, *, picture, row_slice):
    if slab.backing is None or not scanner.emulsion_relief:
        return density
    from .film_relief import combine_density, scanner_relief
    relief = scanner_relief(scanner)
    front = relief.surface(medium, slab, row_slice) if picture else relief.flat(slab)
    return combine_density(density, front)


def _observe_density(density, medium, scanner, model, *, picture=False, row_slice=None):
    if scanner is not None and scanner.reflection_lighting == "free" and not is_transmission_capture(model):
        from .reflection_rig import scan_return
        support = (medium.metadata.get("film_process_model") or {}).get("support_reflectance_rgb") if medium else None
        result = scan_return(density, scanner, backed=model != "normal_reflection_capture_v1",
                             medium=medium if picture else None, row_slice=row_slice, support=support)
        return -np.log10(np.maximum(result, np.float32(1e-35)))
    if model in (scan_slab.TRANSMISSION, scan_slab.REFLECTION):
        slab = scan_slab.slab_for(scanner, reflected=model == scan_slab.REFLECTION)
        observed = slab.effective_density(density, aperture_fraction(medium, row_slice) if picture else None)
        return _surface_port(observed, medium, scanner, slab, picture=picture, row_slice=row_slice)
    if model in ("white_backed_reflection_v1", "silver_surface_backed_reflection_v1"):
        return reflected_density(density, scanner, backed=True)
    if model == "normal_reflection_capture_v1":
        process = medium.metadata.get("film_process_model") or {}
        return reflected_density(density, scanner, backed=False, support=process.get("support_reflectance_rgb"))
    return density


def _spectral_density(medium, scanner, model, **kwargs):
    spectral = None if medium is None else medium.spectral_medium
    profile = scanner.spectral_observation_profile
    if scanner.reflection_lighting == "free" and model in (scan_slab.REFLECTION, "white_backed_reflection_v1"):
        from .reflection_rig import spectral_density
        return spectral_density(medium, scanner, **kwargs)
    if model in (scan_slab.TRANSMISSION, scan_slab.REFLECTION):
        slab = scan_slab.slab_for(scanner, reflected=model == scan_slab.REFLECTION)
        aperture = None if kwargs.get("clear_base") else aperture_fraction(medium, kwargs.get("row_slice"))
        observed = spectral_observation_density(spectral, profile, slab=slab, aperture=aperture, **kwargs)
        # An achromatic dielectric surface commutes with normalized observer integration.
        return _surface_port(observed, medium, scanner, slab, picture=not kwargs.get("clear_base"),
                             row_slice=kwargs.get("row_slice"))
    if model == "white_backed_reflection_v1":
        from .spectral_optics import capture_spectral_medium
        response = sum(weight * capture_spectral_medium(spectral, profile, passes=length, **kwargs)
                       for length, weight in reflection_paths(scanner))
        return -np.log10(np.maximum(response, np.float32(1e-35)))
    density = spectral_observation_density(spectral, profile, **kwargs)
    return _observe_density(density, medium, scanner, model, picture=not kwargs.get("clear_base"),
                            row_slice=kwargs.get("row_slice"))


def _optical_density_with_optional_reference_border(
    optical_density_rgb: np.ndarray,
    config: DarkroomConfig,
    medium: DevelopedNegative,
) -> np.ndarray:
    """Frame a derived optical master without mutating or replacing the medium."""
    from film_foundry.core import engine as _host
    _clear_base_optical_density_rgb = _host._clear_base_optical_density_rgb
    if not bool(config.scanner.include_clear_base_border):
        return optical_density_rgb
    optical = np.asarray(optical_density_rgb, dtype=np.float32)
    border = scanner_raw_export_border_width(
        optical.shape,
        config.output.scanner_raw_border_percent,
        config.output.scanner_raw_border_min_px,
    )
    if border <= 0:
        return optical
    height, width = optical.shape[:2]
    canvas = np.empty(
        (height + border * 2, width + border * 2, 3),
        dtype=np.float32,
    )
    canvas[...] = _clear_base_optical_density_rgb(config, medium).reshape(1, 1, 3)
    canvas[border : border + height, border : border + width] = optical
    return canvas


def _with_scan_interpretation(
    negative_config: DarkroomConfig,
    scan_config: DarkroomConfig,
) -> DarkroomConfig:
    """保留已冲洗负片的胶片身份，只替换当前扫描/输出解释。"""
    combined = copy.deepcopy(negative_config)
    combined.scanner = copy.deepcopy(scan_config.scanner)
    combined.output = copy.deepcopy(scan_config.output)
    combined.look.print_contrast = float(scan_config.look.print_contrast)
    combined.look.print_exposure_ev = float(scan_config.look.print_exposure_ev)
    combined.enable_subtractive = bool(scan_config.enable_subtractive)
    combined.fast_mode = bool(scan_config.fast_mode)
    combined.debug_output = bool(scan_config.debug_output)
    combined.save_sidecar = bool(scan_config.save_sidecar)
    combined.comparison_grid = bool(scan_config.comparison_grid)
    return combined


def _config_for_developed_medium_export(
    medium: DevelopedNegative,
    requested_config: DarkroomConfig,
) -> DarkroomConfig:
    """Build an export config without accepting material optics from a caller."""
    from film_foundry.core import engine as _host
    _config_from_developed_medium_identity = _host._config_from_developed_medium_identity
    _apply_final_medium_observation = _host._apply_final_medium_observation
    _with_scan_interpretation = _host._with_scan_interpretation
    stored = medium.metadata.get("runtime_config")
    if isinstance(stored, DarkroomConfig):
        material_config = copy.deepcopy(stored)
    else:
        material_config = _config_from_developed_medium_identity(medium)
    _apply_final_medium_observation(material_config, medium)
    return _with_scan_interpretation(material_config, requested_config)


def _config_from_developed_medium_identity(negative: DevelopedNegative) -> DarkroomConfig:
    config = DarkroomConfig()
    config.film.medium_family = str(getattr(negative, "medium_family", "film"))
    config.film.medium_process = str(getattr(negative, "medium_process", "negative"))
    if negative.image_polarity in ("positive", "negative"):
        config.film.image_polarity = negative.image_polarity
    config.film.film_base_density_rgb = (0.03, 0.03, 0.035) if str(getattr(negative, "base_type", "")) == "clear_base" else config.film.film_base_density_rgb

    interpreters = tuple(str(v) for v in getattr(negative, "compatible_interpreters", ()) or ())
    if interpreters == ("transmission_scan",):
        _align_interpreter_to_medium(config, negative)
        return config
    if "reflective_scan" in interpreters:
        _align_interpreter_to_medium(config, negative)
        return config
    if "positive_transparency_scan" in interpreters or (
        str(getattr(negative, "image_polarity", "")) == "positive"
        and str(getattr(negative, "view_mode", "")) == "transmissive"
    ):
        config.scanner.interpreter_key = "positive_transparency_scan"
        config.scanner.target_medium_process = config.film.medium_process
        config.scanner.input_polarity = "positive"
        config.scanner.output_polarity = "positive"
        config.scanner.scan_method = "positive_transparency"
        return config

    config.scanner.interpreter_key = "negative_scan"
    config.scanner.target_medium_process = "negative"
    config.scanner.input_polarity = "negative"
    config.scanner.output_polarity = "positive"
    return config



def _medium_optical_density_rgb(
    medium: DevelopedNegative,
    film,
    row_slice: slice | None = None,
    scanner=None,
) -> np.ndarray:
    """Return authoritative RGB density, falling back to the portable CMY master."""
    model = scan_capture_model(scanner, medium) if scanner is not None else None
    if model == "silver_surface_backed_reflection_v1":
        from .film_surface_optics import observe_surface
        # Unit illumination here. Lamp colour, response and sensor clipping
        # still belong to the shared density capture path, including in tiles.
        if scanner.reflection_lighting == "free":
            from .reflection_rig import silver_return
            from .scanner import reflection_light_parameters
            ratio = silver_return(medium, scanner.reflection_lights, reflection_light_parameters(scanner, backed=True)[1],
                                  scanner.reflection_view_angle, row_slice=row_slice, white_backing=True)
        else:
            ratio = surface_return(scanner, lambda view: observe_surface(
                medium, view, row_slice=row_slice, white_backing=True))
        np.maximum(ratio, np.finfo(np.float32).tiny, out=ratio)
        np.log10(ratio, out=ratio)
        return np.negative(ratio, out=ratio)
    if scanner is not None and scanner.spectral_observation_profile is not None:
        if model != "transmission_illuminant_sensor_v2":
            return _spectral_density(medium, scanner, model, row_slice=row_slice)
        from .observation_reuse import observe_density
        return observe_density(medium.spectral_medium, scanner.spectral_observation_profile,
                               row_slice, spectral_observation_density)
    if medium.optical_density_rgb is not None:
        optical = np.asarray(medium.optical_density_rgb, dtype=np.float32)
        optical = optical if row_slice is None else optical[row_slice]
    else:
        density = medium.density_grain if row_slice is None else medium.density_grain[row_slice]
        optical = negative_total_density_rgb(density, film)
    return _observe_density(optical, medium, scanner, model, picture=True, row_slice=row_slice)


def _resolve_scan_interpretation_config(
    negative: DevelopedNegative,
    config: DarkroomConfig | None,
    prepared_config: bool,
) -> tuple[DarkroomConfig, bool]:
    """Resolve scan-time config without changing the developed negative identity."""
    from film_foundry.core import engine as _host
    _apply_final_medium_observation = _host._apply_final_medium_observation
    _with_scan_interpretation = _host._with_scan_interpretation
    _config_from_developed_medium_identity = _host._config_from_developed_medium_identity
    stored = negative.metadata.get("runtime_config")
    if isinstance(stored, DarkroomConfig):
        material_config = copy.deepcopy(stored)
        _apply_final_medium_observation(material_config, negative)
        if config is None:
            return material_config, True
        if not prepared_config:
            return _with_scan_interpretation(material_config, config), True
        return config, prepared_config

    material_config = _config_from_developed_medium_identity(negative)
    has_observation_snapshot = _apply_final_medium_observation(material_config, negative)
    if config is None:
        return material_config, has_observation_snapshot
    if has_observation_snapshot and not prepared_config:
        return _with_scan_interpretation(material_config, config), True
    return config, prepared_config


def _align_interpreter_to_medium(config: DarkroomConfig, medium: DevelopedNegative) -> None:
    """Resolve the legacy automatic mode into explicit observation controls."""
    compatible = tuple(str(value) for value in medium.compatible_interpreters)
    if not compatible:
        return
    key = compatible[0]
    config.scanner.interpreter_key = key
    config.scanner.target_medium_process = str(medium.medium_process)
    config.scanner.input_polarity = str(medium.image_polarity)
    config.scanner.output_polarity = "positive"
    # Automatic endpoints share one luminance range. Independent RGB ranges
    # would silently white-balance a deliberately coloured material or scan.
    # Strength, percentiles and the user's enable switch remain explicit.
    config.scanner.scan_normalize_mode = "luma"
    if key == "transmission_scan":
        config.scanner.remove_base_mask = False
        config.scanner.invert_transmission = False
        config.scanner.input_polarity = "uninterpreted"
        config.scanner.output_polarity = "same_as_input"
        config.scanner.target_medium_process = "transmissive"
        config.scanner.scan_method = "direct_transmission"
    elif key in ("positive_transparency_scan", "reflective_scan"):
        config.scanner.remove_base_mask = False
        config.scanner.invert_transmission = False
        config.scanner.scan_method = "reflection" if medium.view_mode == "reflective" else "positive_transparency"
    elif key == "negative_scan":
        config.scanner.remove_base_mask = True
        config.scanner.invert_transmission = True
        config.scanner.scan_method = "negative_inversion"


def _validate_interpreter_compatibility(config: DarkroomConfig, medium: DevelopedNegative) -> None:
    # Explicit user choices are observation decisions, not material mutations.
    # The medium contract remains useful for recommendations and legacy auto
    # mode, but it must not prohibit a direct negative transparency capture or
    # an intentionally unconventional interpretation.
    selection = str(config.scanner.interpretation_mode or "auto").strip().lower()
    if selection in {"manual", "negative", "positive", "direct"}:
        return
    compatible = tuple(str(value) for value in medium.compatible_interpreters)
    requested = str(config.scanner.interpreter_key)
    if compatible and requested not in compatible:
        raise ValueError(
            f"Interpreter '{requested}' is incompatible with developed medium "
            f"'{medium.medium_process}' ({medium.image_polarity}); expected one of {compatible}."
        )


