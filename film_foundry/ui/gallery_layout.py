"""Photo geometry and compact list metadata for the desktop library."""
from datetime import datetime
from pathlib import Path

from film_foundry.ui.curve_editor import text


HEIGHTS = {'sparse': 180, 'medium': 126, 'dense': 88}


def wall_tiles(ratios, width, target, spacing):
    """Fit each full row to the viewport, keeping a short final row at target size."""
    tiles = []
    start = 0
    available = max(1, width - spacing * 2 - 1)
    while start < len(ratios):
        end = start
        total = 0.
        while end < len(ratios):
            trial = total + ratios[end]
            room = available - (end - start + 1)*16 - (end - start)*spacing
            if end > start and room / trial < target:
                previous = (room + 16 + spacing) / total
                if previous - target <= target - room / trial:
                    break
            total = trial
            end += 1
            if room <= total * target:
                break
        count = end - start
        room = max(count, available - count*16 - (count-1)*spacing)
        height = room / total
        if end == len(ratios) and height > target * 1.18:
            height = target
        # Round cumulative widths so adjacent tiles share all rounding remainders.
        used = 0
        fraction = 0.
        for ratio in ratios[start:end]:
            fraction += ratio * height
            boundary = round(fraction)
            tiles.append((16 + max(1,boundary-used), max(1,round(height))))
            used = boundary
        start = end
    return tiles


def image_details(path):
    """Read header fields in the thumbnail worker. No RGB decode or GPS lookup."""
    from PIL import Image
    try:
        with Image.open(path) as image:
            width, height = image.size
            tags = image.getexif()
            if image.format=='TIFF':
                width,height=image.tag_v2.get(256,width),image.tag_v2.get(257,height)
            if tags.get(274) in (5,6,7,8):
                width,height = height,width
            exposure = tags.get_ifd(34665) if 34665 in tags else tags
            details = []
            model = tags.get(272)
            if isinstance(model,str) and model.strip():details.append(model.strip())
            for tag, pattern in ((37386,'{:g} mm'),(33437,'f/{:g}'),(34855,'ISO {:g}')):
                value = exposure.get(tag)
                if value:
                    try:details.append(pattern.format(float(value)))
                    except (ValueError,TypeError,ZeroDivisionError):pass
            return f'{width} × {height}', ' · '.join(details)
    except (OSError,ValueError,TypeError,KeyError,OverflowError,SyntaxError,Image.DecompressionBombError):
        if Path(path).suffix.lower() in ('.tif','.tiff'):
            from film_foundry.core.io_utils import probe_image_dimensions
            try:
                width,height=probe_image_dimensions(path)
                return f'{width} × {height}', ''
            except (OSError,ValueError):
                pass
        return '', ''


def file_details(entry):
    size = entry.get('bytes')
    if size is None:weight = ''
    elif size >= 1024**2:weight = f'{size/1024**2:.1f} MiB'
    elif size >= 1024:weight = f'{size/1024:.0f} KiB'
    else:weight = f'{size} B'
    when = entry.get('time')
    try:date = datetime.fromtimestamp(when).strftime('%Y-%m-%d %H:%M') if when else ''
    except (ValueError,OSError,OverflowError):date = ''
    return ' · '.join(filter(None,(Path(entry['path']).suffix[1:].upper(),weight))), date


def stack_materials(entry, families):
    keys = entry.get('library_families') or {run.get('family') for run in entry.get('runs',())}
    if not keys and entry.get('family'):keys={entry['family']}
    return ' / '.join(text(zh,en) for key,zh,en in families if key in keys)
