"""Small file-entry smoke cases for complete, sparse and preparation presets."""
from dataclasses import asdict
import json

import pytest

from film_foundry.app.darkroom_preset import from_work, load
from film_foundry.app.preset_exchange import apply_items, current_items, encode_items, import_file_items, read_items
from film_foundry.app.preset_repair import PresetRepairs
from film_foundry.app.preset_validation import checked_config, legacy_fields
from film_foundry.model.config import DarkroomConfig


def test_complete_052_settings_reset_only_selected_banks(tmp_path):
    data = asdict(DarkroomConfig())
    for bank in ('scanner', 'chemistry', 'film_border'):
        for key in legacy_fields(bank, {}):
            data[bank].pop(key)
    path = tmp_path / 'settings.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    repairs = PresetRepairs()
    items = import_file_items(path, repairs=repairs)
    assert not repairs.changes
    target = DarkroomConfig()
    target.scanner.scan_fixed_range = (.2, .7)
    target.chemistry.form_emulsion_geometry = True
    target.film_border.film_size_mm = (36., 24.)
    scanner = next(item for item in items if item['kind'] == 'scanner')
    assert scanner['name'] == 'settings'
    selected = apply_items(target, [scanner])
    assert selected.scanner.scan_fixed_range is None and selected.chemistry.form_emulsion_geometry
    restored = apply_items(target, items)
    assert restored.scanner.film_optics == 'effective' and not restored.chemistry.form_emulsion_geometry
    assert restored.film_border.film_size_mm is None
    data['scanner'].pop('print_gamma')
    with pytest.raises(ValueError, match='print_gamma'):
        checked_config(data, complete='settings')


def test_display_endpoints_round_trip(tmp_path):
    room = tmp_path / 'sample.ffroom'
    settings = tmp_path / 'settings.json'
    options = dict(interpretation='auto', link_scanner=False, auto_develop=False, run_as_preview=False)
    config = DarkroomConfig()
    for levels in ((.05, .9), ((.05, .06, .07), (.88, .89, .90))):
        config.scanner.scan_fixed_range = levels
        room.write_text(json.dumps(from_work(config, 'full', {}, options)), encoding='utf-8')
        assert load(room)[1].scanner.scan_fixed_range == levels
        settings.write_text(json.dumps(asdict(config)), encoding='utf-8')
        assert apply_items(DarkroomConfig(), import_file_items(settings)).scanner.scan_fixed_range == levels
        items = read_items(encode_items(current_items(config)))
        assert apply_items(DarkroomConfig(), items).scanner.scan_fixed_range == levels
    for invalid in ((.1, (.8, .9, .9)), ((.1, .2), (.8, .9)), ((.1, .9, .2), (.8, .7, .9))):
        with pytest.raises(ValueError):
            checked_config({'scanner': {'scan_fixed_range': invalid}})
    damaged = asdict(config)
    damaged['scanner'].pop('scan_fixed_range')
    with pytest.raises(ValueError, match='scan_fixed_range'):
        checked_config(damaged, complete='settings')


def test_preparation_cannot_partially_load_as_config(tmp_path):
    from film_foundry.app.api_cli import _config
    from film_foundry.app.cli import _apply_common_config, build_parser
    from film_foundry.app.preparation_preset import apply_preparation, save_preparation
    from film_foundry.contracts.roll_coating import ARTWORK, artwork_shape

    path = tmp_path / 'prep.json'
    config = DarkroomConfig()
    config.film.halide_pattern = dict(model=ARTWORK, repeat_mm=0., stripe=None, shapes=[dict(artwork_shape(), dose=.12)])
    config.film_border.enabled = True
    prep = save_preparation(path, config)
    result = apply_preparation(DarkroomConfig(), prep)
    assert result.film.halide_pattern and result.film_border.enabled
    args = build_parser().parse_args(['full', 'source.png', 'output.png', '--preset', str(path)])
    with pytest.raises(ValueError, match='film_preparation_v1'):
        _apply_common_config(args)
    for payload in ({'config': prep}, {'config_path': str(path)}):
        with pytest.raises(ValueError, match='film_preparation_v1'):
            _config(payload)
