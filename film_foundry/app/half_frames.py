"""Half-frame gates and diptych scanning. Film coordinates precede output rotation."""
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

from film_foundry.app.workflow import (create_run_directory, develop_image_file, load_formal_photo,
                                       observe_medium_file, scan_medium_output)
from film_foundry.core.color import inverted_photo_exposure, srgb_to_linear
from film_foundry.core.film_border import half_frame_margin as _side_margin
from film_foundry.core.atomic_io import atomic_write_json
from film_foundry.core.computation_control import cancellation_scope
from film_foundry.core.io_utils import probe_image_dimensions, save_image_bundle
from film_foundry.core.sidecar import final_positive_sidecar


def _source_gate_size(path, *, require_size=True):
    if path.suffix.lower() != '.npz':
        return probe_image_dimensions(path)
    from film_foundry.core.formed_film_border import image_gate_rows
    from film_foundry.core.negative_io import (
        _load_medium_metadata, _read_developed_medium_metadata_from_npz, probe_scan_archive_memory,
    )
    from zipfile import BadZipFile
    try:
        info = probe_scan_archive_memory(path)
    except (BadZipFile, EOFError) as exc:
        raise ValueError(f'无法读取底片尺寸 · {path.name}') from exc
    if info is None:
        if not require_size:
            return None  # Independent frames can still use the existing legacy reader.
        raise ValueError(f'无法确定底片方向 · {path.name}')
    width, height = info[:2]
    descriptor = _read_developed_medium_metadata_from_npz(path)
    if not descriptor and path.with_suffix(path.suffix + '.json').is_file():
        _, descriptor, _ = _load_medium_metadata(path)
    medium_header = SimpleNamespace(metadata={'developed_medium': descriptor}, frame_shape=(height, width))
    rows = image_gate_rows(medium_header)
    if rows:
        top, bottom, left, right = rows
        return right - left, bottom - top
    return width, height


class PairDirectionMismatch(ValueError):
    pass


def pair_direction(paths):
    """Compare the visible gates after source orientation, before creating any output."""
    directions = []
    for path in paths:
        width, height = _source_gate_size(Path(path))
        directions.append('landscape' if width > height else 'portrait' if height > width else 'square')
    if len(directions) != 2 or directions[0] != directions[1]:
        raise PairDirectionMismatch('两格的观看方向不同。请选择相同方向的两张照片或底片。')
    return directions[0]


def check_frame_inputs(paths, mode):
    if mode == 'single':
        for path in paths:
            _source_gate_size(Path(path), require_size=False)
        return None
    return pair_direction(paths)


def _fit_gate(image, gate):
    """Fit the entire picture inside an 18×24 gate without stretching it."""
    height, width = gate.shape[:2]
    h, w = image.shape[:2]
    scale = min(1., width / w, height / h)
    size = max(1, round(w * scale)), max(1, round(h * scale))
    if size != (w, h):
        image = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    x, y = (width - size[0]) // 2, (height - size[1]) // 2
    gate[y:y + size[1], x:x + size[0]] = image


def _scan_margin_color(scan):
    image = scan.output_srgb
    axis = scan.metadata.get('visible_rebate_axis')
    if axis == 'vertical':
        return image[0, 0].copy()
    if axis == 'horizontal':
        width = image.shape[1]
        samples = np.linspace(0, width - 1, min(17, width), dtype=int)
        return np.median(image[0, samples], axis=0)
    return 0


