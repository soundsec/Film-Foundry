"""Local film-gate silhouettes. Recipes carry their own copy of the coverage."""
import base64
from pathlib import Path
from uuid import uuid4

import numpy as np
from PIL import Image, ImageOps

from film_foundry.app.paths import app_root
from film_foundry.contracts.insect_silhouette import SIDE, silhouette_pixels
from film_foundry.core.atomic_io import atomic_write_json, strict_json_load


def fit_mask(mask):
    bounds = mask.getbbox()
    if bounds is None:
        raise ValueError('剪影为空 / Empty silhouette')
    mask = mask.crop(bounds)
    longest = max(mask.size)
    size = tuple(max(1, round(n * (SIDE - 4) / longest)) for n in mask.size)
    mask = mask.resize(size, Image.Resampling.LANCZOS)
    canvas = Image.new('L', (SIDE, SIDE))
    canvas.paste(mask, ((SIDE - size[0]) // 2, (SIDE - size[1]) // 2))
    return canvas


def import_mask(path):
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert('RGBA')
    alpha = image.getchannel('A')
    if alpha.getextrema()[0] < 255:
        return fit_mask(alpha)
    gray = image.convert('L')
    if gray.getextrema()[0] == gray.getextrema()[1]:
        raise ValueError('需要有背景对比的剪影 / The silhouette needs a contrasting background')
    # Estimate polarity from the border, so either black or white ink works.
    values = np.asarray(gray)
    background = int(np.median(np.concatenate((values[0], values[-1], values[:, 0], values[:, -1]))))
    if background >= 128:
        gray = gray.point(lambda x: max(0, background - x) * 255 / background)
    else:
        gray = gray.point(lambda x: max(0, x - background) * 255 / (255 - background))
    return fit_mask(gray)


def make_silhouette(name, mask):
    value = {'name': name.strip(), 'mask64': base64.b64encode(fit_mask(mask).tobytes()).decode('ascii')}
    silhouette_pixels(value)
    return value


class InsectLibrary:
    def __init__(self, directory=None):
        self.directory = Path(directory) if directory is not None else app_root() / 'user_presets' / 'insects'

    def entries(self):
        records, unreadable = [], []
        for path in self.directory.glob('*.json'):
            try:
                value = strict_json_load(path)
                silhouette_pixels(value)
                records.append((path, value))
            except (ValueError, OSError) as exc:
                unreadable.append(f'{path.name}: {exc}')
        return sorted(records, key=lambda r: (r[1]['name'].casefold(), r[0].name)), unreadable

    def save(self, value):
        silhouette_pixels(value)
        path = self.directory / (uuid4().hex + '.json')
        atomic_write_json(path, value)
        return path
