"""Near-field reflection. Coordinates are millimetres from the centre of the master."""
from functools import partial

import numpy as np

from . import scan_slab
from .computation_control import checkpoint
from film_foundry.contracts.light_layout import LIMITS, MAX_LIGHTS, REFERENCE_MM, STRIP_ORDERS, lamp, lights
from .light_field import grid, eye, rays, samples, sources, plane_irradiance, reflection_samples
from .film_relief import _sampling, _fresnel, scanner_relief
from .scan_perforations import aperture_fraction

MODEL = "near_field_reflection_v1"


def frame_mm(medium):
    pitch = .001*_sampling(medium)[0]
    h, w = medium.frame_shape[:2]
    return w*pitch, h*pitch


def record(items, medium=None):
    info = dict(model=MODEL, lights=lights(items), reference_distance_mm=REFERENCE_MM,
                origin="master_centre_x_right_y_down_z_front", strip_integration="gauss_legendre_area",
                power="axial_intensity", reference="flat_centre")
    if medium is not None:
        info["pixel_pitch_um"], info["scale_source"] = _sampling(medium)
        info["frame_mm"] = list(frame_mm(medium))
    return info


def _receiver(kernel, *fields):
    """Bind fixed optical maps to all pixels or gather once per sparse lamp."""
    dense = partial(kernel, *fields)
    def select(active=None):
        if active is None:
            return dense
        return partial(kernel, *(a[active] if np.ndim(a) >= 2 else a for a in fields))
    return select


def _surface(normal, alpha, view, index):
    """Factor out the observer and local roughness once per tile (Smith GGX)."""
    nx, ny, nz = normal
    vx, vy, vz = view
    nv = nx*vx + ny*vy + nz*vz
    a2 = alpha**2
    v = np.maximum(nv, 0.)
    root_v = np.sqrt(a2 + (1.-a2)*v*v)

    def glint(nx, ny, nz, nv, a2, v, root_v, light):
        lx, ly, lz = light
        nl = nx*lx + ny*ly + nz*lz
        vh = np.sqrt(.5*(1.+vx*lx+vy*ly+vz*lz))
        nh = np.minimum(1., (nl+nv)/(2.*vh))
        distribution = a2/(1.+(a2-1.)*nh*nh)**2
        l = np.maximum(nl, 0.)
        g = 2.*l / np.maximum(l*root_v + v*np.sqrt(a2+(1.-a2)*l*l), 1e-20)
        return np.where(nv > 0., .25*distribution*_fresnel(vh, index)*g, 0.)
    return _receiver(glint, nx, ny, nz, nv, a2, v, root_v)


def _bulk(density, slab, holes, backed, support, vz, *, spectral=False):
    """Precompute the exit leg and card feedback once per block, across all lamps."""
    if backed:
        d = scan_slab._passive_density(density) if slab is not None else density
        fraction = 0.
        if holes is not None and spectral:
            fraction = holes.astype(np.float64)
            d = d/np.maximum(1.-fraction, 1e-12)
        elif holes is not None:
            fraction, d = scan_slab.separate_open_area(d, holes)
        if slab is None:
            def straight(d, fraction, mu, interface=None):
                return mu*(fraction + (1.-fraction)*np.power(10., -d*(1./mu+1./vz)))
            return _receiver(straight, d, fraction)
        feedback, _ = slab.hemisphere(d)
        outgoing = (1.-fraction)*scan_slab._transmit(d, slab.index, vz)/(1.-slab.backing*feedback)
        def backed_ray(d, fraction, outgoing, mu, interface=None):
            return slab.backing*mu*(fraction + outgoing*scan_slab._transmit(d, slab.index, mu, interface))
        return _receiver(backed_ray, d, fraction, outgoing)
    if support is None:
        diffuse = np.power(10., -density)
        return _receiver(lambda diffuse, mu: mu*diffuse, diffuse)
    from .optical_relay import support_density
    base = support_density(support)
    coating = np.maximum(density-base, 0.)*.5
    return _receiver(lambda coating, mu: mu*np.power(10., -base-coating*(1./mu+1./vz)), coating)


