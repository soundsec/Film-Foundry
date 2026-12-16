"""Small physical limits and acquisition smoke checks for optional film optics."""
from dataclasses import replace
import json
from pathlib import Path

import numpy as np
import pytest

from film_foundry.app.workflow import observe_medium_file
from film_foundry.core.engine import develop_negative, scan_medium_direct, scan_medium_output
from film_foundry.core.medium_export import save_developed_medium_at_path
from film_foundry.core.scan_slab import MODEL, TRANSMISSION, REFLECTION, ray_powers, slab_for
from film_foundry.core.sidecar import scanner_raw_base_reference
from film_foundry.model.config import DarkroomConfig, ScannerConfig
from film_foundry.tests.test_spectral_optics import config as spectral_config, image


def test_slab_power_apertures_and_feedback():
    density = np.array([0., .1, 1., 3.])
    for angle in (0., 60., 80.):
        t, r, a = ray_powers(density, 1.5, angle)
        assert np.min([t, r, a]) >= 0.
        np.testing.assert_allclose(t+r+a, 1., atol=1e-14, rtol=0.)
    slab = slab_for(ScannerConfig(film_optics=MODEL), reflected=False)
    assert slab.throughput(0.) == pytest.approx(12/13)
    mixed = slab.through_apertures(np.zeros((1, 2, 3)), np.array([[0., 1.]]), spectral=False)
    np.testing.assert_allclose(mixed[0,:,0], [12/13, 1.])
    np.testing.assert_allclose(replace(slab, index=1.).throughput(density), 10.**-density)
    backed = replace(slab, backing=1., incident_deg=60.)
    np.testing.assert_allclose(replace(backed, index=1.).throughput(density), .5 * 10.**(-3*density))
    np.testing.assert_array_equal(replace(backed, backing=0.).throughput(density), np.zeros_like(density))
    # Lossless sheet + white card under uniform radiance: external mirror
    # reflection and diffuse return together must recover unit radiance.
    diffuse = replace(backed, incident_deg=None, view_deg=35.)
    assert diffuse.throughput(0.) + ray_powers(0., 1.5, 35.)[1] == pytest.approx(1., abs=1e-13)


def test_backing_quadrature_and_optional_lookup():
    from film_foundry.core.execution_topology import execution_topology
    d = np.array([0., 1e-8, .0312, .35, .73, 1.1, 2.81, 8., 16., 18.])
    slab = slab_for(ScannerConfig(film_optics=MODEL, reflection_light_angle=18.), reflected=True)
    for incident in (18., None):
        full = replace(slab, incident_deg=incident)
        fast = replace(full, fast=True)
        with execution_topology('reference'):
            ref = full.throughput(d)
        np.testing.assert_allclose(full.throughput(d), ref, rtol=2e-14, atol=0.)
        np.testing.assert_allclose(fast.throughput(d), ref, atol=1e-7, rtol=0.)
        assert fast.throughput(18.) == ref[-1]
        np.testing.assert_array_equal(replace(fast, backing=0.).throughput(d), 0.)
    with pytest.raises(ValueError):
        replace(slab, backing=0.).throughput(-.1)


def test_fast_reflection_retains_rig_relief_and_rgb_endpoints():
    from film_foundry.core.scan_slab import FAST_MODEL
    from film_foundry.core.reflection_rig import lamp
    cfg = DarkroomConfig(enable_grain=False, enable_halation=False, enable_mtf=False)
    cfg.chemistry.form_emulsion_geometry = True
    medium = develop_negative(image(), cfg)
    cfg.processing.scan_tile_threshold_megapixels = .00001
    cfg.processing.scan_tile_rows = 5
    cfg.scanner = replace(cfg.scanner, capture_geometry="reflection", emulsion_relief=True,
                          film_optics=MODEL, scan_fixed_range=((.01, .02, .03), (.88, .89, .90)))
    for lighting in ("directional", "free"):
        cfg.scanner.reflection_lighting = lighting
        cfg.scanner.reflection_lights = [lamp()] if lighting == "free" else []
        cfg.scanner.film_optics = MODEL
        full = scan_medium_output(medium, cfg)
        cfg.scanner.film_optics = FAST_MODEL
        fast = scan_medium_output(medium, cfg)
        record = fast.metadata["scanner_light_exposure"]
        assert record["film_optics"]["model"] == FAST_MODEL
        assert record["film_optics"]["hemisphere_lookup"]["outside"] == "direct_quadrature"
        assert record["emulsion_relief"]["height_source"] == "developed_geometry"
        np.testing.assert_allclose(fast.output_srgb, full.output_srgb, atol=3e-6, rtol=0.)


