"""Project formed grain and accident densities into the RGB and spectral optical masters."""
import numpy as np

from .accidents import add_layer_deposits
from .derived_cache import pseudoinverse_3x3
from .spectral_grain import apply_spectral_emulsion_grain


def project_layer_grain(
    formed_optical_density_rgb, optical_layer_density, formed_density_cmy, density_grain, accidents,
    *, absorption_matrix, monochrome, optical_layer_density_is_effective_delta,
    write_compatibility_master, spectral_components, spectral_grain_range, independent_silver,
    external_spectral,
):
    """Update optical masters in place; return the additional RGB density for spectral observation.

    The deferred compatibility master can alias optical_layer_density. Finish reading each
    tile's grain delta before writing the corresponding accident and grain density.
    """
    accident_maps = accidents.maps
    accident_reticulation_optical_scale = float(accidents.reticulation_density_scale)
    spectral_post_process = (
        np.zeros_like(formed_optical_density_rgb)
        if spectral_components is not None and any(
            name in accident_maps for name in ("chemical_stain", "silver_plating", "reticulation")
        ) else None
    )
    if external_spectral is not None:
        spectral_post_process = external_spectral
    if formed_optical_density_rgb is not None:
        # Grain remains a layer/emulsion phenomenon and therefore passes
        # through the dye absorption matrix. Chemical stain, deposited surface
        # silver, and reticulation are separate post-process components: stain
        # is converted from its own layer-colour definition; silver and reduced
        # gelatin topography enter as neutral broadband RGB density. Do not send
        # the combined compatibility-master delta through one matrix, or those
        # neutral components would silently become coloured dye.
        absorption = np.asarray(absorption_matrix, dtype=np.float32).reshape(3, 3)
        height, width = optical_layer_density.shape[:2]
        delta_rows = max(1, min(height, int(2_000_000 / max(width, 1))))
        stain_map = accident_maps.get("chemical_stain")
        plating_map = accident_maps.get("silver_plating")
        reticulation_map = accident_maps.get("reticulation")
        stain_scale = accidents.chemical_stain_layer_scale
        plating_scale = float(accidents.surface_silver_density_scale)
        for start in range(0, height, delta_rows):
            stop = min(start + delta_rows, height)
            # Subtract the already-authored accident master first. Only the
            # stochastic layer-grain delta belongs to this conversion.
            if optical_layer_density_is_effective_delta:
                layer_delta = optical_layer_density[start:stop]
            else:
                layer_delta = (
                    optical_layer_density[start:stop]
                    - formed_density_cmy[start:stop]
                )
            if spectral_grain_range is not None:
                apply_spectral_emulsion_grain(
                    spectral_components[start:stop], layer_delta, spectral_grain_range,
                    independent_silver=independent_silver,
                )
            if monochrome:
                # The legacy dye-layer generator has partly independent layer
                # noise.  Silver-only monochrome observation must collapse
                # that proxy to one neutral broadband density contribution.
                rgb_delta = np.mean(
                    layer_delta,
                    axis=-1,
                    keepdims=True,
                    dtype=np.float32,
                )
            else:
                rgb_delta = np.einsum("...l,rl->...r", layer_delta, absorption).astype(
                    np.float32,
                    copy=False,
                )
            formed_optical_density_rgb[start:stop] += rgb_delta
            if stain_map is not None and stain_scale is not None:
                stain_layers = (
                    stain_map[start:stop, ..., None]
                    * np.asarray(stain_scale, dtype=np.float32).reshape(1, 1, 3)
                )
                if monochrome:
                    stain_rgb = stain_layers
                else:
                    stain_rgb = np.einsum(
                        "...l,rl->...r", stain_layers, absorption
                    ).astype(np.float32, copy=False)
                formed_optical_density_rgb[start:stop] += stain_rgb
                if spectral_post_process is not None:
                    spectral_post_process[start:stop] += stain_rgb
                del stain_layers, stain_rgb
            if plating_map is not None and plating_scale > 0.0:
                formed_optical_density_rgb[start:stop] += (
                    plating_map[start:stop, ..., None] * plating_scale
                )
                if spectral_post_process is not None:
                    spectral_post_process[start:stop] += plating_map[start:stop, ..., None] * plating_scale
            if (
                reticulation_map is not None
                and accident_reticulation_optical_scale > 0.0
            ):
                formed_optical_density_rgb[start:stop] += (
                    reticulation_map[start:stop, ..., None]
                    * accident_reticulation_optical_scale
                )
                if spectral_post_process is not None:
                    spectral_post_process[start:stop] += (
                        reticulation_map[start:stop, ..., None] * accident_reticulation_optical_scale
                    )
            np.maximum(formed_optical_density_rgb[start:stop], 0.0, out=formed_optical_density_rgb[start:stop])
            if write_compatibility_master:
                # Reuse the private formed+grain layer buffer as the final
                # compatibility master.  Keep the eager arithmetic order:
                # formed -> stain -> plating proxy -> reticulation proxy
                # -> pure grain delta.
                density_tile = density_grain[start:stop]
                np.copyto(density_tile, formed_density_cmy[start:stop])
                add_layer_deposits(
                    density_tile, accident_maps, rows=slice(start, stop),
                    chemical_stain_layer_scale=stain_scale,
                    surface_silver_layer_scale=accidents.surface_silver_layer_scale,
                    reticulation_layer_scale=accidents.reticulation_layer_scale,
                )
                density_tile += layer_delta
                np.maximum(density_tile, 0.0, out=density_tile)
                del density_tile
            del layer_delta, rgb_delta
    return spectral_post_process


def project_bath_dye_grain(
    coating_grain, bath_dyes, bath_products, stock_dyes, formed_optical_density_rgb,
    density_grain, formed_density_cmy, *, absorption_matrix, spectral_components,
    spectral_post_process, discard_formation_layer_masters,
):
    """Return the compatibility master, detaching it from formed dye only when required."""
    from film_foundry.contracts.spectral_optics import SPECTRAL_COMPONENTS
    from .film_process.substances import declared_product, ProfileDye

    definitions = {**bath_products, **{key: rgb for key, (rgb, _) in stock_dyes.items()}}
    products = {key: declared_product(key, definitions[key]) for key in bath_dyes}
    if not discard_formation_layer_masters and np.shares_memory(density_grain, formed_density_cmy):
        density_grain = density_grain.copy()
    inverse = pseudoinverse_3x3(absorption_matrix)
    for key, change in coating_grain.bath_dye_grain(bath_dyes):
        product = products[key]
        rgb_change = change[..., None] * np.asarray(product.density_rgb, np.float32)
        formed_optical_density_rgb += rgb_change
        if spectral_components is not None:
            if isinstance(product, ProfileDye):
                spectral_components[..., SPECTRAL_COMPONENTS.index(product.component)] += change
            else:
                spectral_post_process += rgb_change
        if not discard_formation_layer_masters:
            density_grain += np.einsum("...r,lr->...l", rgb_change, inverse)
    np.maximum(formed_optical_density_rgb, 0., out=formed_optical_density_rgb)
    if not discard_formation_layer_masters:
        np.maximum(density_grain, 0., out=density_grain)
    return density_grain
