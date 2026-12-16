"""Small native-strip path including a punched image and an intact opposite edge."""
from dataclasses import replace

import numpy as np

from film_foundry.app.preview_inputs import preview_latent, preview_medium
from film_foundry.contracts.coating_stack import example_stack
from film_foundry.contracts.edge_composition import reference_plates
from film_foundry.contracts.edge_design import reference_designs
from film_foundry.contracts.roll_coating import ARTWORK, artwork_shape
from film_foundry.core.engine import expose_image_to_latent, develop_negative_from_latent, scan_medium_output
from film_foundry.core.film_border import resolve_film_border_layout
from film_foundry.core.formed_film_border import image_gate_rows
from film_foundry.core.latent_io import load_exposed_latent, save_exposed_latent, latent_identity_from_film
from film_foundry.core.scan_perforations import aperture_fraction
from film_foundry.model.config import DarkroomConfig


def test_invasive_edge_freezes_geometry_without_punching_the_opposite_margin(tmp_path):
    cfg = DarkroomConfig(enable_mtf=False, enable_grain=False, enable_halation=False)
    plate = dict(reference_plates()[3], bottom=[])
    design = reference_designs()["invasive"]
    cfg.film_border = replace(cfg.film_border, enabled=True, formation_mode="native", edge_design=design,
                              factory_composition=plate, film_size_mm=(36.,24.), frame_data={"shutter":.008},
                              factory_mark_type="laser", sprocket_wear=.15, rebate_glow=.02)
    pattern = dict(model=ARTWORK, repeat_mm=0., stripe=None, shapes=[
        dict(artwork_shape(), layer_stock={"B-fast":{"silver":.6, "coupler":1.}})])
    cfg.film = replace(cfg.film, coating_stack=example_stack(), halide_pattern=pattern)
    image = np.full((100, 192, 3), .38, np.float32)
    for vertical in (False, True):
        src = np.rot90(image,-1) if vertical else image
        def strip(field):
            return np.rot90(field) if vertical else field

        layout = resolve_film_border_layout(cfg.film_border, src.shape, strip_coordinates=True)
        assert layout.image_rect == (0, 4, 192, 100) and layout.edge_rows == (23, 14)
        assert len(layout.sprocket_holes) == 8
        latent = expose_image_to_latent(src, cfg)
        path = tmp_path / "edge.darkroom_latent.npz"
        save_exposed_latent(path, latent, identity=latent_identity_from_film(cfg.film))
        loaded,_ = load_exposed_latent(path)
        assert loaded.roll_window.margins == (4, 14)
        pools = strip(loaded.halide)
        assert not pools[14,12].any() and pools[14,24].any() and pools[-8,12].any()
        small = preview_latent(loaded, 81)
        assert small.roll_window.margins == (2,6)
        # Later recipe changes cannot replace the frozen plate.
        blank_cfg = replace(cfg, film_border=replace(cfg.film_border, enabled=False, edge_design=None))
        medium = develop_negative_from_latent(loaded, blank_cfg)
        assert image_gate_rows(medium) == ((0,192,14,114) if vertical else (4,104,0,192))
        apertures = strip(aperture_fraction(medium,None))
        assert apertures[14,12] == 1. and not apertures[23:].any()
        optical = strip(medium.optical_density_rgb)
        assert not optical[14,12].any() and optical[-8,12].any()
        before = optical.copy()
        thumb = preview_medium(medium,81)
        assert image_gate_rows(thumb) is not None and aperture_fraction(thumb,None) is not None
        scan_medium_output(medium, blank_cfg)
        np.testing.assert_array_equal(optical,before)
