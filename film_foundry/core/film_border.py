"""Film-edge geometry and independent in-picture film-plane imprint exposure.

Actual rebate formation lives in formed_film_border; scanner reference borders
remain a separate observation-canvas option.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from film_foundry.model.config import FilmBorderConfig
from film_foundry.contracts.edge_marks import normalize_edge_pattern


FILM_BORDER_PIPELINE_STATUS = "formed_rebate_reference_v1"
ROLL_120_FORMATS = ("120", "6x4.5", "6x6", "6x7", "6x9")
FILM_BORDER_FORMAT_KEYS = ("135", "110", "half_frame", *ROLL_120_FORMATS)
FILM_BORDER_SPROCKET_ROWS = ("none", "top", "bottom", "both")
FILM_BORDER_IMPRINT_STYLES = ("none", "laser_dot", "optical_amber", "lab_edge")
FILM_BORDER_IMPRINT_SIDES = ("top", "bottom")

_DEFAULT_SPROCKET_COUNTS = {
    "135": 8,
    "half_frame": 4,
    "110": 1,
    "120": 0,
}
_EDGE_IMPRINT_EXPOSURE = {
    "laser_dot": (np.array([1.00, 0.16, 0.05], dtype=np.float32), 9.0),
    "optical_amber": (np.array([1.00, 0.55, 0.12], dtype=np.float32), 4.5),
    "lab_edge": (np.array([0.55, 1.00, 0.48], dtype=np.float32), 6.0),
}
_IMPRINT_LATIN_FONT_CANDIDATES = (
    Path(r"C:\Windows\Fonts\consola.ttf"),
    Path(r"C:\Windows\Fonts\arial.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
)
_IMPRINT_FONT_CANDIDATES = (
    Path(r"C:\Windows\Fonts\msyh.ttc"),
    Path(r"C:\Windows\Fonts\msyh.ttf"),
    Path(r"C:\Windows\Fonts\arial.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
)


@dataclass(frozen=True, slots=True)
class SprocketHoleSpec:
    """One sprocket opening in normalized canvas coordinates (x0, y0, x1, y1)."""

    normalized_rect: tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class FilmBorderImprintSpec:
    """Legacy layout slot; actual in-picture exposure uses its own image gate.

    Retained for old layout consumers, never rasterized into factory rebates.
    """

    style: str
    side: str
    text: str
    time: str
    origin_xy: tuple[float, float]
    height_ratio: float


@dataclass(frozen=True, slots=True)
class FactoryEdgeSpec:
    """Factory-stencil slot outside the perforations."""

    side: str
    normalized_rect: tuple[float, float, float, float]
    pattern_code: str
    flip: bool


@dataclass(frozen=True, slots=True)
class FilmBorderLayout:
    """Resolved rebate geometry consumed by the formation-side rasterizer."""

    format_key: str
    canvas_size: tuple[int, int]
    image_rect: tuple[int, int, int, int]
    sprocket_holes: tuple[SprocketHoleSpec, ...]
    imprint: FilmBorderImprintSpec | None
    pipeline_status: str = FILM_BORDER_PIPELINE_STATUS
    factory_edges: tuple[FactoryEdgeSpec, ...] = ()
    edge_rows: tuple[int, int] = (0, 0)  # Transport coordinates, including overlap into the gate.


def vertical_transport(config, width, height, *, gate=None):
    """In half frame the 18 mm edge follows transport; on full frame it is 36 mm."""
    if config.transport_axis == "short_edge":
        return width > height
    if config.transport_axis != "format":
        return config.transport_axis == "vertical"
    return width > height if (gate or config.format_key) in {"half_frame","6x4.5"} else height > width


def clockwise_window(rect):
    x0, y0, x1, y1 = rect
    return (1-y1, x0, 1-y0, x1)


def imprint_orientation(config,width,height):
    """Map the camera gate's stamp into the already oriented source image."""
    if not config.imprint_gate_locked:return 1
    orientation=config.imprint_source_orientation
    vertical=vertical_transport(config,width,height)
    # EXIF 5..8 already exchanged axes during decode. Rotate the native gate
    # only when its transport direction differs from the stored raster's.
    if vertical != (orientation>=5):
        # A portrait half-gate is already a quarter turn from a full 135 gate.
        if config.format_key in ('half_frame','6x4.5'):
            return (0,8,7,6,5,2,1,4,3)[orientation]
        return (0,6,5,8,7,4,3,2,1)[orientation]
    return orientation


