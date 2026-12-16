"""Small end-to-end checks for registered surface acquisition."""
import json
from pathlib import Path

import numpy as np
import pytest

from film_foundry.app.material_lab_session import MaterialLabSession
from film_foundry.app.preview_session import PreviewSession
from film_foundry.app.workflow import observe_medium_file
from film_foundry.core.engine import develop_negative, scan_medium_direct, scan_medium_output
from film_foundry.core.medium_export import save_developed_medium_at_path
from film_foundry.core.sidecar import scanner_raw_base_reference
from film_foundry.model.config import DarkroomConfig
from film_foundry.tests.test_film_surface_optics import config as silver_config, scene


def _products(tmp_path, kind, **parameters):
    lab = MaterialLabSession(kind)
    wedge = np.repeat(np.array([.002, .03, .18, .7], np.float32), 24)
    lab.image = np.broadcast_to(wedge[None, :, None], (48, 96, 3)).copy()
    lab.run_standard(parameters, seed=7)
    if kind == "paper":
        lab.process("dry", {"seconds": 3600})
    if kind == "peel":
        lab.process("clear_negative")
    path = tmp_path / (kind + ".ffmaterial.npz")
    lab.save_products(path, precision="full")
    return path, lab.group.bodies


def test_plate_reverses_brightness_order_but_matte_paper_does_not(tmp_path):
    cfg = DarkroomConfig()
    cfg.scanner.scan_normalize = False
    session = PreviewSession()
    for kind, settings in (("plate", {}), ("paper", {"surface_gloss": 0.})):
        path, _ = _products(tmp_path, kind, **settings)
        readings = []
        for angle in (0., 25.):
            cfg.scanner.reflection_view_angle = angle
            scan, *_ = observe_medium_file(path, cfg, preview_session=session, preview_long_edge=96)
            assert scan.metadata["material_capture"]["geometry"] == "reflection"
            assert scan.metadata["capture_measurement"]["reference_source"] == "no_blank"
            readings.append(scan.negative_linear.mean(axis=(0, 2)).reshape(4, -1).mean(axis=1))
        straight, tilted = readings
        assert straight[0] > straight[-1]
        if kind == "plate":
            assert tilted[0] < tilted[-1]
        else:
            np.testing.assert_allclose(straight, tilted, atol=.001)


def test_separated_products_choose_distinct_paths_and_support_reference(tmp_path):
    path, bodies = _products(tmp_path, "peel", transfer="silver_compound", donor_mode="silver_negative")
    cfg = DarkroomConfig()
    cfg.scanner.transmission_light_ev = -1.
    cfg.scanner.transmission_light_temperature_k = 6500.
    cfg.processing.memory_budget_mb = 32
    cfg.processing.memory_budget_policy = "error"
    for body in bodies:
        scan, *_ = observe_medium_file(path, cfg, source_body_id=body.body_id)
        record = scan.metadata["material_capture"]
        assert record["body_id"] == body.body_id
        if body.usable_negative:
            assert (record["geometry"], scan.metadata["resolved_interpretation"]) == ("transmission", "negative")
            readings = scan.metadata["capture_measurement"]
            assert readings["reference_source"] == "modeled_support"
            np.testing.assert_allclose(np.asarray(readings["reference_rgb"]) * 2, scan.metadata["base_anchor_rgb"])
            cfg.scanner.capture_geometry = "reflection"
            backed, *_ = observe_medium_file(path, cfg, source_body_id=body.body_id)
            assert backed.metadata["resolved_interpretation"] == "negative"
            assert backed.metadata["material_capture"]["geometry"] == "reflection"
            lamp = np.asarray(record["illuminant_rgb"])
            np.testing.assert_allclose(backed.negative_linear, scan.negative_linear ** 2 / lamp, atol=1e-6)
            np.testing.assert_allclose(backed.metadata["base_anchor_rgb"],
                                       np.asarray(scan.metadata["base_anchor_rgb"]) * record["support_transmission"], atol=1e-6)
            cfg.scanner.capture_geometry = "auto"
        else:
            assert (record["geometry"], scan.metadata["resolved_interpretation"]) == ("reflection", "positive")
    cfg.scanner.capture_geometry = "transmission"
    cfg.scanner.material_role = "receiver"
    with pytest.raises(ValueError, match="reflection"):
        observe_medium_file(path, cfg)


