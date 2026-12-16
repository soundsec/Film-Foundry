"""Small integration checks for the shared preparation draft and physical gate."""
from dataclasses import replace

import numpy as np

from film_foundry.contracts.coating_stack import example_stack
from film_foundry.core.engine import expose_linear_to_latent
from film_foundry.core.roll_coating import RollWindow
from film_foundry.model.config import DarkroomConfig
from film_foundry.tests.test_desktop_usability import desktop


def test_imprint_and_stock_follow_the_unprojected_gate():
    cfg = DarkroomConfig(enable_mtf=False, enable_halation=False, enable_grain=False)
    cfg.film.spatial_reference_short_edge_mm = 24.
    cfg.chemistry.frame_size = "half_frame"
    cfg.film_border = replace(cfg.film_border, imprint_style="laser_dot", imprint_text="FF",
                              imprint_position_xy=(.22,.72))
    source = np.zeros((72, 96, 3), np.float32)
    for gate in ("half_frame", "6x4.5"):
        assert RollWindow.from_gate(cfg.film_border, source.shape, frame_size=gate).vertical
    implicit = expose_linear_to_latent(source, cfg)
    explicit = expose_linear_to_latent(source, replace(cfg, film_border=replace(cfg.film_border, format_key="half_frame")))
    assert np.ptp(implicit.developability) > 0
    np.testing.assert_array_equal(implicit.developability, explicit.developability)
    assert cfg.film_border.format_key == "135" and not cfg.film_border.enabled


def test_film_preparation_draft_and_freeze(desktop):
    panel = desktop
    panel.show_workbench()
    initial = panel._config()
    initial.film = replace(initial.film, coating_stack=example_stack(), halide_pattern=None)
    initial.processing.layered_response = False
    initial.chemistry.frame_size = "half_frame"
    panel._apply_loaded_config(initial)
    panel.film_border_menu_action.trigger()
    room = panel.find_configuration_dialog("film-preparation")
    room.preview.automatic.setChecked(False)
    artwork = room.edit_artwork()
    artwork.add("rectangle", as_layer=True)
    artwork.layer_stock.silver.setValue(20.)
    artwork.accept()
    stamp = room.edit_imprint()
    stamp.original_laser()
    stamp.content.setText("FF")
    stamp.time.setText("12.12")
    stamp.side.setCurrentIndex(stamp.side.findData("top"))
    stamp.accept()
    assert not room.draft.film_border.enabled
    assert room.draft.film_border.format_key == "135"
    assert room.draft.film_border.imprint_side == "top"
    edge = room.edit_border()
    assert edge.format.currentData() == "half_frame"
    edge.enabled.setChecked(True)
    edge.mode.setCurrentIndex(edge.mode.findData("native"))
    edge.accept()
    room.direct.setChecked(True)
    check = room.preview_config()
    assert check.scanner.interpretation_mode == "direct" and check.scanner.capture_geometry == "transmission"
    assert room.draft.scanner == initial.scanner
    assert panel._config().film.halide_pattern is None
    assert panel._config().film_border == initial.film_border
    room.accept()
    applied = panel._config()
    assert applied.scanner == initial.scanner
    assert panel.scan_surface.rig.stock == applied.film.halide_pattern
    layer = applied.film.halide_pattern["shapes"][0]["layer_stock"]
    assert list(layer.values()) == [dict(silver=.2, coupler=1.)]
    assert applied.formation_film().ordered_coatings and not applied.processing.layered_response
    assert applied.film_border.enabled and applied.film_border.formation_mode == "native"
    assert applied.film_border.format_key == "half_frame"
    assert applied.film_border.imprint_text == "FF" and applied.film_border.imprint_time == "12.12"
    panel.film_border_button.qt.click()
    room = panel.find_configuration_dialog("film-preparation")
    room.preview.automatic.setChecked(False)
    stamp = room.edit_imprint()
    stamp.content.clear()
    stamp.accept()
    room.reset()
    assert room.draft.film_border == applied.film_border
    edge = room.edit_border()
    edge.enabled.setChecked(False)
    edge.accept()
    room.reject()
    assert panel._config().film_border == applied.film_border
    panel.control_resets.reset_group(panel.film_border_group.qt)
    assert panel._config().film.halide_pattern is None
    assert panel._config().film_border == initial.film_border
    for mode in ("develop_latent", "scan"):
        panel.pipeline_mode.set(mode)
        panel._update_mode_visibility()
        assert not panel.film_border_menu_action.isEnabled() and not panel.film_border_group.qt.isEnabled()
        assert panel._edit_film_preparation() is None