def picture_gate(border, frame_size):
    """An explicit rebate or paired half-frame owns its transport geometry."""
    if (not border.enabled and border.format_key == '135' and border.imprint_pair_gate is None
            and frame_size in FILM_BORDER_FORMAT_KEYS):
        return frame_size
    return border.format_key


def picture_imprint_border(config):
    """Resolve the picture gate without writing it back to the dormant rebate."""
    border = config.film_border
    gate = picture_gate(border, config.chemistry.frame_size)
    if gate == border.format_key:
        return border
    mode = "attached" if border.formation_mode == "sprocket_panorama" else border.formation_mode
    return replace(border, format_key=gate, formation_mode=mode)


def validate_film_border_config(config: FilmBorderConfig) -> FilmBorderConfig:
    if config.formation_mode not in {"attached", "native", "sprocket_panorama"}:
        raise ValueError("Unknown film border formation mode")
    if config.factory_repeat not in {"stock_frame","per_gate"}:
        raise ValueError("Unknown factory plate repeat")
    if config.transport_axis not in {"format", "horizontal", "vertical", "short_edge"}:
        raise ValueError("Unknown film transport axis")
    if config.formation_mode == "sprocket_panorama" and config.format_key != "135":
        raise ValueError("Exposure through the perforations requires full-frame 135 stock in a wide gate")
    if config.lettering_size not in {"legacy", "format_mm"}:
        raise ValueError("Unknown factory lettering size model")
    if config.strip_layout not in {"frame_layout_v1", "registered_strip_v2"}:
        raise ValueError("Unrecognized perforation model")
    format_key = str(config.format_key).strip().lower()
    if format_key not in FILM_BORDER_FORMAT_KEYS:
        raise ValueError(
            "film_border.format_key must be one of: "
            + ", ".join(FILM_BORDER_FORMAT_KEYS)
        )
    sprocket_rows = str(config.sprocket_rows).strip().lower()
    if sprocket_rows not in FILM_BORDER_SPROCKET_ROWS:
        raise ValueError(
            "film_border.sprocket_rows must be one of: "
            + ", ".join(FILM_BORDER_SPROCKET_ROWS)
        )
    imprint_style = str(config.imprint_style).strip().lower()
    if imprint_style not in FILM_BORDER_IMPRINT_STYLES:
        raise ValueError(
            "film_border.imprint_style must be one of: "
            + ", ".join(FILM_BORDER_IMPRINT_STYLES)
        )
    imprint_side = str(config.imprint_side).strip().lower()
    if imprint_side not in FILM_BORDER_IMPRINT_SIDES:
        raise ValueError(
            "film_border.imprint_side must be one of: "
            + ", ".join(FILM_BORDER_IMPRINT_SIDES)
        )
    rebate = float(config.rebate_height_ratio)
    if not math.isfinite(rebate) or not 0.02 <= rebate <= 0.80:
        raise ValueError("film_border.rebate_height_ratio must be between 0.02 and 0.80.")
    sprocket_count = config.sprocket_count
    if sprocket_count is not None:
        try:
            sprocket_count = int(sprocket_count)
        except (TypeError, ValueError) as exc:
            raise ValueError("film_border.sprocket_count must be an integer or None.") from exc
        if sprocket_count < 0:
            raise ValueError("film_border.sprocket_count must be non-negative.")
    from film_foundry.contracts.edge_composition import normalize_composition
    composition = normalize_composition(config.factory_composition)
    if composition is not None and config.strip_layout != "registered_strip_v2":
        raise ValueError("A custom edge plate requires registered_strip_v2")
    if config.factory_mark_type not in {"ink", "hard", "laser", "laser_etched"}:
        raise ValueError("film_border.factory_mark_type must be ink, hard, laser, or laser_etched.")
    spread = float(config.factory_mark_spread)
    if not 0 <= config.rebate_glow <= 1:
        raise ValueError("film_border.rebate_glow must be between 0 and 1")
    if not 0 <= config.sprocket_wear <= 1:
        raise ValueError("film_border.sprocket_wear must be between 0 and 1")
    if config.rebate_glow_model not in ('edge_scatter_v1','edge_scatter_v2'):
        raise ValueError("Unknown film rebate scatter model")
    seed=config.rebate_pattern_seed
    if seed is not None and (type(seed) is not int or not 0<=seed<2**32):
        raise ValueError("film_border.rebate_pattern_seed must be an unsigned 32-bit integer")
    if config.factory_layout not in {'legacy','text_code','combined','text_only','code_text','cinema','compact','roll_markings'}:
        raise ValueError('Unknown factory lettering layout')
    if config.factory_barcode not in {'legacy','code128c','none','blocks','staggered_blocks','paired_blocks'}:
        raise ValueError('Unknown factory barcode')
    if isinstance(config.factory_barcode_seed,bool) or not isinstance(config.factory_barcode_seed,int) or not 0<=config.factory_barcode_seed<=2147483647:
        raise ValueError('Factory barcode seed must be an integer within 0–2147483647')
    if not math.isfinite(config.loading_offset) or not -.5<=config.loading_offset<=.5:
        raise ValueError('Loading offset must be within -0.5 to 0.5 frames')
    if config.advance_marker_style not in {'legacy','arrow','double_arrow','chevron','triangle','outline_triangle','outline_pentagon','none'}:
        raise ValueError('Unknown advance marker style')
    positions={}
    for name in ('factory_offset_top','factory_offset_bottom','advance_marker_offset'):
        value=tuple(float(v) for v in getattr(config,name))
        if len(value)!=2 or any(not math.isfinite(v) or not -1<=v<=1 for v in value):
            raise ValueError(name+' requires two offsets within -1 to 1')
        positions[name]=value
    if not math.isfinite(config.factory_exposure_ev) or not -4<=config.factory_exposure_ev<=4:
        raise ValueError('Factory exposure must be within -4 to +4 EV')
    light_colors={}
    for name in ('factory_light_color_rgb','imprint_light_color_rgb','factory_ink_transmission_rgb'):
        value=getattr(config,name)
        if value is None and name=='imprint_light_color_rgb':
            light_colors[name]=None
            continue
        try:
            value=tuple(float(v) for v in value)
        except (TypeError,ValueError) as exc:
            raise ValueError(name+' requires three linear RGB values within 0–1') from exc
        if len(value)!=3 or any(not math.isfinite(v) or not 0<=v<=1 for v in value):
            raise ValueError(name+' requires three linear RGB values within 0–1')
        light_colors[name]=value
    if not math.isfinite(config.imprint_exposure_ev) or not -4<=config.imprint_exposure_ev<=4:
        raise ValueError('Imprint exposure must be within -4 to +4 EV')
    if not math.isfinite(config.factory_exposure_variation) or not 0<=config.factory_exposure_variation<=1:
        raise ValueError('Factory exposure variation must be within 0–1')
    if config.advance_direction not in {'left','right'}:
        raise ValueError('Advance direction must be left or right')
    for value,limit,name in ((config.factory_batch,4095,'factory_batch'),(config.frame_number,9999,'frame_number'),
                             (config.strip_frame_index,9999,'strip_frame_index')):
        if value is not None and (isinstance(value,bool) or int(value)!=value or not 0<=value<=limit):
            raise ValueError('Invalid film_border.'+name)
    if config.imprint_font not in {'legacy','seven_segment','seven_segment_open','seven_segment_narrow','dot_matrix'}:
        raise ValueError('Unknown imprint font')
    if type(config.imprint_gate_locked) is not bool or type(config.imprint_source_orientation) is not int or not 1<=config.imprint_source_orientation<=8:
        raise ValueError('Invalid camera gate imprint orientation')
    position=config.imprint_position_xy
    if config.imprint_pair_gate not in (None, 'pair', 'left', 'right'):
        raise ValueError('Unknown half-frame imprint window')
    if position is not None:
        position=tuple(float(v) for v in position)
        if len(position)!=2 or any(not math.isfinite(v) or not 0<=v<=1 for v in position):
            raise ValueError('Imprint position requires two normalized coordinates')
    if not math.isfinite(config.imprint_scale) or not .25<=config.imprint_scale<=3:
        raise ValueError('Imprint scale must be within .25–3')
    if not math.isfinite(spread) or not 0 <= spread <= 3:
        raise ValueError("film_border.factory_mark_spread must be between 0 and 3.")
    from film_foundry.contracts.edge_composition import normalize_film_size, normalize_frame_data
    from .imprint_optics import normalize_imprint_optics
    from film_foundry.contracts.edge_design import normalize_design
    from film_foundry.contracts.edge_optics import normalize_edge_optics
    design = normalize_design(config.edge_design)
    optics = normalize_edge_optics(config.edge_optics)
    if optics is not None and config.formation_mode == "attached":
        raise ValueError("过片与散射需要原生片带 / Transport optics require a native strip")
    if design is not None and config.formation_mode != "native":
        raise ValueError("自由片边需要原生片带 / Custom edges require native formation")
    return FilmBorderConfig(
        edge_design=design, film_size_mm=normalize_film_size(config.film_size_mm),
        edge_optics=optics,
        frame_data=normalize_frame_data(config.frame_data),
        enabled=bool(config.enabled),
        format_key=format_key,
        strip_layout=config.strip_layout, factory_repeat=config.factory_repeat, transport_axis=config.transport_axis, formation_mode=config.formation_mode, lettering_size=config.lettering_size,
        sprocket_rows=("bottom" if config.strip_layout == "registered_strip_v2" and format_key == "110" and sprocket_count is None and sprocket_rows == "both" else sprocket_rows),
        rebate_height_ratio=rebate,
        sprocket_count=sprocket_count,
        factory_marks=bool(config.factory_marks),
        stock_label=str(config.stock_label),
        factory_layout=config.factory_layout,
        factory_composition=composition,
        factory_batch=int(config.factory_batch),
        factory_barcode=config.factory_barcode,
        factory_barcode_seed=config.factory_barcode_seed,
        loading_offset=float(config.loading_offset),
        strip_frame_index=None if config.strip_frame_index is None else int(config.strip_frame_index),
        advance_marker_style=config.advance_marker_style,
        **positions,
        factory_exposure_ev=float(config.factory_exposure_ev),
        **light_colors,
        factory_exposure_variation=float(config.factory_exposure_variation),
        frame_number=None if config.frame_number is None else int(config.frame_number),
        advance_direction=config.advance_direction,
        factory_pattern_top=normalize_edge_pattern(config.factory_pattern_top),
        factory_pattern_bottom=normalize_edge_pattern(config.factory_pattern_bottom),
        factory_pattern_linked=bool(config.factory_pattern_linked),
        factory_flip_top=bool(config.factory_flip_top),
        factory_flip_bottom=bool(config.factory_flip_bottom),
        factory_mark_type=config.factory_mark_type,
        factory_mark_spread=spread,
        rebate_glow=float(config.rebate_glow),
        sprocket_wear=float(config.sprocket_wear),
        rebate_glow_model=config.rebate_glow_model,
        rebate_pattern_seed=seed,
        imprint_style=imprint_style,
        imprint_optics=normalize_imprint_optics(config.imprint_optics),
        imprint_gate_locked=config.imprint_gate_locked,
        imprint_source_orientation=config.imprint_source_orientation,
        imprint_pair_gate=config.imprint_pair_gate,
        imprint_side=imprint_side,
        imprint_text=str(config.imprint_text or ""),
        imprint_time=str(config.imprint_time or ""),
        imprint_font=config.imprint_font,
        imprint_position_xy=position,
        imprint_scale=float(config.imprint_scale),
        imprint_exposure_ev=float(config.imprint_exposure_ev),
    )