def _blocks(shape, start, stop, medium, relief):
    if relief and medium is not None:
        yield from relief.facets(medium, slice(start, stop))
        return
    stride = max(1, 65536//shape[1])
    for top in range(start, stop, stride):
        rows = slice(top, min(stop, top+stride))
        holes = aperture_fraction(medium, rows) if medium is not None else None
        yield rows, 0., 0., relief.roughness if relief else None, holes


def illuminate(density, *, items, kelvin, view_angle, medium=None, row_slice=None, slab=None,
               relief=None, backed=True, support=None, front_only=False, normalize=False, long_edge_mm=36.):
    """Linear RGB before common lamp EV, sensor matrix and gain. Blank = flat centre."""
    d = np.asarray(density)
    shape = (1, 1, 3) if d.ndim == 1 else d.shape
    if medium is not None:
        shape = medium.frame_shape
    pitch = .001*_sampling(medium)[0] if medium is not None else long_edge_mm/max(shape[:2])
    start, stop, step = (row_slice or slice(None)).indices(shape[0])
    if step != 1 or d.size != (stop-start)*shape[1]*3:
        raise ValueError("Inconsistent reflection rows")
    out = np.zeros((stop-start, shape[1], 3), np.float32)
    view = eye(view_angle, relief.azimuth_deg if relief else 0.)
    front_only = front_only or (slab is not None and slab.backing == 0.)
    prepared = tuple(sources(items, kelvin, normalize))
    if not prepared or (front_only and not relief):
        return out.reshape(d.shape)
    for rows, dx, dy, alpha, holes in _blocks(shape, start, stop, medium, relief):
        local = slice(rows.start-start, rows.stop-start)
        x, y = grid(shape, pitch, rows)
        if not backed and support is None and not relief:
            out[local] = plane_irradiance(x, y, prepared)*np.power(10., -d.reshape(out.shape)[local])
            continue
        total = np.zeros(out[local].shape, np.float64)
        bulk = surface_model = None
        for entry, power in prepared:
            # Do not prepare the stack or glint for a tile outside every stop.
            active, directions = reflection_samples(entry, x, y, vectors=bool(relief))
            target = total if active is None else total[active]
            surface = transfer = glint = None
            for light, scale in directions:
                if not front_only:
                    if transfer is None:
                        if bulk is None:
                            bulk = _bulk(d.reshape(out.shape)[local], slab, holes, backed, support, view[2])
                        transfer = bulk(active)
                    target += (scale[..., None]*power)*transfer(light[2][..., None])
                if relief:
                    if glint is None:
                        if surface_model is None:
                            nz = 1./np.sqrt(1.+dx*dx+dy*dy)
                            surface_model = _surface((-dx*nz, -dy*nz, nz), alpha, view, slab.index)
                        glint = surface_model(active)
                        surface = np.zeros(target.shape[:-1], np.float64)
                    surface += scale*glint(light)
            if surface is not None:
                if holes is not None:
                    surface *= 1.-(holes if active is None else holes[active])
                target += surface[..., None]*power
            if active is not None:
                total[active] = target
        out[local] = total
    return out.reshape(d.shape)


def scan_return(density, scanner, *, backed, medium=None, row_slice=None, support=None, long_edge_mm=36.):
    from .scanner import reflection_light_parameters
    _, kelvin = reflection_light_parameters(scanner, backed=backed)
    if scanner.spectral_observation_profile is not None:
        kelvin = None
    slab = scan_slab.slab_for(scanner, reflected=True) if scanner.film_optics in scan_slab.MODELS else None
    relief = scanner_relief(scanner) if slab and scanner.emulsion_relief else None
    return illuminate(density, items=scanner.reflection_lights, kelvin=kelvin, view_angle=scanner.reflection_view_angle,
                      medium=medium, row_slice=row_slice, slab=slab, relief=relief, backed=backed,
                      support=support, normalize=not backed, long_edge_mm=long_edge_mm)


def spectral_density(medium, scanner, *, clear_base=False, row_slice=None):
    """Integrate each lamp path inside the existing observer's wavelength loop."""
    from .spectral_optics import capture_spectral_medium
    shape = (1, 1, 3) if clear_base else medium.frame_shape
    pitch = 1. if clear_base else .001*_sampling(medium)[0]
    offset = 0 if clear_base or row_slice is None else row_slice.indices(shape[0])[0]
    holes = None if clear_base else aperture_fraction(medium, row_slice)
    slab = scan_slab.slab_for(scanner, reflected=True) if scanner.film_optics in scan_slab.MODELS else None
    vz = eye(scanner.reflection_view_angle)[2]

    prepared = tuple(sources(scanner.reflection_lights, None))
    nodes = sum(e["order"]*STRIP_ORDERS[e["order"]] if e["kind"] == "strip" else 1 for e, _ in prepared)
    # The angles, weights and Fresnel factors are independent of wavelength.
    # Bound scratch space per observer. Stream rays if even one row exceeds it.
    capacity = (8*1024*1024)//(8*5*max(nodes, 1)*shape[1])

    class BandTransfer:
        row_limit = capacity or 128
        cached_start = None
        fields = None

        def geometry(self, rows):
            x, y = grid(shape, pitch, rows)
            for entry, power in prepared:
                for light, scale in samples(entry, x, y, vectors=False):
                    mu = light[2]
                    interface = scan_slab._interface(slab.index, mu) if slab and slab.index != 1. else None
                    yield mu, scale*power[0], interface

        def through_apertures(self, density, aperture, *, spectral, start):
            if slab is not None and slab.backing == 0.:
                return np.zeros_like(density)
            rows = slice(offset+start, offset+start+len(density))
            total = np.zeros_like(density, np.float64)
            if capacity and self.cached_start != start:
                self.fields = None
                self.fields = tuple(self.geometry(rows))
                self.cached_start = start
            transfer = None
            for mu, weight, interface in self.fields if capacity else self.geometry(rows):
                checkpoint()
                if transfer is None:
                    transfer = _bulk(density, slab, aperture, True, None, vz, spectral=spectral)()
                total += weight*transfer(mu, interface)
            return total

    ratio = capture_spectral_medium(medium.spectral_medium, scanner.spectral_observation_profile,
                                    row_slice=row_slice, clear_base=clear_base, slab=BandTransfer(), aperture=holes)
    if slab and scanner.emulsion_relief:
        # The air/coating interface is achromatic in this model.
        ratio += illuminate(ratio, items=scanner.reflection_lights, kelvin=None,
                            view_angle=scanner.reflection_view_angle, medium=None if clear_base else medium,
                            row_slice=row_slice, slab=slab, relief=scanner_relief(scanner), front_only=True)
    return -np.log10(np.maximum(ratio, np.float32(1e-35)))


def silver_return(medium, items, kelvin, view_angle, *, row_slice=None, white_backing=False, background=0.):
    from .film_surface_optics import surface_blocks
    from .material_family import ViewingConditions
    shape = medium.frame_shape
    pitch = _sampling(medium)[0]*.001
    start, stop, _ = (row_slice or slice(None)).indices(shape[0])
    view = ViewingConditions(view_direction=eye(view_angle), background_rgb=(0.,)*3)
    image = np.zeros((stop-start, shape[1], 3), np.float32)
    for rows, observe, transmitted in surface_blocks(medium, view, row_slice, white_backing, pixels=65536):
        chunk = image[rows.start-start:rows.stop-start]
        for light, power in rays(items, shape, pitch, rows, kelvin):
            chunk += power*observe(light)
        if background and not white_backing:
            chunk += background*transmitted
    return image
