"""Relative linear irradiance on the roll, in millimetres and before sensitometry."""
from functools import lru_cache

import numpy as np

from film_foundry.contracts.roll_coating import edge_hardness


@lru_cache(maxsize=128)
def _outline(kind, width, height, angle, vertices):
    c, s = np.cos(np.deg2rad(angle)), np.sin(np.deg2rad(angle))
    if kind == "ellipse":
        a, b = (2/width)**2, (2/height)**2
        scale = a*c*c + b*s*s
        cross = c*s*(a-b)/scale
        determinant = a*b/scale
        radius = 1/np.sqrt(determinant)
        return (-radius, radius), (scale, cross, determinant), ()
    points = (np.asarray(vertices or ((0,0),(1,0),(1,1),(0,1))) - .5) * (width,height)
    px, py = points[:,0]*c-points[:,1]*s, points[:,0]*s+points[:,1]*c
    edges = tuple((min(py[i],py[i-1]),max(py[i],py[i-1]),px[i],py[i],
                   (px[i]-px[i-1])/(py[i]-py[i-1])) for i in range(len(points)) if py[i]!=py[i-1])
    return tuple(sorted(set(py))), None, edges


def _geometry(row):
    return _outline(row["kind"], *row["size_mm"], row["angle_deg"],
                    tuple(map(tuple,row.get("points", ()))))


def _spans(y, geometry):
    _, ellipse, edges = geometry
    if ellipse is not None:
        a, b, d = ellipse
        half = np.sqrt(np.maximum(0.,1-d*y*y)/a)
        yield -b*y-half, -b*y+half
    elif edges:
        crossings = [np.where((y>=low)&(y<high),x+slope*(y-origin),np.inf)
                     for low,high,x,origin,slope in edges]
        ordered = np.sort(crossings,axis=0)
        for left,right in zip(ordered[::2],ordered[1::2]):
            valid = np.isfinite(right)
            yield np.where(valid,left,0.), np.where(valid,right,0.)


def repeated_aperture(x, y, row, pitch):
    """Number of illuminated copies at a point on a periodically exposed strip."""
    count = np.zeros(np.broadcast_shapes(x.shape,y.shape),np.float32)
    for left,right in _spans(y,_geometry(row)):
        width = right-left
        count += np.floor(width/pitch) + ((x-left) % pitch < width % pitch)
    return count


def _tent_cdf(distance, radius):
    t = np.clip(distance/radius,-1.,1.)
    return .5+t*(1-.5*np.abs(t))


def _blurred_span(x, left, right, pitch, radius):
    if not pitch:
        return _tent_cdf(x-left,radius)-_tent_cdf(x-right,radius)
    width = right-left
    rem = width % pitch
    phase = (x-left) % pitch
    if radius < .5*pitch:
        value = np.floor(width/pitch)
        for offset in (-pitch,0.,pitch):
            z = phase+offset
            value = value + _tent_cdf(z,radius)-_tent_cdf(z-rem,radius)
        return value
    # A triangular diffuser is two box integrals. A periodic second primitive
    # keeps the work constant even if a very broad beam spans many pitches.
    duty = rem/pitch
    def primitive(s):
        t = (s % pitch)/pitch
        return .5*((1-duty)*t*t-np.maximum(t-duty,0.)**2-duty*(1-duty)*t)
    delta = primitive(phase+radius)-2*primitive(phase)+primitive(phase-radius)
    return np.maximum(0.,width/pitch+delta*(pitch/radius)**2)


_NODES, _WEIGHTS = np.polynomial.legendre.leggauss(4)


def _diffuse(x,y,row,pitch,radius):
    """Project the whole aperture through a normalized, finite tent diffuser."""
    if row["kind"] == "rectangle" and row["angle_deg"] % 90 == 0:
        width,height = row["size_mm"]
        if row["angle_deg"] % 180:
            width,height = height,width
        return (_blurred_span(x,-width/2,width/2,pitch,radius) *
                (_tent_cdf(y+height/2,radius)-_tent_cdf(y-height/2,radius)))
    geometry = _geometry(row)
    breaks = geometry[0]
    result = np.zeros(np.broadcast_shapes(x.shape,y.shape),np.float64)
    # Integrate each smooth vertical interval separately to preserve thin slits
    # and horizontal edges. The horizontal convolution is analytic.
    for low,high in zip(breaks,breaks[1:]):
        segment = geometry
        if geometry[2]:
            active = tuple(edge for edge in geometry[2] if edge[0] < high and edge[1] > low)
            segment = ((),None,active)
        for lo,hi in ((np.maximum(low,y-radius),np.minimum(high,y)),
                      (np.maximum(low,y),np.minimum(high,y+radius))):
            half = np.maximum(0.,hi-lo)*.5
            if not np.any(half):
                continue
            mid = (lo+hi)*.5
            for node,weight in zip(_NODES,_WEIGHTS):
                yy = mid+half*node
                factor = half*weight*np.maximum(0.,1.-np.abs(y-yy)/radius)/radius
                for left,right in _spans(yy,segment):
                    result += factor*_blurred_span(x,left,right,pitch,radius)
    return np.maximum(result,0.)


