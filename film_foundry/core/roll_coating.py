"""Sample coating and factory light fields in millimetres on a strip or sheet."""
from dataclasses import dataclass
from math import isfinite

import numpy as np

from .film_border import half_frame_margin, picture_gate, vertical_transport
from film_foundry.contracts.roll_coating import ARTWORK, has_layer_stock

# Along transport, across transport and nominal frame pitch, in mm.
EXTRA_GATES = {"110": (17., 13., 19.), "120": (56., 56., 58.),
               "6x4.5": (41.5, 56., 43.5), "6x6": (56., 56., 58.),
               "6x7": (69., 56., 71.), "6x9": (82.6, 56., 84.6), "4x5": (120., 96., 122.)}


def design_gate(border, frame_size):
    if (not border.enabled and border.format_key == "135" and border.imprint_pair_gate is None
            and frame_size == "4x5"):
        return frame_size
    return picture_gate(border, frame_size)


def has_field(pattern, field):
    if not pattern or pattern.get("model") != ARTWORK:
        return bool(pattern) and field == "silver"
    rows = pattern["shapes"]
    if pattern.get("imprint", {}).get("layer") == field and pattern["imprint"]["strength"]:
        return True
    if field == "base":
        return any(any(r.get("base_cmy", ())) for r in rows)
    if field == "reserve":
        return any(r.get("reserve") for r in rows)
    if field == "silver":
        return pattern["stripe"] is not None or any(r["silver"] is not None for r in rows)
    if field == "flash":
        rig = pattern.get("lighting")
        if rig and rig["enabled"] and any(lamp.get("enabled", True) for lamp in rig["lights"]):
            return True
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


def layer_stock_regions(u, v, pattern, selected):
    """Yield disjoint regions per layer. Later shapes take precedence, even at 100%."""
    claimed = {}
    for row in reversed(pattern["shapes"]):
        stock = row.get("layer_stock")
        if not stock:
            continue
        targets = stock.keys() & selected
        if not targets:
            continue
        mask = shape_mask(u, v, row, pattern["repeat_mm"])
        if not mask.any():
            continue
        for key in targets:
            previous = claimed.get(key)
            active = mask if previous is None else mask & ~previous
            claimed[key] = mask if previous is None else mask | previous
            yield key, active, stock[key]


