"""Small optical controls for the independent emulsion reflection port."""
from dataclasses import replace
import json
from pathlib import Path

import numpy as np

from film_foundry.app.film_observation import FilmViewingSettings, load_observable_medium, observe
from film_foundry.app.preview_session import PreviewSession
from film_foundry.app.selection_preview import SelectionPreviewSession
from film_foundry.app.workflow import film_preset_record, observe_medium_file
from film_foundry.core.color import linear_to_srgb
from film_foundry.core.engine import develop_negative, scan_medium_direct, scan_medium_output
from film_foundry.core.film_relief import MODEL, height_source
from film_foundry.core.medium_export import save_developed_medium_at_path
from film_foundry.core.scan_slab import MODEL as SLAB
from film_foundry.core.sidecar import scanner_raw_base_reference
from film_foundry.model.config import DarkroomConfig


def _scan_config():
    cfg = DarkroomConfig(enable_grain=False, enable_mtf=False, enable_halation=False)
    cfg.scanner = replace(cfg.scanner, film_optics=SLAB, capture_geometry="reflection",
                          slab_backing_reflectance=0., emulsion_relief=True,
                          reflection_light_angle=18., reflection_light_temperature_k=5500.,
                          reflection_light_ev=0., scan_normalize=False)
    cfg.processing.scan_tile_threshold_megapixels = .00001
    cfg.processing.scan_tile_rows = 5
    return cfg


def test_slide_inventory_view_and_scan(tmp_path):
    cfg = SelectionPreviewSession().film_config(film_preset_record("kodachrome_64_like"))
    image = np.linspace(.02, .98, 32*48*3, dtype=np.float32).reshape(32, 48, 3)
    medium = develop_negative(image, cfg, np.random.default_rng(7))
    assert medium.bath_dyes
    original = medium.optical_density_rgb.copy()
    cfg = _scan_config()
    view = FilmViewingSettings(mode="reflection", light_angle=18., background=0.)
    direct = scan_medium_direct(medium, cfg, "auto")
    assert direct.metadata["resolved_interpretation"] == "positive"
    np.testing.assert_allclose(observe(medium, view), linear_to_srgb(direct.negative_linear), atol=2e-6)
    np.testing.assert_allclose(scan_medium_output(medium, cfg).output_srgb, direct.output_srgb, atol=2e-6)
    cfg.save_sidecar = cfg.output.save_scanner_raw = True
    cfg.output.watermark_scanner_raw_border = cfg.output.export_layer_pack = False
    path = tmp_path / "slide.npz"
    files = save_developed_medium_at_path(tmp_path/"input.png", path, medium, cfg)
    side = json.loads(Path(files["scanner_raw_sidecar"]).read_text(encoding="utf8"))
    assert side["scanner_light_exposure"]["emulsion_relief"]["model"] == MODEL
    anchor = side.pop("clear_base_reference_rgb")
    np.testing.assert_allclose(anchor, scanner_raw_base_reference(side), atol=1e-6)
    compact = load_observable_medium(path)
    assert compact.bath_dyes is None and not compact.relief_dye_load.flags.writeable
    np.testing.assert_allclose(observe(compact, view), observe(medium, view), atol=2e-6)
    session = PreviewSession()
    cfg.scanner.emulsion_relief = False
    observe_medium_file(path, cfg, preview_session=session, preview_long_edge=24)
    cfg.scanner.emulsion_relief = True
    preview, *_ = observe_medium_file(path, cfg, preview_session=session, preview_long_edge=24)
    assert preview.metadata["scanner_light_exposure"]["emulsion_relief"]["height_source"] == "archived_dye_equivalents"
    np.testing.assert_array_equal(original, medium.optical_density_rgb)


