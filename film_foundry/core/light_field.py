"""Shared millimetre light source sampling for pre-exposure and read-only reflection."""
from functools import lru_cache
import math

import numpy as np

from film_foundry.contracts.light_layout import REFERENCE_MM, STRIP_ORDERS, lights
from .computation_control import checkpoint


@lru_cache(maxsize=6)
def _nodes(order):
    x, w = np.polynomial.legendre.leggauss(order)
    return tuple(zip(.5*x, .5*w))


def _emitters(entry):
    x, y, z = (entry[k] for k in ("x_mm", "y_mm", "z_mm"))
    if entry["kind"] == "point":
        yield x, y, z, 1.
        return
    a = math.radians(entry["angle_deg"])
    c, s = math.cos(a), math.sin(a)
    tilt = math.radians(entry["tilt_deg"])
    ct, st = math.cos(tilt), math.sin(tilt)
    for u, wu in _nodes(entry["order"]):
        for v, wv in _nodes(STRIP_ORDERS[entry["order"]]):
            along, span = u*entry["length_mm"], v*entry["width_mm"]
            across = span*ct
            yield x+c*along-s*across, y+s*along+c*across, z+span*st, wu*wv


def grid(shape, pitch, rows):
    h, w = shape[:2]
    return ((np.arange(w)[None, :] - (w-1)*.5)*pitch,
            (np.arange(rows.start, rows.stop)[:, None] - (h-1)*.5)*pitch)


def eye(angle, azimuth=0.):
    a, b = math.radians(angle), math.radians(azimuth)
    return math.sin(a)*math.cos(b), math.sin(a)*math.sin(b), math.cos(a)


def sources(items, kelvin, normalize=False):
    """Prepare small colour factors once. No array tied to a master survives the call."""
    from .scanner import color_temperature_rgb
    for entry in lights(items):
        if not entry["enabled"]:
            continue
        if entry["kind"] == "beam":
            footprint = entry["footprint"]
            rgb = np.asarray(footprint["light_rgb"], np.float32)
            if kelvin is None and not np.all(rgb == rgb[0]):
                raise ValueError("光谱观察需中性投影光束 / A spectral observer requires an achromatic mask")
            power = (rgb*footprint["dose"]).astype(np.float64)
        else:
            rgb = np.ones(3) if kelvin is None else color_temperature_rgb(entry["temperature_k"] or kelvin)
            if normalize and kelvin is not None:
                rgb = rgb / color_temperature_rgb(6500.)
            power = rgb.astype(np.float64)*REFERENCE_MM**2
        if power.any():
            yield entry, power*2.**entry["ev"]


def _projection(entry, x, y):
    from .roll_beams import beam_weight
    row = dict(entry["footprint"], center_mm=[entry["x_mm"], entry["y_mm"]], angle_deg=entry["angle_deg"])
    return beam_weight(x, y, row, entry["repeat_mm"])


def _stop(entry, x, y):
    """Field transmission in film coordinates, invariant across all emitter nodes."""
    from .roll_beams import aperture_weight
    stop = entry["field_stop"]
    angle = entry.get("angle_deg", 0.)
    radius = stop["spread_mm"]
    hardness = stop["edge_hardness"]
    # Reject non-intersecting tiles before either the diffuser or area sampling.
    a = math.radians(angle)
    c, s = abs(math.cos(a)), abs(math.sin(a))
    w, h = stop["size_mm"]
    margin = radius if hardness < 1. else 0.
    xc, yc = entry["x_mm"], entry["y_mm"]
    for axis, centre, reach in ((y, yc, .5*(s*w+c*h)+margin), (x, xc, .5*(c*w+s*h)+margin)):
        if axis.size and (axis.min() > centre+reach or axis.max() < centre-reach):
            return None
    row = dict(center_mm=(xc, yc), angle_deg=angle, size_mm=(w, h),
               kind="ellipse" if entry["kind"] == "point" else "rectangle")
    weight = aperture_weight(x, y, row, 0., hardness, radius, mask=True)
    return weight if np.any(weight) else None


def samples(entry, px, py, *, vectors):
    """Yield direction and scalar power before the receiving surface. Skip unused axes."""
    if entry["kind"] == "beam":
        direction = eye(entry["tilt_deg"], entry["azimuth_deg"])
        field = _projection(entry, px, py)
        if not np.any(field):
            return
        yield tuple(np.broadcast_to(c, field.shape) for c in direction), np.asarray(field, np.float64)
        return
    stop = None
    if "field_stop" in entry:
        stop = _stop(entry, px, py)
        if stop is None:
            return
    yield from _near_field(entry, px, py, stop, vectors)


def reflection_samples(entry, x, y, *, vectors):
    """Gather lit sites once for a narrow strip. x and y are the two grid axes."""
    if entry["kind"] != "strip" or "field_stop" not in entry:
        return None, samples(entry, x, y, vectors=vectors)
    stop = _stop(entry, x, y)
    if stop is None:
        return None, ()
    # Avoid gather/scatter overhead on dense tiles. No attenuation threshold.
    if np.count_nonzero(stop)*2 >= stop.size:
        return None, _near_field(entry, x, y, stop, vectors)
    active = np.nonzero(stop)
    return active, _near_field(entry, x[0, active[1]], y[active[0], 0], stop[active], vectors)