def test_silver_reflection_tiled_archive_and_fixed_raw(tmp_path):
    cfg = silver_config()
    cfg.scanner.capture_geometry = "reflection"
    cfg.scanner.reflection_light_angle = 18.
    cfg.scanner.reflection_view_angle = -18.
    cfg.scanner.scan_normalize = False
    cfg.processing.scan_tile_threshold_megapixels = .00001
    cfg.processing.scan_tile_rows = 5
    cfg.save_sidecar = cfg.output.save_scanner_raw = True
    cfg.output.watermark_scanner_raw_border = cfg.output.export_layer_pack = False
    medium = develop_negative(scene(), cfg)
    density = medium.optical_density_rgb.copy()
    silver = medium.process_surface["surface_silver_mg_m2"].copy()
    direct = scan_medium_direct(medium, cfg, "auto")
    tiled = scan_medium_output(medium, cfg)
    np.testing.assert_allclose(tiled.output_srgb, direct.output_srgb, atol=1e-6)
    path = tmp_path / "silver.npz"
    paths = save_developed_medium_at_path(tmp_path / "source.png", path, medium, cfg)
    side = json.loads(Path(paths["scanner_raw_sidecar"]).read_text(encoding="utf8"))
    assert side["capture_model"] == "silver_surface_backed_reflection_v1"
    anchor = side.pop("clear_base_reference_rgb")
    np.testing.assert_allclose(anchor, scanner_raw_base_reference(side), atol=1e-6)
    saved, *_ = observe_medium_file(path, cfg, retain_stages=True)
    np.testing.assert_allclose(saved.scanner_raw, direct.scanner_raw, atol=1e-6)
    cfg.scanner.reflection_view_angle = 18.
    moved, *_ = observe_medium_file(path, cfg, retain_stages=True)
    assert moved.scanner_raw.mean() < direct.scanner_raw.mean()
    raw, *_ = observe_medium_file(Path(paths["scanner_raw_path"]), cfg, retain_stages=True)
    np.testing.assert_allclose(raw.scanner_raw, direct.scanner_raw, atol=2e-5)
    assert raw.metadata["scanner_light_exposure"]["view_angle"] == -18.
    np.testing.assert_array_equal(medium.optical_density_rgb, density)
    np.testing.assert_array_equal(medium.process_surface["surface_silver_mg_m2"], silver)


def test_both_film_polarities_keep_interpretation_and_paper_locks_to_reflection():
    from film_foundry.app.selection_preview import SelectionPreviewSession
    from film_foundry.app.workflow import film_preset_record
    from film_foundry.core.scanner import medium_scan_illuminant

    for key, polarity in (("harman_phoenix_ii_d55", "negative"), ("kodachrome_64_like", "positive"),
                          ("ilfochrome_classic", "positive")):
        cfg = SelectionPreviewSession().film_config(film_preset_record(key))
        cfg.scanner.scan_normalize = False
        medium = develop_negative(scene(), cfg)
        automatic = scan_medium_direct(medium, cfg, "auto")
        cfg.scanner.capture_geometry = "reflection"
        reflected = scan_medium_direct(medium, cfg, "auto")
        assert reflected.metadata["resolved_interpretation"] == polarity
        cfg.scanner.capture_geometry = "transmission"
        if key == "ilfochrome_classic":
            np.testing.assert_array_equal(automatic.negative_linear, reflected.negative_linear)
            with pytest.raises(ValueError, match="Opaque"):
                scan_medium_output(medium, cfg)
        else:
            transmitted = scan_medium_direct(medium, cfg, "auto")
            assert transmitted.metadata["resolved_interpretation"] == polarity
            np.testing.assert_array_equal(automatic.negative_linear, transmitted.negative_linear)
            lamp = medium_scan_illuminant(cfg.scanner, medium)
            expected = np.clip(transmitted.negative_linear ** 2 / lamp, 1e-6, 1.)
            np.testing.assert_allclose(reflected.negative_linear, expected, atol=1e-6)


def test_full_file_and_rescan_record_same_capture(tmp_path):
    from film_foundry.core.engine import process_file
    from film_foundry.core.io_utils import save_image
    from film_foundry.core.negative_io import load_developed_medium_for_scan

    cfg = DarkroomConfig(enable_grain=False, enable_mtf=False, enable_halation=False, save_sidecar=True)
    cfg.output.save_scanner_raw = cfg.output.export_layer_pack = cfg.output.export_transparent_plate = False
    source = tmp_path / "source.png"
    save_image(scene(), source, cfg.output)
    for geometry in ("auto", "reflection"):
        cfg.scanner.capture_geometry = geometry
        cfg.scanner.reflection_light_ev = -1.
        paths = {}
        result = process_file(source, tmp_path / (geometry + ".png"), cfg, artifact_paths=paths)
        record = json.loads(result.with_suffix(".png.json").read_text(encoding="utf8"))["scan_metadata"]
        medium = load_developed_medium_for_scan(paths["negative_path"])
        rescan = scan_medium_output(medium, cfg).metadata
        for key in ("capture_model", "optical_capture", "scanner_light_exposure", "capture_sensor", "scanner_color_response"):
            assert record[key] == json.loads(json.dumps(rescan[key]))


