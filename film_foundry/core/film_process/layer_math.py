"""Exact short reductions over physical pools in interleaved images."""
import numpy as np

from ..execution_topology import reference_execution_enabled


def sum_layers(values, *, dtype=np.float32, keepdims=False):
    """Retain NumPy's left-to-right accumulation and explicit accumulator type."""
    if values.ndim < 2 or values.shape[-1] != 3 or values.dtype != np.float32 or reference_execution_enabled():
        return values.sum(axis=-1, dtype=dtype, keepdims=keepdims)
    total = np.add(values[..., 0], values[..., 1], dtype=dtype)
    np.add(total, values[..., 2], out=total)
    return total[..., None] if keepdims else total


def mean_layers(values, *, keepdims=False):
    if values.ndim < 2 or values.shape[-1] != 3 or values.dtype != np.float32 or reference_execution_enabled():
        return values.mean(axis=-1, keepdims=keepdims)
    total = sum_layers(values, keepdims=keepdims)
    total /= np.float32(3.)
    return total
