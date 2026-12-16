"""Native strip optics. Only the two exposed edge bands have working buffers."""
from math import ceil, sqrt

import cv2
import numpy as np

from .formed_film_border import _edge_variation, _strip_fields, _strip_number, half_frame_plate, stock_pitch
from .roll_coating import EXTRA_GATES


def _scale(config, layout):
    """Pixels per millimetre along/across transport, independent of caption size."""
    width, height = layout.canvas_size
    if config.formation_mode == "sprocket_panorama":
        return height / 35., height / 35.
    along, across, _ = EXTRA_GATES.get(config.format_key,
                                        (18. if config.format_key == "half_frame" else 36., 24., 0.))
    return width / along, layout.image_rect[3] / across


def _split(rows):
    top, bottom = rows
    yield slice(0, top)
    yield slice(top, top+bottom)


def transport_wear(config, holes, layout):
    """Integrate contact on the loaded wall, then accumulate loss on surviving emulsion."""
    sx, sy = _scale(config, layout)
    reach = max(1, round(.26*sx))
    shoulder = max(1, round(.05*sy))
    right = config.advance_direction == "right"
    passes = config.edge_optics["passes"]
    wear = np.zeros_like(holes)
    for side, band in enumerate(_split(layout.edge_rows)):
        aperture = holes[band]
        if not aperture.any():
            continue
        # One-sided pressure, tapering towards the end of the tooth's contact patch.
        # A clipped perforation continues at the next pitch, never into the other row.
        padded = cv2.copyMakeBorder(aperture, 0, 0, reach, reach, cv2.BORDER_WRAP)
        pressure = cv2.blur(padded, (reach+1, 2*shoulder+1),
                            anchor=(reach if right else 0, shoulder), borderType=cv2.BORDER_CONSTANT)
        pressure = pressure[:, reach:-reach]
        pressure = np.maximum(pressure - aperture, 0.)
        pressure *= min(1., .26*sx/reach) * ((reach+1)/reach)
        pressure *= _edge_variation(config, holes.shape[1], side, 0, shifted=True)
        if config.rebate_pattern_seed is not None:
            # Local ridges along the tooth face. The profile is sampled in stock
            # millimetres, independent of preview resolution and transport rotation.
            half = half_frame_plate(config)
            frame = half[0] if half else _strip_number(config) or 1
            rng = np.random.default_rng([config.rebate_pattern_seed, config.factory_batch, frame, side, 3])
            depth = (np.arange(len(pressure))+.5) / (.095*sy)
            knots = rng.uniform(.45, 1.25, ceil(depth[-1])+1)
            ridges = np.interp(depth, np.arange(len(knots)), knots).astype(np.float32)
            pressure *= (ridges[::-1] if side else ridges)[:, None]
        np.clip(pressure, 0., 1., out=pressure)
        # At each pass only the remaining fraction is subject to new damage.
        wear[band] = 1. - (1. - config.sprocket_wear*pressure)**passes
    return wear


def _scatter(source, sx, sy, *, periodic=False):
    """Finite, unit-area PSF. Large footprints use three variance-matched box passes."""
    sx, sy = max(.35, sx), max(.35, sy)
    pad = ceil(4*sx) if periodic else 0
    if pad:
        source = cv2.copyMakeBorder(source, 0, 0, pad, pad, cv2.BORDER_WRAP)
    if max(sx, sy) <= 6.:
        result = cv2.GaussianBlur(source, (0, 0), sx, sigmaY=sy, borderType=cv2.BORDER_CONSTANT)
    else:
        def boxes(sigma):
            # The variance of an odd, unit-area box with radius r is r(r+1)/3.
            r = int((sqrt(1.+4*sigma*sigma)-1)/2)
            high = round(3*(sigma*sigma-r*(r+1))/(2*r+2))
            return [2*r+1+2*(i < high) for i in range(3)]
        result = source
        for size in zip(boxes(sx), boxes(sy)):
            result = cv2.blur(result, size, borderType=cv2.BORDER_CONSTANT)
    return result[:, pad:-pad] if pad else result


