from dataclasses import replace
from pathlib import Path

import numpy as np

from film_foundry.app.workflow import config_from_share_code, encode_recipe_share, film_preset_record
from film_foundry.core.engine import (
    develop_negative, develop_negative_from_latent, expose_linear_to_latent, scan_medium_output,
)
from film_foundry.core.latent_io import (
    latent_identity_from_film, load_exposed_latent, save_exposed_latent, unexposed_latent_like,
)
from film_foundry.model.config import DarkroomConfig, merge_config_presets


def stock():
    presets = Path(__file__).resolve().parents[1] / "presets"
    return merge_config_presets(*(DarkroomConfig.from_json(presets / name) for name in (
        "film/silver_stripe_135.json", "scanner/bw_neutral_scan.json", "develop/standard_bw_negative.json")))


def flat(shape):
    return np.full((*shape, 3), 0.45, np.float32)


def test_adjacent_half_gates_sample_the_same_uncut_stock():
    config = stock()
    config.film_border.loading_offset = 0.25

    def expose(slot, size, *, pair=False, vertical=False):
        border = replace(config.film_border, format_key="135" if pair else "half_frame",
                         strip_frame_index=slot, imprint_pair_gate="pair" if pair else None,
                         transport_axis="vertical" if vertical else "horizontal")
        return expose_linear_to_latent(flat(size), replace(config, film_border=border), np.random.default_rng(1))

    # Four pixels per mm: 72 exposed pixels, two masked pixels on either side.
    left = expose(23, (96, 72))
    right = expose(24, (96, 72))
    pair = expose(23, (96, 152), pair=True)
    np.testing.assert_array_equal(left.halide, pair.halide[:, 2:74])
    np.testing.assert_array_equal(right.halide, pair.halide[:, 78:150])
    assert not np.array_equal(left.halide, right.halide)
    rotated = expose(23, (152, 96), pair=True, vertical=True)
    np.testing.assert_array_equal(np.rot90(rotated.halide), pair.halide)
    blank = unexposed_latent_like(left, frame_index=24)
    np.testing.assert_array_equal(blank.halide, right.halide)
    assert not blank.developability.any()


def test_patterned_inventory_survives_development_and_rescan(tmp_path):
    config = stock()
    assert film_preset_record("silver_stripe_135")["group"] == "special"
    assert config_from_share_code(encode_recipe_share(config)).film.halide_pattern == config.film.halide_pattern
    config.film_border = replace(config.film_border, format_key="half_frame", strip_frame_index=23)
    image = flat((96, 72))
    state = expose_linear_to_latent(image, config, np.random.default_rng(1))
    assert 0.45 <= state.halide.min() < 0.451 and 0.999 < state.halide.max() <= 1
    assert np.ptp(state.developability) == 0
    archive = tmp_path / "stripe.darkroom_latent.npz"
    save_exposed_latent(archive, state, identity=latent_identity_from_film(config.film))
    loaded, _ = load_exposed_latent(archive)
    assert loaded.roll_window == state.roll_window
    np.testing.assert_array_equal(loaded.halide, state.halide)
    # The loaded latent owns the stock and the slot even if the job selects another.
    other = replace(config, film=replace(config.film, halide_pattern=None),
                    film_border=replace(config.film_border, strip_frame_index=24))
    medium = develop_negative_from_latent(loaded, other, np.random.default_rng(1))
    density = medium.optical_density_rgb.copy()
    assert np.ptp(density[..., 0]) > 0.5
    scan_medium_output(medium, config)
    np.testing.assert_array_equal(medium.optical_density_rgb, density)
    # Exercise global row offsets when formation streams the same stock in tiles.
    config.processing.material_tile_threshold_megapixels = 0.001
    config.processing.material_tile_rows = 13
    tiled = develop_negative(image, config, np.random.default_rng(1), input_encoding="linear_rgb")
    np.testing.assert_allclose(tiled.optical_density_rgb, density, rtol=0, atol=2e-6)