def _gaussian(x,y,row,pitch):
    """Rotated Gaussian with the specified full widths at half maximum."""
    width,height = row["size_mm"]
    angle = np.deg2rad(row["angle_deg"])
    c,s = np.cos(angle),np.sin(angle)
    ax,ay = 4*np.log(2)/np.square([width,height])
    a = ax*c*c+ay*s*s
    phase = x+c*s*(ax-ay)*y/a
    across = np.exp(-(ax*ay/a)*y*y)
    if not pitch:
        return across*np.exp(-a*phase*phase)
    phase = (phase+pitch/2) % pitch-pitch/2
    rate = a*pitch*pitch
    # Sum nearby sources for a narrow beam. The equivalent Fourier series
    # converges faster for a broad beam. Both tails are below float32 precision.
    if rate >= np.pi:
        reach = int(np.ceil(np.sqrt(24/rate)+.5))
        along = sum(np.exp(-a*(phase+k*pitch)**2) for k in range(-reach,reach+1))
    else:
        reach = int(np.ceil(np.sqrt(24*rate)/np.pi))
        along = np.ones_like(phase)
        for k in range(1,reach+1):
            along += 2*np.exp(-(np.pi*k)**2/rate)*np.cos(2*np.pi*k*phase/pitch)
        along *= np.sqrt(np.pi/rate)
    return across*along


def _sharp(u, v, row, pitch, *, mask):
    from .roll_coating import shape_mask
    width,height = row["size_mm"]
    angle = np.deg2rad(row["angle_deg"])
    if not mask and pitch and abs(np.cos(angle))*width+abs(np.sin(angle))*height > pitch:
        return repeated_aperture(u-row["center_mm"][0], v-row["center_mm"][1], row, pitch)
    return shape_mask(u,v,row,pitch)


def aperture_weight(u, v, row, pitch, hardness, radius, *, mask=False):
    """A single transmission mask is bounded. Repeated roll exposures add."""
    if hardness == 1.:
        return _sharp(u, v, row, pitch, mask=mask)
    x, y = u-row["center_mm"][0], v-row["center_mm"][1]
    field = np.asarray(_diffuse(x, y, row, pitch, radius))
    if mask:
        np.clip(field, 0., 1., out=field)
    if hardness:
        field *= 1.-hardness
        field += hardness*_sharp(u, v, row, pitch, mask=mask)
    return field.astype(np.float32)


def beam_weight(u, v, row, pitch):
    beam = row.get("beam") or {}
    hardness = edge_hardness(beam)
    radius = beam.get("spread_mm", 1.)
    if beam.get("profile") != "gaussian":
        return aperture_weight(u, v, row, pitch, hardness, radius)
    x, y = u-row["center_mm"][0], v-row["center_mm"][1]
    if beam["aperture"]:
        field = _gaussian(x, y, row, pitch)
        field *= aperture_weight(u, v, row, pitch, hardness, radius, mask=True)
    elif hardness == 1.:
        field = _gaussian(x, y, row, pitch)
    else:
        # Unmasked Gaussian: match the tent's per-axis variance r²/6 with
        # a Gaussian diffuser. Broaden both FWHMs and conserve integrated dose.
        size = np.asarray(row["size_mm"], np.float64)
        wide = np.sqrt(size*size + (8.*np.log(2.)/6.)*radius**2)
        field = _gaussian(x, y, dict(row, size_mm=wide), pitch)
        field *= (1.-hardness)*np.prod(size/wide)
        if hardness:
            field += hardness*_gaussian(x, y, row, pitch)
    return field.astype(np.float32)
