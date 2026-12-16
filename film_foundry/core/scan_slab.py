"""Noncoherent transfer through a locally uniform absorbing sheet in air.

D is internal decadic attenuation at normal incidence. The two identical
lossless interfaces are explicit. All powers are linear and dimensionless.
The backed channel collects only the diffuse return from the backing.
"""
from dataclasses import dataclass
from functools import lru_cache
import math

import numpy as np

from .computation_control import checkpoint
from .execution_topology import reference_execution_enabled


MODEL = "dielectric_slab_v1"
FAST_MODEL = "dielectric_slab_fast_v1"
MODELS = (MODEL, FAST_MODEL)
TRANSMISSION = "dielectric_slab_transmission_v1"
REFLECTION = "dielectric_slab_backed_reflection_v1"


def validate_film_optics(scanner):
    if type(scanner.emulsion_relief) is not bool:
        raise ValueError("scanner.emulsion_relief must be boolean")
    if scanner.emulsion_relief:
        from .film_relief import scanner_relief
        scanner_relief(scanner)
        if scanner.capture_geometry == "reflection" and scanner.film_optics not in MODELS:
            raise ValueError(f"乳剂浮雕反射需选择平行片 / Relief requires --film-optics {MODEL} or {FAST_MODEL}")
    if scanner.film_optics not in ("effective", *MODELS):
        raise ValueError("Unknown scanner.film_optics")
    for name, low, high in (("slab_refractive_index", 1., 3.),
                            ("slab_backing_reflectance", 0., 1.),
                            ("transmission_cone_deg", 0., 90.)):
        value = getattr(scanner, name)
        if type(value) not in (float, int) or not low <= value <= high:
            raise ValueError(f"scanner.{name} must be between {low} and {high}")
    if type(scanner.slab_quadrature_order) is not int or not 4 <= scanner.slab_quadrature_order <= 64:
        raise ValueError("scanner.slab_quadrature_order must be an integer from 4 to 64")


@lru_cache(maxsize=64)
def _projected_cone(order, lower_cosine):
    """Gauss-Legendre rule for 2 mu dmu / (1 - mu_min²), unit incident flux."""
    if lower_cosine == 1.:
        return ((1., 1.),)
    nodes, weights = np.polynomial.legendre.leggauss(order)
    mu = lower_cosine + (nodes + 1.) * ((1. - lower_cosine) / 2.)
    return tuple(zip(mu.tolist(), (weights * mu / (1. + lower_cosine)).tolist()))


def _interface(index, mu):
    # Air -> slab refraction. Reciprocity gives identical interface powers
    # on the reverse path. Sum each polarization's power series separately.
    root = np.sqrt if isinstance(mu, np.ndarray) else math.sqrt
    internal = root((index - 1.) * (index + 1.) + mu * mu) / index
    rs = ((mu - index * internal) / (mu + index * internal)) ** 2
    rp = ((index * mu - internal) / (index * mu + internal)) ** 2
    return internal, rs, rp


def _polarized_transmission(a, r):
    return (1. - r) ** 2 * a / (1. - (r * a) ** 2)


def _transmit(density, index, mu, interface=None):
    """Exit power only, without allocating the unused reverse-port arrays."""
    if index == 1.:
        return np.exp((-math.log(10.) / mu)*density)
    internal, rs, rp = _interface(index, mu) if interface is None else interface
    a = np.exp((-math.log(10.) / internal) * density)
    return .5*(_polarized_transmission(a, rs)+_polarized_transmission(a, rp))


def _ray(density, index, mu):
    internal, rs, rp = _interface(index, mu)
    a = np.exp((-math.log(10.) / internal) * density)
    if index == 1.:
        return a, np.zeros_like(a)

    def power(r):
        t = _polarized_transmission(a, r)
        return t, r + r * a * t

    ts, rs_total = power(rs)
    tp, rp_total = power(rp)
    return .5 * (ts + tp), .5 * (rs_total + rp_total)


