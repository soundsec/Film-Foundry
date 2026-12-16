"""One small desktop round trip: preset, temporary edits and portable work."""
from dataclasses import replace

from PIL import Image

from film_foundry.app.film_workspace import load_film_workspace, save_film_workspace, snapshot_film_workspace
from film_foundry.app.preparation_preset import load_preparation, overridden_parts, save_preparation
from film_foundry.contracts.edge_composition import reference_plates
from film_foundry.contracts.roll_coating import ARTWORK, artwork_shape
from film_foundry.tests.test_desktop_usability import desktop


def test_preparation_override_survives_portable_work(desktop, tmp_path):
    panel = desktop
    panel.show_workbench()
    source = tmp_path / "frame.png"
    Image.new("RGB", (20, 12), "gray").save(source)
    panel.input_path.set(str(source))
    panel.edit_tools.initialize()
    config = panel._config()
    config.film.halide_pattern = dict(model=ARTWORK, repeat_mm=38., stripe=None,
                                     shapes=[dict(artwork_shape(), reserve=1.)])
    edge = dict(margin=.15, intrusion=.08, count=8, width=.48, height=.50, offset=.63, phase=0.)
    config.film_border = replace(
        config.film_border, enabled=True, formation_mode="native",
        edge_design=dict(top=edge, bottom=dict(edge, intrusion=0., count=0)),
        film_size_mm=(36., 24.), factory_composition=reference_plates()[3],
        frame_data={"aperture": 2.8}, strip_frame_index=5, imprint_source_orientation=6,
        imprint_style="laser_dot", imprint_text="BASE", frame_number=12,
    )
    path = tmp_path / "studio.json"
    saved = save_preparation(path, config)
    assert not {"frame_data", "strip_frame_index", "imprint_source_orientation"} & saved["film_border"].keys()
    room = panel._edit_film_preparation()
    room.preview.automatic.setChecked(False)
    room.open_preset(path)
    assert room.preset == saved and not room.restore_all.isEnabled()
    assert room.draft.film_border.imprint_source_orientation == 1
    assert room.draft.film_border.frame_data is None
    assert room.draft.film_border.film_size_mm == (36., 24.)
    assert room.draft.film_border.frame_number == 12
    assert room.draft.film_border.factory_composition == config.film_border.factory_composition
    room.draft.film.halide_pattern = None
    room.draft.film_border.edge_design["top"]["count"] = 4
    stamp = room.edit_imprint()
    stamp.content.setText("WORK")
    stamp.accept()
    assert overridden_parts(room.draft, room.preset) == {"artwork", "border", "imprint"}
    room.part_resets["artwork"].click()
    assert room.draft.film.halide_pattern == config.film.halide_pattern
    assert overridden_parts(room.draft, room.preset) == {"border", "imprint"}
    room.accept()
    assert panel._config().film_border.imprint_text == "WORK"
    assert load_preparation(path) == saved
    panel.edit_tools.travel(False)
    assert panel._preparation_preset is None
    panel.edit_tools.travel(True)
    assert panel._preparation_preset == saved
    pack = tmp_path / "session.fffilm"
    save_film_workspace(pack, snapshot_film_workspace(panel._session_payload(), [source]))
    path.rename(tmp_path / "moved.json")
    work = load_film_workspace(pack)
    panel._preparation_preset = None
    panel._apply_session_payload(work.session)
    room = panel._edit_film_preparation()
    room.preview.automatic.setChecked(False)
    assert room.preset == saved
    assert room.draft.film_border.imprint_text == "WORK"
    assert room.draft.film_border.edge_design["top"]["count"] == 4
    room.restore_all.click()
    assert room.draft.film_border.imprint_text == "BASE"
    assert room.draft.film_border.edge_design["top"]["count"] == 8
    room.reset()
    assert room.draft.film_border.imprint_text == "WORK"
    room.reject()
