"""Editable strip designs. A style expands to ordinary film-border settings."""
from dataclasses import replace

from .edge_design import reference_designs


def _code(x, y, width, height, source, pitch=1000):
    return ["barcode", x, y, width, height, "code128c", pitch, {"source": source, "quiet": 10}]


def _camera(y, h):
    return [["field", x, y, width, h, kind] for x, width, kind in (
        (38, 152, "aperture"), (218, 218, "shutter"),
        (464, 204, "focal_length"), (696, 266, "iso"))]


def _style(format_key, design, top, bottom, *, passes, glow, halo, radius, wear=0., leak=0., laser=False):
    holes = [side for side in ("top", "bottom") if design[side]["count"]]
    barcode = next((slot[5] for slot in top + bottom if slot[0] == "barcode"), "none")
    return dict(
        enabled=True, formation_mode="native", strip_layout="registered_strip_v2",
        format_key=format_key, transport_axis="format", factory_repeat="stock_frame",
        edge_design=design, sprocket_rows="both" if len(holes) == 2 else holes[0] if holes else "none",
        sprocket_count=None, rebate_height_ratio=design["top"]["margin"], loading_offset=0.,
        factory_marks=True, factory_flip_top=False, factory_flip_bottom=False,
        factory_composition={"version": 2, "font": "print_sans", "top": top, "bottom": bottom},
        factory_layout="text_only" if barcode == "none" else "text_code", factory_barcode=barcode,
        factory_mark_type="laser" if laser else "hard", factory_mark_spread=.32 if laser else 0.,
        factory_light_color_rgb=(1., 1., 1.), factory_exposure_ev=0., factory_exposure_variation=.04,
        sprocket_wear=wear, rebate_glow=glow, rebate_glow_model="edge_scatter_v2",
        edge_optics=dict(model="transport_v1", passes=passes, hole_leak=leak, mark_halo=halo, radius_mm=radius),
    )


def _roll(upper, lower):
    sides = reference_designs()["plain"]
    sides["top"]["margin"] = upper
    sides["bottom"]["margin"] = lower
    return sides


def edge_styles():
    """Return fresh fields for each style so a local edit cannot change a reference."""
    designs = reference_designs()
    # Leave a continuous outside track for the legend. Only the holes cross the gate.
    designs["invasive"]["top"].update(margin=.08, intrusion=.15)
    return {
        "135_archive": _style(
            "135", designs["classic"],
            [["number", 42, 58, 115, 226, "plain"], ["text", 202, 58, 596, 226, ""],
             ["direction", 890, 76, 56, 190, "arrow"]],
            [_code(36, 687, 610, 256, "batch_frame"), ["number", 725, 698, 222, 234, "A_arrow"]],
            passes=2, glow=.025, halo=.08, radius=.10, wear=.04, leak=.06),
        "135_track": _style(
            "135", reference_designs()["classic"],
            [["direction", 38, 80, 58, 182, "arrow"], ["text", 174, 55, 652, 230, ""],
             ["direction", 904, 80, 58, 182, "arrow"]],
            [["barcode", 0, 678, 455, 272, "blocks", 1000, {"length_mm":15.12, "module_mm":.27}],
             ["number", 461, 690, 78, 248, "plain"],
             ["barcode", 545, 678, 455, 272, "blocks", 1000, {"length_mm":15.12, "module_mm":.27}]],
            passes=3, glow=.025, halo=.07, radius=.09, wear=.06, leak=.08),
        "135_motion": _style(
            "135", designs["invasive"],
            [["text", 42, 48, 440, 246, ""], ["number", 676, 48, 96, 246, "plain"],
             ["direction", 884, 78, 66, 186, "double_arrow"]],
            [["number", 12, 282, 92, 436, "plain"], _code(112, 250, 380, 500, "frame", 500),
             ["number", 512, 282, 92, 436, "A"]],
            passes=4, glow=.06, halo=.12, radius=.14, wear=.10, leak=.12, laser=True),
        "135_camera": _style(
            "135", designs["single"],
            _camera(58, 230),
            [["text", 26, 298, 348, 404, ""], ["number", 398, 298, 108, 404, "plain"],
             _code(555, 240, 420, 520, "frame")],
            passes=2, glow=.02, halo=.09, radius=.10, wear=.05, leak=.04),
        "120_catalog": _style(
            "120", _roll(.052, .058),
            [["number", 36, 240, 94, 520, "plain"], ["text", 202, 240, 596, 520, ""],
             ["direction", 906, 282, 50, 436, "arrow"]],
            [_code(56, 202, 540, 596, "batch_frame"), ["field", 636, 240, 308, 520, "film_size"]],
            passes=1, glow=.02, halo=.08, radius=.11),
        "120_track": _style(
            "120", _roll(.05, .062),
            [["text", 40, 228, 408, 544, ""], ["direction", 462, 270, 76, 460, "arrow"],
             ["text", 552, 228, 408, 544, ""]],
            [["barcode", 0, 188, 457, 624, "paired_blocks", 1000, {"length_mm":24., "module_mm":.2}],
             ["number", 464, 205, 72, 590, "plain"],
             ["barcode", 543, 188, 457, 624, "paired_blocks", 1000, {"length_mm":24., "module_mm":.2}]],
            passes=1, glow=.015, halo=.055, radius=.09),
        "120_index": _style(
            "120", _roll(.044, .068),
            [["text", 56, 204, 376, 592, ""], ["text", 568, 204, 376, 592, ""]],
            [["number", 46, 232, 134, 536, "arrow"], _code(244, 202, 512, 596, "batch"),
             ["number", 820, 232, 134, 536, "arrow"]],
            passes=2, glow=.04, halo=.10, radius=.16, laser=True),
        "120_camera": _style(
            "120", _roll(.056, .056),
            [["text", 40, 258, 370, 484, ""], ["number", 452, 258, 96, 484, "plain"],
             ["field", 590, 258, 370, 484, "film_size"]],
            _camera(258, 484),
            passes=1, glow=.015, halo=.06, radius=.09),
    }


def apply_edge_style(border, key):
    """Retain the stock label, batch identity, advance direction and camera imprint."""
    styles = edge_styles()
    if key not in styles:
        raise ValueError("Unknown edge style")
    settings = styles[key]
    if settings["format_key"] == "120" and border.format_key in ("6x4.5", "6x6", "6x7", "6x9"):
        settings["format_key"] = border.format_key
    return replace(border, **settings, frame_number=1 if border.frame_number is None else border.frame_number)
