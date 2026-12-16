"""Reflection at the frozen medium. Combine incident directions before sensor readout."""
from dataclasses import replace
import math

import numpy as np


# Two equal-area annuli on the projected hemisphere. Equal weights represent
# equal illuminance on the plane. Only glossy observers also need azimuths.
_DIFFUSE_COSINES = (math.sqrt(.75), .5)


def directional_surface(role, schema_version):
    """Registered opaque bodies that resolve an angle-dependent return."""
    return role == "silver_plate" or (schema_version >= 2 and role in (
        "paper_print", "wet_positive", "cyanotype_print", "noble_print"))


def reflection_paths(scanner):
    """Return (length through a single coating, projected intensity) per ray."""
    outgoing = 1. / math.cos(math.radians(scanner.reflection_view_angle))
    if scanner.reflection_lighting == "diffuse":
        return tuple((1. / mu + outgoing, .5) for mu in _DIFFUSE_COSINES)
    mu = math.cos(math.radians(scanner.reflection_light_angle))
    return ((1. / mu + outgoing, mu),)


def reflected_density(density, scanner, *, backed, support=None):
    """A film records one pass. A print already records its support and both passes."""
    paths = reflection_paths(scanner)
    density = np.asarray(density, np.float32)
    if paths == ((2., 1.),):
        return density * 2 if backed else density
    if not backed and support is None:
        # Without separate layers the record is a diffuse reflectance.
        return density - np.float32(math.log10(sum(weight for _, weight in paths)))
    if backed:
        coating, base = density, 0.
    else:
        from .optical_relay import support_density
        base = support_density(support)
        coating = np.maximum(density - base, 0.) * .5
    if len(paths) == 1:
        length, weight = paths[0]
        return coating * length + base - np.float32(math.log10(weight))
    # Add linear light in the log domain so high densities do not underflow.
    a, b = (length for length, _ in paths)
    scale = math.log(10.)
    return base + coating * a + (math.log(2.) - np.logaddexp(0., coating * ((a-b) * scale))) / scale


def backed_return(transmission, scanner):
    """White backing for a body whose observer returns linear transmission."""
    paths = reflection_paths(scanner)
    return sum(np.power(transmission, length) * weight for length, weight in paths)


def surface_return(scanner, observe, *, illuminant=(1., 1., 1.), projects_light=True):
    """Sum a surface's directional observations at one fixed sensor angle.

    Plate and silver observers already project light onto the surface. Sheet
    observers accept incident irradiance and separately evaluate their gloss.
    """
    from .scanner import reflection_view
    view = reflection_view(scanner, illuminant=illuminant)
    if scanner.reflection_lighting == "directional":
        result = observe(view)
        if not projects_light:
            result *= view.light_direction[2]
        return result
    total = None
    for mu in _DIFFUSE_COSINES:
        radius = math.sqrt(1. - mu * mu)
        for i in range(8):
            azimuth = i * math.pi / 4
            direction = (radius * math.cos(azimuth), radius * math.sin(azimuth), mu)
            sample = observe(replace(view, light_direction=direction))
            sample *= 1. / (16 * mu if projects_light else 16)
            if total is None:
                total = sample
            else:
                total += sample
    return total