def test_stock_retention_frozen_once_for_dry_and_estimated_relief(tmp_path):
    from film_foundry.app.preset_exchange import current_items, apply_items
    from film_foundry.contracts.relief_response import MODEL as RESPONSE, material_response
    from film_foundry.core.film_relief import Relief
    from film_foundry.app.workflow import config_from_share_code, encode_recipe_share

    cfg = _scan_config()
    assert material_response(cfg.film)["retention"] == .04
    assert material_response(replace(cfg.film, medium_process="slide"))["retention"] == .2
    slide = SelectionPreviewSession().film_config(film_preset_record("kodachrome_64_like"))
    assert material_response(slide.film)["retention"] == 1.
    full = replace(cfg.film, relief_response=dict(model=RESPONSE, retention=1.))
    assert config_from_share_code(encode_recipe_share(replace(cfg, film=full))).film.relief_response == full.relief_response
    stock = [item for item in current_items(cfg) if item["kind"] == "film"]
    assert apply_items(slide, stock).film.relief_response is None
    image = np.linspace(.03, .98, 32*48*3, dtype=np.float32).reshape(32,48,3)
    def form(stock):
        return develop_negative(image, replace(cfg, film=stock), np.random.default_rng(9))
    def slopes(medium):
        return next(Relief().facets(medium))[1]
    weak, strong = form(cfg.film), form(full)
    np.testing.assert_array_equal(weak.optical_density_rgb, strong.optical_density_rgb)
    np.testing.assert_allclose(slopes(weak), slopes(strong)*.04, atol=1e-10)
    cfg.chemistry.form_emulsion_geometry = True
    dry, raised = form(cfg.film), form(full)
    assert np.ptp(raised.emulsion_geometry[..., 0]) > 0
    np.testing.assert_allclose(slopes(dry), slopes(raised)*.04, atol=3e-9)
    assert Relief().record(dry)["proxy_scale"] == 1.
    flat = form(replace(full, relief_response=dict(model=RESPONSE, retention=0.)))
    assert np.ptp(flat.emulsion_geometry[..., 0]) == 0.
    cfg.output.save_scanner_raw = cfg.output.export_layer_pack = False
    path = tmp_path / "weak.npz"
    save_developed_medium_at_path(tmp_path/"input.png", path, dry, cfg)
    restored = load_observable_medium(path)
    np.testing.assert_array_equal(slopes(restored), slopes(dry))
    assert Relief().record(restored)["material_response"]["retention"] == .04


def test_directional_ridge_flat_reference_and_path_isolation():
    cfg = _scan_config()
    medium = develop_negative(np.full((32,48,3), .3, np.float32), cfg)
    density = np.zeros(medium.frame_shape, np.float32)
    density[:, 12:36] = 1.7
    medium = replace(medium, optical_density_rgb=density, clear_base_optical_density_rgb=(0.,)*3)
    assert height_source(medium) == "net_density_proxy"
    view = FilmViewingSettings(mode="reflection", light_angle=18., background=0.)
    right = observe(medium, view)
    left = observe(medium, replace(view, light_angle=-18.))
    assert right[16,12,0] < right[16,35,0]
    np.testing.assert_allclose(right, left[:,::-1], atol=1e-6)
    flat = observe(medium, replace(view, relief_height_um=0.))
    assert np.ptp(flat[..., 0]) == 0.
    # Cross-light removes the signed contrast. The change in normal.z remains.
    transverse = observe(medium, replace(view, relief_azimuth_deg=90.))
    np.testing.assert_allclose(transverse, transverse[:,::-1], atol=1e-6)
    np.testing.assert_allclose(transverse, observe(medium, replace(view, relief_azimuth_deg=-90.)), atol=1e-6)
    assert transverse[16,12,0] < flat[16,12,0]
    cfg.scanner.reflection_lighting = "diffuse"
    dome = scan_medium_direct(medium, cfg, "auto")
    assert np.isfinite(dome.negative_linear).all()
    np.testing.assert_allclose(dome.output_srgb, scan_medium_output(medium, cfg).output_srgb, atol=2e-6)
    cfg.scanner.capture_geometry = "transmission"
    before = scan_medium_output(medium, cfg)
    cfg.scanner.emulsion_relief = False
    np.testing.assert_array_equal(before.output_srgb, scan_medium_output(medium, cfg).output_srgb)