def _join(parts):
    gate_heights = [rows[1] - rows[0] if rows else image.shape[0] for image, _, rows in parts]
    gate_height = max(gate_heights)
    gate_width = max(image.shape[1] for image, _, _ in parts)
    sizes = []
    for (image, _, _), aperture_height in zip(parts, gate_heights):
        h, w = image.shape[:2]
        # Scale the photographed apertures. The rounded film rebates can differ
        # by a pixel even on two equally proportioned gates.
        scale = min(gate_width / w, gate_height / aperture_height)
        sizes.append((round(w * scale), round(h * scale)))
    height = max(h for _, h in sizes)
    width = sum(w + 2 * _side_margin(w) for w, _ in sizes)
    joined = np.zeros((height, width, 3), parts[0][0].dtype)
    x = 0
    for (image, color, gate_rows), (w, h) in zip(parts, sizes):
        margin = _side_margin(w)
        y = (height - h) // 2
        pitch = w + 2 * margin
        slot = joined[y:y + h, x:x + pitch]
        gate = slot[:, margin:margin + w]
        if (h, w) == image.shape[:2]:
            gate[:] = image
        else:
            cv2.resize(image, (w, h), dst=gate, interpolation=cv2.INTER_LINEAR)
            if gate_rows:
                gate_rows = tuple(round(row * h / image.shape[0]) for row in gate_rows)
        top, bottom = gate_rows or (0, h)
        slot[top:bottom, :margin] = color
        slot[top:bottom, margin + w:] = color
        # The factory marks and perforations span a full pitch regardless of aperture width.
        for band in (slice(0, top), slice(bottom, h)):
            strip = gate[band]
            if strip.size:
                slot[band] = cv2.resize(strip, (pitch, strip.shape[0]), interpolation=cv2.INTER_NEAREST_EXACT)
        x += pitch
    return joined


