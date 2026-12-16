"""Directed checks for free-plate barcode data and placement."""
from dataclasses import replace

import numpy as np
import pytest

from film_foundry.contracts.edge_barcode import code128c_modules, code128c_symbols
from film_foundry.contracts.edge_composition import barcode_digits, plate_code, read_plate
from film_foundry.core.film_border import resolve_film_border_layout
from film_foundry.core.formed_film_border import _strip_masks
from film_foundry.model.config import FilmBorderConfig


def test_numeric_plate_stamp_keeps_its_payload_and_pitch_across_the_gate():
    slot = ["barcode", 250, 0, 450, 1000, "code128c", 1500, {"source":"batch_frame", "quiet":12}]
    plate = {"version":2, "font":"print_sans", "top":[slot], "bottom":[]}
    assert read_plate(plate_code(plate)) == plate
    cfg = FilmBorderConfig(enabled=True, sprocket_rows="none", factory_batch=123, factory_composition=plate)

    def row(frame, width=1000, flip=False):
        border = replace(cfg, frame_number=frame, factory_flip_top=flip)
        layout = resolve_film_border_layout(border, (64, width), strip_coordinates=True)
        return _strip_masks(border, layout, "FF")[0][1]

    # The second stamp spans 1.75–2.20 pitches. Both halves must print frame 2.
    bits = np.frombuffer(code128c_modules("01230002", 12), np.uint8)
    assert len(bits) == 103
    expected = np.pad(np.repeat(bits, 4), 19)
    np.testing.assert_array_equal(np.r_[row(2)[750:], row(3)[:200]], expected)
    np.testing.assert_array_equal(np.r_[row(2, flip=True)[750:], row(3, flip=True)[:200]], expected[::-1])
    # Below one pixel per unit, the smaller preview integrates the same area.
    small = row(1, 100)[25:70]
    assert small.mean() == pytest.approx(np.frombuffer(code128c_modules("01230001",12), np.uint8).mean(), abs=1e-6)


def test_custom_plate_digits_keep_zeroes_and_reject_invalid_encodings():
    slot = ["barcode", 0, 0, 1000, 500, "code128c", 1000, {"source":"custom", "quiet":10, "digits":"0012"}]
    plate = {"version":2, "font":"grid", "top":[], "bottom":[slot]}
    assert barcode_digits(read_plate(plate_code(plate))["bottom"][0], 48, 21) == "0012"
    assert code128c_symbols("0012") == (105, 0, 12, 26, 106)
    assert len(code128c_modules("0012")) == 77
    assert len(code128c_modules("01"*16, 32)) == 275
    for length in (6,7):
        old = dict(plate, bottom=[slot[:length]])
        assert read_plate(plate_code(old)) == old
    for invalid in ({"digits":"001"}, {"digits":"１２"}, {"digits":"01"*17}, {"quiet":9}, {"source":"batch"}):
        with pytest.raises(ValueError):
            plate_code(dict(plate, bottom=[slot[:7]+[dict(slot[7], **invalid)]]))


def test_fixed_module_width_is_independent_of_the_box():
    from film_foundry.core.barcode_layout import barcode_plan, visible_barcodes
    settings = dict(source="batch_frame", quiet=10, length_mm=15., module_mm=.12)
    slot = ["barcode", 200, 0, 600, 1000, "code128c", 1000, settings]
    plate = dict(version=2, font="print_sans", top=[slot], bottom=[])
    cfg = FilmBorderConfig(enabled=True, sprocket_rows="none", frame_number=12, factory_composition=plate)
    layout = resolve_film_border_layout(cfg, (40, 900))
    assert read_plate(plate_code(plate)) == plate
    assert barcode_plan(slot, cfg).length_mm == pytest.approx(11.88)
    initial = _strip_masks(cfg, layout, "FF")[0][1]
    slot[1], slot[3] = 100, 800
    np.testing.assert_array_equal(initial, _strip_masks(cfg, layout, "FF")[0][1])
    assert not list(visible_barcodes(slot, cfg, 12, 0, 200))
    settings["length_mm"] = 24.
    assert barcode_plan(slot, cfg).repeats == 2
    symbol = np.repeat(np.frombuffer(code128c_modules("00000012"), np.uint8), 3)
    np.testing.assert_allclose(_strip_masks(cfg, layout, "FF")[0][1], np.pad(np.tile(symbol, 2), 153), atol=1e-6)
    settings["length_mm"] = 10.
    assert not _strip_masks(cfg, layout, "FF")[0].any()
    assert not list(visible_barcodes(slot, cfg, 12, 0, 1000))
    slot[5], slot[7] = "paired_blocks", dict(length_mm=12., module_mm=.12)
    assert read_plate(plate_code(plate)) == plate
    first = _strip_masks(cfg, layout, "FF")[0][1]
    slot[7]["length_mm"] = 24.
    second = _strip_masks(cfg, layout, "FF")[0][1]
    assert first.any() and second.sum() > first.sum()
    np.testing.assert_allclose(first[300:600], second[150:450], atol=1e-6)
