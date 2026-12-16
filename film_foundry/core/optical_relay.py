"""Linear relay operations. No scanner inversion, normalisation or display LUT."""
import numpy as np
from film_foundry.contracts.optical_cascade import OpticalRelay


def transmission_radiance(optical_density, illuminant_rgb):
    density = np.asarray(optical_density, dtype=np.float32)
    if density.ndim != 3 or density.shape[-1] != 3 or min(density.shape[:2]) <= 0:
        raise ValueError('Relay requires an authoritative HxWx3 optical master')
    if not np.isfinite(np.min(density)) or not np.isfinite(np.max(density)) or np.min(density) < 0:
        raise ValueError('Relay optical density must be finite and nonnegative')
    result = np.power(np.float32(10.), -density)
    result *= np.asarray(illuminant_rgb, np.float32)
    return result


def backed_reflection_radiance(optical_density, relay):
    """Ideal matte reflector behind a purely absorbing master, in linear RGB.

    Effective ray angles are in the coating. The incident cosine refers to a
    white card at normal incidence; gloss and internal scattering are omitted.
    """
    cos_in, cos_out = np.cos(np.deg2rad([relay.light_angle, relay.view_angle]))
    transmission = transmission_radiance(optical_density, (1., 1., 1.))
    np.power(transmission, 1 / cos_in + 1 / cos_out, out=transmission)
    transmission *= cos_in * np.asarray(relay.illuminant_rgb) * np.asarray(relay.backing_reflectance_rgb)
    return transmission


def support_density(rgb):
    # The archive stores finite densities. Preserve exactly black channels in
    # the material reflectance as well, so their returned light is exactly zero.
    return -np.log10(np.maximum(np.asarray(rgb, np.float32), np.finfo(np.float32).tiny))


def print_reflection_radiance(normal_density, rgb, relay):
    """Recover the coating path from the normal-incidence reflection master."""
    cos_in, cos_out = np.cos(np.deg2rad([relay.light_angle, relay.view_angle]))
    coating = np.maximum(normal_density - support_density(rgb), 0.)
    coating *= np.float32(-.5 * (1 / cos_in + 1 / cos_out))
    np.power(10., coating, out=coating)
    coating *= np.asarray(cos_in * np.asarray(rgb) * np.asarray(relay.illuminant_rgb), np.float32)
    return coating


def apply_local_exposures(dose, regions):
    """Apply elliptical printing exposures on the receiver, in bounded row blocks."""
    from film_foundry.contracts.scan_framing import pixel_bounds
    height,width = dose.shape[:2]
    for region in regions:
        if not region.ev:
            continue
        l,t,r,b = region.rect
        angle=np.deg2rad(region.angle)
        c,s=np.cos(angle),np.sin(angle)
        cx,cy=(l+r)*width/2,(t+b)*height/2
        rx,ry=(r-l)*width/2,(b-t)*height/2
        dx,dy=abs(c)*rx+abs(s)*ry,abs(s)*rx+abs(c)*ry
        x0,x1=max(0,int(np.floor(cx-dx))),min(width,int(np.ceil(cx+dx)))
        y0,y1=max(0,int(np.floor(cy-dy))),min(height,int(np.ceil(cy+dy)))
        x=np.arange(x0,x1,dtype=np.float64)+.5-cx
        for start in range(y0,y1,128):
            end=min(start+128,y1)
            y=(np.arange(start,end,dtype=np.float64)+.5-cy)[:,None]
            u=(c*x+s*y)/rx;v=(-s*x+c*y)/ry
            distance=np.sqrt(u*u+v*v) if region.shape=='ellipse' else np.maximum(abs(u),abs(v))
            if region.feather:
                weight=np.clip((1-distance)/region.feather,0,1)
                weight=weight*weight*(3-2*weight)
            else:
                weight=distance<=1
            if region.shape=='gradient':weight=weight*np.clip((1+u)/2,0,1)
            gain = np.exp2(region.ev*weight).astype(np.float32)
            dose[start:end,x0:x1] *= gain[:,:,None]


def _enlarge_field(image, shape, scale):
    """Map receiver centres back to a centred field without a scale² canvas."""
    import cv2
    h, w = shape
    sh, sw = image.shape[:2]
    # Area prefilter when rendering a small proof from a much larger master.
    filtered = min(sh, round(h*scale)), min(sw, round(w*scale))
    if filtered != (sh, sw):
        sh, sw = filtered
        image = cv2.resize(image, (sw, sh), interpolation=cv2.INTER_AREA)
    dx, dy = sw/(w*scale), sh/(h*scale)
    inverse = np.array([[dx, 0., ((sw-1) - dx*(w-1))/2],
                        [0., dy, ((sh-1) - dy*(h-1))/2]])
    return cv2.warpAffine(image, inverse, (w, h), borderMode=cv2.BORDER_REPLICATE,
                          flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)


def relay_dose(radiance, settings: OpticalRelay):
    """Project linear light onto a fixed receiver, then apply filter and time.

    This ideal relay has no calibrated aperture, distance or magnification loss.
    Its exposure time scales relative dose; reciprocity failure is not modeled.
    """
    image = np.asarray(radiance, dtype=np.float32)
    if image.ndim != 3 or image.shape[-1] != 3 or min(image.shape[:2]) <= 0:
        raise ValueError('Relay requires HxWx3 linear radiance')
    if not np.isfinite(np.min(image)) or not np.isfinite(np.max(image)) or np.min(image) < 0:
        raise ValueError('Relay radiance must be finite and nonnegative')
    enlarged = settings.projection_scale != 1.
    if enlarged:
        image = _enlarge_field(image, settings.output_shape or image.shape[:2], settings.projection_scale)
    elif settings.output_shape and settings.output_shape != image.shape[:2]:
        import cv2
        h, w = settings.output_shape
        mode = cv2.INTER_AREA if h <= image.shape[0] and w <= image.shape[1] else cv2.INTER_LINEAR
        image = cv2.resize(image, (w, h), interpolation=mode)
    if settings.flip_horizontal:
        image = image[:, ::-1]
    gain = np.power(10., -np.asarray(settings.filter_density_rgb, np.float64)) * settings.exposure_seconds * 2 ** settings.exposure_ev
    result = image if enlarged and not settings.flip_horizontal else np.array(image, dtype=np.float32, copy=True)
    result *= gain.astype(np.float32)
    if settings.local_exposures:
        apply_local_exposures(result,settings.local_exposures)
    if not np.isfinite(np.max(result)):
        raise ValueError('Optical relay dose overflow')
    return result
