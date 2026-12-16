"""Estimate the exposure that formed a negative using a same-process reference strip.

The resulting positive renders estimated exposure in sRGB. A stock-specific
profile reverses that stock's measured tonal response; a separated profile
also reverses its modeled dye and receptor mixing.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, PngImagePlugin

from film_foundry.core.atomic_io import atomic_output_path
from film_foundry.core.color import linear_to_srgb
from film_foundry.core.negative_densitometry import negative_wedge_positive, print_filter_density
from film_foundry.core.negative_io import load_developed_medium_for_scan


def export_positive(source, profile_path, target, blank_roi=None):
    source, profile_path, target = map(Path, (source, profile_path, target))
    if target.suffix.lower() != '.png' or target.resolve() in (source.resolve(), profile_path.resolve()):
        raise ValueError('Choose a separate PNG output')
    profile = json.loads(profile_path.read_text(encoding='utf-8-sig'))
    if profile.get('model') not in ('neutral_negative_wedge_rgb_v1', 'separated_negative_wedge_rgb_v1'):
        raise ValueError('Unknown negative wedge profile')
    medium = load_developed_medium_for_scan(source)
    if medium.image_polarity != 'negative' or medium.view_mode != 'transmissive' or medium.optical_density_rgb is None:
        raise ValueError('Choose a transmissive negative with an archived optical density master')
    density = medium.optical_density_rgb
    blank = profile['blank_density_rgb']
    if blank_roi is not None:
        x, y, w, h = blank_roi
        if min(x, y) < 0 or min(w, h) < 1 or x+w > density.shape[1] or y+h > density.shape[0]:
            raise ValueError('Blank rectangle must be inside the archived optical image')
        blank = np.median(density[y:y+h, x:x+w], axis=(0, 1)).tolist()
    calibration = (density, profile['blank_density_rgb'], profile['relative_exposure'], profile['wedge_density_rgb'])
    separation = {}
    if profile['model'] == 'separated_negative_wedge_rgb_v1':
        from film_foundry.core.negative_separation import separated_negative_positive
        separation = {key: profile[key] for key in ('density_from_records', 'primary_secondary_white_response')}
        linear, counts = separated_negative_positive(*calibration, separation['density_from_records'],
                                                      separation['primary_secondary_white_response'], sample_blank=blank)
    else:
        linear, counts = negative_wedge_positive(*calibration, sample_blank_density_rgb=blank)
    record = dict(model=profile['model'], source=source.name, profile=profile_path.name,
                  calibration_blank_density_rgb=profile['blank_density_rgb'],
                  relative_exposure=profile['relative_exposure'], wedge_density_rgb=profile['wedge_density_rgb'],
                  blank_density_rgb=blank, blank_roi=blank_roi, print_filter_density_rgb=print_filter_density(blank),
                  above_display_white_rgb=np.count_nonzero(linear > 1., axis=(0, 1)).tolist(), **separation, **counts)
    info = PngImagePlugin.PngInfo()
    info.add_text('FilmFoundryNegativeWedge', json.dumps(record, allow_nan=False))
    pixels = np.rint(linear_to_srgb(linear, consume_input=True) * 255).astype(np.uint8)
    with atomic_output_path(target) as tmp:
        Image.fromarray(pixels).save(tmp, format='PNG', pnginfo=info)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('profile', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--blank-roi', type=int, nargs=4, metavar=('X', 'Y', 'W', 'H'),
                        help='Unexposed developed area inside the archived density master')
    args = parser.parse_args()
    print(json.dumps(export_positive(args.source, args.profile, args.output, args.blank_roi), indent=2))


if __name__ == '__main__':
    main()
