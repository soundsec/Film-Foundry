"""Exposure stencil, permanent front ink, substrate print and factory light on sheets."""
import numpy as np

from .computation_control import checkpoint
from .roll_coating import has_field, sample_field


def sheet_extent(shape, long_edge_mm):
    h, w = shape[:2]
    pitch = long_edge_mm/max(h, w)
    return w*pitch, h*pitch


def _blocks(material, shape):
    """The artwork reference centre (19, 12) coincides with the sheet centre."""
    h, w = shape[:2]
    pitch = material.material_long_edge_mm/max(h, w)
    u = 19.+(np.arange(w)[None, :]-(w-1)*.5)*pitch
    stride = max(1, min(256, 131072//w))
    for start in range(0, h, stride):
        checkpoint()
        rows = slice(start, min(h, start+stride))
        v = 12.+(np.arange(rows.start, rows.stop)[:, None]-(h-1)*.5)*pitch
        yield rows, u, v


def apply_reserve(material, stock):
    """Reduce the available coating at laydown. Leave substrate texture intact."""
    if not has_field(material.artwork, "reserve"):
        return stock
    result = np.empty_like(stock, dtype=np.float32)
    for rows, u, v in _blocks(material, stock.shape):
        result[rows] = stock[rows]*(1.-sample_field(u, v, material.artwork, "reserve"))
    return result


def prepare_exposure(image, material):
    """A sheet receives light before its family's own spectral or chemical response."""
    artwork = material.artwork
    if not artwork:
        return image
    stencil, ink, flash = (has_field(artwork, k) for k in ("silver", "dye", "flash"))
    if not (stencil or ink or flash):
        return image
    result = np.empty_like(image, dtype=np.float32)
    for rows, u, v in _blocks(material, image.shape):
        part = result[rows]
        part[:] = image[rows]
        if flash:
            part += sample_field(u, v, artwork, "flash", sheet=True)
        if ink:
            part *= np.power(10., -sample_field(u, v, artwork, "dye"))
        if stencil:
            part *= sample_field(u, v, artwork, "silver")[..., None]
    return result


def print_layer(material, shape, *, negative=False, side="whole"):
    """Freeze effective RGB throughput once at formation, independent of observation."""
    artwork = material.artwork
    if not artwork:
        return None
    base = side != "donor" and has_field(artwork, "base")
    coat = side != "receiver" and has_field(artwork, "dye")
    if not (base or coat):
        return None
    result = np.empty((*shape[:2], 3), np.float32)
    for rows, u, v in _blocks(material, shape):
        # The substrate field is effective return density. Front ink is crossed
        # on both legs of a reflection and once on a transmitting negative.
        density = sample_field(u, v, artwork, "base") if base else 0.
        if coat:
            density = density + (1. if negative else 2.)*sample_field(u, v, artwork, "dye")
        np.power(10., -density, out=result[rows])
    return result
