"""Fixed physical bar modules on the factory plate, before any camera crop."""
from dataclasses import dataclass
from functools import lru_cache
from math import ceil, floor

import numpy as np

from film_foundry.contracts.edge_barcode import code128c_modules
from film_foundry.contracts.edge_composition import barcode_digits, barcode_occurrences
from film_foundry.contracts.edge_marks import block_bar_pattern
from .roll_coating import EXTRA_GATES


@dataclass(frozen=True, slots=True)
class BarcodePlan:
    pitch_mm: float
    box_mm: float
    length_mm: float
    min_length_mm: float
    module_mm: float
    repeats: int
    required_width: int
    units: int


def _pitch(config):
    # The same transport axis as the strip optics. A stock-frame pair is
    # engraved once on the full plate, before selecting either half.
    if config.format_key == "half_frame" and config.factory_repeat != "stock_frame":
        return 18.
    return EXTRA_GATES.get(config.format_key, (36.,))[0]


def _symbol_size(slot):
    if slot[5] != "code128c":
        return 1
    digits = barcode_digits(slot, 0, 0)
    return len(code128c_modules(digits, slot[7]["quiet"] if len(slot) == 8 else 10))


def fit_bar_dimensions(slot, config):
    """Choose a pitch once when switching on fixed-size printing."""
    span = _pitch(config)*slot[3]/1000
    modules = {"blocks": 64, "paired_blocks": 128, "staggered_blocks": 128}.get(slot[5])
    modules = modules or _symbol_size(slot)
    return {"length_mm": max(.1, floor(span*1000+1e-8)/1000),
            "module_mm": min(1., max(.01, floor(span*1000/modules+1e-8)/1000))}


def barcode_plan(slot, config):
    """Length is a budget. Complete symbols include both clear margins."""
    pitch = _pitch(config)
    box = pitch*slot[3]/1000
    options = slot[7]
    length, module = options["length_mm"], options["module_mm"]
    symbol_size = _symbol_size(slot)
    minimum = symbol_size*module
    repeats = floor(min(box, length)/minimum+1e-9)
    units = repeats*symbol_size
    return BarcodePlan(pitch, box, units*module, minimum, module, repeats,
                       ceil(length*1000/pitch-1e-9), units)


def visible_barcodes(slot, config, index, start, end):
    """Only report codes whose actual print run crosses the observed gate."""
    inset = 0.
    if len(slot) == 8 and "length_mm" in slot[7]:
        plan = barcode_plan(slot, config)
        if not plan.units:
            return
        inset = max(0., (slot[3]-plan.length_mm*1000/plan.pitch_mm)/2)
    for left, owner in barcode_occurrences(slot, index, start, end):
        if left+inset < end and left+slot[3]-inset > start:
            yield left, owner


@lru_cache(maxsize=128)
def _motif(batch, owner, style, seed):
    pattern = block_bar_pattern(batch, owner, style, seed)
    bits = np.unpackbits(np.frombuffer(pattern.bits, np.uint8)).reshape(pattern.height, pattern.width)
    # Strip segment padding. The twin tracks use two stencil pixels per
    # clock unit. Repetition continues the motif at its original module pitch.
    if style == "blocks":
        return bits[::6, 8:-8:2]
    return bits[:1, 4:-4]


def metric_tracks(slot, config, owner, pixels, start, stop):
    """Integrate exact module coverage across pixel cells, including subpixel bars."""
    plan = barcode_plan(slot, config)
    if not plan.units:
        return None
    if slot[5] == "code128c":
        digits = barcode_digits(slot, config.factory_batch, owner)
        motif = np.frombuffer(code128c_modules(digits, slot[7]["quiet"]), np.uint8)[None, :]
    else:
        motif = _motif(config.factory_batch, owner, slot[5], config.factory_barcode_seed)
    # Integrate a periodic row via a short prefix table. There is no upscaled
    # bitmap, even for a long strip or a very fine module pitch.
    step = pixels/plan.pitch_mm * plan.module_mm
    edges = np.arange(stop-start+1, dtype=np.float64) - (stop-start)*.5
    phase = np.clip(edges/step + plan.units*.5, 0., plan.units)
    periods, position = np.divmod(phase, motif.shape[1])
    prefix = np.arange(motif.shape[1]+1)
    tracks = []
    for row in motif:
        total = np.concatenate(([0.], np.cumsum(row, dtype=np.float64)))
        area = periods*total[-1] + np.interp(position, prefix, total)
        tracks.append(np.clip(np.diff(area)*step, 0., 1.))
    return np.asarray(tracks, np.float32)
