"""Read-only dry-emulsion relief hypothesis and independent front reflection.

Prefer the archived dry coating. Earlier masters use dye load or net density.
"""
from dataclasses import dataclass
from functools import lru_cache
import math

import numpy as np

from .computation_control import checkpoint
from .film_process.dye_archive import PREFIX
from .scan_perforations import aperture_fraction

MODEL = "emulsion_relief_ggx_v1"
SMOOTH_UM = 12.
VIEW_INDEX = 1.5


def read_dye_load(data, metadata, shape):
    """Reduce one validated bath product at a time, keeping only one scalar per pixel."""
    info = metadata.get("film_process_model", {}).get("bath_dye_inventory")
    if not info:
        return None
    total = np.zeros(shape, np.float32)
    for key in sorted(info["products"]):
        checkpoint()
        pool = data[PREFIX + key]
        if pool.shape != (*shape, len(info["layer_ids"])) or pool.dtype != np.float32:
            raise ValueError("Invalid emulsion dye pool geometry")
        if not np.isfinite(pool).all() or np.any(pool < 0.):
            raise ValueError("Invalid emulsion dye pool")
        total += pool.sum(axis=2)
        del pool
    return total


def height_source(medium):
    if medium.emulsion_geometry is not None:
        return "developed_geometry"
    if medium.relief_dye_load is not None or medium.bath_dyes:
        return "archived_dye_equivalents"
    if medium.metadata.get("film_process_model", {}).get("bath_dye_inventory"):
        raise ValueError("请载入染料记录以观察浮雕 / Load the medium with include_relief=True")
    if medium.optical_density_rgb is None:
        raise ValueError("乳剂浮雕需要成品光学母版 / Relief needs a finished optical master")
    return "net_density_proxy"


def _stock_response(medium):
    from film_foundry.contracts.relief_response import validate_response
    raw = (medium.metadata.get("film_process_model") or {}).get("relief_response")
    return validate_response(raw) if raw is not None else None


def _proxy_scale(medium, response):
    # A recorded height already includes retention. Unversioned masters
    # retain the original observation convention for reproducibility.
    return 1. if medium.emulsion_geometry is not None or response is None else response["retention"]


def _sampling(medium):
    from .formed_film_border import image_gate_rows
    process = medium.metadata.get("film_process_model") or {}
    geometry = process.get("material_geometry") or {}
    runtime = medium.metadata.get("runtime_config")
    length = geometry.get("frame_long_edge_mm") or getattr(getattr(runtime, "chemistry", None), "frame_long_edge_mm", None)
    h, w = medium.frame_shape[:2]
    gate = image_gate_rows(medium)
    if gate:
        if gate[0]:
            h = gate[1] - gate[0]
        else:
            w = gate[3] - gate[2]
    return 1000. * (length or 36.) / max(h, w), ("archive" if length else "assumed_36mm")


def _height_fraction(medium, rows, holes):
    # Three equivalents define one unit. No frame percentiles or tone mapping.
    if medium.relief_dye_load is not None:
        return medium.relief_dye_load[rows] / 3.
    if medium.bath_dyes:
        return sum(medium.bath_dyes[k][rows].sum(axis=2) for k in sorted(medium.bath_dyes)) / 3.
    height_source(medium)
    base = medium.clear_base_optical_density_rgb
    density = medium.optical_density_rgb[rows]
    if holes is not None:
        from .scan_slab import separate_open_area
        _, density = separate_open_area(density.astype(np.float64), holes)
    if base is not None:
        density = density - np.asarray(base, np.float32)
    height = 1. - np.power(10., -np.maximum(density, 0.)).mean(axis=2)
    return height if holes is None else height * (1.-holes)


def _fresnel(cosine, index):
    if index == 1.:
        return 0.
    c = np.maximum(cosine, 0.)
    nu = np.sqrt(1. - (1. - c*c) / (index*index))
    return .5 * (((c-index*nu)/(c+index*nu))**2 + ((index*c-nu)/(index*c+nu))**2)


def _smith_over_view(l, v, alpha):
    """Height-correlated Smith G2 divided by N.V, with a finite grazing limit."""
    def root(c):
        return np.sqrt(alpha**2 + (1.-alpha**2)*c*c)
    return 2.*l / np.maximum(l*root(v) + v*root(l), 1e-20)


