"""处理管线中的显式状态对象。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from film_foundry.core.spectral_optics import SpectralMedium

import numpy as np

from film_foundry.core.frame_identity import (
    FRAME_IDENTITY_KEY,
    frame_identity_from_mapping,
)


@dataclass(slots=True)
class DevelopedNegative:
    """冲洗完成的胶片介质，保存层母版与派生光学母版。

    ``density_cmy`` / ``density_grain`` 服务于层效果、制版、分层导出和
    旧格式兼容；默认观察使用 ``optical_density_rgb``。显式光谱观察读取
    ``spectral_medium`` 的最终组分，两者都是只读输入，不反推或改写材料。
    """

    linear_input: np.ndarray
    after_mtf: np.ndarray
    after_halation: np.ndarray
    density_cmy: np.ndarray
    density_grain: np.ndarray
    # Authoritative final optical observation when supplied by the unified
    # material-pool path.  ``density_cmy``/``density_grain`` remain portable
    # compatibility and layer-export masters, not the scanner's only truth.
    optical_density_rgb: np.ndarray | None = None
    clear_base_optical_density_rgb: tuple[float, float, float] | None = None
    medium_family: str = "film"
    medium_process: str = "negative"
    image_polarity: str = "negative"
    view_mode: str = "transmissive"
    base_type: str = "orange_mask"
    color_system: str = "color_negative_dye"
    compatible_interpreters: tuple[str, ...] = ("negative_scan",)
    metadata: dict[str, Any] = field(default_factory=dict)
    spectral_medium: SpectralMedium | None = None
    process_surface: dict[str,np.ndarray] | None = None
    non_imaging_pools: np.ndarray | None = None
    bath_dyes: dict[str, np.ndarray] | None = None
    colored_coupler_amounts: np.ndarray | None = None
    # Optional, read-only sum of archived dye pools for a viewing copy only.
    # Full masters already have bath_dyes. Never written back to the archive.
    relief_dye_load: np.ndarray | None = None
    emulsion_geometry: np.ndarray | None = None

    def __post_init__(self) -> None:
        if self.emulsion_geometry is not None:
            g = self.emulsion_geometry
            if (g.shape != (*self.frame_shape[:2], 2) or g.dtype != np.float32
                    or not np.isfinite(g).all() or np.any(g[..., 0] < 0.)
                    or np.any(g[..., 1] < .025) or np.any(g[..., 1] > 1.)):
                raise ValueError("Invalid developed emulsion geometry")
            g.setflags(write=False)
        if self.relief_dye_load is not None:
            if (self.relief_dye_load.shape != self.frame_shape[:2] or
                    not np.isfinite(self.relief_dye_load).all() or np.any(self.relief_dye_load < 0.)):
                raise ValueError("Invalid observation dye map")
            self.relief_dye_load.setflags(write=False)
        if self.colored_coupler_amounts is not None:
            from .film_process.masking import declared_layers, validate_amounts
            validate_amounts(self.colored_coupler_amounts, self.frame_shape[:2], declared_layers(self.metadata))
        if self.bath_dyes is not None:
            from .film_process.dye_archive import declaration, validate_pools
            validate_pools(declaration(self), self.bath_dyes, self.frame_shape[:2])
        if self.non_imaging_pools is not None:
            from .film_process.non_imaging import validate_pools
            specs = self.metadata.get("film_process_model", {}).get("non_imaging_layers", ())
            validate_pools(self.non_imaging_pools, self.frame_shape[:2], specs)
            self.non_imaging_pools.setflags(write=False)
        if self.process_surface is not None:
            from film_foundry.core.process_operations import validate_surface_fields
            self.process_surface=validate_surface_fields(self.process_surface)
        if self.spectral_medium is not None:
            if self.spectral_medium.component_amounts.shape[:2] != self.frame_shape[:2]:
                raise ValueError("spectral medium geometry must match optical master")
        if self.optical_density_rgb is None:
            return
        optical = np.asarray(self.optical_density_rgb, dtype=np.float32)
        # 构造即转移派生母版的所有权；scanner 只能读取，不能回写。
        optical.setflags(write=False)
        self.optical_density_rgb = optical

    @property
    def layer_masters_available(self) -> bool:
        """Whether the portable CMY compatibility masters are resident.

        A scan-only NPZ load may intentionally keep only the authoritative RGB
        optical master.  Zero-sized CMY sentinels mean "not loaded", never a
        black or empty developed medium.  The ordinary/full loader continues
        to populate both layer masters.
        """
        density_cmy = np.asarray(self.density_cmy)
        density_grain = np.asarray(self.density_grain)
        return density_cmy.size > 0 and density_grain.size > 0

    @property
    def frame_shape(self) -> tuple[int, int, int]:
        """Return the authoritative observation geometry without copying."""
        if self.optical_density_rgb is not None:
            return tuple(int(value) for value in self.optical_density_rgb.shape)
        return tuple(int(value) for value in np.asarray(self.density_grain).shape)

    @property
    def legacy_formed_layer_density(self) -> np.ndarray:
        """Explicit semantic alias for the historical ``density_cmy`` field."""
        return self.density_cmy

    @property
    def legacy_composite_layer_density(self) -> np.ndarray:
        """Explicit semantic alias for the historical ``density_grain`` field.

        The composite includes emulsion grain and layer-space proxies for some
        post-process accidents, so it is not an isolated grain-delta map.
        """
        return self.density_grain


# Generic aliases for future media such as slides, instant film, direct-positive
# paper, daguerreotype-style plates, and other image-bearing materials.
DevelopedMedium = DevelopedNegative


@dataclass(slots=True)
class ScannedPositive:
    """扫描/打印解释后的正像状态。

    各公开诊断阶段继续保存独立、可写的快照；即使两个字段在某条路径上数值
    相同，也不得通过可写别名互相污染。优化只能转交私有临时缓冲，不能降低
    这些阶段的精度或删除 Inspector 契约。
    """

    negative_linear: np.ndarray
    negative_base_balanced: np.ndarray
    positive_raw: np.ndarray
    negative_channel_reconstructed: np.ndarray
    scanner_raw: np.ndarray
    negative_total_density: np.ndarray
    positive_linear: np.ndarray
    output_srgb: np.ndarray
    positive_no_grain: np.ndarray
    interpreter_key: str = "negative_scan"
    input_polarity: str = "negative"
    output_polarity: str = "positive"
    view_mode: str = "display"
    metadata: dict[str, Any] = field(default_factory=dict)


RenderedPositive = ScannedPositive


@dataclass(slots=True)
class ScanOutput:
    """Output-only scan result without Inspector stage retention."""

    output_srgb: np.ndarray
    interpreter_key: str = "negative_scan"
    input_polarity: str = "negative"
    output_polarity: str = "positive"
    view_mode: str = "display"
    metadata: dict[str, Any] = field(default_factory=dict)


def developed_medium_metadata(medium: DevelopedMedium) -> dict[str, Any]:
    """Return portable metadata that identifies how a developed medium is viewed."""
    payload = {
        "medium_family": getattr(medium, "medium_family", "film"),
        "medium_process": getattr(medium, "medium_process", "negative"),
        "image_polarity": getattr(medium, "image_polarity", "negative"),
        "view_mode": getattr(medium, "view_mode", "transmissive"),
        "base_type": getattr(medium, "base_type", "orange_mask"),
        "color_system": getattr(medium, "color_system", "color_negative_dye"),
        "compatible_interpreters": list(getattr(medium, "compatible_interpreters", ("negative_scan",))),
        "authoritative_optical_density_rgb": getattr(medium, "optical_density_rgb", None) is not None,
        "array_semantics_version": 1,
        "array_semantics": {
            "density_cmy": {
                "role": "legacy_formed_layer_density",
                "legacy_field": True,
                "authoritative_for_scan": False,
                "description": (
                    "Three-channel compatibility layer proxy before emulsion grain "
                    "and post-process deposit proxies; not guaranteed to be pure dye CMY."
                ),
            },
            "density_grain": {
                "role": "legacy_composite_layer_density",
                "legacy_field": True,
                "authoritative_for_scan": False,
                "is_pure_grain_delta": False,
                "description": (
                    "Final compatibility layer proxy including emulsion grain and "
                    "post-process layer-proxy accidents; not an isolated grain field."
                ),
            },
            "optical_density_rgb": {
                "role": "derived_total_optical_density_rgb",
                "read_only": True,
                "authoritative_for_scan": getattr(medium, "optical_density_rgb", None) is not None,
                "description": (
                    "Derived total RGB optical-density master observed by the scanner; "
                    "it does not replace the final material state."
                ),
            },
        },
    }
    clear_base = getattr(medium, "clear_base_optical_density_rgb", None)
    spectral_medium = getattr(medium, "spectral_medium", None)
    if spectral_medium is not None:
        payload["spectral_medium"] = spectral_medium.metadata()
        payload["array_semantics"]["spectral_component_amounts"] = {
            "role": "normalized_final_material_components", "read_only": True,
            "coefficient_unit": "normalized_final_pool_v1",
            "authoritative_for_spectral_observation": True,
        }
        if spectral_medium.emulsion_coverage is not None:
            payload['array_semantics']['spectral_component_amounts']['role']='frozen_full_coverage_source_components'
            payload['array_semantics']['spectral_emulsion_coverage']={'role':'emulsion_area_ownership','model':'emulsion_area_mixture_v1','read_only':True}
            if spectral_medium.covered_density_rgb is not None:payload['array_semantics']['spectral_covered_density_rgb']={'role':'density_on_covered_emulsion','read_only':True}
        if spectral_medium.post_process_density_rgb is not None:
            payload["array_semantics"]["spectral_post_process_density_rgb"] = {
                "role": "signed_final_medium_optical_overlay", "read_only": True,
                "model": "piecewise_rgb_density_overlay_v1",
                "authoritative_for_spectral_observation": True,
            }
    if clear_base is not None:
        payload["clear_base_optical_density_rgb"] = [float(value) for value in clear_base]
    metadata = getattr(medium, "metadata", {})
    inventory = metadata.get("film_process_model", {}).get("bath_dye_inventory")
    if inventory:
        for product, spec in inventory["products"].items():
            payload["array_semantics"]["bath_dye_pool_" + product] = {
                "axes": ["y", "x", "layer"], "layer_ids": inventory["layer_ids"],
                "role": "remaining_image_dye" if "preloaded_equivalents_per_pixel_by_layer" in spec else "remaining_bath_supplied_dye",
                "product": product, "read_only": True}
    colored_layers = metadata.get("film_process_model", {}).get("colored_coupler_layers")
    if colored_layers:
        payload["array_semantics"]["colored_coupler_amounts"] = {
            "axes": ["y", "x", "emulsion"], "layer_ids": [row["id"] for row in colored_layers],
            "role": "remaining_incorporated_colored_coupler", "unit": "normalized_pool_unit", "read_only": True}
    if metadata.get("film_process_model", {}).get("non_imaging_layers"):
        payload["array_semantics"]["non_imaging_pools"] = {
            "axes": ["y", "x", "non_imaging_layer", "component"],
            "components": ["metallic_silver", "bleached_halide", "support_coverage"],
            "silver_unit": "normalized_pool_unit", "uniform_grid": [1, 1],
        }
    if isinstance(metadata, dict):
        from film_foundry.contracts.data_kernel import FORMED_FILM_REBATE_KEY
        rebate = metadata.get(FORMED_FILM_REBATE_KEY, metadata.get('developed_medium', {}).get(FORMED_FILM_REBATE_KEY))
        if isinstance(rebate, dict):
            payload[FORMED_FILM_REBATE_KEY] = rebate
        precision=metadata.get('storage_precision') or metadata.get('developed_medium',{}).get('storage_precision')
        if precision:payload['storage_precision']=precision
        process_model = metadata.get("film_process_model")
        if process_model is None and isinstance(metadata.get("developed_medium"), dict):
            process_model = metadata["developed_medium"].get("film_process_model")
        if isinstance(process_model, dict):
            payload["film_process_model"] = process_model
        input_color = metadata.get("input_color")
        if isinstance(metadata.get('process_control'),dict):payload['process_control']=metadata['process_control']
        if isinstance(metadata.get('film_process_continuation'),dict):payload['film_process_continuation']=metadata['film_process_continuation']
        if isinstance(input_color, dict):
            payload["input_color"] = input_color
        identity = frame_identity_from_mapping(metadata)
        if identity is not None:
            payload[FRAME_IDENTITY_KEY] = dict(identity)
    return payload