def _gate_loader(paths, *, independent=False, landscape_pair=False, invert_photo=False):
    def load(_path, config, axes, long_edge):
        records = []
        canvas = None
        for i, path in enumerate(paths):
            image, color = load_formal_photo(path, config, axes, long_edge)
            if invert_photo:
                image = inverted_photo_exposure(image, linear_input=color['encoding'] == 'linear_rgb')
                color = dict(color, invert_photo=True)
            elif color['encoding'] != 'linear_rgb':
                image = srgb_to_linear(image)
            if landscape_pair:
                image = np.rot90(image)
            if canvas is None:
                paired = len(paths) == 2
                edge = max(image.shape[:2])
                unit = max(1, edge * 3 // 19 if paired else edge // 4)
                width, height = 3 * unit, 4 * unit
                if independent and image.shape[1] > image.shape[0]:
                    width, height = height, width
                margin = _side_margin(width) if paired else 0
                pitch = width + 2 * margin
                canvas = np.zeros((height, pitch * len(paths), 3), image.dtype)
            start = i * pitch + margin
            _fit_gate(image, canvas[:, start:start + width])
            del image
            records.append({'path': str(path), 'color': color})
        return (np.rot90(canvas, -1) if landscape_pair else canvas), {
            'encoding': 'linear_rgb', 'working_space': 'linear_srgb', 'half_frame_sources': records}
    return load


def half_frame_work(paths, mode, config, output, *, control=None, on_result=None):
    """Form source photos or scan already-developed optical NPZs, in supplied order."""
    if control:
        control.check_cancel()
    paths = tuple(Path(path).resolve() for path in paths)
    if mode not in ('native', 'post', 'single') or not (len(paths) == 2 or mode == 'single' and len(paths) == 1):
        raise ValueError('Choose two sources, or one source for an independent half-frame.')
    if any(not p.is_file() for p in paths):
        raise ValueError('A selected source is missing.')
    if any(p.suffix.lower() == '.npz' for p in paths) and mode == 'native':
        raise ValueError('Native diptychs require two photographs before exposure.')
    landscape_pair = check_frame_inputs(paths, mode) == 'landscape'
    if control:
        control.check_cancel()
    root, run_id = create_run_directory(output, 'half_frame')
    cfg = deepcopy(config)
    if cfg.film_border.edge_design and (cfg.film_border.format_key == 'half_frame') and mode == 'native':
        from film_foundry.contracts.edge_design import double_pitch
        cfg.film_border.edge_design = double_pitch(cfg.film_border.edge_design)
    cfg.film_border = replace(cfg.film_border, format_key='135' if mode == 'native' else 'half_frame',
                              transport_axis='format' if mode == 'single' else 'vertical' if landscape_pair else 'horizontal',
                              factory_repeat='stock_frame', sprocket_count=None)
    cfg.chemistry.frame_long_edge_mm = 38. if mode == 'native' else 24.
    if cfg.film.spatial_reference_short_edge_mm is None:
        cfg.film.spatial_reference_short_edge_mm = 24.
    first_slot = (cfg.film_border.strip_frame_index or 1) if cfg.film.halide_pattern else 1
    groups = (paths,) if mode == 'native' else [(p,) for p in paths]
    parts, media, records = [], [], []

    def save(image, name, inputs, masters):
        target = root / (name + '.' + cfg.output.format.lower().lstrip('.'))
        details = {'mode': mode, 'sources': list(map(str, inputs)), 'media': list(map(str, masters))}
        if control:
            control.check_cancel()
        sidecar = None
        if cfg.save_sidecar:
            sidecar = final_positive_sidecar(output_path=target, config=cfg, negative_path=masters[0],
                                            provenance={'half_frame': details})
        save_image_bundle(image, target, cfg.output, sidecar)
        manifest = target.with_name(target.name + '.result.json')
        role = f'{run_id}:{name}'
        artifacts = {f'scan:{role}': str(target), 'result': str(manifest)}
        if sidecar:
            artifacts[f'scan_metadata:{role}'] = str(target.with_suffix(target.suffix + '.json'))
        for i, master in enumerate(masters[1:], 2):
            artifacts[f'medium:{role}:{i}'] = str(master)
        record = {'key': role, 'source': str(inputs[0]), 'medium': str(masters[0]),
                  'label': ' + '.join(p.stem for p in inputs), 'cover': str(target), 'artifacts': artifacts}
        atomic_write_json(manifest, record)
        records.append(record)
        if on_result:
            on_result(record)

    with cancellation_scope(control.check_cancel) if control else nullcontext():
        for index, group in enumerate(groups, 1):
            path = group[0]
            if control: control.check_cancel()
            if path.suffix.lower() == '.npz':
                scan, _, _, _ = observe_medium_file(path, cfg, control=control, include_preview=False)
                master = path
            else:
                window = ('left', 'right')[index-1] if mode == 'post' else ('pair' if mode == 'native' else None)
                slot = first_slot + index - 1
                cfg.film_border = replace(cfg.film_border, frame_number=index, imprint_pair_gate=window)
                if cfg.film.halide_pattern is not None:
                    cfg.film_border = replace(cfg.film_border, strip_frame_index=slot)
                # Transform each photograph before it meets the unexposed margins.
                gate_config = replace(cfg, exposure=replace(cfg.exposure, invert_photo=False))
                medium, master, _ = develop_image_file(path, root / f'gate-{index}', gate_config, control=control,
                    right_path=group[1] if mode == 'native' else None,
                    source_loader=_gate_loader(group, independent=mode == 'single', landscape_pair=landscape_pair,
                                               invert_photo=cfg.exposure.invert_photo),
                    frame_identity={'roll_id':run_id,'frame_index':slot})
                scan = scan_medium_output(medium, cfg, str(cfg.scanner.interpretation_mode or 'auto'))
                del medium
            if mode == 'post':
                image = scan.output_srgb
                rows = scan.metadata.get('visible_gate_rows')
                if landscape_pair:
                    columns = scan.metadata.get('visible_gate_columns')
                    rows = (image.shape[1]-columns[1], image.shape[1]-columns[0]) if columns else None
                    image = np.rot90(image)
                parts.append((image, _scan_margin_color(scan), rows))
                media.append(master)
            else:
                save(scan.output_srgb, 'native-pair' if mode == 'native' else f'half-{index}', group, [master])
            del scan
        if mode == 'post':
            if control:
                control.check_cancel()
            joined = _join(parts)
            if landscape_pair:
                joined = np.rot90(joined, -1)
            parts.clear()
            save(joined, 'scanned-pair', paths, media)
    return records
