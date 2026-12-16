"""Portable artwork import for film and independent media."""
from pathlib import Path

from film_foundry.contracts.roll_coating import STAMP_EDGE, imprint, sheet_artwork, validate_halide_pattern
from film_foundry.core.atomic_io import atomic_write_json, strict_json_load


def import_imprint(path, layer="base"):
    from PIL import Image, ImageOps
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGBA")
        image.thumbnail((STAMP_EDGE, STAMP_EDGE), Image.Resampling.LANCZOS)
        return imprint(*image.size, image.tobytes(), layer=layer)


def load_artwork(path, *, sheet=False):
    payload = strict_json_load(Path(path))
    return (sheet_artwork if sheet else validate_halide_pattern)(payload)


def save_artwork(path, pattern):
    atomic_write_json(Path(path), validate_halide_pattern(pattern))