@lru_cache(maxsize=12)
def _uniform_response(index, alpha, order):
    """Integrate uniform dome radiance over projected GGX half vectors.

    Inverse-CDF sampling of D(h) cos(theta_h) resolves narrow glints.
    The half-vector Jacobian cancels the NDF and factor four in the BRDF.
    """
    nodes, weights = np.polynomial.legendre.leggauss(order)
    u = (nodes[:, None] + 1.) * .5
    hz = 1. / np.sqrt(1. + alpha**2*u/(1.-u))
    phi = (np.arange(order*2) + .5) * (math.pi/order)
    hx = np.sqrt(1.-hz**2) * np.cos(phi)
    cosines = np.linspace(0., 1., 257)
    table = np.empty_like(cosines)
    for i in range(0, len(cosines), 16):
        v = cosines[i:i+16, None, None]
        vh = np.maximum(0., v*hz + np.sqrt(1.-v*v)*hx)
        l = np.maximum(0., 2.*vh*hz - v)
        reflected = _fresnel(vh, index) * _smith_over_view(l, v, alpha) * vh/hz
        table[i:i+16] = (reflected.mean(axis=2) @ weights) * .5
    return cosines, table


@dataclass(frozen=True, slots=True)
class Relief:
    height_um: float = 3.
    roughness: float = .1
    azimuth_deg: float = 0.

    def __post_init__(self):
        for name, low, high in (("height_um", -20, 20), ("roughness", .025, 1.), ("azimuth_deg", -180, 180)):
            value = getattr(self, name)
            if type(value) not in (int, float) or not low <= value <= high:
                raise ValueError(f"Invalid relief {name}, expected {low} to {high}")

    def record(self, medium):
        pitch, source = _sampling(medium)
        calibration = {}
        response = _stock_response(medium)
        if response is not None:
            calibration.update(material_response=response, proxy_scale=_proxy_scale(medium, response))
        if medium.emulsion_geometry is not None:
            calibration.update(height_gain=self.height_um/3., alpha_gain=self.roughness/.1)
        return dict(model=MODEL, height_source=height_source(medium), height_um=self.height_um, **calibration,
                    ggx_alpha=self.roughness, azimuth_deg=self.azimuth_deg, smoothing_sigma_um=SMOOTH_UM,
                    pixel_pitch_um=pitch, scale_source=source)

    def _glint(self, dx, dy, index, incident, view, order, alpha=None):
        # Coordinates on the emulsion face: +x right, +y down, +z toward viewer.
        az = math.radians(self.azimuth_deg)
        nz = 1. / np.sqrt(1. + dx*dx + dy*dy)
        slope = -(dx*math.cos(az) + dy*math.sin(az)) * nz
        def dot(angle):
            return slope*math.sin(angle) + nz*math.cos(angle)
        v = dot(view)
        alpha = self.roughness if alpha is None else alpha
        if incident is None:
            if np.ndim(alpha) == 0:
                return np.where(v > 0., np.interp(v, *_uniform_response(index, alpha, order)), 0.)
            # Interpolate the integral over local roughness, not the normals.
            z = np.log(alpha/.025)/math.log(40.)*32
            response = np.zeros_like(v)
            for k in range(math.floor(z.min()), math.ceil(z.max())+1):
                mask = np.abs(z-k) < 1.
                if mask.any():
                    table = _uniform_response(index, .025*40.**(k/32), order)
                    response[mask] += (1.-np.abs(z[mask]-k))*np.interp(v[mask], *table)
            return np.where(v > 0., response, 0.)
        l = dot(incident)
        h = dot(.5*(incident+view))
        f = _fresnel(math.cos(.5*(incident-view)), index)
        a2 = alpha**2
        # pi * BRDF * N.L in the same units as the Lambertian backing.
        pi_d = a2 / (1. + (a2-1.)*h*h)**2
        result = .25 * pi_d * f * _smith_over_view(np.maximum(l, 0.), np.maximum(v, 0.), alpha)
        return np.where((l > 0.) & (v > 0.) & (h > 0.), result, 0.)

    def flat(self, slab):
        return float(self._glint(0., 0., slab.index,
            None if slab.incident_deg is None else math.radians(slab.incident_deg),
            math.radians(slab.view_deg), slab.order))

    def facets(self, medium, row_slice=None):
        """Yield global rows, slopes and microfacet width with shared tile halos."""
        import cv2
        h, w = medium.frame_shape[:2]
        start, stop, step = (row_slice or slice(None)).indices(h)
        if step != 1 or stop <= start:
            raise ValueError("Expected contiguous relief rows")
        pitch, _ = _sampling(medium)
        response = _stock_response(medium)
        scale = self.height_um * _proxy_scale(medium, response)
        sigma = SMOOTH_UM / pitch
        radius = min(max(h, w), int(math.ceil(3.*sigma)))
        rows = max(1, 131072 // w)
        for top in range(start, stop, rows):
            checkpoint()
            bottom = min(stop, top+rows)
            lo, hi = max(0, top-radius-1), min(h, bottom+radius+1)
            source = slice(lo, hi)
            keep = slice(top-lo, bottom-lo)
            holes = aperture_fraction(medium, source)
            # Dye inventories already include the remaining material fraction.
            alpha = self.roughness
            if medium.emulsion_geometry is not None:
                field = medium.emulsion_geometry[source]
                height = field[..., 0].astype(np.float64)/3.
                if holes is not None:
                    height *= 1.-holes
                alpha = np.clip(field[keep, :, 1].astype(np.float64)*(self.roughness/.1), .025, 1.)
            else:
                height = _height_fraction(medium, source, holes).astype(np.float64)
                if response is not None:
                    alpha = min(1., max(.025, self.roughness * (response["roughness"] / .08)))
            size = (2*radius+1,)*2
            def smooth(a):
                return cv2.GaussianBlur(a, size, sigma, borderType=cv2.BORDER_REPLICATE)
            height = smooth(height)
            if holes is not None:
                height /= np.maximum(smooth(1.-holes.astype(np.float64)), 1e-12)
            def slope(x, y):
                return cv2.Sobel(height, cv2.CV_64F, x, y, ksize=3, scale=scale/(8.*pitch),
                                 borderType=cv2.BORDER_REPLICATE)[keep]
            yield slice(top, bottom), slope(1,0), slope(0,1), alpha, None if holes is None else holes[keep]

    def surface(self, medium, slab, row_slice=None):
        h, w = medium.frame_shape[:2]
        start, stop, _ = (row_slice or slice(None)).indices(h)
        result = np.empty((stop-start, w), np.float32)
        light = None if slab.incident_deg is None else math.radians(slab.incident_deg)
        for block, dx, dy, alpha, holes in self.facets(medium, row_slice):
            spec = self._glint(dx, dy, slab.index, light, math.radians(slab.view_deg), slab.order, alpha)
            if holes is not None:
                spec *= 1.-holes
            result[block.start-start:block.stop-start] = spec
        return result


def scanner_relief(scanner):
    return Relief(scanner.relief_height_um, scanner.relief_roughness, scanner.relief_azimuth_deg)


def combine_density(density, front):
    """Add surface and backing powers in linear light before the common sensor."""
    ratio = np.power(10., -density) + np.asarray(front, np.float32)[..., None]
    return -np.log10(np.maximum(ratio, np.float32(1e-35)))


def reflected_view(medium, relief, light, light_angle, view_angle, background, ev, *, lights=None, kelvin=None):
    """Free-standing film with an independent, neutral background behind it."""
    from .scan_slab import Slab, ray_powers, separate_open_area
    if medium.optical_density_rgb is None:
        raise ValueError("乳剂浮雕需要成品光学母版 / Relief needs a finished optical master")
    slab = Slab(VIEW_INDEX, 16, 0., None, light_angle, view_angle)
    if lights is None:
        front = relief.surface(medium, slab)
        image = front[..., None] * np.asarray(light, np.float32)
    else:
        from .reflection_rig import illuminate
        image = illuminate(medium.optical_density_rgb, items=lights, kelvin=kelvin, view_angle=view_angle,
                           medium=medium, slab=slab, relief=relief, front_only=True)
    if background:
        rows = max(1, 65536 // image.shape[1])
        for start in range(0, len(image), rows):
            checkpoint()
            block = slice(start, start+rows)
            density = medium.optical_density_rgb[block]
            holes = aperture_fraction(medium, block)
            if holes is not None:
                fraction, density = separate_open_area(density.astype(np.float64), holes)
            t, _, _ = ray_powers(density, slab.index, view_angle)
            if holes is not None:
                t += (1.-t)*fraction
            image[block] += background*t
    image *= 2.**ev
    return image
