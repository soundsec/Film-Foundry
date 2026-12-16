"""Per-emulsion stock ratios follow the physical strip and the archived latent."""
from dataclasses import replace

import numpy as np
import pytest

from film_foundry.contracts.coating_stack import example_stack
from film_foundry.contracts.roll_coating import ARTWORK, artwork_shape, sheet_artwork, validate_layer_stock
from film_foundry.core.engine import develop_negative_from_latent, expose_linear_to_latent
from film_foundry.core.latent_io import (
    latent_identity_from_film, load_exposed_latent, save_exposed_latent, unexposed_latent_like,
)
from film_foundry.model.config import DarkroomConfig


def test_named_layer_stock_is_local_and_survives_freezing(tmp_path):
    cfg = DarkroomConfig(enable_mtf=False, enable_halation=False, enable_grain=False)
    cfg.processing.layered_response = False
    stack = example_stack()
    fast = " B fast "
    stack["layers"][0]["id"] = fast

    def band(x, width, **values):
        return dict(artwork_shape("rectangle"), center_mm=[x, 12.], size_mm=[width, 24.], **values)

    pattern = dict(model=ARTWORK, stripe=None, repeat_mm=0., shapes=[
        band(19., 36., silver=.8, coupler_cmy=[1., 1., .5]),
        band(13., 24., layer_stock={fast: dict(silver=0., coupler=.25),
                                    "B-slow": dict(silver=.5, coupler=1.)}),
        band(19., 12., layer_stock={fast: dict(silver=.5, coupler=1.)}),
        band(34., 6., reserve=1.),
    ])
    cfg.film = replace(cfg.film, coating_stack=stack, halide_pattern=pattern, base_density_role="support_only")
    assert cfg.formation_film().ordered_coatings
    with pytest.raises(ValueError, match="单张"):
        sheet_artwork(pattern)
    with pytest.raises(ValueError, match="yellow-filter"):
        validate_layer_stock(dict(pattern, shapes=[band(19., 36., layer_stock={
            "yellow-filter": dict(silver=.2, coupler=1.)})]), cfg.film)
    with pytest.raises(ValueError, match="分层潜影"):
        cfg.formation_film(frozen_mode="reduced")

    cfg.film.coating_stack["layers"][0]["masking_coupler"] = dict(fraction=1., density_rgb=[1., 1., 1.])
    state = expose_linear_to_latent(np.full((24, 36, 3), .2, np.float32), cfg)
    samples = np.s_[12, [3, 15, 27, 33], :3]
    np.testing.assert_allclose(state.halide[samples], [
        [0., .24, .32], [.16, .24, .32], [.32, .48, .32], [0., 0., 0.]])
    np.testing.assert_allclose(state.coupler[samples], [
        [.05, .3, .4], [.2, .3, .4], [.2, .3, .4], [0., 0., 0.]])
    np.testing.assert_array_equal(state.emulsion_coverage[12, [3, 15, 27, 33]], [1., 1., 1., 0.])
    # Less colored coupler in the fast layer admits more light to the slow layer below.
    assert state.developability[12, 3, 1] > state.developability[12, 15, 1]
    path = save_exposed_latent(tmp_path / "layer.darkroom_latent.npz", state,
                               identity=latent_identity_from_film(cfg.film))
    frozen, metadata = load_exposed_latent(path)
    assert metadata["coating_ids"][0] == fast
    blank = unexposed_latent_like(frozen, frame_index=1)
    for name in ("halide", "coupler"):
        np.testing.assert_array_equal(getattr(frozen, name), getattr(state, name))
        np.testing.assert_array_equal(getattr(blank, name), getattr(state, name))
    next_slot = unexposed_latent_like(frozen, frame_index=2)
    np.testing.assert_allclose(next_slot.halide[12, 3, :3], [.4, .6, .4])
    medium = develop_negative_from_latent(frozen, cfg)
    assert np.isfinite(medium.optical_density_rgb).all()
