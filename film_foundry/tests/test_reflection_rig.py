"""Small physical controls for placed reflection lights and archived surface geometry."""
from dataclasses import replace

import numpy as np
import pytest

from film_foundry.app.film_observation import FilmViewingSettings, load_observable_medium, observe
from film_foundry.app.selection_preview import SelectionPreviewSession
from film_foundry.app.workflow import film_preset_record
from film_foundry.core.color import linear_to_srgb
from film_foundry.core.engine import develop_negative, scan_medium_direct, scan_medium_output
from film_foundry.core.medium_export import save_developed_medium_at_path
from film_foundry.core.reflection_rig import lamp, lights, scan_return
from film_foundry.core.scan_slab import MODEL
from film_foundry.model.config import ScannerConfig
from film_foundry.tests.test_spectral_optics import config as spectral_config, image


def test_axial_distance_power_and_rotating_strip():
    scanner = ScannerConfig(capture_geometry="reflection", reflection_lighting="free",
                            reflection_light_temperature_k=5500.)
    def power(*sources):
        scanner.reflection_lights = list(sources)
        return scan_return(np.zeros((21, 21, 3), np.float32), scanner, backed=True)
    point = lamp()
    near = power(point)
    far = power(dict(point, z_mm=72.))
    np.testing.assert_allclose(near[10, 10], 4.*far[10, 10], rtol=1e-6)
    strip = lamp("strip")
    horizontal = power(strip)
    assert horizontal[10, 3, 0] > horizontal[3, 10, 0]
    np.testing.assert_allclose(power(dict(strip, angle_deg=90.)), horizontal.transpose(1, 0, 2), atol=1e-6)
    np.testing.assert_allclose(power(point, strip), near+horizontal, atol=1e-6)
    np.testing.assert_allclose(power(dict(strip, order=32)), horizontal, atol=2e-6)
    np.testing.assert_array_equal(power(point, dict(strip, enabled=False)), near)
    with pytest.raises(ValueError):
        lights([dict(point, z_mm=0.)])


def test_dry_archive_and_mixed_lamps(tmp_path):
    cfg = SelectionPreviewSession().film_config(film_preset_record("kodachrome_64_like"))
    pixels = np.linspace(.02, .98, 32*48*3, dtype=np.float32).reshape(32,48,3)
    def form():
        return develop_negative(pixels, cfg, np.random.default_rng(7))
    original = form()
    cfg.chemistry.form_emulsion_geometry = True
    dry = form()
    cfg.processing.material_tile_threshold_megapixels = .00001
    cfg.processing.material_tile_rows = 7
    tiled = form()
    np.testing.assert_allclose(dry.emulsion_geometry, tiled.emulsion_geometry, atol=2e-6)
    np.testing.assert_array_equal(original.optical_density_rgb, dry.optical_density_rgb)
    assert original.emulsion_geometry is None and np.ptp(dry.emulsion_geometry[..., 0]) > 0.
    cfg.chemistry.emulsion_dry_s = 0.
    assert form().emulsion_geometry[..., 0].mean() > dry.emulsion_geometry[..., 0].mean()
    cfg.chemistry.emulsion_dry_s = 600.
    cfg.output.save_scanner_raw = cfg.output.export_layer_pack = False
    path = tmp_path/"slide.npz"
    save_developed_medium_at_path(tmp_path/"source.png", path, dry, cfg)
    medium = load_observable_medium(path)
    np.testing.assert_array_equal(dry.emulsion_geometry, medium.emulsion_geometry)
    assert not medium.emulsion_geometry.flags.writeable
    sources = [dict(lamp(), x_mm=-8., temperature_k=3100.), dict(lamp("strip"), angle_deg=54., temperature_k=8400.)]
    view = FilmViewingSettings(mode="reflection", lights=sources, background=0.)
    cfg.scanner = ScannerConfig(film_optics=MODEL, slab_backing_reflectance=0., emulsion_relief=True,
                                capture_geometry="reflection", reflection_lighting="free", reflection_lights=sources,
                                reflection_light_ev=0., scan_normalize=False)
    cfg.processing.scan_tile_threshold_megapixels = .00001
    cfg.processing.scan_tile_rows = 5
    direct = scan_medium_direct(medium, cfg, "auto")
    np.testing.assert_allclose(observe(medium, view), linear_to_srgb(direct.negative_linear), atol=2e-6)
    np.testing.assert_allclose(scan_medium_output(medium, cfg).output_srgb, direct.output_srgb, atol=2e-6)
    cfg.scanner.capture_geometry = "transmission"
    unlit = scan_medium_output(medium, cfg)
    cfg.scanner.reflection_lights = [dict(lamp(), ev=10.)]
    np.testing.assert_array_equal(unlit.output_srgb, scan_medium_output(medium, cfg).output_srgb)


def test_spectral_placed_light_uses_observer_spectrum_and_global_rows():
    cfg = spectral_config()
    medium = develop_negative(image(), cfg)
    cfg.scanner = replace(cfg.scanner, capture_geometry="reflection", reflection_lighting="free",
                          reflection_lights=[dict(lamp(), x_mm=-6., temperature_k=3000.)],
                          film_optics=MODEL, slab_backing_reflectance=.6)
    cfg.processing.scan_tile_threshold_megapixels = .00001
    cfg.processing.scan_tile_rows = 5
    direct = scan_medium_direct(medium, cfg, "auto")
    assert direct.metadata["scanner_light_exposure"]["rig"]["spectrum"] == "observation_profile"
    cfg.scanner.reflection_lights[0]["temperature_k"] = 9000.
    np.testing.assert_allclose(scan_medium_output(medium, cfg).output_srgb, direct.output_srgb, atol=2e-6)


def test_punched_film_keeps_spatial_illumination_at_openings():
    from film_foundry.tests.test_formed_film_border import recipe, source
    cfg = recipe()
    cfg.chemistry.form_emulsion_geometry = True
    medium = develop_negative(source(), cfg)
    holes = np.all(medium.optical_density_rgb == 0., axis=-1)
    assert holes.any() and medium.emulsion_geometry.shape[:2] == holes.shape
    cfg.scanner = replace(cfg.scanner, capture_geometry="reflection", reflection_lighting="free",
                          reflection_lights=[dict(lamp(), x_mm=14.)], reflection_light_ev=-1.,
                          reflection_light_temperature_k=5500., include_clear_base_border=False)
    for model in ("effective", MODEL):
        cfg.scanner.film_optics = model
        cfg.scanner.emulsion_relief = model == MODEL
        raw = scan_medium_direct(medium, cfg, "auto").negative_linear
        assert np.ptp(raw[..., 0][holes]) > .01
        if model == "effective":
            expected = raw[holes]
        else:
            np.testing.assert_allclose(raw[holes], expected, atol=1e-6)
