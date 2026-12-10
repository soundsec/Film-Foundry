"""Sample coating and factory light fields in millimetres on an uncut 135 strip."""
from dataclasses import dataclass
from math import isfinite

import numpy as np

from .film_border import half_frame_margin, vertical_transport
from film_foundry.contracts.roll_coating import ARTWORK


def has_field(pattern, field):
    if not pattern or pattern.get("model") != ARTWORK:
        return bool(pattern) and field == "silver"
    rows = pattern["shapes"]
    if field == "silver":
        return pattern["stripe"] is not None or any(r["silver"] is not None for r in rows)
    if field == "flash":
        return any(r["dose"] and any(r["light_rgb"]) for r in rows)
    if field == "coupler":
        return any(r["coupler_cmy"] is not None for r in rows)
    return any(any(r["dye_cmy"]) for r in rows)


def shape_mask(u, v, row, repeat=0.):
    x, y = u-row["center_mm"][0], v-row["center_mm"][1]
    angle = np.deg2rad(row["angle_deg"])
    c, s = np.cos(angle), np.sin(angle)
    width, height = row["size_mm"]
    if repeat:
        # The nearest copy suffices when projected outlines cannot overlap.
        x = (x + repeat/2) % repeat - repeat/2
        if abs(c)*width + abs(s)*height > repeat:
            from .roll_beams import repeated_aperture
            return repeated_aperture(x, y, row, repeat) > 0
    a = (c*x + s*y)/width + .5
    b = (-s*x + c*y)/height + .5
    if row["kind"] == "rectangle":
        return (a >= 0) & (a < 1) & (b >= 0) & (b < 1)
    if row["kind"] == "ellipse":
        return (a-.5)**2 + (b-.5)**2 <= .25
    inside = np.zeros(a.shape, dtype=bool)
    x0, y0 = row["points"][-1]
    for x1, y1 in row["points"]:
        if y1 != y0:
            inside ^= ((b > y0) != (b > y1)) & (a < (x1-x0)*(b-y0)/(y1-y0)+x0)
        x0, y0 = x1, y1
    return inside


def sample_field(u, v, pattern, field):
    """Sample one manufacturing field. Coordinates are pixel centres in stock mm."""
    artwork = pattern.get("model") == ARTWORK
    stripe = pattern["stripe"] if artwork else pattern
    size = np.broadcast_shapes(u.shape, v.shape)
    if field == "silver":
        if stripe is None:
            result = np.ones(size, np.float32)
        else:
            phase = (u + stripe["slope"]*v)*(2*np.pi/stripe["period_mm"])
            minimum = stripe["minimum_fraction"]
            result = (minimum + (1-minimum)*(.5+.5*np.cos(phase))).astype(np.float32)
    elif field == "coupler":
        result = np.ones((*size, 3), np.float32)
    else:
        result = np.zeros((*size, 3), np.float64 if field == "flash" and artwork else np.float32)
    if not artwork:
        return result
    repeat = pattern["repeat_mm"]
    for row in pattern["shapes"]:
        if field == "silver":
            if row["silver"] is not None:
                result[shape_mask(u, v, row, repeat)] = row["silver"]
        elif field == "coupler":
            if row["coupler_cmy"] is not None:
                result[shape_mask(u, v, row, repeat)] = row["coupler_cmy"]
        elif field == "flash":
            if row["dose"] and any(row["light_rgb"]):
                from .roll_beams import beam_weight
                energy = np.asarray(row["light_rgb"], np.float32) * row["dose"]
                result += beam_weight(u, v, row, repeat)[..., None] * energy
        elif any(row["dye_cmy"]):
            result[shape_mask(u, v, row, repeat)] += row["dye_cmy"]
    return result.astype(np.float32,copy=False)