def test_slab_archives_and_tiled_scan(tmp_path):
    cfg = DarkroomConfig(enable_grain=False, enable_halation=False, enable_mtf=False)
    medium = develop_negative(image(), cfg)
    saved = medium.optical_density_rgb.copy()
    cfg.scanner.film_optics = MODEL
    cfg.scanner.slab_backing_reflectance = .82
    cfg.scanner.transmission_cone_deg = 28.
    cfg.scanner.reflection_light_angle = 45.
    cfg.scanner.scan_normalize = False
    cfg.processing.scan_tile_threshold_megapixels = .00001
    cfg.processing.scan_tile_rows = 5
    cfg.save_sidecar = cfg.output.save_scanner_raw = True
    cfg.output.watermark_scanner_raw_border = cfg.output.export_layer_pack = False
    for geometry, model in (("transmission", TRANSMISSION), ("reflection", REFLECTION)):
        cfg.scanner.capture_geometry = geometry
        direct = scan_medium_direct(medium, cfg, "auto")
        tiled = scan_medium_output(medium, cfg)
        np.testing.assert_allclose(tiled.output_srgb, direct.output_srgb, atol=1e-6)
        assert tiled.metadata["capture_model"] == model
        path = tmp_path / (geometry + ".npz")
        files = save_developed_medium_at_path(tmp_path / "source.png", path, medium, cfg)
        side = json.loads(Path(files["scanner_raw_sidecar"]).read_text(encoding="utf8"))
        assert side["capture_model"] == model
        assert side["scanner_light_exposure"]["film_optics"]["integration"] == "effective_rgb"
        anchor = side.pop("clear_base_reference_rgb")
        np.testing.assert_allclose(anchor, scanner_raw_base_reference(side), atol=1e-6)
        raw, *_ = observe_medium_file(Path(files["scanner_raw_path"]), cfg, retain_stages=True)
        np.testing.assert_allclose(raw.scanner_raw, direct.scanner_raw, atol=2e-5)
        assert raw.metadata["capture_model"] == model
    np.testing.assert_array_equal(medium.optical_density_rgb, saved)


def test_slab_punched_film_uses_open_gate_in_raw_and_tiles():
    from film_foundry.tests.test_formed_film_border import recipe, source
    cfg = recipe()
    medium = develop_negative(source(), cfg)
    holes = np.all(medium.optical_density_rgb == 0., axis=-1)
    assert np.any(holes)
    cfg.scanner.film_optics = MODEL
    cfg.scanner.include_clear_base_border = False
    cfg.scanner.slab_backing_reflectance = .8
    cfg.scanner.reflection_light_angle = 60.
    cfg.scanner.reflection_light_ev = cfg.scanner.transmission_light_ev = 0.
    cfg.scanner.reflection_light_temperature_k = cfg.scanner.transmission_light_temperature_k = 5500.
    cfg.processing.scan_tile_threshold_megapixels = .00001
    cfg.processing.scan_tile_rows = 5
    for geometry, expected in (("transmission", 1.), ("reflection", .4)):
        cfg.scanner.capture_geometry = geometry
        direct = scan_medium_direct(medium, cfg, "auto")
        np.testing.assert_allclose(direct.negative_linear[..., 0][holes], expected, atol=1e-6)
        np.testing.assert_allclose(scan_medium_output(medium, cfg).output_srgb, direct.output_srgb, atol=2e-6)


def test_slab_integrates_spectra_before_rgb():
    cfg = spectral_config()
    medium = develop_negative(image(), cfg)
    cfg.scanner.film_optics = MODEL
    state = medium.spectral_medium
    observer = cfg.scanner.spectral_observation_profile
    wave = np.asarray(observer.wavelengths_nm)
    d = np.einsum('...k,kn->...n', state.component_amounts.astype(np.float64), state.profile.component_absorbance)
    source = np.asarray(observer.response_rgb) * observer.illuminant
    def integrate(v):
        return np.sum((v[..., :-1]+v[..., 1:]) * np.diff(wave) * .5, axis=-1)
    # Independent normal-incidence solution with Fresnel power R = 0.04.
    t = 10. ** -d
    power = .96**2 * t / (1. - (.04*t)**2)
    expected = np.stack([integrate(power*row)/integrate(row) for row in source], axis=-1)
    result = scan_medium_direct(medium, cfg, "auto")
    np.testing.assert_allclose(result.negative_linear, expected, rtol=2e-6)
    cfg.scanner.capture_geometry = "reflection"
    cfg.scanner.reflection_lighting = "diffuse"
    cfg.processing.scan_tile_threshold_megapixels = .00001
    cfg.processing.scan_tile_rows = 5
    ref = scan_medium_direct(medium, cfg, "auto")
    assert ref.metadata["scanner_light_exposure"]["film_optics"]["integration"] == "per_wavelength"
    np.testing.assert_allclose(ref.output_srgb, scan_medium_output(medium, cfg).output_srgb, atol=1e-6)