def _hemisphere_reference(d, index, order, diffuse):
    """Projected return and, for a uniform dome, the incident transmission."""
    feedback = np.zeros_like(d)
    incoming = np.zeros_like(d) if diffuse else None
    for mu, weight in _projected_cone(order, 0.):
        t, r = _ray(d, index, mu)
        feedback += weight * r
        if diffuse:
            incoming += weight * t
    return feedback, incoming


@lru_cache(maxsize=64)
def _return_coefficients(index, order):
    # For each polarization R = r + r(1-r)^2 x/(1-r^2 x),
    # where x is the round-trip internal transmittance. No exit
    # transmission image is needed to integrate the card's return.
    terms = []
    for mu, weight in _projected_cone(order, 0.):
        internal, s, p = _interface(index, mu)
        terms.append((-2.*math.log(10.)/internal, weight*.5, s+p,
                      s*s, s*(1.-s)**2, p*p, p*(1.-p)**2))
    return tuple(terms)


def _directional_feedback(d, index, order):
    result = np.zeros_like(d)
    x, s, p = (np.empty_like(d) for _ in range(3))
    for exponent, weight, surface, ss, ts, pp, tp in _return_coefficients(index, order):
        np.multiply(d, exponent, out=x)
        np.exp(x, out=x)
        np.multiply(x, -ss, out=s)
        s += 1.
        np.divide(ts, s, out=s)
        np.multiply(x, -pp, out=p)
        p += 1.
        np.divide(tp, p, out=p)
        s += p
        s *= x
        s += surface
        s *= weight
        result += s
    return result


def _passive_density(density):
    d = np.asarray(density, dtype=np.float64)
    if not np.isfinite(d).all() or np.any(d < -1e-6):
        raise ValueError("平行片需要非负的片内光密度 / Slab optics require finite nonnegative internal density")
    return np.maximum(d, 0.)


def separate_open_area(density, aperture):
    """Undo the linear area mixture recorded by a punched RGB master."""
    t = np.power(10., -density)
    fraction = np.minimum(aperture[..., None], t.min(axis=-1, keepdims=True))
    bulk = -np.log10(np.maximum((t - fraction) / np.maximum(1. - fraction, 1e-12), 1e-35))
    return fraction, bulk


def ray_powers(density, index, angle_deg):
    """Independent slab diagnostic. Returns transmitted, reflected and absorbed fractions."""
    if not 1. <= index <= 3. or not -90. < angle_deg < 90.:
        raise ValueError("Invalid slab index or exterior ray angle")
    d = _passive_density(density)
    mu = math.cos(math.radians(angle_deg))
    t, r = _ray(d, index, mu)
    internal, rs, rp = _interface(index, mu)
    loss = -np.expm1((-math.log(10.) / internal) * d)
    # Sum independent losses along successive traversals for a power audit.
    absorption = sum((1. - f) * loss / ((1. - f) + f * loss) for f in (rs, rp)) * .5
    return t, r, absorption


