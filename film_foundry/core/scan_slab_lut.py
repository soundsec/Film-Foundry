"""Optional lookup for the two angle integrals of a backed film.

Only the angle integrals are tabulated. Directional legs, microfacets,
aperture mixing and the card's geometric series remain per sample.
"""
from functools import lru_cache
from threading import Lock

import numpy as np

from .scan_slab import _hemisphere_reference


_SCALE = 4096
_LAST = 4 * _SCALE
_LIMIT = (_LAST / _SCALE)**2
_build_lock = Lock()


def table_record():
    return dict(grid="quadratic_density_v1", samples=_LAST+1, maximum_density=_LIMIT,
                interpolation="linear_in_density", outside="direct_quadrature")


@lru_cache(maxsize=12)
def _table(index, order):
    # Concentrate samples near clear film where grazing rays change fastest.
    d = np.square(np.arange(_LAST+1, dtype=np.float64) / _SCALE)
    feedback, incoming = _hemisphere_reference(d, index, order, True)
    for a in (feedback, incoming):
        a.setflags(write=False)
    return feedback, incoming


def evaluate(d, index, order, diffuse):
    """Interpolate flux, with full quadrature beyond the table domain."""
    # Parallel scan rows often hit the very first lookup at the same time.
    with _build_lock:
        feedback, incoming = _table(index, order)
    d = np.asarray(d, dtype=np.float64)
    outside = d > _LIMIT
    bounded = np.minimum(d, _LIMIT)
    left = np.minimum((np.sqrt(bounded)*_SCALE).astype(np.intp), _LAST-1)
    right = left + 1
    # d_i = i² / scale². Interpolate between d_i and d_(i+1), not sqrt(d).
    weight = (bounded*(_SCALE*_SCALE) - left*left) / (left+right)

    def interpolate(values):
        low = values[left]
        return low + weight * (values[right] - low)

    r = interpolate(feedback)
    t = interpolate(incoming) if diffuse else None
    if np.any(outside):
        if d.ndim == 0:
            return _hemisphere_reference(d, index, order, diffuse)
        r_high, t_high = _hemisphere_reference(d[outside], index, order, diffuse)
        r[outside] = r_high
        if diffuse:
            t[outside] = t_high
    return r, t