def _edge_extents(design, height, formed_shape):
    """Invert the integer padding rule when reopening a latent strip."""
    sides = design["top"], design["bottom"]
    def margins(gate):
        return tuple(round(gate * side["margin"]) for side in sides)
    if formed_shape:
        # Gate + rounded margins is strictly increasing. Resized previews
        # can fall between two possible integer sizes.
        low, high = 1, height
        while low < high:
            mid = (low+high)//2
            if mid + sum(margins(mid)) < height:
                low = mid+1
            else:
                high = mid
        gate = low
        top = min(height-gate, margins(gate)[0])
        bottom = height-gate-top
    else:
        gate = height
        top, bottom = margins(gate)
    inside = [round(gate * side["intrusion"]) for side in sides]
    return gate, top, bottom, (top+inside[0], bottom+inside[1])


def _designed_holes(design, canvas_h, edge_rows):
    for idx, key in enumerate(("top", "bottom")):
        row, span = design[key], edge_rows[idx]
        count = row["count"]
        if not count or not span:
            continue
        half = row["height"] / 2
        centre = min(1-half, max(half, row["offset"]))
        y0, y1 = (centre-half)*span/canvas_h, (centre+half)*span/canvas_h
        if idx:
            y0, y1 = 1-y1, 1-y0
        for i in range(count):
            x = i+.5+row["phase"]
            yield SprocketHoleSpec(normalized_rect=((x-row["width"]/2)/count, y0,
                                                      (x+row["width"]/2)/count, y1))


