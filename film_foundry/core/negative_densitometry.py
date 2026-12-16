"""Reference measurements on the finished transmissive negative, in RGB optical density."""
import numpy as np


def _blank(value):
    density = np.asarray(value, dtype=np.float64)
    if density.shape != (3,) or not np.isfinite(density).all() or np.any(density < 0):
        raise ValueError("Expected three finite, nonnegative blank densities")
    return density


def print_filter_density(blank_density_rgb):
    """Least additive RGB filtration that makes a blank transmit equally under white light."""
    blank = _blank(blank_density_rgb)
    return tuple(float(value) for value in blank.max() - blank)


def negative_wedge_positive(optical_density_rgb, blank_density_rgb, exposure, wedge_density_rgb,
                            *, sample_blank_density_rgb=None):
    """Return per-channel neutral-equivalent linear exposure and out-of-range pixel counts.

    Wedge and image are absolute densities in the same observation system. A separately
    measured image blank can account for a uniform change of support density.
    """
    blank = _blank(blank_density_rgb)
    sample_blank = blank if sample_blank_density_rgb is None else _blank(sample_blank_density_rgb)
    levels = np.asarray(exposure, dtype=np.float64)
    readings = np.asarray(wedge_density_rgb, dtype=np.float64)
    if (levels.ndim != 1 or levels.size < 2 or not np.isfinite(levels).all()
            or levels[0] <= 0 or np.any(np.diff(levels) <= 0)):
        raise ValueError("Supply increasing positive linear wedge exposures")
    if readings.shape != (levels.size, 3) or not np.isfinite(readings).all():
        raise ValueError("Each exposure requires one absolute RGB density reading")
    relative = readings - blank
    if np.any(relative[0] <= 0) or np.any(np.diff(relative, axis=0) <= 0):
        raise ValueError("Use the strictly rising part of the wedge above blank in every channel")
    density = np.asarray(optical_density_rgb)
    if density.ndim < 1 or density.shape[-1] != 3 or not np.isfinite(density).all():
        raise ValueError("Expected finite RGB optical densities")
    log_levels = np.log10(levels)
    positive = np.empty(density.shape, dtype=np.float32)
    below, above = [], []
    for index in range(3):
        delta = density[..., index].astype(np.float64) - sample_blank[index]
        axis = relative[:, index]
        below.append(int(np.count_nonzero(delta < 0)))
        above.append(int(np.count_nonzero(delta > axis[-1])))
        # The blank has zero exposure and hence no finite log H. Join it to the first
        # measured patch in linear exposure, then interpolate the measured D–log H curve.
        positive[..., index] = np.where(
            delta < axis[0], levels[0] * np.clip(delta / axis[0], 0., 1.),
            10. ** np.interp(delta, axis, log_levels))
    return positive, {"below_blank_rgb": below, "above_wedge_rgb": above}