def _spread_into(belt, source, sx, sy, side, colour, *, periodic=False):
    """Filter only non-empty rows, including a guard out to the physical image gate."""
    occupied = np.flatnonzero(np.any(source, axis=1))
    if not occupied.size:
        return
    origin = len(belt)-len(source) if side else 0
    guard = ceil(4*sy)+1
    start = max(0, int(occupied[0])+origin-guard)
    stop = min(len(belt), int(occupied[-1])+origin+guard+1)
    a, b = max(start, origin), min(stop, origin+len(source))
    region = source[a-origin:b-origin]
    if a > start or b < stop:
        region = cv2.copyMakeBorder(region, a-start, stop-b, 0, 0, cv2.BORDER_CONSTANT)
    spread = _scatter(region, sx, sy, periodic=periodic)
    for channel, gain in enumerate(colour):
        if gain:
            belt[start:stop, :, channel] += spread * gain


def transport_fields(config, layout, label):
    """Return masks in physical edge rows plus incident RGB in independently padded rows."""
    stock, full, window = stock_pitch(config, layout)
    marks, holes, _ = _strip_fields(stock, full, label)
    rows = full.edge_rows
    optics = stock.edge_optics
    printed = stock.factory_mark_type in ("laser", "hard") and stock.factory_marks
    halo = optics["mark_halo"] if printed else 0.
    leak = optics["hole_leak"] if full.sprocket_holes else 0.
    sx, sy = _scale(stock, full)
    radius = optics["radius_mm"]
    # A narrow free edge may not contain the whole PSF. Allow it to enter the
    # gate without materialising a full-frame field or mixing the two rebates.
    width, height = full.canvas_size
    guard = max(4*radius if halo else 0., 1. if leak else 0., 1.4 if stock.rebate_glow else 0.)
    extra = min(ceil(guard*sy), (height-sum(rows))//2)
    light_rows = tuple(n+extra if n else 0 for n in rows)
    light = np.zeros((sum(light_rows), width, 3), np.float32)
    lamp = np.asarray(stock.factory_light_color_rgb, np.float32)*(1.8*2**stock.factory_exposure_ev)
    # The scattered fraction is removed from the direct beam. No channel can
    # be created by halation when the corresponding lamp channel is dark.
    diffuse = lamp * np.array((.56, .33, .20), np.float32) * halo
    stray = np.array((.34, .066, .019), np.float32)
    for side, (band, target) in enumerate(zip(_split(rows), _split(light_rows))):
        if not rows[side]:
            continue
        belt = light[target]
        material = slice(-rows[side], None) if side else slice(0, rows[side])
        aperture = holes[band]
        if printed:
            belt[material] = marks[band, :, None]*(lamp-diffuse)
            if halo and diffuse.any():
                _spread_into(belt, marks[band]*(1-aperture), sx*radius, sy*radius, side, diffuse)
        if leak and aperture.any():
            incident = aperture*_edge_variation(stock, width, side, 2, shifted=True)
            _spread_into(belt, incident, .105*sx, .105*sy, side, stray*(1.55*leak), periodic=True)
            _spread_into(belt, incident, .25*sx, .25*sy, side, stray*(.45*leak), periodic=True)
        if stock.rebate_glow:
            # Illumination entering from the cut edge decays in physical distance.
            n = min(len(belt), ceil(1.4*sy))
            depth = (np.arange(n, dtype=np.float32)+.5)/sy
            strength = _edge_variation(stock, width, side, 1, shifted=True)
            profile = np.exp(-depth/.24)[:, None]*strength
            outer = belt[::-1] if side else belt
            outer[:n] += profile[..., None]*(stray*stock.rebate_glow)
    return marks[:, window], holes[:, window], light[:, window], light_rows