@dataclass(frozen=True, slots=True)
class Slab:
    index: float
    order: int
    cone_deg: float
    backing: float | None
    incident_deg: float | None
    view_deg: float
    fast: bool = False

    def hemisphere(self, d, *, diffuse=False):
        """Shared by point, strip, projected and uniform illumination."""
        if self.index == 1. and not diffuse:
            return 0., None
        if self.fast:
            from .scan_slab_lut import evaluate
            return evaluate(d, self.index, self.order, diffuse)
        if diffuse or reference_execution_enabled():
            return _hemisphere_reference(d, self.index, self.order, diffuse)
        return _directional_feedback(d, self.index, self.order), None

    def throughput(self, density):
        """Evaluate a scalar, an RGB tile or one spectral band before any channel mixing."""
        checkpoint()
        d = _passive_density(density)
        if self.backing is None:
            if not self.cone_deg:
                return _ray(d, self.index, 1.)[0]
            cone = _projected_cone(self.order, math.cos(math.radians(self.cone_deg)))
            result = np.zeros_like(d)
            for mu, weight in cone:
                result += weight * _ray(d, self.index, mu)[0]
            return result

        # A Lambertian card in air depolarizes and redistributes every return.
        # Each further round trip contributes a factor rho * R_hemisphere.
        if self.backing == 0. and not reference_execution_enabled():
            return np.zeros_like(d)
        feedback, incoming = self.hemisphere(d, diffuse=self.incident_deg is None)
        view = math.cos(math.radians(self.view_deg))
        outgoing = _transmit(d, self.index, view)
        if self.incident_deg is not None:
            mu = math.cos(math.radians(self.incident_deg))
            incoming = mu * (outgoing if mu == view else _transmit(d, self.index, mu))
        return self.backing * incoming * outgoing / (1. - self.backing * feedback)

    def through_apertures(self, density, aperture, *, spectral, start=0):
        """Resolve the recorded open area before applying the nonlinear transfer."""
        if aperture is None or not np.any(aperture):
            return self.throughput(density)
        d = _passive_density(density)
        if spectral:
            # Formation scaled the deposited amounts by the remaining area.
            fraction = aperture.astype(np.float64)
            bulk = d / np.maximum(1. - fraction, 1e-12)
        else:
            # RGB masters store a linear area mixture of air and material.
            fraction, bulk = separate_open_area(d, aperture)
        bare = 1. if self.backing is None else self.backing
        if self.backing is not None and self.incident_deg is not None:
            bare *= math.cos(math.radians(self.incident_deg))
        return fraction * bare + (1. - fraction) * self.throughput(bulk)

    def effective_density(self, density, aperture=None):
        """Adapt the power ratio to the existing density/sensor boundary in bounded strips."""
        density = np.asarray(density)
        result = np.empty(density.shape, np.float32)
        rows = max(1, 65536 // math.prod(density.shape[1:]))
        for start in range(0, len(density), rows):
            block = slice(start, start + rows)
            response = self.through_apertures(density[block], None if aperture is None else aperture[block],
                                              spectral=False)
            result[block] = -np.log10(np.maximum(response, 1e-35))
        return result

    def observe_transmission(self, transmission):
        """A recovered negative supplies unit-illuminated transmission instead of density."""
        t = np.asarray(transmission)
        if np.any(t < 0.):
            raise ValueError("Negative film transmission")
        if t.ndim == 0:
            return self.throughput(-math.log10(max(float(t), 1e-35)))
        result = np.empty_like(t, dtype=np.float32)
        rows = max(1, 65536 // math.prod(t.shape[1:]))
        for start in range(0, len(t), rows):
            block = slice(start, start + rows)
            result[block] = self.throughput(-np.log10(np.maximum(t[block].astype(np.float64), 1e-35)))
        return result

    def record(self, *, spectral):
        info = dict(model=FAST_MODEL if self.fast else MODEL, relative_refractive_index=self.index,
                    normal_density="internal_single_pass", surrounding_medium="air",
                    integration="per_wavelength" if spectral else "effective_rgb",
                    polarization="unpolarized", quadrature="gauss_legendre_projected_cosine",
                    quadrature_order=self.order)
        if self.backing is None:
            info.update(cone_half_angle_deg=self.cone_deg, normalization="open_gate")
        else:
            info.update(backing="lambertian_air_gap", reflectance=self.backing,
                        front_specular="excluded", backing_feedback="all_orders")
            if self.fast and self.backing:
                from .scan_slab_lut import table_record
                info["hemisphere_lookup"] = table_record()
        return info


def slab_for(scanner, *, reflected):
    validate_film_optics(scanner)
    if scanner.film_optics not in MODELS:
        raise ValueError("Dielectric slab optics were not selected")
    return Slab(scanner.slab_refractive_index, scanner.slab_quadrature_order,
                scanner.transmission_cone_deg if not reflected else 0.,
                scanner.slab_backing_reflectance if reflected else None,
                scanner.reflection_light_angle if reflected and scanner.reflection_lighting == "directional" else None,
                scanner.reflection_view_angle if reflected else 0.,
                fast=scanner.film_optics == FAST_MODEL)
