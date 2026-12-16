"""Relative photon dose on the three records of a color print receiver."""
from dataclasses import asdict, dataclass

import numpy as np

from film_foundry.contracts.spectral_optics import SpectralObservationProfile, _wave, _rows, _vector
from .spectral_optics import capture_spectral_medium


def blank_filter_spectrum(medium, rect):
    """Measure mean spectral transmission over an unexposed rectangle and flatten it by attenuation."""
    from .spectral_optics import SpectralMedium
    if medium is None:
        raise ValueError('A measured blank spectrum requires an archived spectral master')
    x, y, w, h = rect
    height, width = medium.component_amounts.shape[:2]
    if (any(type(v) is not int for v in rect) or min(x, y) < 0 or min(w, h) < 1
            or x+w > width or y+h > height):
        raise ValueError('Select an unexposed rectangle inside the film')
    region = np.s_[y:y+h, x:x+w]
    def crop(value):
        return None if value is None else value[region]
    sample = SpectralMedium(medium.profile, medium.component_amounts[region], medium.base_component_amounts,
                            crop(medium.post_process_density_rgb), emulsion_coverage=crop(medium.emulsion_coverage),
                            covered_density_rgb=crop(medium.covered_density_rgb))
    wave = medium.profile.wavelengths_nm
    bands = np.eye(len(wave))
    trans = np.empty(len(wave))
    for start in range(0, len(wave), 3):
        indices = np.minimum(np.arange(start, start+3), len(wave)-1)
        observer = SpectralObservationProfile('blank_band_measurement', wave, (1.,)*len(wave), bands[indices].tolist())
        read = capture_spectral_medium(sample, observer).mean(axis=(0, 1), dtype=float)
        trans[start:start+3] = read[:len(trans[start:start+3])]
    if np.any(trans <= 0):
        raise ValueError('A blocked wavelength prevents passive blank equalization on this grid')
    density = -np.log10(trans)
    return tuple(density.max() - density)


@dataclass(frozen=True)
class PrintSpectra:
    wavelengths_nm: tuple
    lamp_photons_per_nm: tuple
    filter_density: tuple
    paper_sensitivity_rgb: tuple

    def __post_init__(self):
        wave = _wave(self.wavelengths_nm)
        object.__setattr__(self, 'wavelengths_nm', wave)
        for name in ('lamp_photons_per_nm', 'filter_density'):
            object.__setattr__(self, name, _vector(getattr(self, name), len(wave), name))
        object.__setattr__(self, 'paper_sensitivity_rgb',
                           _rows(self.paper_sensitivity_rgb, 3, len(wave), 'paper_sensitivity_rgb'))

    def as_dict(self):
        return asdict(self)


def spectral_paper_irradiance(medium, spectra):
    """Integrate lamp × filter transmission × film transmission × receptor sensitivity."""
    if medium is None or medium.profile.wavelengths_nm != spectra.wavelengths_nm:
        raise ValueError('Print spectra require a film spectral master on the same wavelength grid')
    wave = spectra.wavelengths_nm
    lamp = np.asarray(spectra.lamp_photons_per_nm) * 10.**-np.asarray(spectra.filter_density)
    response = np.asarray(spectra.paper_sensitivity_rgb) * lamp
    gate = np.sum((response[:, 1:] + response[:, :-1]) * (.5*np.diff(wave)), axis=1)
    if not np.isfinite(gate).all() or np.any(gate > np.finfo(np.float32).max):
        raise ValueError('Paper exposure exceeds the supported range')
    # The shared transmission operator returns a fraction of open gate. Restore
    # the independent open-gate dose of each receptor, including zero light.
    response[gate == 0] = 1.
    observer = SpectralObservationProfile('print_receiver', wave, (1.,)*len(wave), response.tolist())
    relative = capture_spectral_medium(medium, observer)
    return relative * gate.astype(np.float32)
