"""Small controls at the common lamp, roll and reflection boundaries."""
from dataclasses import replace
import numpy as np
import pytest

from film_foundry.contracts.light_layout import field_stop, lamp, lights, set_factory_lights, stock_lights
from film_foundry.contracts.roll_coating import ARTWORK, artwork_shape, with_edge
from film_foundry.core.engine import expose_linear_to_latent, develop_negative_from_latent, scan_medium_direct
from film_foundry.core.latent_io import unexposed_latent_like, save_exposed_latent, load_exposed_latent, latent_identity_from_film
from film_foundry.core.light_field import grid, sources, rays, plane_irradiance
from film_foundry.core.roll_coating import sample_field
from film_foundry.core.reflection_rig import scan_return
from film_foundry.app.workflow import config_from_share_code, encode_recipe_share
from film_foundry.tests.test_roll_coating import stock


def test_edge_mixture_on_stock_and_projected_light():
    from film_foundry.core.roll_beams import beam_weight
    u, v = np.arange(36)[None, :]+1.5, np.arange(24)[:, None]+.5
    cfg = stock()
    cfg.scanner.reflection_lighting = "free"
    for kind, gaussian, aperture in (("rectangle", False, False), ("polygon", False, False),
                                      ("ellipse", True, True), ("ellipse", True, False)):
        row = dict(artwork_shape(kind), dose=1., size_mm=[6., 4.])
        if gaussian:
            row["beam"].update(profile="gaussian", aperture=aperture)
        def field(h):
            row["beam"] = with_edge(row["beam"], h, 2.)
            return beam_weight(u, v, row, 38.)
        sharp, soft, mixed = field(1.), field(0.), field(.25)
        assert np.max(abs(soft-sharp)) > .01
        np.testing.assert_allclose(mixed, .25*sharp+.75*soft, atol=1e-7)
        if gaussian and not aperture:
            np.testing.assert_allclose(soft.sum(), sharp.sum(), rtol=1e-6)
        pattern = dict(model=ARTWORK, stripe=None, repeat_mm=38., shapes=[row])
        cfg.scanner.reflection_lights = stock_lights(pattern)
        expected = sample_field(u, v, pattern, "flash")
        np.testing.assert_allclose(scan_return(np.zeros_like(expected), cfg.scanner, backed=True), expected, atol=1e-7)


def test_masked_lamp_retains_angular_response_and_skips_dark_tiles(monkeypatch):
    from film_foundry.core import light_field, reflection_rig
    from film_foundry.core.scan_slab import MODEL
    s = replace(stock().scanner, capture_geometry="reflection", reflection_lighting="free",
                film_optics=MODEL, emulsion_relief=True, slab_backing_reflectance=.6)
    x, y = grid((24, 36), 1., slice(0, 24))
    d = np.full((24, 36, 3), .23, np.float32)
    for original in (lamp(), dict(lamp("strip"), angle_deg=23., tilt_deg=35.)):
        stop = dict(field_stop(original), size_mm=[13., 7.], edge_hardness=.25, spread_mm=2.)
        masked = dict(original, field_stop=stop)
        s.reflection_lights = [original]
        full = scan_return(d, s, backed=True)
        s.reflection_lights = [masked]
        weight = light_field._stop(masked, x, y)
        np.testing.assert_allclose(scan_return(d, s, backed=True), full*weight[..., None], atol=1e-7)
        q = sum(a[2][..., None]*f for a, f in rays([masked], (24,36), 1., slice(0,24), 5500.))
        np.testing.assert_allclose(plane_irradiance(x, y, sources([masked], 5500.)), q, atol=1e-10)
        with pytest.raises(ValueError):
            lights([dict(original, field_stop=dict(stop, edge_hardness=1.01))])
    def unnecessary(*args, **kwargs):
        pytest.fail("Fully masked tile prepared area rays or optical response")
    monkeypatch.setattr(light_field, "_emitters", unnecessary)
    monkeypatch.setattr(reflection_rig, "_bulk", unnecessary)
    s.reflection_lights = [dict(masked, y_mm=80.)]
    assert not np.any(scan_return(d, s, backed=True))


