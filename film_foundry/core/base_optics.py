"""Resolve permanent support and integral-mask absorption on a film stock."""
import numpy as np
from film_foundry.contracts.coating_stack import has_masking_couplers

from film_foundry.contracts.spectral_optics import SPECTRAL_COMPONENTS, SpectralMaterialProfile


def spectral_mask_present(profile):
    if profile is None:
        return False
    profile = SpectralMaterialProfile.from_value(profile)
    return any(profile.component_absorbance[SPECTRAL_COMPONENTS.index("masking_coupler")])


def base_and_mask_density(film):
    role = film.base_density_role
    if role not in (None, "support_only", "support_and_mask"):
        raise ValueError("Unknown film base density role")
    total = np.asarray(film.film_base_density_rgb, np.float32)
    floor = np.asarray(film.clear_support_density_rgb, np.float32)
    if role is not None and any(x.shape != (3,) or not np.isfinite(x).all() or np.any(x < 0.) for x in (total, floor)):
        raise ValueError("Explicit base and support densities must be finite nonnegative RGB triples")
    total, floor = np.maximum(total, 0.), np.maximum(floor, 0.)
    if role == "support_only" and spectral_mask_present(film.spectral_material_profile):
        raise ValueError("A support-only base cannot carry a masking-coupler spectrum")
    native_mask = film.effective_record_count != 1 and str(film.image_polarity).strip().lower() == "negative"
    composition = (film.reaction_profile or {}).get("composition", {})
    if has_masking_couplers(film.coating_stack):
        if role != "support_only" or film.effective_record_count == 1 or composition.get("incorporated_couplers") == "absent":
            raise ValueError("Layer-colored couplers require a chromogenic stock with a separately declared support_only base")
    if composition.get("incorporated_couplers") == "absent":
        native_mask = False
        if (role == "support_and_mask" and np.any(total > floor)) or spectral_mask_present(film.spectral_material_profile):
            raise ValueError("An integral colored coupler requires incorporated couplers")
    if role == "support_and_mask" and np.any(floor > total):
        raise ValueError("Support density cannot exceed combined support and mask density")
    support = np.minimum(floor, total) if role == "support_and_mask" or (role is None and native_mask) else total
    return tuple(map(float, support)), tuple(map(float, total - support))


def base_type(film, remaining=1.):
    support, mask = base_and_mask_density(film)
    if remaining > 0 and (any(mask) or spectral_mask_present(film.spectral_material_profile) or has_masking_couplers(film.coating_stack)):
        return "orange_mask" if film.base_density_role is None else "integral_mask"
    identified_support = (film.base_density_role is not None
                          or tuple(film.clear_support_density_rgb) == tuple(film.film_base_density_rgb))
    if identified_support and max(support) != min(support):
        return "tinted_support"
    return "clear_base"