@dataclass(frozen=True, slots=True)
class RollWindow:
    gate: str
    slot: int
    vertical: bool
    height: int
    width: int
    rebate: int = 0
    loading_offset_mm: float = 0.0

    def __post_init__(self):
        if self.gate not in ("135", "half_frame", "half_pair"):
            raise ValueError("This coating uses 135 full-frame or half-frame stock")
        if type(self.vertical) is not bool or any(type(v) is not int for v in
                (self.slot, self.height, self.width, self.rebate)):
            raise ValueError("Invalid roll window coordinates")
        if (type(self.loading_offset_mm) not in (float, int) or not isfinite(self.loading_offset_mm)
                or abs(self.loading_offset_mm) > 19):
            raise ValueError("Invalid roll loading offset in mm")
        cross = self.width if self.vertical else self.height
        if min(self.slot, self.height, self.width) < 1 or not 0 <= 2*self.rebate < cross:
            raise ValueError("Invalid roll window extent")

    @classmethod
    def from_record(cls, value):
        if value is None:
            return None
        if not isinstance(value, dict) or set(value) != {"gate", "slot", "vertical", "height", "width", "rebate", "loading_offset_mm"}:
            raise ValueError("Invalid frozen roll window")
        return cls(**value)

    @classmethod
    def from_gate(cls, border, shape, rebate=0):
        h, w = map(int, shape[:2])
        # Native pairs carry two half-frame pitches, including the masked margins.
        gate = "half_pair" if border.imprint_pair_gate == "pair" else border.format_key
        return cls(gate, border.strip_frame_index or 1,
                   vertical_transport(border, w, h), h, w, rebate,
                   border.loading_offset * (38.0 if gate == "135" else 19.0))

    def _along_mm(self, pixel, length):
        if self.gate == "135":
            return (self.slot - 1)*38.0 + 1.0 + pixel*36.0/length
        origin = (self.slot - 1)*19.0
        if self.gate == "half_frame":
            return origin + 0.5 + pixel*18.0/length
        pitch = length/2
        side = np.floor(pixel/pitch)
        within = pixel - side*pitch
        margin = min(float(half_frame_margin(round(pitch*18/19))), pitch/3)
        local = np.interp(within, [0, margin, pitch-margin, pitch], [0, 0.5, 18.5, 19])
        return origin + side*19.0 + local

    def blocks(self, row_start, count):
        from .computation_control import checkpoint
        width = self.width
        if row_start < 0 or row_start + count > self.height:
            raise ValueError("Rows fall outside the exposed roll window")
        x = np.arange(width, dtype=np.float64)[None, :] + 0.5
        across = self.width if self.vertical else self.height
        mm_per_row = 24.0/(across-2*self.rebate)
        block_rows = max(1, min(128, 262144 // width))
        for start in range(0, count, block_rows):
            checkpoint()
            stop = min(count, start + block_rows)
            y = np.arange(start+row_start, stop+row_start, dtype=np.float64)[:, None] + 0.5
            if self.vertical:
                u = self._along_mm(y, self.height)
                v = (self.width-x-self.rebate)*mm_per_row
            else:
                u = self._along_mm(x, width)
                v = (y-self.rebate)*mm_per_row
            yield slice(start, stop), u-self.loading_offset_mm, v

    def apply(self, halide, pattern, row_start=0):
        if halide.shape[1] != self.width:
            raise ValueError("Halide width differs from the exposed roll window")
        if has_field(pattern, "silver"):
            for rows, u, v in self.blocks(row_start, len(halide)):
                halide[rows] *= sample_field(u, v, pattern, "silver")[..., None]

    def dye_density(self, film, u, v):
        cmy = sample_field(u, v, film.halide_pattern, "dye")
        return np.maximum(0., cmy @ np.asarray(film.dye_absorption_matrix, np.float32).T)

    def apply_coupler(self, pool, film, row_start=0):
        if pool is None or film.effective_record_count == 1 or not has_field(film.halide_pattern, "coupler"):
            return
        from .film_process.coatings import emulsions, record_indices
        indices = record_indices(emulsions(film), film.effective_record_count) if film.ordered_coatings else None
        for rows, u, v in self.blocks(row_start, len(pool)):
            ratios = sample_field(u, v, film.halide_pattern, "coupler")
            pool[rows] *= ratios if indices is None else ratios[..., indices]
