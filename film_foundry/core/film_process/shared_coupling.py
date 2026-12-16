"""Opt-in competition between incorporated coupler and one finite working-bath aliquot."""
import numpy as np

from .bath_dyes import couple_from_bath
from .formation_history import add_product
from .substances import ProfileDye


def _share_inventory(incorporated, demand, demand_sum, capacity):
    """One aliquot per pixel, allocated by layer demand, equal reactivity within each layer."""
    native = np.empty_like(incorporated)
    supplied = np.empty_like(incorporated)
    # Keep double-precision allocation scratch independent of the image height.
    rows = max(1, 262144 // max(1, demand.shape[1] * demand.shape[2]))
    for start in range(0, demand.shape[0], rows):
        block = slice(start, start + rows)
        local, total = demand[block], demand_sum[block]
        external = np.divide(local, total, out=np.zeros_like(local, dtype=np.float64), where=total > 0)
        external *= capacity
        available = incorporated[block] + external
        share = np.minimum(local, available)
        np.divide(share, available, out=share, where=available > 0)
        np.multiply(incorporated[block], share, out=native[block])
        np.multiply(external, share, out=supplied[block])
    return native, supplied


def apply_bath_coupling(state, converted_silver, step, compatibility, changes, *, oxidation_balance=False, fog=None):
    if step.bath_coupler.coupling_model != "shared_inventory_v1":
        return couple_from_bath(state, converted_silver, step, compatibility, changes,
                                oxidation_balance=oxidation_balance)
    source = step.bath_coupler
    demand_by_layer = converted_silver
    if step.dye_coupling_ratio is not None or compatibility.dye_coupling != 1.:
        ratio = np.asarray(step.dye_coupling_ratio or 1., np.float32) * max(compatibility.dye_coupling, 0.)
        if np.any(ratio > 1.):
            raise ValueError("Shared coupling requires at most one coupling equivalent per oxidation equivalent")
        demand_by_layer = converted_silver * ratio
    demand = demand_by_layer.sum(axis=-1, keepdims=True, dtype=np.float64)
    capacity = source.equivalents_per_pixel
    native_totals = 0.
    if state.coupler is None:
        fraction = np.minimum(demand, capacity)
        np.divide(fraction, demand, out=fraction, where=demand > 0)
        formed = ((demand_by_layer * fraction).astype(np.float32) if oxidation_balance
                  else demand_by_layer * fraction.astype(np.float32))
    else:
        native, formed = _share_inventory(state.coupler, demand_by_layer, demand, capacity)
        state.coupler -= native
        state.dye += native
        if fog is not None:
            fog_share = np.divide(fog, converted_silver, out=np.zeros_like(fog), where=converted_silver > 0)
            add_product(state, "dye", native, native * fog_share, step.formation_response)
        if changes is not None:
            native_totals = native.sum(axis=(0, 1), dtype=np.float64)
            changes.update(coupler=-float(native_totals.sum()), dye=float(native_totals.sum()))
            changes.update({f"image_dye_formed_layer_{i}": float(v) for i, v in enumerate(native_totals)})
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
        unused = converted_silver.sum(axis=(0, 1), dtype=np.float64) - by_layer - native_totals
        unused = np.maximum(unused, 0.)
        changes["uncoupled_oxidation"] = float(unused.sum())
        changes.update({f"uncoupled_oxidation_layer_{i}": float(v) for i, v in enumerate(unused)})
        changes["bath_coupler_used"] = amount
        changes["bath_dye_formed"] = amount
        changes.update({f"bath_dye_formed_layer_{i}": float(v) for i, v in enumerate(by_layer)})