def test_artwork_fields_across_halves_and_repeat_seam():
    from film_foundry.contracts.roll_coating import ARTWORK, artwork_shape
    from film_foundry.core.roll_coating import RollWindow, sample_field, shape_mask

    ellipse = dict(artwork_shape(), silver=0.3, dye_cmy=[0.4, 0, 0], dose=0.2, light_rgb=[1, 0, 0])
    polygon = dict(artwork_shape("polygon"), silver=0.8, coupler_cmy=[0.25, 1., 0.5],
                   dye_cmy=[0.1, 0.2, 0], dose=0.3, light_rgb=[0, 1, 0])
    pattern = dict(model=ARTWORK, repeat_mm=38., stripe=None, shapes=[ellipse, polygon])
    for field, expected in (("silver", 0.8), ("coupler", [0.25, 1, 0.5]),
                            ("dye", [0.5, 0.2, 0]), ("flash", [0.2, 0.3, 0])):
        np.testing.assert_allclose(sample_field(np.array(19.), np.array(12.), pattern, field), expected)
        def sample(gate, slot, width):
            window = RollWindow(gate, slot, False, 96, width)
            return np.concatenate([sample_field(u,v,pattern,field) for _,u,v in window.blocks(0,96)])
        pair = sample("half_pair",23,152)
        np.testing.assert_array_equal(sample("half_frame",23,72), pair[:,2:74])
        np.testing.assert_array_equal(sample("half_frame",24,72), pair[:,78:150])
    u, v = np.meshgrid(np.arange(38)+.37, np.arange(24)+.21)
    for row in (ellipse, polygon, artwork_shape("rectangle")):
        for width in (9, 94):
            row = dict(row, center_mm=[38., 12.], size_mm=[width, 9.], angle_deg=17.)
            # Repeating ink is a union of copies, including the outline at the cell boundary.
            actual = shape_mask(u,v,row,38.)
            explicit = np.logical_or.reduce([shape_mask(u+offset,v,row) for offset in (-76,-38,0,38,76)])
            np.testing.assert_array_equal(actual, explicit)


def test_color_artwork_latent_blank_and_fixed_dye(tmp_path):
    from film_foundry.contracts.roll_coating import ARTWORK, artwork_shape

    presets = Path(__file__).resolve().parents[1] / "presets"
    config = merge_config_presets(*(DarkroomConfig.from_json(presets / name) for name in (
        "film/clear_modern_negative.json", "scanner/neutral_scan.json", "develop/standard_color_negative.json")))
    config.enable_grain = config.enable_halation = config.enable_mtf = False
    plain = config.film
    shape = dict(artwork_shape("rectangle"), center_mm=[8.,12.], silver=.3,
                 coupler_cmy=[.25,1.,.5], dye_cmy=[.6,.1,0.], dose=.35, light_rgb=[1.,.2,0.])
    pattern = dict(model=ARTWORK, repeat_mm=0., stripe=None, shapes=[shape])
    config.film = replace(plain,halide_pattern=pattern)
    assert config_from_share_code(encode_recipe_share(config)).film.halide_pattern == pattern
    config.film_border = replace(config.film_border, format_key="half_frame", strip_frame_index=1)
    image = flat((48,36))
    rng = lambda: np.random.default_rng(7)
    state = expose_linear_to_latent(image,config,rng())
    control = expose_linear_to_latent(image,replace(config,film=plain),rng())
    y,x = 24,15
    np.testing.assert_allclose(state.halide[y,x], control.halide[y,x]*.3)
    np.testing.assert_allclose(state.coupler[y,x],control.coupler[y,x]*[.25,1.,.5])
    np.testing.assert_array_equal(state.developability[0,0],control.developability[0,0])
    blank = unexposed_latent_like(state,frame_index=1)
    assert blank.developability[y,x].max() > 0 and not blank.developability[0,0].any()
    next_blank = unexposed_latent_like(state,frame_index=2)
    assert not next_blank.developability.any()
    np.testing.assert_array_equal(next_blank.coupler,control.coupler)

    archive = tmp_path / "artwork.darkroom_latent.npz"
    save_exposed_latent(archive,state,identity=latent_identity_from_film(config.film))
    loaded, _ = load_exposed_latent(archive)
    medium = develop_negative_from_latent(loaded,replace(config,film=plain),rng())
    direct = develop_negative(image,config,rng(),input_encoding="linear_rgb")
    np.testing.assert_allclose(medium.optical_density_rgb,direct.optical_density_rgb,atol=2e-6)
    scan_medium_output(medium,config)

    shape = dict(shape,silver=None,coupler_cmy=None,dose=0.)
    dyed = replace(config,film=replace(plain,halide_pattern=dict(pattern,shapes=[shape])))
    density = lambda c: develop_negative(np.zeros_like(image),c,rng(),input_encoding="linear_rgb").optical_density_rgb
    delta = density(dyed) - density(replace(config,film=plain))
    expected = np.asarray(plain.dye_absorption_matrix) @ shape["dye_cmy"]
    np.testing.assert_allclose(delta[y,x],expected,atol=2e-6)
    np.testing.assert_allclose(delta[0,0],0.,atol=2e-6)


