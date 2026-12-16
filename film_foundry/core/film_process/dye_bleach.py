"""Silver-mediated dye destruction and the associated layer inventories."""
import numpy as np

from film_foundry.contracts.photochemistry import DYE_BLEACH_SILVER_PRODUCTS
from .bath_dyes import remove_dyes
from .formation_history import retain_product


def apply_silver_dye_bleach(state, step, rate, material_response, bath_contact, pool_changes):
    """React the image layers and any accessible non-imaging silver in this bath."""
    if bath_contact is not None:
        rate = rate * bath_contact[..., None]
    iodizing = step.reagent in DYE_BLEACH_SILVER_PRODUCTS
    passive, passive_amount = None, 0.
    if iodizing and state.non_imaging_pools is not None:
        from .non_imaging import iodize_silver, reaction_rate
        # Emulsion selectivity is indexed only by photosensitive records.
        access = reaction_rate(step, bath_contact) * np.clip(material_response, 0., 1.)
        passive, passive_amount = iodize_silver(state, access, pool_changes)
    return passive_amount + _silver_dye_bleach(state, rate, pool_changes, retain_halide=iodizing, passive=passive)


def _silver_dye_bleach(state, contact, changes, *, retain_halide=False, passive=None):
    """Reduced endpoint in reaction equivalents. Co-located dyes share available image silver."""
    pools = list((state.bath_dyes or {}).values())
    if state.dye is not None:
        pools.append(state.dye)
    if not pools and not retain_halide:
        if changes is not None:
            changes.update(metallic_silver=0., silver_to_bath=0., image_dye_destroyed=0.)
            changes.update({f"silver_to_bath_layer_{i}": 0. for i in range(state.halide.shape[-1])})
        return 0.
    silver = state.metallic_silver
    destroyed = 0.
    if pools:
        total_dye = pools[0].copy()
        for pool in pools[1:]:
            total_dye += pool
        extent = np.minimum(silver, total_dye) * contact
        if retain_halide and state.material_snapshot is not None:
            from film_foundry.contracts.coating_stack import bleach_transfer_paths
            paths = bleach_transfer_paths(state.material_snapshot.film.get("coating_stack"))
            if paths:
                # Local reaction has first use of the donor's equivalents. All
                # paths read the same state; incoming activity cannot be relayed.
                incoming = np.zeros_like(extent)
                converted = silver * contact
                for is_passive, donor, receiver, transmission in paths:
                    available = passive[..., donor] if is_passive else converted[..., donor] - extent[..., donor]
                    incoming[..., receiver] += available * transmission
                extra = np.minimum(incoming, total_dye - extent)
                extent += extra
                if changes is not None:
                    for receiver in {r for _, _, r, _ in paths}:
                        changes[f"interlayer_dye_destroyed_layer_{receiver}"] = float(extra[..., receiver].sum(dtype=np.float64))
        dye_fraction = np.divide(extent, total_dye, out=np.zeros_like(extent), where=total_dye > 0.)
        retain_product(state, "dye", 1. - dye_fraction)
        destroyed = remove_image_dyes(state, dye_fraction)
    if retain_halide:
        # Dye limits dye destruction. The iodizing bath also converts image
        # silver left in depleted or originally dye-free emulsion.
        extent = silver * contact
        if state.bleached_halide is None:
            state.bleached_halide = extent.copy()
        else:
            state.bleached_halide += extent
    if state.conditioned_silver is not None or state.formation_history is not None:
        silver_fraction = np.divide(extent, silver, out=np.zeros_like(extent), where=silver > 0.)
        if state.conditioned_silver is not None:
            state.conditioned_silver *= 1. - silver_fraction
        retain_product(state, "silver", 1. - silver_fraction)
    silver -= extent
    by_layer = extent.sum(axis=tuple(range(extent.ndim - 1)), dtype=np.float64)
    amount = float(by_layer.sum())
    if changes is not None:
        changes.update(metallic_silver=-amount, silver_to_bath=0. if retain_halide else amount, image_dye_destroyed=destroyed)
        destination = "to_bath"
        if retain_halide:
            changes["bleached_halide"] = amount
            destination = "to_bleached_halide"
        changes.update({f"silver_{destination}_layer_{i}": float(v) for i, v in enumerate(by_layer)})
    return amount


def remove_image_dyes(state, fraction):
    amount = 0.
    if state.dye is not None:
        removed = state.dye * fraction
        state.dye -= removed
        amount = float(np.sum(removed, dtype=np.float64))
    if state.bath_dyes:
        amount += remove_dyes(state, fraction)
    return amount
