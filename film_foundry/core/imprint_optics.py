"""Film-plane laser pulses with finite spot and motion during each pulse."""

from functools import lru_cache
import math

import cv2
import numpy as np
from PIL import Image, ImageDraw

MODEL = "laser_spot_v1"
LIMITS = {"pitch_um": (25., 300.), "core_fwhm_um": (15., 350.),
          "skirt_fraction": (0., .6), "skirt_ratio": (1.25, 6.), "feed_um": (0., 500.)}
DEFAULTS = dict(model=MODEL, pitch_um=60., core_fwhm_um=56., skirt_fraction=.08,
                skirt_ratio=3., feed_um=8.)


def normalize_imprint_optics(value):
    if value is None:
        return None
    if not isinstance(value, dict) or value.keys() != DEFAULTS.keys() or value["model"] != MODEL:
        raise ValueError("Invalid film_border.imprint_optics model or fields")
    result = {"model": MODEL}
    for key, (low, high) in LIMITS.items():
        number = value[key]
        if type(number) not in (float, int) or not low <= number <= high:
            raise ValueError(f"Invalid film_border.imprint_optics.{key}")
        result[key] = float(number)
    return result


def laser_styles():
    """Independent plate settings. Lettering, colour and lamp EV stay with the frame."""
    def style(font, scale, x, y, **optics):
        return dict(imprint_style="laser_dot", imprint_font=font, imprint_scale=scale,
                    imprint_side="top" if y < .5 else "bottom", imprint_position_xy=(x, y),
                    imprint_gate_locked=True, imprint_optics=dict(DEFAULTS, **optics))

    return {
        "record": style("legacy", 1.12, .95, .95),
        "matrix": style("legacy", 1.35, .05, .95, pitch_um=110., core_fwhm_um=65.,
                        skirt_fraction=.045, feed_um=0.),
        "digital": style("seven_segment_narrow", 1.10, .95, .95, pitch_um=50., core_fwhm_um=48.),
        "caption": style("legacy", 1.13, .5, .05, pitch_um=40., core_fwhm_um=50.,
                         skirt_fraction=.13, feed_um=40.),
    }


def _gate_um(config, vertical):
    from .roll_coating import EXTRA_GATES
    if config.imprint_pair_gate is not None:
        along, across = 38., 24.
    elif config.formation_mode == "sprocket_panorama":
        along, across = 36., 35.
    elif config.format_key == "half_frame":
        along, across = 18., 24.
    else:
        along, across, _ = EXTRA_GATES.get(config.format_key, (36., 24., 38.))
    width, height = (across, along) if vertical else (along, across)
    return width * 1000., height * 1000.


def _display_plate(label, face, size, limit, font_loader):
    from film_foundry.contracts.exposure_glyphs import ROWS
    from .imprint_glyphs import render_display_text
    # Keep the seven-segment digits. Reserve a blank character cell for each
    # unsupported symbol and draw it with the camera back's regular typeface.
    cells = "".join(c if ord(c) in ROWS else " " for c in label)
    plate = render_display_text(cells, face, size, limit)
    if cells == label:
        return plate
    image = Image.fromarray(plate)
    draw = ImageDraw.Draw(image)
    advance = image.width / (len(label) - .15)
    font = font_loader(max(1, round(.84 * advance)), label)
    for i, char in enumerate(label):
        if cells[i] != char:
            draw.text(((i + .425) * advance, image.height / 2), char, fill=255, font=font, anchor="mm")
    return np.asarray(image)


