"""Invert three dye records and a measured, piecewise-linear exposure response."""
from itertools import permutations

import numpy as np

from .negative_densitometry import _blank, negative_wedge_positive


# Measurement order matches the controlled incident patches.
PATCHES = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 1, 1],
                    [1, 0, 1], [1, 1, 0], [1, 1, 1]], dtype=float)


def _tables(absorption, responses):
    absorption, responses = np.asarray(absorption, float), np.asarray(responses, float)
    if (absorption.shape != (3, 3) or responses.shape != (7, 3)
            or not all(np.isfinite(x).all() and (x >= 0).all() for x in (absorption, responses))
            or np.any(responses[-1] <= 0) or np.linalg.matrix_rank(absorption) < 3):
        raise ValueError("Need independent dye absorption columns and seven nonnegative RGB patch responses")
    response = responses / responses[-1]
    sectors, edges = [], {}
    orientations = []
    for high, mid, low in permutations(range(3)):
        # For R >= G >= B, RGB = (R-G)R + (G-B)Y + B*white. Likewise in other sectors.
        ix = [high, 3+low, 6]
        rays, rgb = response[ix], PATCHES[ix]
        if np.linalg.matrix_rank(rays) < 3:
            raise ValueError("Color calibration has indistinguishable exposures")
        orientations.append(np.linalg.slogdet(rays)[0] * np.linalg.slogdet(rgb)[0])
        sectors.append((np.linalg.inv(rays), rgb))
        # Only the outer face (smallest RGB component zero) can bound the gamut.
        for subset in ((high,), (3+low,), (high, 3+low)):
            if subset not in edges:
                boundary = response[list(subset)]
                edges[subset] = (np.linalg.pinv(boundary), boundary, PATCHES[list(subset)])
    if min(orientations) != max(orientations):
        raise ValueError("Exposure calibration folds over itself")
    return np.linalg.inv(absorption).T, sectors, tuple(edges.values())


def _scene_rgb(records, sectors, edges):
    flat = records.reshape(-1, 3)
    result = np.zeros_like(flat)
    pending = np.arange(len(flat))
    for inverse, rgb in sectors:
        coeff = flat[pending] @ inverse
        inside = np.all(coeff >= -32*np.finfo(float).eps, axis=1)
        result[pending[inside]] = np.maximum(coeff[inside], 0.) @ rgb
        pending = pending[~inside]
        if not len(pending):
            break
    # For a noisy reading outside the cone, find its nearest feasible face, edge or origin.
    if len(pending):
        target = flat[pending]
        best = np.sum(target**2, axis=1)
        for inverse, rays, rgb in edges:
            coeff = target @ inverse
            error = np.sum((coeff @ rays - target)**2, axis=1)
            use = np.all(coeff >= 0, axis=1) & (error < best)
            result[pending[use]] = coeff[use] @ rgb
            best[use] = error[use]
    return result.reshape(records.shape), len(pending)


def separated_negative_positive(density, blank, levels, wedge, absorption, responses, *, sample_blank=None):
    """Unmix net density, invert each record's neutral wedge, then unmix incident exposure."""
    inverse, sectors, edges = _tables(absorption, responses)
    blank = _blank(blank)
    floor = blank if sample_blank is None else _blank(sample_blank)
    wedge = np.asarray(wedge, float)
    if wedge.shape != (len(levels), 3):
        raise ValueError("Each wedge exposure needs three absolute density readings")
    record_wedge = (wedge - blank) @ inverse
    density = np.asarray(density)
    if density.ndim != 3 or density.shape[-1] != 3 or not all(density.shape):
        raise ValueError("Expected a nonempty HxWx3 density master")
    result = np.empty(density.shape, np.float32)
    low, high = np.zeros(3, int), np.zeros(3, int)
    outside = 0
    for start in range(0, len(density), 64):
        net = (density[start:start+64] - floor) @ inverse
        records, counts = negative_wedge_positive(net, (0, 0, 0), levels, record_wedge)
        result[start:start+64], count = _scene_rgb(records.astype(float), sectors, edges)
        low += counts['below_blank_rgb']
        high += counts['above_wedge_rgb']
        outside += count
    return result, dict(below_blank_records=low.tolist(), above_wedge_records=high.tolist(),
                        outside_exposure_gamut_pixels=outside)
