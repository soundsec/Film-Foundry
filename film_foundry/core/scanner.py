"""扫描 / 数字化阶段。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from film_foundry.core.color import luminance, linear_to_srgb
from film_foundry.core.color_mixer import apply_color_mixer
from film_foundry.core.execution_topology import reference_execution_enabled
from film_foundry.core.scan_sensor import scatter_light, read_sensor
from film_foundry.core import scan_slab
from film_foundry.model.config import (
    FilmStockConfig,
    SCANNER_COLOR_RESPONSE_MODELS,
    ScannerConfig,
    normalize_scanner_color_curve_rgb,
    normalize_scanner_tone_curve,
    normalize_color_mixer,
)


_IDENTITY_RGB_MATRIX = np.eye(3, dtype=np.float32)
_IDENTITY_RGB_MATRIX.setflags(write=False)
_UNIT_RGB_GAMMA = np.ones((1, 1, 3), dtype=np.float32)
_UNIT_RGB_GAMMA.setflags(write=False)


def encode_scan_output(image, scanner, *, consume_input=False):
    """Shared display encoding, tone curve and colour mixer for all observers."""
    encoded = linear_to_srgb(image, consume_input=consume_input)
    return apply_color_mixer(apply_scanner_tone_curve(encoded, scanner, consume_input=True), scanner.color_mixer)


def _is_identity_rgb_matrix(matrix: np.ndarray) -> bool:
    return bool(np.array_equal(matrix, _IDENTITY_RGB_MATRIX))


def scanner_color_curve_is_active(curves: object) -> bool:
    """True when piecewise RGB curves change the historical identity mapping."""
    if curves is None:
        return False
    normalized = normalize_scanner_color_curve_rgb(curves)
    for channel in normalized:
        xs = np.asarray([point[0] for point in channel], dtype=np.float64)
        ys = np.asarray([point[1] for point in channel], dtype=np.float64)
        if not np.allclose(ys, xs, rtol=0.0, atol=1e-7):
            return True
    return False


def scanner_color_response_record(scanner: ScannerConfig) -> dict[str, str]:
    """Name capture-side device 1D and output-referred mapping without a 3-D LUT."""
    model = str(getattr(scanner, "color_response_model", "simple_channel_adjust_v1")).strip().lower()
    if model not in SCANNER_COLOR_RESPONSE_MODELS:
        model = "simple_channel_adjust_v1"
    return {
        "model": model,
        **({"color_mixer": "output_hsl_bands_v1"} if normalize_color_mixer(scanner.color_mixer) is not None else {}),
        "tone": "piecewise_output_luma_v1" if scanner_tone_curve_is_active(scanner.tone_curve) else "none",
        "curve": (
            "piecewise_rgb_v1"
            if scanner_color_curve_is_active(getattr(scanner, "color_curve_rgb", None))
            else "none"
        ),
        "device": (
            "piecewise_rgb_v1"
            if scanner_color_curve_is_active(getattr(scanner, "device_response_rgb", None))
            else "none"
        ),
    }


def _apply_piecewise_rgb_curves(
    image: np.ndarray,
    curves: object,
    *,
    consume_input: bool = False,
    clip_min: float = 0.0,
    clip_max: float = 1.0,
) -> np.ndarray:
    image = np.asarray(image, dtype=np.float32)
    if not scanner_color_curve_is_active(curves):
        if consume_input and image.dtype == np.float32 and image.flags.writeable:
            return image
        return image.astype(np.float32, copy=False)
    normalized = normalize_scanner_color_curve_rgb(curves)
    can_consume = bool(
        consume_input
        and image.dtype == np.float32
        and image.flags.writeable
    )
    output = image if can_consume else image.copy()
    for channel, points in enumerate(normalized):
        xp = np.asarray([point[0] for point in points], dtype=np.float64)
        fp = np.asarray([point[1] for point in points], dtype=np.float64)
        output[..., channel] = np.interp(
            output[..., channel].astype(np.float64, copy=False),
            xp,
            fp,
        ).astype(np.float32, copy=False)
    np.clip(output, clip_min, clip_max, out=output)
    return output


def apply_scanner_color_curve_rgb(
    image: np.ndarray,
    scanner: ScannerConfig | None = None,
    *,
    consume_input: bool = False,
) -> np.ndarray:
    """Apply optional output-referred RGB curves. Identity/None is a no-op."""
    scanner = scanner or ScannerConfig()
    return _apply_piecewise_rgb_curves(
        image,
        getattr(scanner, "color_curve_rgb", None),
        consume_input=consume_input,
        clip_min=0.0,
        clip_max=1.0,
    )


def scanner_tone_curve_is_active(curve: object) -> bool:
    points = normalize_scanner_tone_curve(curve)
    return points is not None and any(abs(y - x) > 1e-7 for x, y in points)


@dataclass(frozen=True, slots=True)
class PreparedScannerToneCurve:
    """Immutable output curve, validated once for a scan's row blocks."""

    x: tuple[float, ...]
    y: tuple[float, ...]

    @classmethod
    def prepare(cls, curve: object) -> PreparedScannerToneCurve:
        points = normalize_scanner_tone_curve(curve)
        if points is None or not any(abs(y - x) > 1e-7 for x, y in points):
            return cls((), ())
        return cls(tuple(x for x, _ in points), tuple(y for _, y in points))

    def apply(self, image: np.ndarray, *, consume_input: bool = False) -> np.ndarray:
        image = np.asarray(image, dtype=np.float32)
        if not self.x:
            return image
        output = image if consume_input and image.flags.writeable else image.copy()
        brightness = luminance(output)
        target = np.interp(brightness, self.x, self.y).astype(np.float32)
        black = brightness <= 1e-8
        ratio = np.divide(target, brightness, out=np.zeros_like(target), where=~black)
        output *= ratio[..., None]
        output[black] = target[black, None]
        np.clip(output, 0., 1., out=output)
        return output


def apply_scanner_tone_curve(image: np.ndarray, scanner: ScannerConfig | None = None, *, consume_input: bool = False) -> np.ndarray:
    """Map output-encoded brightness, retaining RGB ratios until gamut clipping.

    This is a display brightness proxy, not scene-linear luminance. At black,
    a lifted origin produces neutral gray. Medium/capture arrays stay untouched.
    """
    scanner = scanner or ScannerConfig()
    return PreparedScannerToneCurve.prepare(scanner.tone_curve).apply(
        image, consume_input=consume_input,
    )


def apply_scanner_device_response_rgb(
    image: np.ndarray,
    scanner: ScannerConfig | None = None,
    *,
    consume_input: bool = False,
) -> np.ndarray:
    """Apply optional 1D device curves to recorded scanner_raw. Identity/None is a no-op."""
    scanner = scanner or ScannerConfig()
    return _apply_piecewise_rgb_curves(
        image,
        getattr(scanner, "device_response_rgb", None),
        consume_input=consume_input,
        clip_min=1e-6,
        clip_max=1.0,
    )