def _pulse_coverage(config, label, font_loader, width, height):
    # A raster of the lettering only. Its resolution follows the print head,
    # independent of preview size or subsequent scanning.
    samples = 6
    pitch = config.imprint_optics["pitch_um"]
    size = max(4, round(.045 * config.imprint_scale * min(width, height) * samples / pitch))
    limit = max(1, int(.91 * width / pitch)) * samples
    if config.imprint_font == "legacy":
        font = font_loader(size, label)
        x0, y0, x1, y1 = font.getbbox(label)
        if x1 - x0 > limit:
            font = font_loader(max(1, int(size * limit / (x1 - x0))), label)
            x0, y0, x1, y1 = font.getbbox(label)
        strip = Image.new("L", (max(1, min(limit, x1 - x0)), max(1, y1 - y0)))
        ImageDraw.Draw(strip).text((-x0, -y0), label, font=font, fill=255)
        glyph = np.asarray(strip)
    else:
        glyph = _display_plate(label, config.imprint_font, size, limit, font_loader)
    rows, columns = (max(1, round(n / samples)) for n in glyph.shape)
    return cv2.resize(glyph, (columns, rows), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.


@lru_cache(maxsize=1)
def _normal_tables():
    # Standard normal CDF and its primitive. Linear interpolation gives
    # subpixel cell integrals without sampling a large 2-D superscaled gate.
    z = np.linspace(-7., 7., 16385)
    cdf = np.fromiter((.5 * math.erfc(-x / math.sqrt(2.)) for x in z), np.float64)
    primitive = z * cdf + np.exp(-.5 * z * z) / math.sqrt(2. * math.pi)
    return z, cdf, primitive


def _integral(x, sigma, travel):
    grid, cdf, primitive = _normal_tables()
    if travel <= sigma * .001:
        return np.interp(x / sigma, grid, cdf, left=0., right=1.)
    # The pulse illuminates a line uniformly over its dwell time. The two
    # primitive evaluations integrate all intermediate head positions.
    def ramp(z):
        return np.where(z >= grid[-1], z, np.interp(z, grid, primitive, left=0.))
    return (ramp((x + travel / 2) / sigma) - ramp((x - travel / 2) / sigma)) * (sigma / travel)


def _spread(src, centers, length, sigma, travel):
    """Integrate a row of pulses over output pixels, skipping unlit cells."""
    radius = 6 * sigma + .5 * travel
    start = max(0, math.floor(centers[0] - radius))
    stop = min(length, math.ceil(centers[-1] + radius))
    target = np.zeros((src.shape[0], stop - start), np.float32)
    active = np.flatnonzero(np.any(src, axis=0))
    # Evaluate the kernel on the short support at each distinct subpixel
    # phase. Chunking keeps the temporary table small for broad skirts.
    count = min(stop - start, math.ceil(2 * radius) + 1)
    edges = np.arange(count + 1)
    batch = max(1, 32768 // len(edges))
    for index in range(0, len(active), batch):
        ids = active[index:index + batch]
        left = np.floor(centers[ids] - radius).astype(np.intp).clip(start, stop - count)
        delta = left[:, None] + edges - centers[ids, None]
        weights = np.diff(_integral(delta, sigma, travel), axis=1).clip(min=0.).astype(np.float32)
        for column, offset, kernel in zip(ids, left - start, weights):
            target[:, offset:offset + count] += src[:, column, None] * kernel
    return slice(start, stop), target


def render_laser(shape, config, label, font_loader, *, vertical=False, detail=False):
    """Return additive dose per pixel area. The optional proof shows the first pulses."""
    width, height = _gate_um(config, vertical)
    coverage = _pulse_coverage(config, label, font_loader, width, height)
    optics = config.imprint_optics
    pitch = optics["pitch_um"]
    if detail:
        # Leave a margin of real pulses beyond the visible detail crop.
        coverage = coverage[:, :96]
        width, height = pitch * 64, pitch * (coverage.shape[0] + 4)
        x = y = pitch * 2
        scale = min(12., 320. / (coverage.shape[0] + 4))
        shape = round(height * scale / pitch), round(width * scale / pitch)
    else:
        free_x, free_y = width - coverage.shape[1] * pitch, height - coverage.shape[0] * pitch
        if config.imprint_position_xy is None:
            x = .045 * width
            y = .014 * height if config.imprint_side == "top" else free_y - .014 * height
            y = min(max(0., y), free_y)
        else:
            x = free_x * config.imprint_position_xy[0]
            y = free_y * config.imprint_position_xy[1]
    sy, sx = shape[0] / height, shape[1] / width
    cx = (x + pitch * (np.arange(coverage.shape[1]) + .5)) * sx
    cy = (y + pitch * (np.arange(coverage.shape[0]) + .5)) * sy
    # Nominal illuminated area of a dot on the original 0.28-pitch plate.
    # Broadening redistributes dose. Only the gate edges can remove it.
    dose = math.pi * (.28 * pitch)**2 * sx * sy
    core = optics["core_fwhm_um"] / math.sqrt(8. * math.log(2.))
    skirt = optics["skirt_fraction"]
    travel = optics["feed_um"]
    mask = np.zeros(shape, np.float32)
    for fraction, sigma in ((1 - skirt, core), (skirt, core * optics["skirt_ratio"])):
        if not fraction:
            continue
        columns, row_dose = _spread(coverage, cx, shape[1], sigma * sx, 0. if vertical else travel * sx)
        rows, patch = _spread(row_dose.T, cy, shape[0], sigma * sy, travel * sy if vertical else 0.)
        mask[rows, columns] += patch.T * (fraction * dose)
    return mask
