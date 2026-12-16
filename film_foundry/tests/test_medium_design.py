"""Small controls for artwork on photographic media."""
from dataclasses import replace

import numpy as np
import pytest

from film_foundry.app import material_families
from film_foundry.app.material_lab_session import FAMILIES, MaterialLabSession
from film_foundry.contracts.roll_coating import ARTWORK, artwork_shape, imprint
from film_foundry.core.engine import expose_linear_to_latent
from film_foundry.core.material_preparation import prepare_exposure
from film_foundry.tests.test_roll_coating import stock


def design(layer="base"):
    tile = imprint(2, 2, bytes([255, 0, 0, 255, 0, 200, 180, 255, 50, 80, 20, 200, 0, 0, 0, 0]), layer=layer)
    tile.update(pitch_mm=[20., 20.], strength=.8)
    patch = dict(artwork_shape(), dose=.14, dye_cmy=[.05, .15, .08])
    return dict(model=ARTWORK, repeat_mm=0., stripe=None, shapes=[patch], imprint=tile)


@pytest.mark.parametrize("kind", FAMILIES)
def test_registered_medium_design(kind, tmp_path):
    session = MaterialLabSession(kind)
    image = np.full((16,24,3), .12, np.float32)
    session.image = image
    pattern = design()
    pattern["shapes"].append(dict(artwork_shape("rectangle"), reserve=1.))
    session.run_standard(dict(artwork=pattern, material_long_edge_mm=36.), seed=7)
    pattern["shapes"][0]["dose"] = 1.
    assert session.state.material.artwork["shapes"][0]["dose"] == .14
    pools = session.state.fields
    stock_field = {"peel":"image_capacity", "integral":"image_capacity", "plate":"sensitized_silver"}.get(kind,"coating")
    assert pools[stock_field][8, 12] == 0. and pools[stock_field][0, 0] > 0.
    if kind in ("peel", "integral"):
        assert not pools["received"][8, 12].any()
    with pytest.raises(TypeError):
        session.state.material.artwork["shapes"][0]["dose"] = .2
    path = tmp_path/(kind+".ffmaterial.npz")
    session.save_products(path, precision="full")
    restored = material_families.load(path)
    for original, body in zip(session.group.bodies, restored.bodies):
        assert not body.print_throughput_rgb.flags.writeable and body.print_throughput_rgb.min() < .99
        np.testing.assert_array_equal(body.print_throughput_rgb, original.print_throughput_rgb)
        np.testing.assert_allclose(material_families.observe(body, chunk_pixels=48, workers=1),
                                   material_families.observe(original), atol=2e-6)
    assert session.recipe()["material"]["artwork"]["imprint"]["layer"] == "base"
    assert np.all(image == .12)


def test_print_side_and_preflash():
    cfg = stock()
    image = np.full((24,36,3), .1, np.float32)
    pattern = design()
    pattern["shapes"] = []
    def latent(side, artwork, gate="135"):
        cfg.film = replace(cfg.film, halide_pattern=artwork)
        cfg.film_border = replace(cfg.film_border, format_key=gate)
        cfg.exposure = replace(cfg.exposure, film_side=side)
        return expose_linear_to_latent(image, cfg, np.random.default_rng(3))
    np.testing.assert_array_equal(latent("emulsion", None).developability, latent("emulsion", pattern).developability)
    assert np.any(latent("base", None).developability != latent("base", pattern).developability)
    assert latent("emulsion", pattern, "6x7").roll_window.gate == "6x7"
    paper = FAMILIES["paper"][1]
    def receive(layer):
        stamp = dict(pattern["imprint"], layer=layer)
        return prepare_exposure(image, paper(artwork=dict(pattern, imprint=stamp), material_long_edge_mm=36.))
    np.testing.assert_array_equal(receive("base"), image)
    assert receive("dye").min() < .1 < receive("flash").max()


def test_uncoated_film_is_clear_support(tmp_path):
    from film_foundry.core.base_optics import base_and_mask_density
    from film_foundry.core.engine import develop_negative_from_latent
    from film_foundry.core.latent_io import (latent_identity_from_film, load_exposed_latent,
                                             save_exposed_latent, unexposed_latent_like)
    cfg = stock()
    stamp = imprint(1, 1, bytes([0, 0, 0, 255]), layer="reserve")
    stamp["size_mm"] = [10., 8.]
    pattern = dict(model=ARTWORK, repeat_mm=0., shapes=[], stripe=None, imprint=stamp)
    cfg.film = replace(cfg.film, halide_pattern=pattern)
    img = np.full((24, 36, 3), .4, np.float32)
    state = expose_linear_to_latent(img, cfg, np.random.default_rng(6))
    assert np.count_nonzero(state.emulsion_coverage == 0.) == 80
    assert not state.halide[8:16, 13:23].any()
    path = tmp_path/"reserve.darkroom_latent.npz"
    save_exposed_latent(path, state, identity=latent_identity_from_film(cfg.film))
    restored, _ = load_exposed_latent(path)
    np.testing.assert_array_equal(restored.emulsion_coverage, state.emulsion_coverage)
    from film_foundry.core.material_latent_grid import MaterialLatentSource
    grid, _ = MaterialLatentSource(cfg.film, exposed_latent=restored).working_state(18)
    assert grid.emulsion_coverage.shape == (12, 18)
    assert grid.emulsion_coverage[6, 9] == 0.
    blank = unexposed_latent_like(restored, frame_index=2)
    assert blank.emulsion_coverage.min() == 1. and blank.halide.min() > 0.
    medium = develop_negative_from_latent(restored, cfg, np.random.default_rng(6))
    support, _ = base_and_mask_density(cfg.film)
    od = medium.optical_density_rgb
    np.testing.assert_allclose(od[8:16, 13:23], np.broadcast_to(support, (8,10,3)), atol=1e-6)
    assert od[0, 0].mean() > od[12, 18].mean()
    from film_foundry.core.engine import develop_negative
    cfg.processing.material_tile_threshold_megapixels = .00001
    cfg.processing.material_tile_rows = 7
    tiled = develop_negative(img, cfg, np.random.default_rng(6))
    np.testing.assert_allclose(tiled.optical_density_rgb[8:16, 13:23], od[8:16, 13:23], atol=1e-6)
