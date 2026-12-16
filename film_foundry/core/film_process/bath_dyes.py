"""Coupling, optical readout and removal of externally supplied image dyes."""
import numpy as np
from .substances import ProfileDye
from .layer_math import sum_layers


def couple_from_bath(state, converted_silver, step, compatibility, changes, *, oxidation_balance=False):
    """One fresh aliquot per site and bath. All coatings compete for that aliquot."""
    source = step.bath_coupler
    demand_by_layer = converted_silver
    if step.dye_coupling_ratio is not None or compatibility.dye_coupling != 1.:
        ratio = np.asarray(step.dye_coupling_ratio or 1., np.float32) * max(compatibility.dye_coupling, 0.)
        demand_by_layer = converted_silver * ratio
    demand = sum_layers(demand_by_layer, keepdims=True, dtype=np.float64)
    capacity = source.equivalents_per_pixel
    fraction = np.minimum(demand, capacity)
    # Zero-demand sites already contain zero. Reuse the aliquot buffer.
    np.divide(fraction, demand, out=fraction, where=demand > 0)
    formed = ((demand_by_layer * fraction).astype(np.float32) if oxidation_balance
              else demand_by_layer * fraction.astype(np.float32))
    by_layer = formed.sum(axis=tuple(range(formed.ndim - 1)), dtype=np.float64)
    amount = float(by_layer.sum())
    if amount:
        if state.bath_dyes is None:
            state.bath_dyes = {}
            state.bath_dye_absorption = {}
        key = source.product.key
        if key in state.bath_dyes:
            state.bath_dyes[key] += formed
        else:
            state.bath_dyes[key] = formed
            state.bath_dye_absorption[key] = source.product.density_rgb
            if isinstance(source.product, ProfileDye):
                if state.bath_dye_spectra is None:
                    state.bath_dye_spectra = {}
                state.bath_dye_spectra[key] = source.product
    if changes is not None:
        if oxidation_balance:
            unused = (demand_by_layer * (1. - fraction)).sum(axis=(0, 1), dtype=np.float64)
            changes["uncoupled_oxidation"] = float(unused.sum())
            changes.update({f"uncoupled_oxidation_layer_{i}": float(v) for i, v in enumerate(unused)})
        changes["bath_coupler_used"] = amount
        changes["bath_dye_formed"] = amount
        changes.update({f"bath_dye_formed_layer_{i}": float(value) for i, value in enumerate(by_layer)})


def product_density(pools, absorption):
    if not pools:
        return None
    density = None
    for key, layers in pools.items():
        contribution = sum_layers(layers, dtype=layers.dtype, keepdims=True) * np.asarray(absorption[key], np.float32)
        if density is None:
            density = contribution
        else:
            density += contribution
    return density


def remove_dyes(state, fraction):
    amount = 0.
    for pool in (state.bath_dyes or {}).values():
        removed = pool * fraction
        pool -= removed
        amount += float(removed.sum(dtype=np.float64))
    return amount


def spectral_sources(result, stock_profile, out=None, *, final_profile=None):
    """Fold identified products into optical species, retaining the per-layer chemical ledger."""
    from ..spectral_optics import final_pool_amounts
    from film_foundry.contracts.spectral_optics import SPECTRAL_COMPONENTS
    base, amounts = final_pool_amounts(result.final_medium, out)
    if final_profile is not None and final_profile is not stock_profile:
        for index, (original, finished) in enumerate(zip(stock_profile.component_absorbance,
                                                        final_profile.component_absorbance)):
            if original != finished and np.any(amounts[..., index]):
                raise ValueError("Cannot assign an external dye spectrum to an occupied intrinsic dye component")
    bindings = {key: SPECTRAL_COMPONENTS.index(product.component)
                for key, product in (result.state.bath_dye_spectra or {}).items()}
    mask = result.final_medium.colored_coupler_density_rgb
    rgb_overlay = mask.copy() if mask is not None else None
    if not bindings:
        external = result.final_medium.bath_dye_density_rgb
        if external is not None:
            rgb_overlay = external if rgb_overlay is None else rgb_overlay + external
        return base, amounts, rgb_overlay
    state = result.state
    for key, pool in (state.bath_dyes or {}).items():
        quantity = pool.sum(axis=-1)
        if state.emulsion_coverage is not None:
            coverage = state.emulsion_coverage
            np.divide(quantity, coverage, out=quantity, where=coverage > 0.)
        if key in bindings:
            amounts[..., bindings[key]] += quantity
        else:
            density = quantity[..., None] * np.asarray(state.bath_dye_absorption[key], np.float32)
            if rgb_overlay is None:
                rgb_overlay = density
            else:
                rgb_overlay += density
    return base, amounts, rgb_overlay
