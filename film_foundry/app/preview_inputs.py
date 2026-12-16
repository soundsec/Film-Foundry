"""Explicit approximate preview copies of frozen material, never persisted.

Area resampling lowers the preview grid while keeping physical frame extent,
profiles, polarity and base anchors. Formal APIs do not use these copies.
"""
from dataclasses import fields, replace
import copy

import numpy as np

from film_foundry.core.preview import resize_to_long_edge


def _scaled_margins(top, bottom, original, across):
    """Scale exterior rows only. An overlapping perforation belt stays inside the gate."""
    if bottom is None:
        rows = min((across-1)//2, max(1, round(top*across/original))) if top else 0
        return rows, rows
    # Even the smallest thumbnail needs one image pixel between the two edges.
    upper = min(across-1, round(top*across/original))
    lower = min(across-1, round(bottom*across/original))
    if upper+lower >= across:
        if top > bottom:
            lower = across-1-upper
        else:
            upper = across-1-lower
    return upper, lower


def _resize_field(value, long_edge):
    """Keep layer axes intact when reducing a patterned stock or a punched support."""
    if not long_edge or not 0 < long_edge < max(value.shape[:2]):
        return value
    if value.ndim <= 2 or (value.ndim == 3 and value.shape[2] <= 4):
        result = resize_to_long_edge(value, long_edge)
        return result.reshape(*result.shape[:2], *value.shape[2:])
    # Non-integer INTER_AREA supports at most four channels. Keep each group
    # small and write directly into the output, including 4-D auxiliary pools.
    bands = value.reshape(*value.shape[:2], -1)
    out = None
    for start in range(0, bands.shape[2], 3):
        chunk = resize_to_long_edge(bands[..., start:start+3], long_edge)
        if out is None:
            out = np.empty((*chunk.shape[:2], bands.shape[2]), dtype=chunk.dtype)
        out[..., start:start+3] = chunk.reshape(*chunk.shape[:2], -1)
    return out.reshape(*out.shape[:2], *value.shape[2:])


def preview_latent(latent, long_edge):
    def pool(value):
        resized = _resize_field(value, long_edge)
        return np.array(value, dtype=np.float32, copy=True) if resized is value else resized

    values = {}
    for field in fields(latent):
        value = getattr(latent, field.name)
        if isinstance(value, np.ndarray):
            values[field.name] = pool(value)
        elif field.name in ("bath_dyes", "formation_history") and value is not None:
            values[field.name] = {name: pool(layer) for name, layer in value.items()}
    if latent.material_geometry is not None:
        values["material_geometry"] = replace(latent.material_geometry, full_shape=values["halide"].shape[:2])
    window = latent.roll_window
    height, width = values["halide"].shape[:2]
    if window is not None and (height, width) != (window.height, window.width):
        original = window.width if window.vertical else window.height
        across = width if window.vertical else height
        top, bottom = _scaled_margins(window.rebate, window.rebate_bottom, original, across)
        values["roll_window"] = replace(window, height=height, width=width, rebate=top,
                                        rebate_bottom=None if window.rebate_bottom is None else bottom)
    result = replace(latent, **values)
    result.validate()
    return result


def preview_medium(medium, long_edge):
    values = {}
    if medium.bath_dyes and long_edge and 0 < long_edge < max(medium.frame_shape[:2]):
        # Observation uses the resized optical master. Inventories stay on the original sampling grid.
        values["bath_dyes"] = None
    for field in fields(medium):
        value = getattr(medium, field.name)
        if isinstance(value, np.ndarray) and value.size:
            values[field.name] = _resize_field(value, long_edge)
    if medium.spectral_medium is not None:
        spectral = medium.spectral_medium
        values["spectral_medium"] = replace(
            spectral, component_amounts=_resize_field(spectral.component_amounts, long_edge),
            emulsion_coverage=(None if spectral.emulsion_coverage is None else resize_to_long_edge(spectral.emulsion_coverage,long_edge)),
            covered_density_rgb=(None if spectral.covered_density_rgb is None else resize_to_long_edge(spectral.covered_density_rgb,long_edge)),
            post_process_density_rgb=(None if spectral.post_process_density_rgb is None else
                                     resize_to_long_edge(spectral.post_process_density_rgb, long_edge)),
        )
    values["metadata"] = copy.deepcopy(medium.metadata)
    from film_foundry.core.formed_film_border import image_gate_rows
    from film_foundry.contracts.data_kernel import FORMED_FILM_REBATE_KEY
    gate=image_gate_rows(medium)
    resized=values.get('optical_density_rgb',values.get('density_cmy'))
    if gate is not None and resized is not None and resized.shape[:2]!=medium.frame_shape[:2]:
        metadata=values['metadata']
        record=metadata.get(FORMED_FILM_REBATE_KEY,metadata.get('developed_medium',{}).get(FORMED_FILM_REBATE_KEY))
        vertical = record.get("transport_axis")=="vertical"
        height, width = resized.shape[:2]
        across = width if vertical else height
        original = medium.frame_shape[1 if vertical else 0]
        if 'rebate_bottom_rows' in record or min(height, across) >= 3:
            top, bottom = _scaled_margins(record['rebate_rows'], record.get('rebate_bottom_rows'), original, across)
            inner = across - top - bottom
            record.update(rebate_rows=top, image_height=inner,
                          image_rect=[bottom,0,inner,height] if vertical else [0,top,width,inner])
            if 'rebate_bottom_rows' in record:
                record['rebate_bottom_rows'] = bottom
    return replace(medium, **values)