def test_flat_rectangle_and_inclined_faces():
    frame = (16, 24)
    rows = slice(0, 16)
    x, y = grid(frame, 1.5, rows)
    strip = dict(lamp("strip"), x_mm=7., z_mm=21., width_mm=4., angle_deg=37., order=32)
    for tilt in (0., 55.):
        items = [dict(strip, tilt_deg=tilt)]
        q = sum(d[2][..., None]*f for d, f in rays(items, frame, 1.5, rows, 5500.))
        analytic = plane_irradiance(x, y, sources(items, 5500.))
        np.testing.assert_allclose(analytic, q, rtol=1e-10)
        pattern = set_factory_lights(None, items, ev=0.)
        np.testing.assert_allclose(sample_field(x+19, y+12, pattern, "flash"), q, rtol=2e-7)
    with pytest.raises(ValueError):
        lights([dict(strip, tilt_deg=70., z_mm=1.)])
    left = dict(strip, x_mm=0., angle_deg=0., tilt_deg=65., z_mm=8.)
    assert not plane_irradiance(x, y, sources([left], 5500.))[0].any()


def test_old_beams_reuse_their_footprint_without_copying_coatings():
    u, v = np.arange(36)[None, :]+1.5, np.arange(24)[:, None]+.5
    cfg = stock()
    cfg.scanner.capture_geometry = "reflection"
    cfg.scanner.reflection_lighting = "free"
    for kind, profile in (("rectangle", "hard"), ("ellipse", "gaussian"), ("polygon", "diffuse")):
        row = dict(artwork_shape(kind), silver=.25, dose=.35, light_rgb=[1., .5, 0.], dye_cmy=[.2,.3,.4])
        row["beam"]["profile"] = profile
        old = dict(model=ARTWORK, stripe=None, repeat_mm=38., shapes=[row])
        expected = sample_field(u, v, old, "flash")
        cfg.scanner.reflection_lights = stock_lights(old)
        assert "silver" not in cfg.scanner.reflection_lights[0]["footprint"]
        reflected = scan_return(np.zeros_like(expected), cfg.scanner, backed=True)
        np.testing.assert_allclose(expected, reflected, atol=1e-7)
        pattern = set_factory_lights(None, cfg.scanner.reflection_lights, ev=0.)
        np.testing.assert_allclose(sample_field(u, v, pattern, "flash"), expected, atol=1e-7)


def test_roll_lights_survive_half_frames_blank_and_archive(tmp_path):
    cfg = stock()
    cfg.enable_grain = cfg.enable_mtf = cfg.enable_halation = False
    items = [dict(lamp(), x_mm=-9., field_stop=field_stop(lamp())), dict(lamp("strip"), tilt_deg=26., angle_deg=30.)]
    pattern = set_factory_lights(cfg.film.halide_pattern, items, ev=-5.)
    cfg.film = replace(cfg.film, halide_pattern=pattern)
    assert cfg.film.halide_pattern == config_from_share_code(encode_recipe_share(cfg)).film.halide_pattern
    cfg.film_border = replace(cfg.film_border, format_key="half_frame", strip_frame_index=1,
                              transport_axis="horizontal")
    def expose(config, shape):
        return expose_linear_to_latent(np.zeros((*shape, 3), np.float32), config, np.random.default_rng(7))
    first = expose(cfg, (48,36))
    second = unexposed_latent_like(first, frame_index=2)
    assert first.developability.max() > 0
    pair = replace(cfg, film_border=replace(cfg.film_border, format_key="135", imprint_pair_gate="pair"))
    whole = expose(pair, (48,76))
    np.testing.assert_array_equal(first.developability, whole.developability[:,1:37])
    np.testing.assert_array_equal(second.developability, whole.developability[:,39:75])
    rotated = expose(replace(pair,film_border=replace(pair.film_border,transport_axis="vertical")), (76,48))
    np.testing.assert_array_equal(np.rot90(rotated.developability), whole.developability)
    path = tmp_path/"shared.darkroom_latent.npz"
    save_exposed_latent(path, first, identity=latent_identity_from_film(cfg.film))
    loaded, _ = load_exposed_latent(path)
    np.testing.assert_array_equal(unexposed_latent_like(loaded, frame_index=2).developability, second.developability)
    medium = develop_negative_from_latent(loaded, cfg, np.random.default_rng(7))
    raw = medium.optical_density_rgb.copy()
    cfg.scanner = replace(cfg.scanner, capture_geometry="reflection", reflection_lighting="free",
                          reflection_lights=stock_lights(medium.metadata["film_process_model"]["halide_pattern"]))
    assert np.isfinite(scan_medium_direct(medium, cfg, "auto").negative_linear).all()
    np.testing.assert_array_equal(medium.optical_density_rgb, raw)
    one = replace(cfg, film=replace(cfg.film, halide_pattern=dict(pattern, repeat_mm=0.)))
    assert not unexposed_latent_like(expose(one,(48,36)), frame_index=3).developability.any()
