"""Shared passive RGB optics for deposited silver, with read-only observation.

This is a reduced extinction/backscatter partition, not measured nanoparticle
optics, a spectral BRDF, or a thin-film interference simulation. The material
owns the coefficients; a viewer changes illumination and directions only.
"""
import math
import numpy as np
from film_foundry.contracts.process_events import RESPONSE_MODEL_V4,validate_process_response
from film_foundry.core.material_family import ViewingConditions

MODEL='deposited_silver_rgb_scattering_v1'


def extinction_coefficients(response):
    """Base-10 optical density per mg/m², also used in the formation master."""
    absorption=float(response['silver_density_per_mg_m2'])
    scattering=np.asarray(response.get('surface_silver_scattering_rgb',(0.,0.,0.)),dtype=np.float32)
    return absorption+scattering


def silver_transfer(mass,response,path_length=1.):
    """Return T and backscatter R with T+R<=1 independently in each channel."""
    extinction=extinction_coefficients(response)
    scattering=np.asarray(response.get('surface_silver_scattering_rgb',(0.,0.,0.)),dtype=np.float32)
    optical=np.asarray(mass,dtype=np.float32)[...,None]*extinction*path_length
    transmission=np.exp(-optical*np.float32(math.log(10.)))
    share=np.divide(scattering,extinction,out=np.zeros(3,np.float32),where=extinction>0)
    reflected=(-np.expm1(-optical*np.float32(math.log(10.))))*share
    return transmission,reflected


def surface_response(medium):
    audit=medium.metadata.get('film_process_model',{}).get('process_surface')
    if not audit or audit.get('observation')!=MODEL:
        raise ValueError('This medium has no recorded reflective silver optics; enable surface silver optics in the material before exposure')
    response=validate_process_response(audit.get('response'))
    if response['model']!=RESPONSE_MODEL_V4:raise ValueError('Reflective silver requires a frozen v4 response')
    if medium.process_surface is None:raise ValueError('Surface fields are not loaded for reflection observation')
    return response


def _vector(value,*,direction=False):
    v=np.asarray(value,dtype=np.float64)
    if v.shape!=(3,) or not np.isfinite(v).all():raise ValueError('Invalid viewing vector')
    if direction:
        length=np.linalg.norm(v)
        if not math.isfinite(length) or length==0:raise ValueError('Invalid viewing direction')
        return v/length
    if np.any(v<0) or np.any(v>1e6):raise ValueError('Invalid viewing radiance')
    return v


def surface_blocks(medium, view, row_slice, white_backing, *, pixels=500000):
    """Prepare the direction-independent surface once for all incident rays in a tile."""
    from film_foundry.core.process_operations import sample_control_rows
    response = surface_response(medium)
    optical = medium.optical_density_rgb
    if optical is None:
        raise ValueError("Reflection requires an authoritative optical master")
    v = _vector(view.view_direction, direction=True)
    light = _vector(view.illuminant_rgb)
    background = _vector(view.background_rgb)
    if v[2] < .05:
        raise ValueError("Viewing direction must face the emulsion within 87 degrees of normal")
    if not math.isfinite(view.exposure_ev) or not -20 <= view.exposure_ev <= 20:
        raise ValueError("Invalid viewing exposure")
    path = 1/v[2]
    rough = response["surface_silver_roughness"]
    directionality = response["surface_silver_directionality"]
    exponent = max(0., 2/(rough*rough)-2)
    mass = medium.process_surface["surface_silver_mg_m2"]
    carbon = medium.process_surface.get("backing_front_mg_m2")
    h, w = optical.shape[:2]
    first, last, step = (row_slice or slice(None)).indices(h)
    if step != 1 or first >= last:
        raise ValueError("Expected contiguous surface rows")
    stride = max(1, pixels//w)
    for start in range(first, last, stride):
        stop = min(last, start+stride)
        sampled = sample_control_rows(mass, (h,w), start, stop)
        _, reflected = silver_transfer(sampled, response, path)
        density = np.maximum(optical[start:stop], 0.)
        transmitted = np.power(10., -density*path)
        front = None
        if carbon is not None:
            audit = medium.metadata["film_process_model"]["process_surface"]
            front = sample_control_rows(carbon, (h,w), start, stop)[..., None]*audit["carbon_backing"]["density_per_mg_m2"]
        else:
            np.minimum(reflected, 1.-transmitted, out=reflected)

        def observe(l, surface=reflected, coating=front, d=density, t=transmitted):
            alignment = np.clip(-l[0]*v[0]-l[1]*v[1]+l[2]*v[2], 0., 1.)
            gain = np.maximum(l[2], 0.)*((1-directionality)+directionality*alignment**exponent)
            mu = l[2]
            if np.ndim(mu):
                mu, gain = mu[..., None], gain[..., None]
            if coating is not None:
                # Carbon is traversed on both legs. Limit the total reflected power
                # after attenuation so the original per-ray budget is retained.
                surface = surface.copy()
                surface *= np.power(10., -coating*(path+1/np.maximum(mu, .05)))
                np.minimum(surface, 1.-t, out=surface)
            back = np.power(10., -d/mu)*(light*mu) if white_backing else background
            return ((surface*(light*gain)+t*back)*(2**view.exposure_ev)).astype(np.float32)

        yield slice(start, stop), observe, transmitted


def observe_surface(medium, view=ViewingConditions(), *, row_slice=None, white_backing=False, incident=None):
    """Front illumination plus a dim transmitted background, in linear RGB."""
    direction = _vector(view.light_direction, direction=True)
    if incident is None and white_backing and direction[2] < .05:
        raise ValueError("Backed reflection requires front illumination")
    h, w = medium.frame_shape[:2]
    first, last, _ = (row_slice or slice(None)).indices(h)
    result = np.empty((max(0,last-first), w, 3), np.float32)
    for rows, observe, _ in surface_blocks(medium, view, row_slice, white_backing):
        local = slice(rows.start-first, rows.stop-first)
        result[local] = observe(direction if incident is None else tuple(x[local] for x in incident))
    return result
