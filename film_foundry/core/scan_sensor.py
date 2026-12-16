"""Optional optical spill and finite sensor readout for a single acquisition."""
import numpy as np


def validate_sensor(scanner):
    if type(scanner.sensor_gain_ev) not in (int, float) or not -16 <= scanner.sensor_gain_ev <= 16:
        raise ValueError("scanner.sensor_gain_ev must be between -16 and 16")
    for name in ("dark_signal", "stray_light_fraction"):
        value = getattr(scanner, name)
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError(f"scanner.{name} must be between 0 and 1")
    if type(scanner.stray_light_radius_px) is not int or not 1 <= scanner.stray_light_radius_px <= 512:
        raise ValueError("scanner.stray_light_radius_px must be an integer from 1 to 512")
    if type(scanner.readout_bits) is not int or not 0 <= scanner.readout_bits <= 24:
        raise ValueError("scanner.readout_bits must be an integer from 0 to 24")


def sensor_record(scanner):
    active = scanner.stray_light_fraction or scanner.dark_signal or scanner.readout_bits or scanner.sensor_gain_ev
    return {
        "model": "local_scatter_readout_v1" if active else "ideal",
        "sensor_gain_ev": scanner.sensor_gain_ev,
        "dark_signal": scanner.dark_signal,
        "readout_bits": scanner.readout_bits,
        "stray_light_fraction": scanner.stray_light_fraction,
        "stray_light_radius_px": scanner.stray_light_radius_px if scanner.stray_light_fraction else 0,
    }


def scatter_light(radiance, scanner, border=0):
    """Move a fraction of incident light before sensor response or clipping.

    The generated clear margin is an independent calibration patch. Only the
    captured picture can illuminate its neighbours. Constant light stays constant.
    """
    if not scanner.stray_light_fraction:
        return
    import cv2
    image = radiance[border:-border, border:-border] if border else radiance
    if image.shape[:2] == (1, 1):
        return
    width = 2 * scanner.stray_light_radius_px + 1
    surround = cv2.blur(image, (width, width), borderType=cv2.BORDER_REPLICATE)
    np.subtract(surround, image, out=surround)
    surround *= scanner.stray_light_fraction
    image += surround


def read_sensor(raw, scanner):
    if scanner.dark_signal:
        raw += scanner.dark_signal
    if scanner.sensor_gain_ev:
        raw *= 2. ** scanner.sensor_gain_ev
    np.clip(raw, 1e-6, 1., out=raw)
    if scanner.readout_bits:
        maximum = (1 << scanner.readout_bits) - 1
        raw *= maximum
        np.rint(raw, out=raw)
        raw /= maximum
        # The density interpreter represents readout code zero by its log floor.
        np.maximum(raw, 1e-6, out=raw)


def neighbourhood(scanner, start, stop, height):
    """Input extent and local output slice along one tile axis."""
    radius = scanner.stray_light_radius_px if scanner.stray_light_fraction else 0
    lo = max(0, start - radius)
    return slice(lo, min(height, stop + radius)), slice(start - lo, stop - lo)
