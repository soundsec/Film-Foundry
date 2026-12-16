from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from film_foundry.app import workflow
from film_foundry.app.cli import _apply_common_config, build_parser, main
from film_foundry.contracts.config_share import decode_config_share, encode_config_share, full_share_code, offline_share_code
from film_foundry.contracts.data_kernel import CONFIG_SHARE_PREFIX
from film_foundry.model.config import DarkroomConfig


def test_offline_v1_vectors_restore_the_pinned_recipe_and_collection():
    from film_foundry.app.preset_exchange import read_items
    changed = "FFS1:D一债嘀佱橉册蛆"
    assert decode_config_share(changed)["scanner"]["scan_saturation"] == 1.15
    assert offline_share_code(full_share_code("FFS1:P4F")) == "FFS1:P4F"
    assert [item["kind"] for item in read_items("FFS1:P4F")] == ["film", "develop", "scanner", "capture"]
    with pytest.raises(ValueError):
        decode_config_share(changed[:-1])


def test_ascii_special_pairs_and_damage():
    from film_foundry.app.preset_exchange import read_items, encode_items, social_shares
    from film_foundry.contracts.short_share import _ascii_bases, encode
    items = read_items(encode(_ascii_bases()['I']))
    items[0]['payload']['film']['recommended_ei'] = 80
    items[1]['payload']['develop']['coating_program']['objects']['working_baths']['cyan_developer']['equivalents_per_pixel'] = 2.8
    full = encode_items(items)
    part, = social_shares(full)
    assert part.fits and part.short.startswith('FFS2:') and part.short.isascii()
    assert read_items(part.short) == items == read_items(full_share_code(part.short))
    for broken in (part.short[:-1], part.short + '=', 'FFS2:!' + part.short[6:]):
        with pytest.raises(ValueError):
            read_items(broken)


def test_material_fragments_preserve_custom_coatings_and_full_file(tmp_path, capsys):
    from film_foundry.app.preset_exchange import current_items, encode_items, read_items, social_shares
    from film_foundry.contracts.config_share import _document_bytes
    from film_foundry.contracts import short_share

    stock = DarkroomConfig.from_json(workflow.film_preset_path('portrait_color_negative'))
    stock.film.name = 'My test'
    stock.film.grain_strength = .044
    stock.film.halation_strength = .09
    code = encode_items([current_items(stock)[0]])
    short = offline_share_code(code)
    assert short.isascii() and len(short) <= 200
    assert short[5] in short_share._material_blocks()
    assert social_shares(short)[0].full == code
    assert _document_bytes(short) == _document_bytes(code)
    for broken in (short[:-2], 'FFS2:!' + short[6:], short[:8] + ('A' if short[8] != 'A' else 'B') + short[9:]):
        with pytest.raises(ValueError):
            read_items(broken)

    layers = [dict(kind='emulsion', record='BGR'[(i - 1) % 3], id=f'层-{i}', amount=.2,
                   speed_ev=(i * 13 % 27) / 8.77 - 1.5, development_rate=.7 + .25 * (i * 83 % 178) / 99,
                   density_rgb=[.01 + .002 * (i * j * 29 % 17) for j in (1, 2, 3)])
              for i in range(1, 16)]
    stack = dict(model='ordered_coatings_v1', layers=layers)
    film = DarkroomConfig.from_dict({'film': {'coating_stack': stack}})
    original = encode_items([current_items(film)[0]])
    part, = social_shares(original)
    assert not part.fits and part.stage == 'all' and part.full == original
    raw = _document_bytes(original)
    assert part.short is None
    with pytest.raises(ValueError, match='ffc2'):
        offline_share_code(original)
    historical = short_share.encode(raw)
    assert _document_bytes(historical) == raw
    assert read_items(historical) == read_items(original)
    assert social_shares(historical)[0].short is None
    scanner = dict(kind='scanner', name='Lamp', payload={'scanner': {'scan_saturation': 1.15}})
    mixed = encode_items([current_items(film)[0], scanner])
    bundle, = social_shares(mixed)
    assert bundle.short is None and bundle.full == mixed
    assert main(['share-config', 'shorten', mixed]) != 0
    result = capsys.readouterr()
    assert '--save-ffc2' in result.err and not result.out
    destination = tmp_path / 'whole.ffc2'
    assert main(['share-config', 'shorten', mixed, '--save-ffc2', str(destination)]) == 0
    assert destination.read_text('utf-8') == mixed
    assert main(['share-config', 'shorten', mixed, '--stage', 'scanner']) == 0
    assert [i['kind'] for i in read_items(capsys.readouterr().out.strip())] == ['scanner']
    columns = short_share._layer_columns(raw)
    assert short_share._expand_layers(columns) == raw
    with pytest.raises(ValueError):
        short_share._expand_layers(b'header\0' + b'x' * 90000 + b'\1\0tail\0a\0b\0c')


