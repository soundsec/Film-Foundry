"""Small physical-strip checks for the optional transport model."""
from dataclasses import replace

import numpy as np

from film_foundry.contracts.edge_styles import apply_edge_style
from film_foundry.core.edge_optics import transport_fields, transport_wear
from film_foundry.core.engine import develop_negative_from_latent, expose_image_to_latent, scan_medium_output
from film_foundry.core.film_border import resolve_film_border_layout
from film_foundry.core.latent_io import unexposed_latent_like
from film_foundry.model.config import DarkroomConfig, FilmBorderConfig


def test_contact_direction_and_independent_exposure_paths():
    border = apply_edge_style(FilmBorderConfig(), "135_camera")
    border = replace(border, factory_marks=False, rebate_glow=0., sprocket_wear=.45)
    layout = resolve_film_border_layout(border, (240, 360))
    _, holes, light, rows = transport_fields(border, layout, "FF")
    assert light[:rows[0]].any() and not light[rows[0]:].any()
    wear = transport_wear(border, holes, layout)
    once = transport_wear(replace(border, edge_optics=dict(border.edge_optics, passes=1)), holes, layout)
    assert np.any(wear > once) and not wear[layout.edge_rows[0]:].any()
    assert not wear[holes == 1.].any()
    left = transport_wear(replace(border, advance_direction="left"), holes, layout)
    assert np.argmax(wear.sum(axis=0)[:45]) > 22 > np.argmax(left.sum(axis=0)[:45])
    # A single green optical mark illuminates clear neighbours, without tinting the far side.
    roll = apply_edge_style(FilmBorderConfig(), "120_catalog")
    roll = replace(roll, rebate_glow=0., factory_light_color_rgb=(0., 1., 0.),
                   factory_composition=dict(roll.factory_composition, bottom=[]),
                   edge_optics=dict(roll.edge_optics, hole_leak=1., mark_halo=1., radius_mm=.38))
    layout = resolve_film_border_layout(roll, (360, 360))
    marks, holes, light, rows = transport_fields(roll, layout, "FF")
    assert not holes.any() and not light[rows[0]:].any()
    assert not light[..., (0, 2)].any()
    top = layout.edge_rows[0]
    assert np.any(light[:top, :, 1][marks[:top] == 0] > 0.)
    assert not transport_fields(replace(roll, factory_mark_type="ink"), layout, "FF")[2].any()


def test_transport_on_vertical_stock_and_unused_slot():
    cfg = DarkroomConfig(enable_mtf=False, enable_halation=False, enable_grain=False)
    cfg.film_border = apply_edge_style(FilmBorderConfig(factory_batch=32, frame_number=7), "135_motion")
    src = np.full((192, 100, 3), .38, np.float32)
    latent = expose_image_to_latent(src, cfg)
    blank = unexposed_latent_like(latent)
    assert blank.developability.any() and not blank.developability[:, 45:55].any()
    frozen = latent.film_border_snapshot
    assert frozen["edge_optics"] == cfg.film_border.edge_optics and "imprint_optics" not in frozen
    cfg.film_border = FilmBorderConfig()
    medium = develop_negative_from_latent(latent, cfg)
    record = medium.metadata["formed_film_rebate"]
    assert record["transport_axis"] == "vertical" and record["holes_by_side"] == {"top": 8, "bottom": 0}
    assert record["barcode"]["payload"] == "0007"
    before = medium.optical_density_rgb.copy()
    scan_medium_output(medium, cfg)
    np.testing.assert_array_equal(medium.optical_density_rgb, before)


def test_centred_frame_and_loaded_barcode_windows():
    from film_foundry.contracts.edge_composition import reference_plates
    from film_foundry.core.engine import develop_negative
    from film_foundry.core.imprint_optics import laser_styles
    cfg = DarkroomConfig(enable_mtf=False, enable_halation=False, enable_grain=False)
    for key in ("135_track", "120_track"):
        border = apply_edge_style(FilmBorderConfig(factory_batch=27, frame_number=12), key)
        left, number, right = border.factory_composition["bottom"]
        assert number[0] == "number" and number[1]*2+number[3] == 1000
        assert left[1] == 0 and right[1]+right[3] == 1000
    cfg.film_border = replace(border, factory_composition=reference_plates()[-1],
                              imprint_time="12", **laser_styles()["record"])
    scene = np.full((100, 216, 3), .38, np.float32)
    film = develop_negative(scene, cfg)
    record = film.metadata["formed_film_rebate"]["barcode"]
    assert record["payloads"] == ["0027", "0012"] and record["identifier_namespace"] == "mixed"
    cfg.film_border.loading_offset = .5
    shifted = develop_negative(scene, cfg)
    payloads = shifted.metadata["formed_film_rebate"]["barcode"]["payloads"]
    assert payloads == ["0011", "0027"]