def test_beam_profiles_blend_linear_energy_before_stock_response():
    from film_foundry.contracts.roll_coating import ARTWORK, artwork_shape
    from film_foundry.core.roll_coating import sample_field
    from film_foundry.core.roll_beams import beam_weight

    def light(profile,kind="rectangle",**fields):
        row = dict(artwork_shape(kind),center_mm=[0.,0.],size_mm=[4.,4.],dose=1.,**fields)
        row["beam"].update(profile=profile,spread_mm=1.)
        return row
    x,y = np.array([0.,1.5,2.,2.5,3.,4.]),np.array(0.)
    hard = light("hard")
    soft = light("diffuse",light_rgb=[1,0,0])
    gaussian = light("gaussian",kind="ellipse",light_rgb=[0,0,1])
    np.testing.assert_array_equal(beam_weight(x,y,hard,0),[1,1,0,0,0,0])
    np.testing.assert_allclose(beam_weight(x,y,soft,0), [1,.875,.5,.125,0,0])
    np.testing.assert_allclose(beam_weight(x,y,gaussian,0)[[0,2,5]], [1,.5,1/16])
    third = dict(soft,dose=.7)
    # Two red lamps can exceed one unit. Adding blue does not attenuate either red lamp.
    pattern = dict(model=ARTWORK,stripe=None,repeat_mm=0.,shapes=[soft,gaussian,third])
    energy = sample_field(x,y,pattern,"flash")
    np.testing.assert_allclose(energy[0],[1.7,0,1])
    np.testing.assert_allclose(energy,sample_field(x,y,dict(pattern,shapes=pattern["shapes"][::-1]),"flash"))
    for row in (soft,gaussian,light("diffuse","polygon"),light("hard")):
        for pitch in (1.,5.):
            expected = sum(beam_weight(x+i*pitch,y,row,0).astype(float) for i in range(-22,23))
            np.testing.assert_allclose(beam_weight(x,y,row,pitch),expected,atol=2e-6)
    stock_cfg = stock()
    stock_cfg.film = replace(stock_cfg.film,halide_pattern=pattern)
    stock_cfg.film_border = replace(stock_cfg.film_border,format_key="half_frame")
    frame = np.zeros((24,18,3),np.float32)
    def expose(rows):
        cfg = replace(stock_cfg,film=replace(stock_cfg.film,halide_pattern=dict(pattern,shapes=rows)))
        return expose_linear_to_latent(frame,cfg,np.random.default_rng(0)).developability
    np.testing.assert_allclose(expose([soft,gaussian,third]),expose([dict(soft,dose=1.7),gaussian]),atol=2e-6)
