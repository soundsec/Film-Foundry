"""Sample embedded millimetre artwork before exposure or during medium formation."""
import base64
from functools import lru_cache
import math

import cv2
import numpy as np

from .color import srgb_to_linear


@lru_cache(maxsize=4)
def _ink(width, height, encoded, layer):
    pixels = np.frombuffer(base64.b64decode(encoded), np.uint8).reshape(height, width, 4)
    rgb = srgb_to_linear(pixels[..., :3].astype(np.float32)/255.)
    # White stock is unprinted. A projected slide instead emits its light colours.
    field = (rgb if layer == "flash" else 1.-rgb)*(pixels[..., 3:4].astype(np.float32)/255.)
    if layer == "reserve":
        field = field @ np.array([.2126, .7152, .0722], np.float32)
        np.clip(field, 0., 1., out=field)
    field.setflags(write=False)
    return field


def imprint_field(u, v, stamp):
    dx, dy = u-stamp["center_mm"][0], v-stamp["center_mm"][1]
    angle = math.radians(stamp["angle_deg"])
    c, s = math.cos(angle), math.sin(angle)
    coords = (c*dx+s*dy, c*dy-s*dx)
    maps = []
    inside = True
    for axis, pitch, size, pixels in zip(coords, stamp["pitch_mm"], stamp["size_mm"], stamp["pixels"]):
        if pitch:
            axis = (axis+.5*pitch) % pitch-.5*pitch
        inside = inside & (axis >= -.5*size) & (axis < .5*size)
        maps.append(np.atleast_2d(((axis/size+.5)*pixels-.5).astype(np.float32)))
    raster = _ink(*stamp["pixels"], stamp["rgba8"], stamp["layer"])
    # OpenCV remap uses signed 16-bit indices internally, even on a wide drum scan.
    result = np.empty(maps[0].shape + raster.shape[2:], np.float32)
    for start in range(0, result.shape[0], 16384):
        for col in range(0, result.shape[1], 16384):
            part = np.s_[start:start+16384, col:col+16384]
            result[part] = cv2.remap(raster, maps[0][part], maps[1][part], cv2.INTER_LINEAR,
                                     borderMode=cv2.BORDER_REPLICATE)
    result[~np.atleast_2d(inside)] = 0.
    result *= stamp["strength"]
    return result.reshape(np.shape(inside) + raster.shape[2:])