def test_material_free_lights_record_archived_scale_at_preview_size(tmp_path):
    from film_foundry.core.reflection_rig import lamp
    from film_foundry.tests.test_medium_design import design

    cfg = DarkroomConfig()
    cfg.scanner.reflection_lighting = "free"
    cfg.scanner.reflection_lights = [lamp()]
    for options, scale, length in (({}, "assumed_36mm", 36.), (dict(artwork=design(), material_long_edge_mm=72.), "archive", 72.)):
        path, _ = _products(tmp_path, "paper", **options)
        scan, *_ = observe_medium_file(path, cfg, preview_long_edge=24)
        rig = scan.metadata["scanner_light_exposure"]["rig"]
        assert rig["scale_source"] == scale
        assert rig["pixel_pitch_um"] == 1000.*length/96
        assert rig["frame_mm"] == [length, length/2]


def test_reflection_illumination_and_gain_precede_display(tmp_path):
    cfg = DarkroomConfig(enable_grain=False)
    cfg.scanner.scan_normalize = False
    cfg.scanner.capture_geometry = "reflection"
    cfg.scanner.reflection_light_ev = -1.
    cfg.scanner.reflection_light_temperature_k = 5000.
    cfg.scanner.transmission_light_temperature_k = 8000.
    cfg.scanner.dark_signal = .01
    medium = develop_negative(scene(), cfg)
    original = medium.optical_density_rgb.copy()
    def read():
        return scan_medium_direct(medium, cfg, "auto").negative_linear
    head_on = read()
    cfg.scanner.reflection_light_angle = 60.
    angled = read()
    from film_foundry.core.scanner import color_temperature_rgb
    lamp = .5 * color_temperature_rgb(5000.)
    expected = .5 * 10. ** (-3. * original) * lamp + .01
    np.testing.assert_allclose(angled, expected, atol=1e-6)
    assert angled.mean() < head_on.mean()
    cfg.scanner.reflection_lighting = "diffuse"
    diffuse = read()
    cfg.scanner.reflection_light_angle = -20.
    cfg.scanner.transmission_light_ev = 2.
    cfg.look.print_exposure_ev = 1.
    np.testing.assert_array_equal(diffuse, read())
    cfg.scanner.sensor_gain_ev = 1.
    np.testing.assert_allclose(read(), np.minimum(2. * diffuse, 1.), atol=1e-6)
    cfg.scanner.sensor_gain_ev = 0.
    cfg.scanner.reflection_light_ev = 0.
    np.testing.assert_allclose(read(), np.minimum(2. * diffuse - .01, 1.), atol=1e-6)
    cfg.scanner.reflection_view_angle = 45.
    assert read().mean() < diffuse.mean() * 2. - .01
    np.testing.assert_array_equal(medium.optical_density_rgb, original)

    path, _ = _products(tmp_path, "plate")
    session = PreviewSession()
    def plate():
        return observe_medium_file(path, cfg, preview_session=session, preview_long_edge=96)[0]
    uniform = plate()
    assert uniform.metadata["scanner_light_exposure"]["light_angle"] is None
    cfg.scanner.reflection_light_ev = -1.
    half = plate().negative_linear
    np.testing.assert_allclose(half, .5 * (uniform.negative_linear + .01), atol=1e-6)
    cfg.scanner.reflection_lighting = "directional"
    assert not np.allclose(plate().negative_linear, half)


def test_fixed_display_endpoints_survive_reframing_on_both_paths():
    from film_foundry.app.selection_preview import SelectionPreviewSession
    from film_foundry.app.workflow import film_preset_record
    from dataclasses import asdict
    cfg = SelectionPreviewSession().film_config(film_preset_record("kodachrome_64_like"))
    cfg.scanner.scan_normalize = True
    cfg.scanner.scan_normalize_strength = 1.
    cfg.processing.scan_tile_rows = 5
    cfg.processing.scan_tile_threshold_megapixels = .00001
    x = np.repeat(np.array([.02, .12, .35, .60, .96], np.float32), 12)
    masters = []
    for width in (60, 48):
        signal = np.broadcast_to(x[None, :width, None], (24, width, 3)).copy()
        master = develop_negative(signal, cfg)
        master.optical_density_rgb = -np.log10(signal)
        masters.append(master)
    for geometry in ("transmission", "reflection"):
        cfg.scanner.capture_geometry = geometry
        cfg.scanner.scan_fixed_range = None
        full, short = (scan_medium_direct(m, cfg, "auto") for m in masters)
        np.testing.assert_array_equal(full.negative_linear[:, :48], short.negative_linear)
        assert abs(full.output_srgb[12, 27, 0] - short.output_srgb[12, 27, 0]) > .05
        levels = full.metadata["display_levels"]
        cfg.scanner.scan_fixed_range = (levels["black"][0], levels["white"][0])
        restored = DarkroomConfig.from_dict(json.loads(json.dumps(asdict(cfg))))
        fixed = scan_medium_output(masters[1], restored)
        assert fixed.metadata["display_levels"]["source"] == "fixed"
        np.testing.assert_allclose(fixed.output_srgb, full.output_srgb[:, :48], atol=1e-6)
    with pytest.raises(ValueError, match="display range"):
        DarkroomConfig.from_dict({"scanner": {"scan_fixed_range": [.8, .2]}})


