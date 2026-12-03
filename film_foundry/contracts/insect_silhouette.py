"""Self-contained 8-bit coverage for a custom film-gate insect."""
import base64
import binascii


SIDE = 64
INSECT_SIZES = {'small': .55, 'normal': 1., 'large': 2.2}


def insect_scale(size):
    if not isinstance(size, str) or size not in INSECT_SIZES:
        raise ValueError('Unknown film-gate insect size')
    return INSECT_SIZES[size]


def silhouette_pixels(value):
    if not isinstance(value, dict) or set(value) != {'name', 'mask64'}:
        raise ValueError('Invalid insect silhouette')
    name = value['name']
    if not isinstance(name, str) or not name.strip() or len(name) > 80 or not name.isprintable():
        raise ValueError('Invalid insect name')
    encoded = value['mask64']
    if not isinstance(encoded, str) or len(encoded) != 4 * ((SIDE * SIDE + 2) // 3):
        raise ValueError('Invalid insect mask size')
    try:
        pixels = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError('Invalid insect mask encoding') from exc
    if len(pixels) != SIDE * SIDE or not any(pixels):
        raise ValueError('Empty or invalid insect mask')
    return pixels
