"""Measurements in linear sensor RGB, before device encoding and display."""
from threading import Lock

import numpy as np


class CaptureMeter:
    """Reduce disjoint capture tiles without retaining another full-size image."""

    def __init__(self):
        self._lock = Lock()
        self.pixels = 0
        self.high = np.zeros(4, dtype=np.int64)
        self.low = np.zeros(4, dtype=np.int64)
        self.minimum = np.ones(3)
        self.maximum = np.zeros(3)
        self.render_anchor = None

    def observe(self, samples, repeats=1):
        # Three channel counts and the number of pixels hitting any channel.
        if not repeats:
            return
        samples = np.asarray(samples)
        height, width, _ = samples.shape
        rows = max(1, 65536 // width)
        high = np.zeros(4, dtype=np.int64)
        low = np.zeros(4, dtype=np.int64)
        minimum = np.ones(3)
        maximum = np.zeros(3)
        for start in range(0, height, rows):
            chunk = samples[start:start + rows]
            any_high = np.zeros(chunk.shape[:2], dtype=bool)
            any_low = np.zeros_like(any_high)
            for channel in range(3):
                values = chunk[..., channel]
                above, below = values >= 1., values <= np.float32(1e-6)
                high[channel] += np.count_nonzero(above)
                low[channel] += np.count_nonzero(below)
                any_high |= above
                any_low |= below
                minimum[channel] = min(minimum[channel], values.min())
                maximum[channel] = max(maximum[channel], values.max())
            high[3] += np.count_nonzero(any_high)
            low[3] += np.count_nonzero(any_low)
        with self._lock:
            self.pixels += height * width * repeats
            self.high += high * repeats
            self.low += low * repeats
            self.minimum = np.minimum(self.minimum, minimum)
            self.maximum = np.maximum(self.maximum, maximum)

    def record(self, reference, source, *, domain="linear_sensor", exposure="same_capture"):
        if not self.pixels:
            raise ValueError("Empty scan measurement")
        readings = {
            "domain": domain, "pixels": self.pixels,
            "reference_source": source, "reference_exposure": exposure,
            "at_ceiling_rgb": self.high[:3].tolist(), "at_floor_rgb": self.low[:3].tolist(),
        }
        if reference is not None:
            base = np.asarray(reference, dtype=float).reshape(3)
            readings.update(reference_rgb=base.tolist(),
                            reference_at_ceiling_rgb=(base >= 1.).tolist(),
                            reference_at_floor_rgb=(base <= np.float32(1e-6)).tolist(),
                            min_net_density_rgb=net_density(self.maximum, base).tolist(),
                            max_net_density_rgb=net_density(self.minimum, base).tolist())
        return {"capture_measurement": readings,
                "scanner_saturation_fraction": float(self.high[3] / self.pixels),
                "scanner_floor_fraction": float(self.low[3] / self.pixels)}


def net_density(sample, reference):
    """Signed channel density relative to the reference, including negative values."""
    return np.log10(np.maximum(reference, 1e-6)) - np.log10(np.maximum(sample, 1e-6))


def inverse_device_curves(curves):
    """Inverse points for a one-to-one device encoding over the sensor range."""
    from film_foundry.model.config import normalize_scanner_color_curve_rgb
    inverse = []
    for channel in normalize_scanner_color_curve_rgb(curves):
        x, y = np.asarray(channel).T
        if x[0] != 0 or x[-1] != 1 or np.any(y < 0) or np.any(y > 1):
            return None
        if np.all(np.diff(y) < 0):
            x, y = x[::-1], y[::-1]
        elif not np.all(np.diff(y) > 0):
            return None
        inverse.append((y, x))
    return inverse


def decode_device_rgb(samples, inverse):
    array = np.asarray(samples, dtype=np.float32)
    decoded = np.empty_like(array)
    for channel, (values, linear) in enumerate(inverse):
        decoded[..., channel] = np.interp(array[..., channel], values, linear)
    return np.clip(decoded, 1e-6, 1., out=decoded)


def linear_manual_reference(scanner, curves):
    """Read an old encoded pick using the device that made it."""
    from film_foundry.core.scanner import scanner_color_curve_is_active
    value = scanner.base_reference_rgb
    if value is None or scanner.base_reference_space == "linear_sensor" or not scanner_color_curve_is_active(curves):
        return value
    inverse = inverse_device_curves(curves)
    if inverse is None:
        raise ValueError("旧片底样本经过不可逆设备曲线，请重新选取空白片边。 / Resample the film edge in linear RGB.")
    return tuple(float(v) for v in decode_device_rgb(value, inverse))