def layer_density_to_optical_density_rgb(
    density_layers: np.ndarray,
    film: FilmStockConfig,
    *,
    base_density_rgb: np.ndarray | tuple[float, float, float] | None = None,
    consume_input: bool = False,
    workers: int = 1,
) -> np.ndarray:
    """Observe image-dye layer density through a specified final film base.

    Uniform base density remains an exactly known anchor.  For a coloured
    base, broad response bands change the effective projection of overlapping
    dye absorptions even after that anchor is divided out.  This three-band
    reduction preserves the legacy result for a neutral base or zero
    interaction strength. ``consume_input`` is an internal ownership transfer:
    the coloured-base path may overwrite the caller's writable layer array
    after its final observation in order to bound one tile-sized temporary.
    """
    density = np.asarray(density_layers, dtype=np.float32)
    if density.ndim != 3 or density.shape[-1] != 3:
        raise ValueError(f"density_layers must have HxWx3 shape, got {density.shape}")
    if consume_input and not bool(density.flags.writeable):
        raise ValueError("consume_input requires a writable private density_layers array")
    reference_topology = reference_execution_enabled()
    if reference_topology:
        consume_input = False
    absorption = np.asarray(film.dye_absorption_matrix, dtype=np.float32).reshape(3, 3)
    base_density = np.clip(
        np.asarray(
            film.film_base_density_rgb if base_density_rgb is None else base_density_rgb,
            dtype=np.float32,
        ).reshape(3),
        0.0,
        None,
    )
    strength = float(
        np.clip(getattr(film, "base_dye_interaction_strength", 0.0), 0.0, 1.0)
    )
    legacy_additive = strength <= 1e-7 or float(np.ptp(base_density)) <= 1e-7

    if not legacy_additive:
        overlap = np.clip(
            np.asarray(film.base_dye_interaction_matrix, dtype=np.float32).reshape(3, 3),
            0.0,
            None,
        )
        row_sums = np.sum(overlap, axis=1, keepdims=True)
        overlap = overlap / np.maximum(row_sums, 1e-6)
        base_t = np.power(10.0, -base_density).astype(np.float32, copy=False)
        base_response = np.maximum(overlap @ base_t, 1e-6)
        base_weighted_overlap = overlap * base_t.reshape(1, 3)

    if not reference_topology:
        from film_foundry.core.desktop_compute import try_dye
        accelerated = try_dye(density, absorption, base_density, strength, legacy_additive,
                              None if legacy_additive else overlap,
                              None if legacy_additive else base_weighted_overlap,
                              None if legacy_additive else base_response)
        if accelerated is not None:
            # Check this material/parameter combination against the authoritative CPU
            # expression, including evenly distributed dark and bright image regions.
            from film_foundry.core.execution_topology import execution_topology
            from film_foundry.core.desktop_compute import reject
            step=max(1, density.shape[0]*density.shape[1]//1024)
            sample=density.reshape(-1,3)[::step].reshape(1,-1,3)
            with execution_topology("reference"):
                expected=layer_density_to_optical_density_rgb(sample,film,base_density_rgb=base_density)
            if np.allclose(accelerated.reshape(-1,3)[::step],expected[0],rtol=2e-6,atol=2e-6):
                return accelerated
            reject("Dye kernel exceeded CPU tolerance")
    height, width = density.shape[:2]
    output = np.empty((height, width, 3), dtype=np.float32)
    # Keep the three working RGB tiles near CPU cache size. This changes only
    # allocation/iteration geometry, not per-pixel arithmetic or precision.
    tile_rows = height
    if not reference_topology and height * width > 131_072:
        tile_rows = max(1, min(height, int(131_072 / max(width, 1))))
    elif height * width > 2_000_000:
        tile_rows = max(1, min(height, int(2_000_000 / max(width, 1))))
    # Independent row blocks share the application's CPU lease. Bound all live
    # private working tiles together to the previous serial tile budget.
    workers = min(4, max(1, workers), height) if not reference_topology and height * width >= 262_144 else 1
    tile_rows = max(1, tile_rows // workers)

    def project_rows(start):
        stop = min(start + tile_rows, height)
        if legacy_additive:
            dye_tile = output[start:stop]
            np.einsum(
                "...l,rl->...r",
                density[start:stop],
                absorption,
                out=dye_tile,
            )
            dye_tile += base_density.reshape(1, 1, 3)
            np.maximum(dye_tile, 0.0, out=dye_tile)
            return

        source_tile = density[start:stop]
        dye_tile = output[start:stop]
        np.einsum(
            "...l,rl->...r",
            source_tile,
            absorption,
            out=dye_tile,
        )
        np.maximum(dye_tile, 0.0, out=dye_tile)
        dye_tile *= -1.0
        np.power(10.0, dye_tile, out=dye_tile)  # reuse as dye transmittance
        # Resolve all three observation bands together. The reduction order
        # inside each row is identical to the former per-channel einsums, but
        # two vectorized contractions replace six scalar contractions. A
        # formation adapter may explicitly transfer its no-longer-observed
        # layer tile so it can hold the temporary reference response.
        reference = (
            source_tile
            if consume_input
            else np.empty_like(source_tile, dtype=np.float32)
        )
        np.einsum("...j,rj->...r", dye_tile, overlap, out=reference)
        coupled = np.einsum(
            "...j,rj->...r",
            dye_tile,
            base_weighted_overlap,
        ).astype(np.float32, copy=False)
        coupled /= base_response.reshape(1, 1, 3)
        np.maximum(reference, 1e-6, out=reference)
        np.divide(coupled, reference, out=coupled)
        np.clip(coupled, 1e-4, 1e4, out=coupled)
        np.power(coupled, strength, out=coupled)
        if reference_topology:
            coupled *= dye_tile
            np.clip(coupled, 1e-6, 1.0, out=coupled)
            np.log10(coupled, out=coupled)
            coupled *= -1.0
            coupled += base_density.reshape(1, 1, 3)
            np.copyto(dye_tile, coupled)
        else:
            # This is the final consumer of dye transmittance.  Let the owned
            # output tile receive the same pointwise product and continue the
            # unchanged clip/log/base sequence there, instead of finishing in
            # a second RGB tile and copying every value back.
            np.multiply(coupled, dye_tile, out=dye_tile)
            np.clip(dye_tile, 1e-6, 1.0, out=dye_tile)
            np.log10(dye_tile, out=dye_tile)
            dye_tile *= -1.0
            dye_tile += base_density.reshape(1, 1, 3)
    starts = range(0, height, tile_rows)
    if workers == 1:
        for start in starts:
            project_rows(start)
    else:
        from film_foundry.core.material_parallel import ordered_results
        with ordered_results(starts, project_rows, workers=workers) as (_, results):
            for _ in results:
                pass
    np.maximum(output, 0.0, out=output)
    return output


def negative_total_density_rgb(density_cmy: np.ndarray, film: FilmStockConfig) -> np.ndarray:
    """Compatibility CMY master + configured base -> RGB optical density."""
    return layer_density_to_optical_density_rgb(density_cmy, film)


def negative_transmittance_rgb(density_cmy: np.ndarray, film: FilmStockConfig) -> np.ndarray:
    """底片总密度 -> 透过率 T = 10^-D。"""
    return np.power(10.0, -negative_total_density_rgb(density_cmy, film)).astype(
        np.float32,
        copy=False,
    )


def capture_transmitted_medium(
    density_cmy: np.ndarray,
    film: FilmStockConfig,
    scanner: ScannerConfig | None = None,
    *,
    illuminant_rgb: np.ndarray | tuple[float, float, float] | None = None,
) -> np.ndarray:
    """Capture a transmissive medium before positive/negative interpretation.

    This shared physical stage observes immutable developed-medium density
    through an illuminant and sensor response. It does not remove a mask,
    invert a negative, or write back to the developed medium.
    """
    total_density_rgb = negative_total_density_rgb(density_cmy, film)
    if scanner is not None and scanner.film_optics in scan_slab.MODELS:
        total_density_rgb = scan_slab.slab_for(scanner, reflected=False).effective_density(total_density_rgb)
    return capture_optical_density(
        total_density_rgb,
        scanner,
        illuminant_rgb=illuminant_rgb,
    )


def capture_optical_density(
    total_density_rgb: np.ndarray,
    scanner: ScannerConfig | None = None,
    *,
    illuminant_rgb: np.ndarray | tuple[float, float, float] | None = None,
    _out: np.ndarray | None = None,
    encode_device: bool = True,
    meter=None,
    picture_border: int = 0,
) -> np.ndarray:
    """Capture an already formed RGB optical-density field.

    This is the shared physical sampling stage used when a caller also needs
    to retain the exact density field.  It avoids reconstructing the final
    medium twice and does not perform mask removal or polarity interpretation.
    """
    scanner = scanner or ScannerConfig()
    total_density_rgb = np.asarray(total_density_rgb, dtype=np.float32)
    # The negated-density field is a private work buffer. Reuse it first for
    # transmittance and then for illuminated transmittance; this preserves the
    # physical sampling formula while avoiding two full RGB temporaries.
    if _out is None:
        transmittance = np.negative(total_density_rgb, dtype=np.float32)
    else:
        transmittance = np.asarray(_out)
        if (
            transmittance.shape != total_density_rgb.shape
            or transmittance.dtype != np.float32
            or not transmittance.flags.writeable
        ):
            raise ValueError(
                "capture output must be a writable float32 array matching total density"
            )
        np.negative(total_density_rgb, out=transmittance)
    np.power(10.0, transmittance, out=transmittance)
    if illuminant_rgb is None:
        illuminant_rgb = scanner.scanner_light_color
    light = np.asarray(illuminant_rgb, dtype=np.float32).reshape(1, 1, 3)
    transmittance *= light
    return capture_radiance(transmittance, scanner, encode_device=encode_device, meter=meter,
                            picture_border=picture_border)


def capture_radiance(radiance, scanner, *, encode_device=True, meter=None, picture_border=0):
    """Consume an owned linear RGB light buffer at the scanner sensor."""
    scatter_light(radiance, scanner, picture_border)
    response = np.asarray(scanner.scanner_response_matrix, dtype=np.float32).reshape(3, 3)
    if _is_identity_rgb_matrix(response):
        raw = radiance
    else:
        raw = np.einsum("...c,rc->...r", radiance, response).astype(
            np.float32,
            copy=False,
        )
    # scanner_raw is a normalized sensor signal. Saturation belongs here so
    # the image and its clear-base reference clip under the same exposure.
    read_sensor(raw, scanner)
    if meter is not None:
        meter.observe(raw)
    return apply_scanner_device_response_rgb(raw, scanner, consume_input=True) if encode_device else raw


def render_negative_image(
    density_cmy: np.ndarray,
    film: FilmStockConfig,
    scanner: ScannerConfig | None = None,
) -> np.ndarray:
    """Capture a negative transparency through the calibrated backlight."""
    scanner = scanner or ScannerConfig()
    return capture_transmitted_medium(
        density_cmy,
        film,
        scanner,
        illuminant_rgb=negative_backlight_illuminant_rgb(scanner),
    )


def render_transparency_image(
    density_cmy: np.ndarray,
    film: FilmStockConfig,
    scanner: ScannerConfig | None = None,
) -> np.ndarray:
    """Capture a positive transparency through its light-table illuminant."""
    scanner = scanner or ScannerConfig()
    return capture_transmitted_medium(
        density_cmy,
        film,
        scanner,
        illuminant_rgb=light_table_illuminant_rgb(scanner),
    )


def color_temperature_rgb(temperature_k: float) -> np.ndarray:
    """Approximate normalized RGB illuminant for a Kelvin color temperature."""
    # Tanner Helland's Kelvin-to-RGB fit (BSD-2-Clause); see THIRD_PARTY_NOTICES.md.
    # https://tannerhelland.com/2012/09/18/convert-temperature-rgb-algorithm-code.html
    temp = float(np.clip(float(temperature_k), 1000.0, 40000.0)) / 100.0
    if temp <= 66.0:
        red = 255.0
        green = 99.4708025861 * np.log(max(temp, 1e-6)) - 161.1195681661
        blue = 0.0 if temp <= 19.0 else 138.5177312231 * np.log(max(temp - 10.0, 1e-6)) - 305.0447927307
    else:
        red = 329.698727446 * ((temp - 60.0) ** -0.1332047592)
        green = 288.1221695283 * ((temp - 60.0) ** -0.0755148492)
        blue = 255.0
    rgb = np.asarray((red, green, blue), dtype=np.float32)
    rgb = np.clip(rgb, 0.0, 255.0) / 255.0
    return (rgb / max(float(np.max(rgb)), 1e-6)).astype(np.float32, copy=False)


def light_table_illuminant_rgb(scanner: ScannerConfig | None = None) -> np.ndarray:
    """Return positive-transparency light-table RGB including EV and color temperature."""
    scanner = scanner or ScannerConfig()
    kelvin_rgb = color_temperature_rgb(float(scanner.light_table_temperature_k))
    residual_rgb = np.asarray(scanner.scanner_light_color, dtype=np.float32)
    brightness = 2.0 ** float(scanner.light_table_ev)
    return np.clip(kelvin_rgb * residual_rgb * brightness, 1e-6, None).astype(
        np.float32,
        copy=False,
    )


def negative_backlight_illuminant_rgb(scanner: ScannerConfig | None = None) -> np.ndarray:
    """Return the calibrated transmission illuminant used to capture negatives."""
    scanner = scanner or ScannerConfig()
    kelvin_rgb = color_temperature_rgb(float(scanner.negative_backlight_temperature_k))
    residual_rgb = np.asarray(scanner.scanner_light_color, dtype=np.float32)
    brightness = 2.0 ** float(scanner.negative_backlight_ev)
    return np.clip(kelvin_rgb * residual_rgb * brightness, 1e-6, None).astype(
        np.float32,
        copy=False,
    )


def _transmission_light_parameters(scanner: ScannerConfig) -> tuple[float, float]:
    """Resolve shared light controls and the unchanged legacy preset banks.

    New configurations use ``transmission_light_*``. Older scanner presets did
    not have those fields, so ``None`` deliberately falls back to the former
    negative-backlight or positive-light-table bank according to the explicit
    inversion control. The fallback changes no legacy numerical result.
    """
    ev = scanner.transmission_light_ev
    temperature_k = scanner.transmission_light_temperature_k
    legacy_positive = (
        str(scanner.interpretation_mode or "auto").strip().lower() in {"", "auto"}
        and str(scanner.interpreter_key).strip().lower()
        == "positive_transparency_scan"
    )
    use_negative_legacy_bank = (
        bool(scanner.invert_transmission) and not legacy_positive
    )
    if ev is None:
        ev = (
            scanner.negative_backlight_ev
            if use_negative_legacy_bank
            else scanner.light_table_ev
        )
    if temperature_k is None:
        temperature_k = (
            scanner.negative_backlight_temperature_k
            if use_negative_legacy_bank
            else scanner.light_table_temperature_k
        )
    return float(ev), float(temperature_k)


def validate_reflection_angles(scanner):
    if scanner.reflection_lighting not in ("directional", "diffuse", "free"):
        raise ValueError("Reflection lighting must be directional, diffuse or free")
    if scanner.reflection_lighting == "free" or scanner.reflection_lights:
        from film_foundry.contracts.light_layout import lights
        lights(scanner.reflection_lights)
    for name in ("transmission_light_ev", "reflection_light_ev"):
        ev = getattr(scanner, name)
        if ev is not None and (type(ev) not in (int, float) or not -32 <= ev <= 32):
            raise ValueError(f"scanner.{name} must be between -32 and 32")
    for name in ("transmission_light_temperature_k", "reflection_light_temperature_k"):
        k = getattr(scanner, name)
        if k is not None and (type(k) not in (int, float) or not np.isfinite(k) or k <= 0):
            raise ValueError(f"scanner.{name} must be positive and finite")
    for angle in (scanner.reflection_light_angle, scanner.reflection_view_angle):
        if type(angle) not in (int, float) or not -80 <= angle <= 80:
            raise ValueError("Reflection angles must be between -80 and 80 degrees")


def reflection_view(scanner, *, illuminant=(1., 1., 1.), background=(0., 0., 0.)):
    """The same signed, in-plane directions for all registered surface observers."""
    from .material_family import ViewingConditions
    validate_reflection_angles(scanner)

    def direction(degrees):
        radians = np.deg2rad(degrees)
        return (float(np.sin(radians)), 0., float(np.cos(radians)))

    return ViewingConditions(
        illuminant_rgb=tuple(float(x) for x in illuminant), background_rgb=background,
        light_direction=direction(scanner.reflection_light_angle),
        view_direction=direction(scanner.reflection_view_angle),
    )


def is_transmission_capture(model):
    return model in ("transmission_illuminant_sensor_v2", scan_slab.TRANSMISSION)


def scan_capture_model(scanner, medium):
    from .media import capture_geometry, reflection_only
    opaque = reflection_only(getattr(medium, "view_mode", None), getattr(medium, "base_type", None))
    requested = capture_geometry(scanner.capture_geometry, opaque=opaque)
    slab = scanner.film_optics in scan_slab.MODELS
    if opaque:
        if slab:
            raise ValueError("平行片算子只用于透光胶片 / Slab optics require transparent film")
        return "normal_reflection_capture_v1"
    if medium is not None and requested == "reflection":
        from .film_surface_optics import MODEL
        surface = (getattr(medium, "metadata", {}).get("film_process_model", {}).get("process_surface") or {})
        if surface.get("observation") == MODEL:
            if slab:
                raise ValueError("沉银反射请选原有表面算子 / Surface silver reflection requires effective optics")
            if scanner.spectral_observation_profile is not None:
                raise ValueError("表面银反射仅支持 RGB 采集 / Surface silver reflection requires RGB capture")
            return "silver_surface_backed_reflection_v1"
        return scan_slab.REFLECTION if slab else "white_backed_reflection_v1"
    if slab:
        return scan_slab.REFLECTION if requested == "reflection" else scan_slab.TRANSMISSION
    return "transmission_illuminant_sensor_v2"


def reflection_light_parameters(scanner, *, backed):
    """Recover legacy white-card and reflective-stock lamp settings independently."""
    ev, kelvin = _transmission_light_parameters(scanner) if backed else (0., 6500.)
    if (backed and scanner.reflection_light_ev is None and scanner.emulsion_relief
            and scanner.film_optics in scan_slab.MODELS and scanner.reflection_lighting == "directional"):
        # A clear sheet over the card returns both the diffuse and specular beams.
        # Reserve sensor headroom before readout, independently of image content.
        from .film_relief import scanner_relief
        slab = scan_slab.slab_for(scanner, reflected=True)
        white = float(slab.throughput(0.)) + scanner_relief(scanner).flat(slab)
        if white > 1.:
            ev = min(ev, -float(np.log2(white)))
    return (ev if scanner.reflection_light_ev is None else scanner.reflection_light_ev,
            kelvin if scanner.reflection_light_temperature_k is None else scanner.reflection_light_temperature_k)


def reflection_illuminant_rgb(scanner, *, backed, nominal=False):
    ev, kelvin = reflection_light_parameters(scanner, backed=backed)
    color = np.asarray(scanner.scanner_light_color, np.float32)
    if scanner.spectral_observation_profile is None and scanner.reflection_lighting != "free":
        tint = color_temperature_rgb(kelvin)
        if not backed:
            # Native reflective masters historically used the calibrated lamp RGB.
            tint /= color_temperature_rgb(6500.)
        color = color * tint
    return color * (1. if nominal else 2. ** ev)


def reflection_light_record(scanner, model, *, backed):
    ev, kelvin = reflection_light_parameters(scanner, backed=backed)
    record = dict(model=model, stage="reflection_capture", lighting=scanner.reflection_lighting,
                  light_angle=scanner.reflection_light_angle if scanner.reflection_lighting == "directional" else None,
                  view_angle=scanner.reflection_view_angle, effective_ev=ev, calibration_ev=0.,
                  lamp_ev=ev, temperature_k=kelvin if scanner.spectral_observation_profile is None else None,
                  illuminant_rgb=reflection_illuminant_rgb(scanner, backed=backed).tolist())
    if scanner.reflection_lighting == "free":
        from .reflection_rig import record as rig_record
        record["rig"] = rig_record(scanner.reflection_lights)
        record["rig"]["spectrum"] = ("observation_profile" if scanner.spectral_observation_profile is not None
                                    else "lamp_or_global_kelvin")
    if model == scan_slab.REFLECTION:
        transfer = scan_slab.slab_for(scanner, reflected=True)
        record.update(film_optics=transfer.record(spectral=scanner.spectral_observation_profile is not None),
                      backing_reflectance_rgb=[transfer.backing] * 3)
    elif backed:
        record.update(passes=2, backing_reflectance_rgb=[1., 1., 1.])
    return record


def scanner_light_exposure_record(scanner: ScannerConfig, medium=None) -> dict:
    """Record the desktop capture-stage EV; this is not print/scan gain."""
    model = scan_capture_model(scanner, medium)
    if not is_transmission_capture(model):
        record = reflection_light_record(scanner, model, backed=model != "normal_reflection_capture_v1")
        if "rig" in record and medium is not None:
            from .reflection_rig import record as rig_record
            record["rig"].update(rig_record(scanner.reflection_lights, medium))
            process = medium.metadata.get("film_process_model") or {}
            if model == "normal_reflection_capture_v1" and process.get("support_reflectance_rgb") is None:
                record["rig"]["strip_integration"] = "projected_solid_angle"
        if model == scan_slab.REFLECTION and scanner.emulsion_relief and medium is not None:
            from .film_relief import scanner_relief, MODEL
            record["film_optics"]["front_specular"] = MODEL
            record["emulsion_relief"] = scanner_relief(scanner).record(medium)
        return record
    ev, kelvin = _transmission_light_parameters(scanner)
    record = {
        "model": "nominal_base_capture_ev_v2",
        "parameter": "scanner.transmission_light_ev",
        "stage": "transmission_capture",
        "lamp_ev": ev,
        "temperature_k": kelvin if scanner.spectral_observation_profile is None else None,
        "effective_ev": ev,
        "calibration_ev": 0.0,
    }
    if model == scan_slab.TRANSMISSION:
        record["film_optics"] = scan_slab.slab_for(scanner, reflected=False).record(
            spectral=scanner.spectral_observation_profile is not None)
    return record


def medium_scan_illuminant(scanner: ScannerConfig, medium, *, nominal=False) -> np.ndarray:
    model = scan_capture_model(scanner, medium)
    if not is_transmission_capture(model):
        return reflection_illuminant_rgb(scanner, backed=model != "normal_reflection_capture_v1", nominal=nominal)
    if nominal:
        from dataclasses import replace
        scanner = replace(scanner, transmission_light_ev=0.)
    return transmission_illuminant_rgb(scanner)


def transmission_illuminant_rgb(scanner: ScannerConfig | None = None) -> np.ndarray:
    """Return the one illuminant shared by all transmissive captures."""
    scanner = scanner or ScannerConfig()
    ev, temperature_k = _transmission_light_parameters(scanner)
    kelvin_rgb = (np.ones(3, dtype=np.float32) if scanner.spectral_observation_profile is not None
                  else color_temperature_rgb(float(temperature_k)))
    residual_rgb = np.asarray(scanner.scanner_light_color, dtype=np.float32)
    brightness = 2.0 ** float(ev)
    return np.clip(kelvin_rgb * residual_rgb * brightness, 1e-6, None).astype(
        np.float32,
        copy=False,
    )


def scan_negative_raw(
    density_cmy: np.ndarray,
    film: FilmStockConfig,
    scanner: ScannerConfig | None = None,
) -> np.ndarray:
    """兼容旧命名：返回 scanner raw / negative linear。"""
    return render_negative_image(density_cmy, film, scanner)


def estimate_negative_base_transmittance(
    scanner_raw: np.ndarray,
    base_percentile: float = 99.5,
) -> np.ndarray:
    """Estimate a missing clear-base/mask anchor from scanner-domain data.

    This is deliberately a fallback observation, not a material fact.  Each
    channel uses its robust upper transmission envelope because an orange mask
    has very different clear-base transmission in R, G, and B.  Callers must
    prefer a process-aware known base or explicit clear-border samples when
    either exists.
    """
    raw = np.asarray(scanner_raw, dtype=np.float32)
    if raw.ndim != 3 or raw.shape[-1] != 3 or raw.size == 0:
        raise ValueError("scanner_raw must be a non-empty HxWx3 array")
    percentile = float(base_percentile)
    if not np.isfinite(percentile) or not 0.0 <= percentile <= 100.0:
        raise ValueError("base_percentile must be finite and between 0 and 100")
    minimum = float(np.min(raw))
    maximum = float(np.max(raw))
    if not np.isfinite(minimum) or not np.isfinite(maximum):
        raise ValueError("scanner_raw contains non-finite values")
    return np.percentile(raw, percentile, axis=(0, 1)).astype(
        np.float32,
        copy=False,
    )


def negative_base_reference(negative_linear, base_percentile, base_samples, known_base_transmittance_rgb):
    """Return the scanner-domain RGB divisor used for clear-base balancing."""
    if known_base_transmittance_rgb is not None:
        known = np.asarray(known_base_transmittance_rgb, dtype=np.float32)
        if known.size != 3 or not np.all(np.isfinite(known)):
            raise ValueError("known_base_transmittance_rgb must contain three finite values")
        base = np.clip(known.reshape(3), 1e-6, 1.0)
    elif base_samples is None:
        base = estimate_negative_base_transmittance(
            negative_linear,
            base_percentile,
        )
    else:
        samples = np.asarray(base_samples, dtype=np.float32)
        if samples.size == 0 or samples.size % 3 != 0 or not np.all(np.isfinite(samples)):
            raise ValueError("base_samples must contain finite RGB samples")
        samples = np.clip(samples, 1e-6, 1.0).reshape(-1, 3)
        base = np.percentile(samples, 50.0, axis=0).astype(np.float32, copy=False)
    return base


def balance_negative_base(
    negative_linear: np.ndarray,
    base_percentile: float = 99.5,
    base_samples: np.ndarray | None = None,
    known_base_transmittance_rgb: np.ndarray | None = None,
    *,
    consume_input: bool = False,
) -> np.ndarray:
    """去除片基/橙罩颜色；有边框样本时优先使用边框。"""
    negative_linear = np.asarray(negative_linear, dtype=np.float32)
    base = negative_base_reference(negative_linear,base_percentile,base_samples,known_base_transmittance_rgb)
    denominator = np.maximum(base, 1e-6).reshape(1, 1, 3)
    if (
        consume_input
        and negative_linear.dtype == np.float32
        and negative_linear.flags.writeable
    ):
        negative_linear /= denominator
        np.clip(negative_linear, 1e-6, 1.0, out=negative_linear)
        return negative_linear
    balanced = negative_linear / denominator
    return np.clip(balanced, 1e-6, 1.0).astype(np.float32, copy=False)


def invert_negative_image(
    base_balanced_negative: np.ndarray,
    *,
    consume_input: bool = False,
) -> np.ndarray:
    """base-balanced negative -> raw positive density。"""
    image = np.asarray(base_balanced_negative, dtype=np.float32)
    if consume_input and image.dtype == np.float32 and image.flags.writeable:
        np.clip(image, 1e-6, 1.0, out=image)
        np.log10(image, out=image)
        image *= -1.0
        return image
    return (-np.log10(np.clip(base_balanced_negative, 1e-6, 1.0))).astype(
        np.float32,
        copy=False,
    )


def reconstruct_negative_channels(
    scene_density_rgb: np.ndarray,
    scanner: ScannerConfig | None = None,
    dye_absorption_matrix: np.ndarray | tuple[tuple[float, float, float], ...] | None = None,
    *,
    consume_input: bool = False,
) -> np.ndarray:
    """Apply reduced-order scanner channel reconstruction in density space.

    Base-mask removal happens first. The matrix approximates channel crosstalk;
    the per-channel exponents approximate remaining nonlinear response,
    including the extra green/blue treatment masked color negatives can need.
    Identity defaults preserve legacy scans and monochrome neutrality.

    ``dye_absorption_matrix`` remains accepted for source compatibility but is
    deliberately not used. Once the final medium has become total RGB optical
    density, scanner interpretation must not try to separate dye from silver,
    salts, or auxiliary deposits again.
    """
    scanner = scanner or ScannerConfig()
    density = np.asarray(scene_density_rgb, dtype=np.float32)
    can_consume = bool(
        consume_input
        and density.dtype == np.float32
        and density.flags.writeable
    )
    density_is_private = False
    if bool(scanner.negative_channel_compensation_enabled):
        compensation_matrix = negative_scanner_compensation_matrix(
            strength=scanner.negative_channel_compensation_strength,
        )
        if _is_identity_rgb_matrix(compensation_matrix):
            if not can_consume:
                density = density.copy()
                density_is_private = True
        else:
            density = np.einsum("...c,rc->...r", density, compensation_matrix)
            density_is_private = True
        np.maximum(density, 0.0, out=density)
    matrix = np.asarray(scanner.negative_channel_matrix, dtype=np.float32).reshape(3, 3)
    if _is_identity_rgb_matrix(matrix):
        # Public reconstruction has always returned an independent array.
        # Keep that ownership contract while replacing identity einsum with
        # the cheaper exact copy.
        reconstructed = (
            density
            if can_consume or density_is_private
            else density.copy()
        )
    else:
        reconstructed = np.einsum("...c,rc->...r", density, matrix)
    np.maximum(reconstructed, 0.0, out=reconstructed)
    gamma = np.asarray(scanner.negative_channel_gamma, dtype=np.float32).reshape(1, 1, 3)
    np.maximum(reconstructed, 1e-8, out=reconstructed)
    bounded_gamma = np.maximum(gamma, 1e-4)
    if not np.array_equal(bounded_gamma, _UNIT_RGB_GAMMA):
        np.power(reconstructed, bounded_gamma, out=reconstructed)
    return reconstructed.astype(np.float32, copy=False)


def negative_scanner_compensation_matrix(
    *,
    strength: float = 0.35,
) -> np.ndarray:
    """Return a bounded scanner-side blue/green channel correction.

    This is a reduced device/interpretation response, not an inverse of the
    material dye matrix. The optical master has already combined all material
    components, so a material inverse here would incorrectly recolour neutral
    silver and retained salts.
    """
    full = np.asarray(
        (
            (1.00, 0.00, 0.00),
            (-0.035, 1.035, 0.00),
            (-0.055, -0.025, 1.080),
        ),
        dtype=np.float32,
    )
    mix = float(np.clip(strength, 0.0, 1.0))
    identity = np.eye(3, dtype=np.float32)
    return (identity + mix * (full - identity)).astype(np.float32, copy=False)


def negative_material_compensation_matrix(
    dye_absorption_matrix: np.ndarray | tuple[tuple[float, float, float], ...] | None,
    *,
    strength: float = 0.35,
) -> np.ndarray:
    """Compatibility alias for the former material-aware public helper.

    The matrix argument is intentionally ignored; callers now receive the
    scanner-side correction used by the authoritative RGB optical path.
    """
    del dye_absorption_matrix
    return negative_scanner_compensation_matrix(strength=strength)


def _smoothstep(values: np.ndarray, edge0: float, edge1: float) -> np.ndarray:
    source = np.asarray(values)
    if source.dtype != np.float32:
        x = np.clip((source - edge0) / max(edge1 - edge0, 1e-6), 0.0, 1.0)
        return (x * x * (3.0 - 2.0 * x)).astype(np.float32, copy=False)
    x = np.subtract(source, edge0, dtype=np.float32)
    x /= max(edge1 - edge0, 1e-6)
    np.clip(x, 0.0, 1.0, out=x)
    curve = np.multiply(x, x, dtype=np.float32)
    x *= -2.0
    x += 3.0
    curve *= x
    return curve


def _luma_preserving_saturation(
    image: np.ndarray,
    saturation: float,
    *,
    consume_input: bool = False,
    _known_luma: np.ndarray | None = None,
) -> np.ndarray:
    """扫描输出阶段的色彩浓度调节，保留亮度关系，不回写底片材料。"""
    saturation = float(max(saturation, 0.0))
    if abs(saturation - 1.0) < 1e-6:
        if consume_input and image.dtype == np.float32 and image.flags.writeable:
            return image
        return image.astype(np.float32)
    if _known_luma is None:
        luma = luminance(image)[..., None]
    else:
        known_luma = np.asarray(_known_luma, dtype=np.float32)
        if known_luma.shape != image.shape[:2]:
            raise ValueError("known luma must match the image plane")
        luma = known_luma[..., None]
    if consume_input and image.dtype == np.float32 and image.flags.writeable:
        # Preserve the historical ``luma + (image - luma) * saturation``
        # operation order while reusing this private render buffer.
        image -= luma
        image *= saturation
        image += luma
        np.clip(image, 0.0, 1.0, out=image)
        return image
    return np.clip(luma + (image - luma) * saturation, 0.0, 1.0).astype(
        np.float32,
        copy=False,
    )


def _soft_white_rolloff(
    image: np.ndarray,
    softness: float,
    *,
    consume_input: bool = False,
) -> np.ndarray:
    softness = float(np.clip(softness, 0.0, 0.95))
    if softness <= 0.0:
        if consume_input and image.dtype == np.float32 and image.flags.writeable:
            return image
        return image.astype(np.float32)
    image = np.asarray(image, dtype=np.float32)
    knee = 1.0 - softness
    luma = luminance(image)[..., None]
    # Evaluate the established high branch in a private scalar copy, then
    # restore the unchanged low branch with the same mask. This avoids the
    # eager pair of full branches created by np.where.
    rolled = luma.copy()
    rolled -= knee
    rolled *= -1.0
    rolled /= max(1.0 - knee, 1e-6)
    np.exp(rolled, out=rolled)
    rolled *= -1.0
    rolled += 1.0
    rolled *= 1.0 - knee
    rolled += knee
    np.copyto(rolled, luma, where=luma <= knee)
    np.maximum(luma, 1e-6, out=luma)
    np.divide(rolled, luma, out=rolled)
    scale = rolled
    if consume_input and image.dtype == np.float32 and image.flags.writeable:
        image *= scale
        np.clip(image, 0.0, 1.0, out=image)
        return image
    output = np.multiply(image, scale, dtype=np.float32)
    np.clip(output, 0.0, 1.0, out=output)
    return output.astype(np.float32, copy=False)


def _black_adaptation_lift(
    image: np.ndarray,
    strength: float,
    *,
    consume_input: bool = False,
) -> np.ndarray:
    strength = float(np.clip(strength, 0.0, 0.95))
    if strength <= 0.0:
        if consume_input and image.dtype == np.float32 and image.flags.writeable:
            return image
        return image.astype(np.float32)
    image = np.asarray(image, dtype=np.float32)
    luma = luminance(image)[..., None]
    # Blend the luminance towards a square-root shadow curve, then preserve
    # the original RGB ratios.  The former additive lift approached a fixed
    # grey floor as luma approached zero, so distinct dense transparency
    # values could collapse into an apparently blocked shadow.  This mapping
    # keeps 0 -> 0, is monotonic, and remains an observation-only adjustment.
    lifted_luma = np.clip(luma, 0.0, None)
    np.sqrt(lifted_luma, out=lifted_luma)
    lifted_luma -= luma
    lifted_luma *= strength
    lifted_luma += luma
    if reference_execution_enabled():
        # Frozen allocation-heavy expression for developer A/B and rollback.
        scale = np.divide(
            lifted_luma,
            luma,
            out=np.zeros_like(lifted_luma),
            where=luma > 1e-8,
        )
    else:
        # ``lifted_luma`` has no later consumer. Reuse it as the ratio output
        # and retain only a one-byte validity plane instead of allocating a
        # second full float32 luma field. This execution-topology cleanup is
        # shared by every quality/reduction/scaling combination; it does not
        # alter the black-adaptation curve or scanner ownership.
        valid = luma > 1e-8
        np.divide(lifted_luma, luma, out=lifted_luma, where=valid)
        np.logical_not(valid, out=valid)
        np.copyto(lifted_luma, 0.0, where=valid)
        del valid
        scale = lifted_luma
    if consume_input and image.dtype == np.float32 and image.flags.writeable:
        image *= scale
        np.clip(image, 0.0, 1.0, out=image)
        return image
    output = np.multiply(image, scale, dtype=np.float32)
    np.clip(output, 0.0, 1.0, out=output)
    return output.astype(np.float32, copy=False)


def render_positive_scan(
    positive_raw_density: np.ndarray,
    scanner: ScannerConfig | None = None,
    print_contrast: float = 1.0,
    print_exposure_ev: float = 0.0,
    paper_black: float = 0.0,
    paper_white: float = 1.0,
    *,
    consume_input: bool = False,
) -> np.ndarray:
    """raw positive density -> 渲染后的正像线性 RGB。"""
    scanner = scanner or ScannerConfig()
    positive_raw_density = np.asarray(positive_raw_density, dtype=np.float32)
    reference = np.asarray(scanner.print_reference_density, dtype=np.float32)
    color_shift = np.asarray(scanner.print_color_shift, dtype=np.float32)
    gamma = float(scanner.print_gamma) * max(float(print_contrast), 0.01)

    highlight_bias = np.asarray(scanner.highlight_color_bias, dtype=np.float32)
    # A unit highlight bias multiplies every channel by exactly one at every density.
    apply_highlights = reference_execution_enabled() or not np.all(highlight_bias == 1.0)

    if (
        consume_input
        and positive_raw_density.dtype == np.float32
        and positive_raw_density.flags.writeable
    ):
        # The tiled output-only scanner owns this reconstructed-channel tile
        # exclusively. Follow the public formula in the same float32 operation
        # order while transferring that buffer through log density, print
        # mapping, highlight response, saturation, and paper range.
        mapped = positive_raw_density
        mapped -= reference
        mapped *= gamma
        mapped += color_shift
        np.power(10.0, mapped, out=mapped)
        mapped *= 2.0 ** float(print_exposure_ev)

        if str(scanner.print_mapping_mode).lower() == "sigmoid":
            denominator = mapped + 1.0
            np.divide(mapped, denominator, out=mapped)
            del denominator
        else:
            mapped *= -1.0
            np.exp(mapped, out=mapped)
            mapped *= -1.0
            mapped += 1.0
        mapped *= np.asarray(
            scanner.print_color_bias,
            dtype=np.float32,
        ).reshape(1, 1, 3)

        luma = None
        if apply_highlights:
            luma = luminance(mapped)
            highlight_weight = _smoothstep(
                luma,
                scanner.highlight_bias_threshold,
                scanner.highlight_bias_threshold + scanner.highlight_bias_softness,
            )
            factor = np.empty_like(highlight_weight, dtype=np.float32)
            for channel in range(3):
                np.multiply(
                    highlight_weight,
                    np.float32(highlight_bias[channel] - 1.0),
                    out=factor,
                )
                factor += 1.0
                mapped[..., channel] *= factor
                if channel == 0:
                    np.multiply(mapped[..., channel], 0.2126, out=luma)
                elif channel == 1:
                    np.multiply(mapped[..., channel], 0.7152, out=factor)
                    luma += factor
                else:
                    np.multiply(mapped[..., channel], 0.0722, out=factor)
                    luma += factor
            del factor, highlight_weight

        mapped = _luma_preserving_saturation(
            mapped,
            scanner.scan_saturation,
            consume_input=True,
            _known_luma=luma,
        )
        np.clip(mapped, 0.0, 1.0, out=mapped)
        mapped *= float(paper_white) - float(paper_black)
        mapped += float(paper_black)
        return apply_scanner_color_curve_rgb(mapped, scanner, consume_input=True)

    log_positive = (positive_raw_density - reference) * gamma + color_shift
    positive = np.power(10.0, log_positive) * (2.0 ** float(print_exposure_ev))

    if str(scanner.print_mapping_mode).lower() == "sigmoid":
        mapped = positive / (1.0 + positive)
    else:
        mapped = 1.0 - np.exp(-positive)
    mapped = mapped * np.asarray(scanner.print_color_bias, dtype=np.float32)[None, None, :]

    if apply_highlights:
        luma = luminance(mapped)
        highlight_weight = _smoothstep(
            luma,
            scanner.highlight_bias_threshold,
            scanner.highlight_bias_threshold + scanner.highlight_bias_softness,
        )[..., None]
        mapped = mapped * (1.0 + highlight_weight * (highlight_bias - 1.0))
    mapped = _luma_preserving_saturation(
        mapped,
        scanner.scan_saturation,
        consume_input=True,
    )

    # ``mapped`` is private regardless of the caller's input ownership. Apply
    # the established paper range in place instead of returning a second tile.
    np.clip(mapped, 0.0, 1.0, out=mapped)
    mapped *= float(paper_white) - float(paper_black)
    mapped += float(paper_black)
    return apply_scanner_color_curve_rgb(mapped, scanner, consume_input=True)


def scanner_raw_to_positive_rgb(
    scanner_raw: np.ndarray,
    scanner: ScannerConfig | None = None,
    print_contrast: float = 1.0,
    print_exposure_ev: float = 0.0,
    paper_black: float = 0.0,
    paper_white: float = 1.0,
    base_percentile: float = 99.5,
    base_samples: np.ndarray | None = None,
    known_base_transmittance_rgb: np.ndarray | None = None,
    known_base_density_rgb: np.ndarray | None = None,
    dye_absorption_matrix: np.ndarray | tuple[tuple[float, float, float], ...] | None = None,
    *,
    consume_input: bool = False,
) -> np.ndarray:
    """scanner raw -> 去片基 -> 反相 -> 正像渲染。"""
    scanner = scanner or ScannerConfig()
    if known_base_transmittance_rgb is not None and known_base_density_rgb is not None:
        raise ValueError(
            "provide only one of known_base_transmittance_rgb and known_base_density_rgb"
        )
    known_base = known_base_transmittance_rgb
    if known_base_density_rgb is not None:
        density = np.asarray(known_base_density_rgb, dtype=np.float32)
        if density.size != 3 or not np.all(np.isfinite(density)) or np.any(density < 0.0):
            raise ValueError("known_base_density_rgb must contain three finite nonnegative values")
        known_base = capture_optical_density(
            density.reshape(1, 1, 3),
            scanner,
            illuminant_rgb=transmission_illuminant_rgb(scanner),
        ).reshape(3)
    balanced = balance_negative_base(
        scanner_raw,
        base_percentile=base_percentile,
        base_samples=base_samples,
        known_base_transmittance_rgb=known_base,
        consume_input=consume_input,
    )
    raw_positive = invert_negative_image(
        balanced,
        consume_input=consume_input,
    )
    reconstructed = reconstruct_negative_channels(
        raw_positive,
        scanner,
        dye_absorption_matrix=dye_absorption_matrix,
        consume_input=consume_input,
    )
    return render_positive_scan(
        reconstructed,
        scanner,
        print_contrast=print_contrast,
        print_exposure_ev=print_exposure_ev,
        paper_black=paper_black,
        paper_white=paper_white,
        consume_input=consume_input,
    )


def render_positive_transparency_scan(
    transparency_rgb: np.ndarray,
    scanner: ScannerConfig | None = None,
    print_contrast: float = 1.0,
    print_exposure_ev: float = 0.0,
    *,
    consume_input: bool = False,
) -> np.ndarray:
    """Render a positive transparency/light-table scan without negative inversion."""
    scanner = scanner or ScannerConfig()
    image = np.asarray(transparency_rgb, dtype=np.float32)
    can_consume = bool(
        consume_input
        and image.dtype == np.float32
        and image.flags.writeable
    )
    exposure = 2.0 ** float(print_exposure_ev)
    if can_consume:
        image *= exposure
        np.maximum(image, 0.0, out=image)
    else:
        image = np.clip(image * exposure, 0.0, None)
    color_strength = float(np.clip(scanner.positive_scan_color_control_strength, 0.0, 1.0))

    requested_contrast = max(
        float(scanner.print_gamma) * max(float(print_contrast), 0.01),
        0.01,
    )
    contrast = 1.0 + (requested_contrast - 1.0) * color_strength
    if can_consume:
        image -= 0.5
        image *= contrast
        image += 0.5
        np.maximum(image, 0.0, out=image)
    else:
        image = np.clip((image - 0.5) * contrast + 0.5, 0.0, None)
    color_shift = np.power(
        10.0,
        np.asarray(scanner.print_color_shift, dtype=np.float32) * color_strength,
    ).reshape(1, 1, 3)
    if can_consume:
        image *= color_shift
    else:
        image = image * color_shift
    color_bias = 1.0 + (np.asarray(scanner.print_color_bias, dtype=np.float32) - 1.0) * color_strength
    if can_consume:
        image *= color_bias.reshape(1, 1, 3)
    else:
        image = image * color_bias[None, None, :]

    luma = luminance(image)
    highlight_weight = _smoothstep(
        luma,
        scanner.highlight_bias_threshold,
        scanner.highlight_bias_threshold + scanner.highlight_bias_softness,
    )[..., None]
    # This is already an explicitly highlight-gated device response. Applying
    # the general positive color-control limiter a second time made the GUI
    # control nearly inert (for the neutral light table, only ~12% remained).
    # Preset defaults stay close to unity; an explicit user edit is therefore
    # respected at its declared strength without expanding scanner ownership.
    highlight_bias = np.asarray(scanner.highlight_color_bias, dtype=np.float32)
    highlight_bias = highlight_bias[None, None, :]
    if can_consume:
        factor = np.empty_like(highlight_weight, dtype=np.float32)
        for channel in range(3):
            np.multiply(
                highlight_weight,
                np.float32(highlight_bias[0, 0, channel] - 1.0),
                out=factor,
            )
            factor += 1.0
            image[..., channel] *= factor[..., 0]
        del factor
    else:
        image = image * (1.0 + highlight_weight * (highlight_bias - 1.0))
    image = _black_adaptation_lift(
        image,
        scanner.projection_black_adaptation,
        consume_input=can_consume,
    )
    image = _soft_white_rolloff(
        image,
        scanner.projection_white_softness,
        consume_input=can_consume,
    )
    saturation = 1.0 + (float(scanner.scan_saturation) - 1.0) * color_strength
    mapped = _luma_preserving_saturation(
        image,
        saturation,
        # At this point the non-consuming branch also owns a private buffer
        # created by its exposure/contrast path, so both branches can finish
        # saturation without another RGB allocation.
        consume_input=True,
    )
    return apply_scanner_color_curve_rgb(mapped, scanner, consume_input=True)


def normalize_scan_rgb(
    image: np.ndarray,
    black_percentile: float = 0.3,
    white_percentile: float = 99.7,
    strength: float = 1.0,
    mode: str = "luma",
    *,
    consume_input: bool = False,
    measurement_region: tuple[int, int, int, int] | None = None,
) -> np.ndarray:
    """扫描软件后期定黑白点。luma 模式保留色偏，rgb 模式更像自动白平衡。"""
    image = np.asarray(image, dtype=np.float32)
    strength = float(np.clip(strength, 0.0, 1.0))
    if strength <= 0.0:
        if consume_input and image.dtype == np.float32 and image.flags.writeable:
            np.clip(image, 0.0, 1.0, out=image)
            return image
        return np.clip(image, 0.0, 1.0).astype(np.float32, copy=False)

    samples = image
    if measurement_region is not None:
        y0, y1, x0, x1 = measurement_region
        samples = image[y0:y1, x0:x1]
    black, white = scan_normalization_range(
        samples,
        black_percentile=black_percentile,
        white_percentile=white_percentile,
        mode=mode,
    )
    return apply_scan_normalization_range(
        image,
        black,
        white,
        strength=strength,
        mode=mode,
        consume_input=consume_input,
    )


def scan_normalization_range(
    image: np.ndarray,
    black_percentile: float = 0.3,
    white_percentile: float = 99.7,
    mode: str = "luma",
) -> tuple[np.ndarray, np.ndarray]:
    """Measure one global black/white range without changing scan pixels."""
    image = np.asarray(image, dtype=np.float32)

    def percentile_pair(values: np.ndarray) -> tuple[float, float]:
        # ``values`` is a private contiguous scalar work field. Preserve the
        # historical two independent percentile calls (a combined q vector
        # changes interpolation by ~1 ULP), but let NumPy partition this
        # private field in place instead of copying it twice internally.
        black_value = float(
            np.percentile(
                values,
                float(black_percentile),
                overwrite_input=True,
            )
        )
        white_value = float(
            np.percentile(
                values,
                float(white_percentile),
                overwrite_input=True,
            )
        )
        return black_value, white_value

    if str(mode).lower() == "rgb":
        # Process channels independently with one reusable scalar field so
        # percentile selection never needs an HxWx3 work array.
        black_values: list[float] = []
        white_values: list[float] = []
        reference_topology = reference_execution_enabled()
        channel_work = (
            None
            if reference_topology
            else np.empty(image.shape[:2], dtype=np.float32)
        )
        for channel in range(3):
            if reference_topology:
                channel_work = np.ascontiguousarray(image[..., channel])
            else:
                np.copyto(channel_work, image[..., channel])
            black_value, white_value = percentile_pair(channel_work)
            black_values.append(black_value)
            white_values.append(white_value)
        del channel_work
        black = np.asarray(black_values, dtype=np.float32)
        white = np.asarray(white_values, dtype=np.float32)
    else:
        height, width = image.shape[:2]
        luma = np.empty((height, width), dtype=np.float32)
        rows = max(1, min(height, int(2_000_000 / max(width, 1))))
        if reference_execution_enabled():
            for start in range(0, height, rows):
                stop = min(start + rows, height)
                tile = image[start:stop]
                # Frozen allocation topology used for same-version A/B.
                luma[start:stop] = luminance(tile)
        else:
            work = np.empty((rows, width), dtype=np.float32)
            for start in range(0, height, rows):
                stop = min(start + rows, height)
                tile = image[start:stop]
                # Write the established left-to-right float32 expression
                # directly into the final global statistics field and reuse
                # one bounded scalar tile for the G/B contribution.
                luminance(
                    tile,
                    _out=luma[start:stop],
                    _work=work[: stop - start],
                )
            del work
        black_value, white_value = percentile_pair(luma)
        black = np.asarray((black_value, black_value, black_value), dtype=np.float32)
        white = np.asarray((white_value, white_value, white_value), dtype=np.float32)
    return black, white


_NORMALIZATION_WORK_PIXELS = 262_144


def apply_scan_normalization_range(
    image: np.ndarray,
    black: np.ndarray,
    white: np.ndarray,
    *,
    strength: float = 1.0,
    mode: str = "luma",
    consume_input: bool = False,
) -> np.ndarray:
    """Apply the same global measurements using bounded row scratch.

    The full expression remains the developer reference and the small-image
    path. No row estimates its own black/white points. A caller-owned output
    still occupies one RGB frame when input consumption is not permitted.
    """
    image = np.asarray(image, dtype=np.float32)
    if image.ndim != 3 or image.shape[1] == 0 or reference_execution_enabled():
        return _apply_scan_normalization_range_full(
            image, black, white, strength=strength, mode=mode,
            consume_input=consume_input,
        )
    rows = max(1, _NORMALIZATION_WORK_PIXELS // image.shape[1])
    if image.shape[0] <= rows or float(np.clip(strength, 0.0, 1.0)) <= 0.0:
        return _apply_scan_normalization_range_full(
            image, black, white, strength=strength, mode=mode,
            consume_input=consume_input,
        )
    can_consume = consume_input and image.flags.writeable
    output = image if can_consume else np.empty_like(image)
    for start in range(0, image.shape[0], rows):
        stop = min(start + rows, image.shape[0])
        tile = _apply_scan_normalization_range_full(
            image[start:stop], black, white, strength=strength, mode=mode,
            consume_input=can_consume,
        )
        if not can_consume:
            output[start:stop] = tile
    return output


def _apply_scan_normalization_range_full(
    image: np.ndarray,
    black: np.ndarray,
    white: np.ndarray,
    *,
    strength: float = 1.0,
    mode: str = "luma",
    consume_input: bool = False,
) -> np.ndarray:
    """Apply one frozen global range without changing tile calibration.

    ``luma`` changes only luminance: all three channels of each pixel receive
    the same multiplier, so a film cast or light-table chromaticity survives.
    ``rgb`` retains the explicit per-channel normalization used as an
    auto-white-balance-like option.
    """
    image = np.asarray(image, dtype=np.float32)
    strength = float(np.clip(strength, 0.0, 1.0))
    if strength <= 0.0:
        if consume_input and image.dtype == np.float32 and image.flags.writeable:
            np.clip(image, 0.0, 1.0, out=image)
            return image
        return np.clip(image, 0.0, 1.0).astype(np.float32, copy=False)
    black = np.asarray(black, dtype=np.float32).reshape(3)
    white = np.asarray(white, dtype=np.float32).reshape(3)

    scale = white - black
    if float(np.max(scale)) <= 1e-6:
        if consume_input and image.dtype == np.float32 and image.flags.writeable:
            np.clip(image, 0.0, 1.0, out=image)
            return image
        return np.clip(image, 0.0, 1.0).astype(np.float32, copy=False)

    if str(mode).lower() != "rgb":
        # The range was measured from this same Rec.709 luma definition.
        # Remap that scalar, turn it into one per-pixel gain, then blend the
        # gain with identity.  This keeps RGB ratios intact except where the
        # final display gamut itself clips a channel.
        luma = luminance(image)
        gain = luma.copy()
        gain -= float(black[0])
        gain /= max(float(scale[0]), 1e-6)
        np.clip(gain, 0.0, 1.0, out=gain)
        # ``gain`` is already zero wherever the target luma is black. Clamp
        # the private denominator in place to avoid two full-tile boolean
        # masks at large resolutions.
        np.maximum(luma, 1e-8, out=luma)
        np.divide(gain, luma, out=gain)
        del luma
        # ``image * ((1-s) + s*gain)`` preserves chromaticity and needs only
        # one scalar work field, which matters for 30--60 MP tiled scans.
        gain -= 1.0
        gain *= strength
        gain += 1.0
        if consume_input and image.dtype == np.float32 and image.flags.writeable:
            image *= gain[..., None]
            np.clip(image, 0.0, 1.0, out=image)
            return image
        normalized = image * gain[..., None]
        return np.clip(normalized, 0.0, 1.0).astype(np.float32, copy=False)

    if (
        consume_input
        and image.dtype == np.float32
        and image.flags.writeable
        and not reference_execution_enabled()
    ):
        denominator = np.maximum(scale, 1e-6)
        normalized_channel = np.empty(image.shape[:2], dtype=np.float32)
        for channel in range(3):
            np.subtract(
                image[..., channel],
                black[channel],
                out=normalized_channel,
            )
            normalized_channel /= denominator[channel]
            np.clip(normalized_channel, 0.0, 1.0, out=normalized_channel)
            image[..., channel] *= 1.0 - strength
            normalized_channel *= strength
            image[..., channel] += normalized_channel
        np.clip(image, 0.0, 1.0, out=image)
        return image

    normalized = np.clip((image - black) / np.maximum(scale, 1e-6), 0.0, 1.0)
    if consume_input and image.dtype == np.float32 and image.flags.writeable:
        image *= 1.0 - strength
        normalized *= strength
        image += normalized
        np.clip(image, 0.0, 1.0, out=image)
        return image
    blended = image * (1.0 - strength) + normalized * strength
    return np.clip(blended, 0.0, 1.0).astype(np.float32, copy=False)