def _custom_recipe() -> DarkroomConfig:
    config = DarkroomConfig()
    config.film.name = "Pocket Custom"
    config.film.contrast = 1.37
    config.look.exposure_ev = -0.4
    config.chemistry.time_min = 9.5
    config.scanner.scan_saturation = 1.22
    config.look.print_contrast = 1.11
    config.enable_grain = False
    return config


def test_config_share_round_trips_parameter_values_without_preset_files():
    original = _custom_recipe()
    code = workflow.encode_recipe_share(original)
    assert code.startswith(CONFIG_SHARE_PREFIX)
    assert "/" not in code[len(CONFIG_SHARE_PREFIX) :]
    assert "clear_modern_negative" not in code
    restored = workflow.config_from_share_code(
        f"\ufeff {code[:20]} {code[20:]} \n"
    )
    assert restored.film.name == "Pocket Custom"
    assert restored.film.contrast == pytest.approx(1.37)
    assert restored.look.exposure_ev == pytest.approx(-0.4)
    assert restored.chemistry.time_min == pytest.approx(9.5)
    assert restored.scanner.scan_saturation == pytest.approx(1.22)
    assert restored.look.print_contrast == pytest.approx(1.11)
    assert restored.enable_grain is False
    assert asdict(restored.output) == asdict(DarkroomConfig().output)
    assert asdict(restored.processing) == asdict(DarkroomConfig().processing)


def test_config_share_accepts_chemistry_alias():
    code = encode_config_share({"chemistry": {"time_min": 7.25}, "film": {"contrast": 0.9}})
    payload = decode_config_share(code)
    assert "chemistry" not in payload
    assert payload["develop"]["time_min"] == pytest.approx(7.25)
    restored = DarkroomConfig.from_dict(payload)
    assert restored.chemistry.time_min == pytest.approx(7.25)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"film": "clear_modern_negative", "develop": "standard_color_negative", "scanner": "neutral_scan"},
        {"unknown": 1},
        {"film": {"contrast": float("nan")}},
    ],
)
def test_config_share_rejects_names_unknown_fields_and_nan(kwargs):
    with pytest.raises(ValueError):
        encode_config_share(kwargs)


@pytest.mark.parametrize(
    "text",
    [
        "FFC1:clear_modern_negative/standard_color_negative/neutral_scan",
        "FFC2:clear_modern_negative/standard_color_negative/neutral_scan",
        "FFC2:",
        "ffc2:abc",
        "clear_modern_negative/standard_color_negative/neutral_scan",
    ],
)
def test_config_share_rejects_preset_name_and_malformed_text(text):
    with pytest.raises(ValueError):
        decode_config_share(text)


def test_config_from_share_code_does_not_need_local_json(tmp_path):
    source = tmp_path / "only_on_this_machine.json"
    payload = {
        "film": {"name": "Transient", "contrast": 1.19},
        "look": {"exposure_ev": 0.3},
    }
    source.write_text(json.dumps(payload), encoding="utf-8")
    original = DarkroomConfig.from_json(source)
    code = workflow.encode_recipe_share(original)
    source.unlink()
    restored = workflow.config_from_share_code(code)
    assert restored.film.name == "Transient"
    assert restored.film.contrast == pytest.approx(1.19)
    assert restored.look.exposure_ev == pytest.approx(0.3)


def test_cli_config_share_applies_embedded_values():
    code = workflow.encode_recipe_share(_custom_recipe())
    args = build_parser().parse_args(["full", "in.png", "out.png", "--config-share", code])
    config = _apply_common_config(args)
    assert config.film.contrast == pytest.approx(1.37)
    assert config.look.exposure_ev == pytest.approx(-0.4)
    assert config.scanner.scan_saturation == pytest.approx(1.22)


