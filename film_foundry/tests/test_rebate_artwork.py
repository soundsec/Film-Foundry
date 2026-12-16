"""Stock printing survives emulsion damage, while punched holes remove the stock."""
from dataclasses import replace

import numpy as np

from film_foundry.contracts.roll_coating import ARTWORK, artwork_shape
from film_foundry.core.engine import develop_negative
from film_foundry.core.film_border import resolve_film_border_layout
from film_foundry.core.formed_film_border import _strip_masks
from film_foundry.tests.test_formed_film_border import source
from film_foundry.tests.test_spectral_optics import config


def test_printed_support_survives_etch_and_wear_but_not_perforations():
    # A print confined to the top rebate makes swapped edges visible on vertical transport.
    colour = [.12, .21, .32]
    shape = dict(artwork_shape("rectangle"), center_mm=[19., -8.], size_mm=[36., 16.],
                 base_cmy=colour)
    for vertical in (False, True):
        cfg = config()
        image = np.rot90(source(), -1) if vertical else source()
        cfg.film_border = replace(cfg.film_border, enabled=True, formation_mode="native",
                                  stock_label="FOUNDRY", factory_mark_type="hard" if vertical else "laser_etched",
                                  sprocket_wear=1. if vertical else 0.)
        layout = resolve_film_border_layout(cfg.film_border, image.shape, strip_coordinates=True)
        _, holes = _strip_masks(cfg.film_border, layout, "FOUNDRY")
        rows = len(holes)//2
        plain = develop_negative(image, cfg, np.random.default_rng(17))
        cfg.film.halide_pattern = dict(model=ARTWORK, repeat_mm=0., stripe=None, shapes=[shape])
        printed = develop_negative(image, cfg, np.random.default_rng(17))

        def strip(array):
            return np.rot90(array) if vertical else array

        spectrum = printed.spectral_medium
        solid, air = holes[:rows] == 0., holes[:rows] == 1.
        coverage = strip(spectrum.emulsion_coverage)[:rows]
        assert air.any() and np.any(solid & (coverage < 1.))
        delta = strip(printed.optical_density_rgb - plain.optical_density_rgb)
        expected = np.broadcast_to(colour, delta[:rows][solid].shape)
        np.testing.assert_allclose(delta[:rows][solid], expected, atol=2e-6)
        np.testing.assert_allclose(delta[rows:], 0., atol=2e-6)
        surface = strip(spectrum.post_process_density_rgb)
        control = plain.spectral_medium.post_process_density_rgb
        print_density = surface if control is None else surface - strip(control)
        np.testing.assert_allclose(print_density[:rows][solid], expected, atol=2e-6)
        for field in (printed.optical_density_rgb, spectrum.component_amounts, spectrum.post_process_density_rgb):
            assert not strip(field)[:rows][air].any()
