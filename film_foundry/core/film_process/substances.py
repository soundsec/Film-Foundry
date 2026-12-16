"""Definitions of dye products and coupler supplies, independent of processing order."""
from dataclasses import asdict, dataclass, field, replace
from math import isfinite
import re

import numpy as np
from film_foundry.contracts.spectral_optics import SPECTRAL_COMPONENTS


def valid_product_key(key):
    return isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key) is not None


@dataclass(frozen=True, slots=True)
class DyeProduct:
    key: str
    density_rgb: tuple[float, float, float]

    def __post_init__(self):
        if not valid_product_key(self.key):
            raise ValueError("Invalid dye product identifier")
        if not isinstance(self.density_rgb, (tuple, list)):
            raise ValueError("Expected three dye absorption coefficients")
        values = tuple(self.density_rgb)
        if len(values) != 3 or any(type(v) not in (float, int) or not 0 <= v <= 32 for v in values):
            raise ValueError("Expected three dye absorption coefficients in [0, 32]")
        object.__setattr__(self, "density_rgb", values)


@dataclass(frozen=True, slots=True)
class BathCoupler:
    product: DyeProduct
    equivalents_per_pixel: float
    coupling_model: str = "external_only"

    def __post_init__(self):
        amount = self.equivalents_per_pixel
        if self.coupling_model not in ("external_only", "shared_inventory_v1"):
            raise ValueError("Unknown working-bath coupling model")
        if not isinstance(self.product, DyeProduct) or type(amount) not in (float, int) or not isfinite(amount) or amount < 0:
            raise ValueError("Expected a dye product and finite nonnegative coupling capacity")

    def definition(self):
        result = asdict(self)
        if self.coupling_model == "external_only":
            result.pop("coupling_model")
        return result


@dataclass(frozen=True, slots=True)
class ProfileDye(DyeProduct):
    """Absorption belongs to the working-bath product, independently of its formation layer."""
    density_rgb: tuple[float, float, float] = field(init=False)
    component: str
    wavelengths_nm: tuple[float, ...]
    absorbance: tuple[float, ...]

    def __post_init__(self):
        if not valid_product_key(self.key) or self.component not in SPECTRAL_COMPONENTS[:3]:
            raise ValueError("Expected a product identifier and a dye spectrum component")
        axis, values = self.wavelengths_nm, self.absorbance
        if (not isinstance(axis, (tuple, list)) or not isinstance(values, (tuple, list))
                or not 2 <= len(axis) == len(values) <= 256
                or any(type(x) not in (int, float) or not isfinite(x) or x <= 0 for x in axis)
                or any(a >= b for a, b in zip(axis, axis[1:]))
                or any(type(x) not in (int, float) or not 0 <= x <= 32 for x in values)):
            raise ValueError("Invalid sampled bath dye spectrum")
        object.__setattr__(self, "wavelengths_nm", tuple(axis))
        object.__setattr__(self, "absorbance", tuple(values))
        object.__setattr__(self, "density_rgb", tuple(map(float, self.sample((650., 550., 450.)))))
        DyeProduct.__post_init__(self)

    def sample(self, wavelengths):
        axis = self.wavelengths_nm
        if min(wavelengths) < axis[0] or max(wavelengths) > axis[-1]:
            raise ValueError(f"Requested wavelength outside the registered spectrum for {self.key}")
        return np.interp(wavelengths, axis, self.absorbance)

    def definition(self):
        return dict(component=self.component, wavelengths_nm=list(self.wavelengths_nm), absorbance=list(self.absorbance))


def declared_product(key, spec):
    if isinstance(spec, dict) and set(spec) == {"component", "wavelengths_nm", "absorbance"}:
        return ProfileDye(key, **spec)
    return DyeProduct(key, spec)


def developed_spectrum(profile, program):
    if not program:
        return profile
    rows = None
    occupied = {}
    for step in program["sequence"]:
        bath = program["objects"]["working_baths"].get(step.get("bath"), {})
        key = bath.get("product")
        spec = program["objects"]["products"].get(key)
        if not isinstance(spec, dict):
            continue
        if profile is None:
            raise ValueError("Spectral dye formation requires a spectral material profile for the final medium")
        if rows is None:
            rows = list(profile.component_absorbance)
        product = declared_product(key, spec)
        index = SPECTRAL_COMPONENTS.index(product.component)
        values = tuple(map(float, product.sample(profile.wavelengths_nm)))
        if ((any(rows[index]) and rows[index] != values)
                or (index in occupied and occupied[index] != (product.wavelengths_nm, product.absorbance))):
            raise ValueError(f"Different dye spectra registered in the same optical component: {product.component}")
        occupied[index] = product.wavelengths_nm, product.absorbance
        rows[index] = values
    return profile if rows is None else replace(profile, component_absorbance=rows)