def test_cli_config_share_numeric_flag_still_overrides():
    code = workflow.encode_recipe_share(_custom_recipe())
    args = build_parser().parse_args(
        [
            "full",
            "in.png",
            "out.png",
            "--config-share",
            code,
            "--exposure-ev",
            "0.8",
        ]
    )
    config = _apply_common_config(args)
    assert config.look.exposure_ev == pytest.approx(0.8)
    assert config.film.contrast == pytest.approx(1.37)


def test_cli_scan_config_share_applies_only_scanner():
    code = workflow.encode_recipe_share(_custom_recipe())
    args = build_parser().parse_args(["scan", "in.npz", "out.png", "--config-share", code])
    config = _apply_common_config(args)
    default = DarkroomConfig()
    assert asdict(config.film) == asdict(default.film)
    assert asdict(config.chemistry) == asdict(default.chemistry)
    assert config.scanner.scan_saturation == pytest.approx(1.22)
    assert config.look.print_contrast == pytest.approx(1.11)


def test_cli_config_share_rejects_preset_files(tmp_path):
    code = workflow.encode_recipe_share(_custom_recipe())
    args = build_parser().parse_args(
        [
            "full",
            "in.png",
            "out.png",
            "--config-share",
            code,
            "--film-preset",
            "clear_modern_negative",
        ]
    )
    with pytest.raises(ValueError, match="already carries parameter values"):
        _apply_common_config(args)

    session = tmp_path / "session.json"
    session.write_text("{}", encoding="utf-8")
    args = build_parser().parse_args(
        ["full", "in.png", "out.png", "--config-share", code, "--session", str(session)]
    )
    with pytest.raises(ValueError, match="cannot be combined"):
        _apply_common_config(args)


def test_cli_share_config_encode_decode_custom_json(tmp_path, capsys):
    source = tmp_path / "custom.json"
    source.write_text(
        json.dumps({"film": {"contrast": 1.42}, "look": {"exposure_ev": -0.15}}),
        encoding="utf-8",
    )
    rc = main(["share-config", "encode", str(source)])
    assert rc == 0
    code = capsys.readouterr().out.strip()
    assert code.startswith((CONFIG_SHARE_PREFIX, "FFS2:", "FFS1:")) and len(code) <= 400
    assert "clear_modern_negative" not in code
    saved = tmp_path / "full.ffc2"
    assert main(["share-config", "encode", str(source), "--save-ffc2", str(saved)]) == 0
    assert saved.read_text("utf-8") == full_share_code(code)
    assert not capsys.readouterr().out

    rc = main(["share-config", "decode", code])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    restored = DarkroomConfig.from_dict(payload)
    assert restored.film.contrast == pytest.approx(1.42)
    assert restored.look.exposure_ev == pytest.approx(-0.15)


def test_cli_share_config_encode_rejects_share_token_as_file(capsys):
    rc = main(["share-config", "encode", "FFC2:abc"])
    assert rc == 1
    assert "share-config decode" in capsys.readouterr().err


def test_android_ffc2_fixture_matches_desktop_codec():
    fixture = Path(__file__).resolve().parent / "fixtures" / "interchange" / "ffc2_python_sample.txt"
    payload = {
        "film": {"name": "Pocket Custom", "contrast": 1.37},
        "look": {"exposure_ev": -0.4},
    }
    assert fixture.read_text(encoding="utf-8").strip() == encode_config_share(payload)


def test_share_rejects_oversized_input_and_encode_output():
    with pytest.raises(ValueError, match="too large"):
        decode_config_share("FFC2:" + "A" * 524289)
    with pytest.raises(ValueError, match="too large"):
        encode_config_share({"film": {"name": "x" * 262145}})


def test_phone_factory_strip_config_can_be_shared_and_retained():
    values = {"film_border": {"enabled": True, "format_key": "135", "sprocket_rows": "both", "factory_marks": True, "stock_label": "TEST FILM"}}
    decoded = decode_config_share(encode_config_share(values))
    config = DarkroomConfig.from_dict(decoded)
    assert config.film_border.factory_marks
    assert config.film_border.stock_label == "TEST FILM"