def sample_field(u, v, pattern, field, *, sheet=False):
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
    elif field == "reserve":
        result = np.zeros(size, np.float32)
    elif field == "flash" and artwork and pattern.get("lighting", {}).get("enabled"):
        from .light_field import factory_dose
        result = factory_dose(u, v, pattern["lighting"], pattern["repeat_mm"], sheet=sheet)
    elif field == "coupler":
        result = np.ones((*size, 3), np.float32)
    else:
        result = np.zeros((*size, 3), np.float64 if field == "flash" and artwork else np.float32)
    if not artwork:
        return result
    if pattern.get("imprint", {}).get("layer") == field and pattern["imprint"]["strength"]:
        from .material_imprint import imprint_field
        result += imprint_field(u, v, pattern["imprint"])
        if field == "reserve":
            np.clip(result, 0., 1., out=result)
    repeat = pattern["repeat_mm"]
    for row in pattern["shapes"]:
        if field == "silver":
            if row["silver"] is not None:
                result[shape_mask(u, v, row, repeat)] = row["silver"]
        elif field == "reserve":
            # A stencil keeps the strongest exclusion where outlines overlap.
            if row.get("reserve"):
                np.maximum(result, row["reserve"], out=result, where=shape_mask(u, v, row, repeat))
        elif field == "coupler":
            if row["coupler_cmy"] is not None:
                result[shape_mask(u, v, row, repeat)] = row["coupler_cmy"]
        elif field == "flash":
            if row["dose"] and any(row["light_rgb"]):
                from .roll_beams import beam_weight
                energy = np.asarray(row["light_rgb"], np.float32) * row["dose"]
                result += beam_weight(u, v, row, repeat)[..., None] * energy
        elif field == "base":
            if any(row.get("base_cmy", ())):
                result[shape_mask(u, v, row, repeat)] += row["base_cmy"]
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
    rebate_bottom: int | None = None

    @property
    def margins(self):
        return self.rebate, self.rebate if self.rebate_bottom is None else self.rebate_bottom

    def __post_init__(self):
        if self.gate not in ("135", "half_frame", "half_pair") and self.gate not in EXTRA_GATES:
            raise ValueError("Unknown artwork gate")
        if type(self.vertical) is not bool or any(type(v) is not int for v in
                (self.slot, self.height, self.width, self.rebate)):
            raise ValueError("Invalid roll window coordinates")
        if (type(self.loading_offset_mm) not in (float, int) or not isfinite(self.loading_offset_mm)
                or abs(self.loading_offset_mm) > EXTRA_GATES.get(self.gate, (0., 0., 38.))[2]/2):
            raise ValueError("Invalid roll loading offset in mm")
        cross = self.width if self.vertical else self.height
        if (min(self.slot, self.height, self.width) < 1
                or any(type(n) is not int or n < 0 for n in self.margins) or sum(self.margins) >= cross):
            raise ValueError("Invalid roll window extent")

    @classmethod
    def from_record(cls, value):
        if value is None:
            return None
        if not isinstance(value, dict) or set(value)-{"rebate_bottom"} != {"gate", "slot", "vertical", "height", "width", "rebate", "loading_offset_mm"}:
            raise ValueError("Invalid frozen roll window")
        return cls(**value)

    @classmethod
    def from_gate(cls, border, shape, rebate=0, *, frame_size=None, rebate_bottom=None):
        h, w = map(int, shape[:2])
        # Native pairs carry two half-frame pitches, including the masked margins.
        physical = design_gate(border, frame_size)
        gate = "half_pair" if border.imprint_pair_gate == "pair" else physical
        step = EXTRA_GATES[gate][2] if gate in EXTRA_GATES else (38. if gate == "135" else 19.)
        return cls(gate, border.strip_frame_index or 1,
                   vertical_transport(border, w, h, gate=physical), h, w, rebate,
                   border.loading_offset * step, rebate_bottom)

    def _along_mm(self, pixel, length):
        if self.gate in EXTRA_GATES:
            width, _, pitch = EXTRA_GATES[self.gate]
            return 19. + (self.slot-1)*pitch + (pixel/length-.5)*width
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
        height_mm = EXTRA_GATES[self.gate][1] if self.gate in EXTRA_GATES else 24.
        mm_per_row = height_mm/(across-sum(self.margins))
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
            yield slice(start, stop), u-self.loading_offset_mm, v+(12.-height_mm/2)

    def flash(self, pattern, u, v):
        return sample_field(u, v, pattern, "flash", sheet=self.gate in EXTRA_GATES)

    def coating(self, pattern, row_start=0, count=None):
        if not has_field(pattern, "reserve"):
            return None
        height = self.height if count is None else count
        area = np.empty((height, self.width), np.float32)
        for rows, u, v in self.blocks(row_start, height):
            np.subtract(1., sample_field(u, v, pattern, "reserve"), out=area[rows])
        return area

    def coat_stock(self, state, pattern, row_start=0, *, coating_ids=None):
        """A reserved spot has no imaging inventory, even in a reversal bath."""
        if has_layer_stock(pattern):
            if not coating_ids or len(coating_ids) != state.halide.shape[-1]:
                raise ValueError("逐层库存需要分层潜影 / Layer stock requires physical emulsion pools")
            indices = {key: index for index, key in enumerate(coating_ids)}
            for rows, u, v in self.blocks(row_start, len(state.halide)):
                for key, mask, ratios in layer_stock_regions(u, v, pattern, indices):
                    index = indices[key]
                    for pool, ratio in ((state.halide, ratios["silver"]), (state.coupler, ratios["coupler"])):
                        if pool is not None and ratio != 1.:
                            part = pool[rows, :, index]
                            np.multiply(part, ratio, out=part, where=mask)
        area = self.coating(pattern, row_start, len(state.halide))
        if area is None:
            return
        state.emulsion_coverage = area
        for pool in (state.halide, state.coupler, *(state.bath_dyes or {}).values()):
            if pool is not None:
                pool *= area[..., None]
        state.developability[area == 0.] = 0.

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