def resolve_film_border_layout(
    config: FilmBorderConfig,
    image_shape: tuple[int, ...], *, formed_shape=False, strip_coordinates=False,
) -> FilmBorderLayout | None:
    """Return rebate/sprocket/imprint geometry for a formed image gate.

    A disabled config returns None. The layout never expands or rewrites the
    developed medium; callers must not treat it as an applied optical field.
    """
    validated = validate_film_border_config(config)
    if not validated.enabled:
        return None
    if len(image_shape) < 2:
        raise ValueError("film border layout requires an image height and width.")
    height = int(image_shape[0])
    width = int(image_shape[1])
    if height <= 0 or width <= 0:
        raise ValueError("film border layout requires a positive image size.")

    vertical = vertical_transport(validated, width, height)
    if vertical:
        width, height = height, width
    ratio = validated.rebate_height_ratio
    panorama = validated.formation_mode == "sprocket_panorama"
    design = validated.edge_design
    if design is not None:
        height, rebate, lower, spans = _edge_extents(design, height, formed_shape)
        canvas_h = height + rebate + lower
    elif formed_shape or panorama:
        if height < 3:
            raise ValueError("A film strip needs at least three pixel rows")
        canvas_h = height
        rebate = min((height-1)//2, max(1, round(height*ratio/(1+2*ratio))))
        height -= rebate*2
    else:
        rebate = max(1, round(height*ratio))
        canvas_h = height + rebate*2
    if panorama:
        count = validated.sprocket_count
        validated = replace(validated, format_key="135", sprocket_count=count if count is not None else
                            max(1, round(width*35.0/(canvas_h*4.75))))
    canvas_w = width
    image_rect = (0, rebate, width, height)
    if design is None:
        lower = rebate
        spans = (rebate, rebate)
        holes = _sprocket_holes(validated, canvas_w, canvas_h, rebate)
        edges = _factory_edges(validated, canvas_w, canvas_h, rebate)
    else:
        holes = tuple(_designed_holes(design, canvas_h, spans))
        edges = tuple(_factory_edges(validated, canvas_w, canvas_h, span, gate_height=height)[index]
                      for index, span in enumerate(spans) if span and validated.factory_marks)
    imprint = _imprint_spec(validated, canvas_w, canvas_h, rebate)
    layout = FilmBorderLayout(
        format_key=validated.format_key,
        canvas_size=(canvas_w, canvas_h),
        image_rect=image_rect,
        sprocket_holes=holes,
        imprint=imprint,
        pipeline_status=FILM_BORDER_PIPELINE_STATUS,
        factory_edges=edges, edge_rows=spans,
    )

    if vertical and not strip_coordinates:
        if imprint is not None:
            x,y=imprint.origin_xy
            imprint=replace(imprint,origin_xy=(1-y,x))
        return replace(layout, imprint=imprint, canvas_size=(canvas_h, canvas_w), image_rect=(lower,0,height,width),
                       sprocket_holes=tuple(replace(h, normalized_rect=clockwise_window(h.normalized_rect)) for h in holes),
                       factory_edges=tuple(replace(e, normalized_rect=clockwise_window(e.normalized_rect)) for e in layout.factory_edges))
    return layout


def _factory_edges(config, width, height, rebate, *, gate_height=None):
    if not config.factory_marks:
        return ()
    inner, outer = (0.12, 0.84) if config.format_key in ROLL_120_FORMATS else (0.72, 0.96)
    if config.lettering_size == "format_mm":
        # Nominal 1.25 mm of type on the stock, centred in the factory lane.
        gate_mm = 56. if config.format_key in ROLL_120_FORMATS else {"135":24., "half_frame":24., "120":56., "110":13.}[config.format_key]
        pixels_per_mm = height/35. if config.formation_mode == "sprocket_panorama" else (gate_height or (height-2*rebate))/gate_mm
        centre = (inner+outer)/2
        span = min(2*min(centre, 1-centre), (1.25*pixels_per_mm)/rebate)
        if config.format_key not in ROLL_120_FORMATS:
            span = min(span, 2*(centre-.63))
        inner, outer = centre-span/2, centre+span/2
    top = config.factory_pattern_top
    bottom = top if config.factory_pattern_linked else config.factory_pattern_bottom
    return (
        FactoryEdgeSpec("top", (0.04, rebate * (1 - outer) / height, 0.82, rebate * (1 - inner) / height), top, config.factory_flip_top),
        FactoryEdgeSpec("bottom", (0.04, (height - rebate + rebate * inner) / height, 0.82, (height - rebate + rebate * outer) / height), bottom, config.factory_flip_bottom),
    )


def _sprocket_holes(
    config: FilmBorderConfig,
    canvas_w: int,
    canvas_h: int,
    rebate: int,
) -> tuple[SprocketHoleSpec, ...]:
    rows = str(config.sprocket_rows)
    if rows == "none" or config.format_key in ROLL_120_FORMATS:
        return ()
    count = config.sprocket_count
    if count is None:
        count = (6 if config.format_key == "110" and config.strip_layout == "frame_layout_v1"
                 else _DEFAULT_SPROCKET_COUNTS[config.format_key])
    if count <= 0:
        return ()
    hole_w = max(2, int(round(canvas_w / (count * 2.35))))
    hole_h = max(1, int(round(rebate * 0.50)))
    single_registration = config.format_key == "110" and count == 1 and config.strip_layout == "registered_strip_v2"
    if single_registration:
        hole_w = max(1, round(canvas_w * .075))
    # New full-strip stock uses the same native perforation geometry on both engines.
    if config.formation_mode != "attached":
        hole_w = canvas_w*.075 if single_registration else canvas_w*.48/count
        hole_h = rebate*.50
    margin_x = hole_w * 0.55
    usable = max(float(canvas_w) - 2.0 * margin_x - float(hole_w), 1.0)
    specs: list[SprocketHoleSpec] = []
    row_ys: list[float] = []
    if rows in {"top", "both"}:
        row_ys.append(rebate * 0.38)
    if rows in {"bottom", "both"}:
        row_ys.append(float(canvas_h - rebate) + rebate * 0.12)
    for top in row_ys:
        for index in range(count):
            if single_registration:
                left = canvas_w * .94 - hole_w / 2
            elif config.strip_layout == "registered_strip_v2" or config.formation_mode != "attached":
                left = (index + .5) * canvas_w / count - hole_w / 2
            else:
                left = margin_x + usable * (float(index) / float(max(count - 1, 1)))
            specs.append(
                SprocketHoleSpec(
                    normalized_rect=(
                        float(left / canvas_w),
                        float(top / canvas_h),
                        float((left + hole_w) / canvas_w),
                        float((top + hole_h) / canvas_h),
                    )
                )
            )
    return tuple(specs)


def _imprint_spec(
    config: FilmBorderConfig,
    canvas_w: int,
    canvas_h: int,
    rebate: int,
) -> FilmBorderImprintSpec | None:
    style = str(config.imprint_style)
    if style == "none":
        return None
    side = str(config.imprint_side)
    height_ratio = min(0.12, max(0.018, float(rebate) / float(max(canvas_h, 1)) * 0.55))
    x = 0.08
    if side == "top":
        y = (float(rebate) / float(canvas_h)) * 0.16
    else:
        y = 1.0 - (float(rebate) / float(canvas_h)) * 0.16
    return FilmBorderImprintSpec(
        style=style,
        side=side,
        text=str(config.imprint_text),
        time=str(config.imprint_time),
        origin_xy=(x, y),
        height_ratio=height_ratio,
    )


def edge_imprint_label(config: FilmBorderConfig) -> str:
    text = str(config.imprint_text or "").strip()
    time = str(config.imprint_time or "").strip()
    return "  ".join(part for part in (text, time) if part)


def edge_imprint_is_active(config: FilmBorderConfig) -> bool:
    style = str(config.imprint_style or "none").strip().lower()
    return style != "none" and bool(edge_imprint_label(config))


def imprint_exposure_rgb(config: FilmBorderConfig) -> np.ndarray:
    """Resolve relative linear lamp dose; the selected style remains the gate."""
    if config.imprint_style=='none':return np.zeros(3,np.float32)
    color,strength=_EDGE_IMPRINT_EXPOSURE[config.imprint_style]
    if config.imprint_light_color_rgb is not None:
        color=np.asarray(config.imprint_light_color_rgb,dtype=np.float32)
    return (color*float(strength))*2.**config.imprint_exposure_ev


def apply_edge_imprint_to_linear(
    image_linear: np.ndarray,
    border_config: FilmBorderConfig,
) -> tuple[np.ndarray, np.ndarray | None]:
    """Add a film-plane LED/lab flash as extra linear exposure.

    This is formation-side light, not an RGB watermark or scan overlay.
    Empty text and time, or style ``none``, keep a strict identity.
    """
    image_linear = np.asarray(image_linear, dtype=np.float32)
    validated = validate_film_border_config(border_config)
    if not edge_imprint_is_active(validated):
        return image_linear, None
    height, width = image_linear.shape[:2]
    if height <= 0 or width <= 0:
        return image_linear, None
    mask = _render_imprint_mask((height, width), validated)
    if mask is None or float(np.max(mask)) <= 1e-8:
        return image_linear, None
    flashed = image_linear.copy()
    # Restrict the RGB product to the illuminated patch. The mask still has
    # gate dimensions for consumers of the formation map.
    if validated.imprint_style == "laser_dot" and validated.imprint_optics is not None:
        rows = np.flatnonzero(np.any(mask, axis=1))
        cols = np.flatnonzero(np.any(mask[rows[0]:rows[-1]+1], axis=0))
        area = np.s_[rows[0]:rows[-1]+1, cols[0]:cols[-1]+1]
        flashed[area] += mask[area][..., None] * imprint_exposure_rgb(validated)
    else:
        flashed += mask[..., None] * imprint_exposure_rgb(validated)
    return flashed, mask


def half_frame_margin(width):
    """Half the unexposed gap between 18 mm apertures on a 19 mm pitch."""
    return max(1, (width + 18) // 36)


def _render_imprint_mask(shape, config):
    window = config.imprint_pair_gate
    if window is None:
        return _render_gate_imprint(shape, config, imprint_orientation(config, shape[1], shape[0]))
    height, width = shape
    vertical = vertical_transport(config, width, height)
    if vertical:
        height, width = width, height
    if window == 'pair':
        pitch = width // 2
        # The native loader allocates two identical pitches.
        margin = max(1, (pitch + 19) // 38)
    else:
        margin = half_frame_margin(width)
        pitch = width + 2 * margin
    if vertical and not config.imprint_gate_locked:
        # Compose in displayed coordinates, then cut the two physical windows.
        mask = _render_gate_imprint((pitch * 2, height), config, 1, vertical_feed=True)
        if mask is not None:
            mask = np.rot90(mask)
    else:
        mask = _render_gate_imprint((height, pitch * 2), config, 1)
    if mask is None:
        return None
    if window == 'pair':
        mask[:, :margin] = 0
        mask[:, pitch-margin:pitch+margin] = 0
        mask[:, -margin:] = 0
        if mask.shape[1] != width:
            mask = np.pad(mask, ((0, 0), (0, width-mask.shape[1])))
    else:
        start = margin + (pitch if window == 'right' else 0)
        mask = mask[:, start:start + width]
    return np.rot90(mask, -1) if vertical else mask


def _render_gate_imprint(
    shape: tuple[int, int],
    config: FilmBorderConfig,
    orientation: int,
    *,
    vertical_feed: bool = False,
) -> np.ndarray | None:
    height, width = shape
    label = edge_imprint_label(config)
    if not label:
        return None
    if orientation>=5:height,width=width,height
    if config.imprint_style == "laser_dot" and config.imprint_optics is not None:
        from .imprint_optics import render_laser
        from .io_utils import _apply_exif_orientation_array
        if config.imprint_pair_gate is None:
            vertical_feed = vertical_transport(config, shape[1], shape[0]) != (orientation >= 5)
        mask = render_laser((height, width), config, label, _imprint_font, vertical=vertical_feed)
        return _apply_exif_orientation_array(mask, orientation)
    font_size = max(8, int(round(min(height, width) * 0.045 * config.imprint_scale)))
    style = str(config.imprint_style)
    scale=4
    available=max(1,int(width*.91))
    if config.imprint_font not in ("seven_segment_open", "seven_segment_narrow"):
        # Preserve the old date back's font metrics, including its width limit.
        font = _imprint_font(font_size*scale,label)
        bbox=font.getbbox(label)
        if bbox[2]-bbox[0] > available*scale:
            font_size=max(4,int(font_size*available*scale/(bbox[2]-bbox[0])))
            font=_imprint_font(font_size*scale,label);bbox=font.getbbox(label)
    if config.imprint_font == "legacy":
        text_w=max(1,int(math.ceil((bbox[2]-bbox[0])/scale)))
        text_h=max(1,int(math.ceil((bbox[3]-bbox[1])/scale)))
        strip=Image.new("L",(min(available,text_w)*scale,text_h*scale),0)
        ImageDraw.Draw(strip).text((-bbox[0],-bbox[1]),label,font=font,fill=255)
        high=np.asarray(strip,dtype=np.uint8)
    else:
        from film_foundry.core.imprint_glyphs import render_display_text
        high=render_display_text(label,config.imprint_font,font_size*scale,available*scale)
        text_h=max(1,int(math.ceil(high.shape[0]/scale)))
    if style == "optical_amber":
        # Quarter-pixel thinning keeps counters open without erasing strokes.
        high=cv2.erode(high,np.ones((2,2),np.uint8))
    ink=cv2.resize(high,(max(1,high.shape[1]//scale),text_h),interpolation=cv2.INTER_AREA).astype(np.float32)/255.
    x=int(round(width*.045))
    text_w=ink.shape[1]
    margin_y = max(2, int(round(height * 0.014)))
    if str(config.imprint_side) == "top":
        y = margin_y
    else:
        y = height - margin_y - text_h
    y = int(np.clip(y,0,max(0,height-text_h)))
    if config.imprint_position_xy is not None:
        x=round(config.imprint_position_xy[0]*max(0,width-text_w))
        y=round(config.imprint_position_xy[1]*max(0,height-text_h))
    glyph=np.zeros((height,width),np.float32)
    used_h=min(text_h,height-y);used_w=min(text_w,width-x)
    if used_h > 0 and used_w > 0:glyph[y:y+used_h,x:x+used_w]=ink[:used_h,:used_w]
    if style == "lab_edge":
        underline_y=min(height-1,y+text_h+1)
        glyph[underline_y,x:min(width,x+text_w)]=.45
    if style == "laser_dot":
        mask = _laser_dot_mask(glyph, font_size)
    elif style == "optical_amber":
        sigma = max(0.30, float(font_size) / 80.0)
        mask = cv2.GaussianBlur(glyph, (0, 0), sigmaX=sigma, sigmaY=sigma)
    else:
        mask = glyph
    np.clip(mask, 0.0, 1.0, out=mask)
    from .io_utils import _apply_exif_orientation_array
    return _apply_exif_orientation_array(mask.astype(np.float32,copy=False),orientation)


def _laser_dot_mask(glyph: np.ndarray, font_size: int) -> np.ndarray:
    height, width = glyph.shape
    block = max(2, int(round(font_size / 11.0)))
    rows,columns=int(math.ceil(height/block)),int(math.ceil(width/block))
    if rows == 0 or columns == 0:
        return glyph
    padded=np.zeros((rows*block,columns*block),np.float32)
    padded[:height,:width]=glyph
    # Area occupancy catches fine strokes between dot centres. Point samples
    # previously lost those strokes and even whole digits at preview sizes.
    coverage=padded.reshape(rows,block,columns,block).mean(axis=(1,3))
    mask = np.zeros_like(glyph, dtype=np.float32)
    on = coverage > .10
    if not np.any(on):
        return glyph
    ys, xs = np.nonzero(on)
    radius=max(0, int(round(block*.28)))
    for row,column in zip(ys,xs):
        cv2.circle(mask,(int(column*block+block//2),int(row*block+block//2)),radius,1.,-1)
    return mask


def _imprint_font(size: int,label: str = ""):
    candidates=_IMPRINT_FONT_CANDIDATES if any(ord(char)>127 for char in label) else _IMPRINT_LATIN_FONT_CANDIDATES+_IMPRINT_FONT_CANDIDATES
    for path in candidates:
        if not path.is_file():
            continue
        try:
            return ImageFont.truetype(str(path), size=int(size))
        except OSError:
            continue
    return ImageFont.load_default()