def _near_field(entry, px, py, stop, vectors):
    strip = entry["kind"] == "strip"
    projected = None
    if strip and entry["tilt_deg"]:
        # The distance from a receiver to the emitter plane is constant
        # across its quadrature nodes. Clamp to the emitting half-space.
        nx, ny, nz = eye(entry["tilt_deg"], entry["angle_deg"]-90.)
        projected = np.maximum(0., nx*(entry["x_mm"]-px)+ny*(entry["y_mm"]-py)+nz*entry["z_mm"])
    for x, y, z, weight in _emitters(entry):
        checkpoint()
        dx, dy = x-px, y-py
        inv = 1./np.sqrt(dx*dx + dy*dy + z*z)
        mu = z*inv
        scale = weight*inv**2
        if strip:
            scale *= mu if projected is None else projected*inv
        if stop is not None:
            scale *= stop
        yield (dx*inv, dy*inv, mu) if vectors else (None, None, mu), scale


def rays(items, shape, pitch, rows, kelvin, *, normalize=False):
    """RGB adapter for material observers that need a full light vector."""
    px, py = grid(shape, pitch, rows)
    for entry, power in sources(items, kelvin, normalize):
        for light, scale in samples(entry, px, py, vectors=True):
            yield light, scale[..., None]*power


def _strip_plane(entry, x, y):
    """Projected solid angle of a possibly tilted rectangle, integrated by edges.

    For each oriented edge A -> B, twice its z contribution is the angle
    between the two rays times the z component of their unit cross product.
    In the lamp's in-plane frame the long and short edge pairs simplify below.
    """
    z, length, width = entry["z_mm"], entry["length_mm"], entry["width_mm"]
    angle, tilt = math.radians(entry["angle_deg"]), math.radians(entry["tilt_deg"])
    c, s = math.cos(angle), math.sin(angle)
    ct, st = math.cos(tilt), math.sin(tilt)
    dx, dy = entry["x_mm"]-x, entry["y_mm"]-y
    u, v = c*dx+s*dy, c*dy-s*dx
    distance = z*ct-v*st
    if not np.any(distance > 0.):
        return np.zeros_like(distance)
    left, right = u-length*.5, u+length*.5
    bottom, top = v-width*.5*ct, v+width*.5*ct
    low, high = z-width*.5*st, z+width*.5*st
    along = left*right
    across = bottom*top+low*high

    def long_edge(y0, z0):
        radius2 = y0*y0+z0*z0
        radius = np.sqrt(radius2)
        return (y0/radius)*np.arctan2(length*radius, along+radius2)

    def short_edge(x0):
        radius = np.sqrt(x0*x0 + distance*distance)
        return (x0*ct/np.maximum(radius, 1.e-30))*np.arctan2(width*radius, across+x0*x0)

    integral = (long_edge(top, high)-long_edge(bottom, low)) + (short_edge(right)-short_edge(left))
    integral = np.where(distance > 0., integral, 0.)
    # Avoid cancellation for edge-on, tiny or very distant sources. Re-evaluate
    # only the affected sites with the full requested quadrature.
    small = (distance > 0.) & (integral < 1.e-8)
    result = integral*(.5/(length*width))
    if np.any(small):
        bx, by = np.broadcast_arrays(x, y)
        result = np.asarray(result)
        tail = np.zeros(np.count_nonzero(small), np.float64)
        # The flat receiver applies the stop after the complete integral.
        for direction, scale in _near_field(entry, bx[small], by[small], None, False):
            tail += direction[2]*scale
        result[small] = tail
    return result


def plane_irradiance(x, y, prepared):
    """Flat receiver only. Direction-dependent observers use samples instead."""
    field = np.zeros((*np.broadcast_shapes(x.shape, y.shape), 3), np.float64)
    for entry, power in prepared:
        checkpoint()
        stop = None
        if "field_stop" in entry:
            stop = _stop(entry, x, y)
            if stop is None:
                continue
        if entry["kind"] == "strip":
            scale = _strip_plane(entry, x, y)
        elif entry["kind"] == "beam":
            scale = _projection(entry, x, y)*math.cos(math.radians(entry["tilt_deg"]))
        else:
            z = entry["z_mm"]
            r2 = (x-entry["x_mm"])**2 + (y-entry["y_mm"])**2 + z*z
            scale = z/(r2*np.sqrt(r2))
        if stop is not None:
            scale *= stop
        field += scale[..., None]*power
    return field


def lamp_preview(entry, frame_mm, *, kelvin=5500., long_edge=224):
    """Flat incident RGB on the centred guide, before stock response or reflection."""
    w, h = frame_mm
    pitch = max(w, h)/long_edge
    cols, rows = max(1, round(w/pitch)), max(1, round(h/pitch))
    x = ((np.arange(cols)[None, :]+.5)/cols-.5)*w
    y = ((np.arange(rows)[:, None]+.5)/rows-.5)*h
    return plane_irradiance(x, y, sources([entry], kelvin))


def factory_dose(u, v, lighting, repeat, *, sheet=False):
    """Each indexed flash exposes one masked cell. The transport origin is fixed."""
    x = u-lighting["centre_mm"]
    if repeat:
        x = (x+.5*repeat) % repeat - .5*repeat
    if sheet:
        prepared = sources(lighting["lights"], lighting["temperature_k"])
        return plane_irradiance(x, v-12., prepared)*2.**lighting["ev"]
    active = (v >= 0.) & (v < 24.)
    if not repeat:
        active = active & (x >= -19.) & (x < 19.)
    if not active.any():
        return np.zeros((*np.broadcast_shapes(u.shape, v.shape), 3), np.float64)
    prepared = sources(lighting["lights"], lighting["temperature_k"])
    dose = plane_irradiance(x, v-12., prepared)
    dose *= active[..., None] * 2.**lighting["ev"]
    return dose