def test_unknown_reflection_defaults_to_capture_until_polarity_is_selected(tmp_path):
    from film_foundry.core.electronic_negative import save_linear_rgb_tiff
    from film_foundry.core.color import linear_to_srgb
    path = tmp_path / "wedge.reflection.scanner_raw.tiff"
    raw = np.linspace(0., .8, 16*24*3, dtype=np.float32).reshape(16, 24, 3)
    save_linear_rgb_tiff(raw, path)
    cfg = DarkroomConfig()
    cfg.look.print_exposure_ev = 1.
    cfg.scanner.scan_fixed_range = (.2, .8)
    captured = observe_medium_file(path, cfg)[0]
    assert captured.metadata["resolved_interpretation"] == "direct"
    assert captured.metadata["recorded_medium_polarity"] == "undetermined"
    np.testing.assert_allclose(captured.positive_linear, raw, atol=1/65535)
    np.testing.assert_array_equal(captured.output_srgb, linear_to_srgb(captured.positive_linear))
    for role in ("positive", "negative"):
        cfg.scanner.interpretation_mode = role
        rendered = observe_medium_file(path, cfg)[0]
        assert rendered.metadata["resolved_interpretation"] == role
        assert rendered.metadata["display_levels"]["source"] == "fixed"
        assert not np.allclose(rendered.output_srgb, captured.output_srgb)


def test_dense_wedge_lit_neighbour_and_readout_across_tiles(tmp_path):
    cfg = DarkroomConfig(enable_grain=False)
    cfg.scanner.scan_normalize = False
    cfg.scanner.transmission_light_ev = 0.
    cfg.scanner.transmission_light_temperature_k = 6500.
    cfg.processing.scan_tile_threshold_megapixels = .00001
    cfg.processing.scan_tile_rows = 5
    cfg.save_sidecar = cfg.output.save_scanner_raw = True
    cfg.output.watermark_scanner_raw_border = cfg.output.export_layer_pack = cfg.output.export_transparent_plate = False
    medium = develop_negative(np.full((32, 128, 3), .18, np.float32), cfg)
    density = np.repeat(np.linspace(1., 3.1, 8, dtype=np.float32), 16)
    medium.optical_density_rgb = np.broadcast_to(density[None, :, None], (32, 128, 3)).copy()
    medium.clear_base_optical_density_rgb = (0., 0., 0.)
    counts = {}
    for mode in ("transmission", "reflection"):
        cfg.scanner.capture_geometry = mode
        cfg.scanner.stray_light_fraction = cfg.scanner.dark_signal = 0.
        cfg.scanner.readout_bits = 0
        medium.optical_density_rgb[:8] = 7.
        ideal = scan_medium_direct(medium, cfg, "auto")
        assert len(np.unique(ideal.negative_linear[9, 8::16, 0])) == 8
        cfg.scanner.stray_light_radius_px = 4
        cfg.scanner.stray_light_fraction = .01
        cfg.scanner.dark_signal = .0003
        cfg.scanner.readout_bits = 12
        samples = []
        for surround in (7., 0.):
            medium.optical_density_rgb[:8] = surround
            scan = scan_medium_direct(medium, cfg, "auto")
            measured = scan.negative_linear[9, 8::16, 0]
            codes = np.rint(measured * 4095).astype(int)
            samples.append(codes)
        assert np.all(samples[1] > samples[0])
        counts[mode] = len(np.unique(samples[0]))
        tiled = scan_medium_output(medium, cfg)
        np.testing.assert_allclose(tiled.output_srgb, scan.output_srgb, atol=1e-6)
        assert tiled.metadata["capture_measurement"] == scan.metadata["capture_measurement"]
        path = tmp_path / (mode + ".npz")
        paths = save_developed_medium_at_path(tmp_path / "source.png", path, medium, cfg)
        reloaded, *_ = observe_medium_file(Path(paths["scanner_raw_path"]), DarkroomConfig())
        np.testing.assert_allclose(reloaded.negative_linear, scan.negative_linear, atol=2e-5)
        assert reloaded.metadata["capture_sensor"]["readout_bits"] == 12
    assert counts == {"transmission": 8, "reflection": 5}
