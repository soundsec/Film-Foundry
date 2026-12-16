"""A selected exposure tag belongs to one film gate and its frozen latent."""
from dataclasses import replace

import numpy as np
from PIL import Image, TiffImagePlugin

from film_foundry.app.darkroom_preset import from_work
from film_foundry.app.preset_validation import checked_config
from film_foundry.app.workflow import expose_image_file, recipe_share_payload
from film_foundry.contracts.edge_composition import field_text, plate_code, read_plate, reference_plates
from film_foundry.core.film_border import resolve_film_border_layout
from film_foundry.core.formed_film_border import _border_config, _strip_masks
from film_foundry.core.latent_io import load_exposed_latent, unexposed_latent_like
from film_foundry.core.source_image import bind_border_fields
from film_foundry.model.config import DarkroomConfig


def test_capture_fields_follow_source_and_freeze(tmp_path):
    photo, other, blank = (tmp_path / name for name in ("a.jpg", "b.jpg", "no_exif.jpg"))
    image = Image.new("RGB", (192, 96), "gray")
    rational = TiffImagePlugin.IFDRational
    exif = Image.Exif()
    exif[34665] = {33437: rational(28,10), 33434: rational(1,125), 37386: rational(50), 34855: 400}
    image.save(photo, exif=exif)
    exif[34665] = {33434: rational(2)}
    image.save(other, exif=exif)
    image.save(blank)
    plate = read_plate(plate_code(reference_plates()[3]))
    cfg = DarkroomConfig(enable_mtf=False, enable_grain=False, enable_halation=False)
    cfg.film_border = replace(cfg.film_border, enabled=True, factory_composition=plate,
                              film_size_mm=(36., 24.), frame_number=1)
    state, _ = load_exposed_latent(expose_image_file(photo, tmp_path, cfg))
    border = _border_config(state.film_border_snapshot)
    assert cfg.film_border.frame_data is None
    shared = recipe_share_payload(replace(cfg, film_border=border))["film_border"]
    assert "frame_data" not in shared and shared["film_size_mm"] == (36.,24.)
    legacy = from_work(replace(cfg, film_border=border), "full", {}, {})["config"]
    assert "frame_data" not in legacy["film_border"]
    for key in ("edge_design", "film_size_mm"):
        legacy["film_border"].pop(key, None)
    assert checked_config(legacy, complete="room").film_border.film_size_mm is None
    assert [field_text(border, key) for key in ("aperture","shutter","focal_length","iso","film_size")] == [
        "F/2.8","1/125S","50MM","ISO 400","36X24MM"]
    assert bind_border_fields(border, other).frame_data == {"shutter":2.}
    assert bind_border_fields(border, blank).frame_data is None
    assert not unexposed_latent_like(state).film_border_snapshot.get("frame_data")
    only = dict(plate, top=[["field",0,0,1000,320,"shutter"]], bottom=[])
    selected = bind_border_fields(replace(border, factory_composition=only), photo, right_path=other)
    assert selected.frame_data == {"shutter":.008, "right":{"shutter":2.}}
    layout = resolve_film_border_layout(selected, (96, 192))
    mask, _ = _strip_masks(selected, layout, "FF")
    left, right = np.split(mask,2,axis=1)
    assert left.any() and right.any() and not np.array_equal(left,right)
    missing = bind_border_fields(selected, blank)
    assert not _strip_masks(missing, layout, "FF")[0].any()
    for side in (1,2):
        half = replace(selected, format_key="half_frame", frame_number=side, frame_data={"shutter":.008})
        view = resolve_film_border_layout(half, (96,96),strip_coordinates=True)
        np.testing.assert_array_equal(_strip_masks(half, view, "FF")[0], left)
