"""Equal-area aperture readings under uniform illumination."""
import numpy as np


def aperture_density(relative_flux, *, minimum_flux=0.):
    """Measure a rectangular patch of linear transmission or reflection."""
    mean_flux = np.mean(relative_flux, axis=(0, 1), dtype=np.float64)
    with np.errstate(divide="ignore"):
        return -np.log10(np.maximum(mean_flux, minimum_flux))


def aperture_density_from_density(density):
    """Integrate a finite density master without underflow on dense patches."""
    density = np.asarray(density, dtype=np.float64)
    clear = density.min(axis=(0, 1))
    return clear + aperture_density(10. ** (clear - density))
