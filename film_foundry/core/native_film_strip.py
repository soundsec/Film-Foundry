"""Expose a scene, factory lamp and aperture on a common piece of stock."""
from dataclasses import replace

import numpy as np

from .film_border import apply_edge_imprint_to_linear
from .formed_film_border import REBATE_STRAY_RGB, _strip_fields, factory_label, ink_density
from .emulsion_integrity import mix_density


def bands(height, rows):
    """Map disjoint physical belts to a compact top-then-bottom buffer."""
    top, bottom = rows
    if top:
        yield slice(0, top), slice(0, top)
    if bottom:
        yield slice(height-bottom, height), slice(top, top+bottom)


def expose_strip(image, config, layout):
    border = config.film_border
    _, start, _, span = layout.image_rect
    actual_image = image
    vertical = border.transport_axis == "vertical"
    if vertical:
        image = np.rot90(image)
    scene = image if border.formation_mode == "sprocket_panorama" else image[start:start+span]
    if vertical:
        scene = np.rot90(scene, -1)
    imprinted, imprint = apply_edge_imprint_to_linear(scene, border)
    scene[:] = imprinted
    if border.edge_optics is not None:
        from .edge_optics import transport_fields
        _, holes, light, rows = transport_fields(border, layout, factory_label(border, config.film))
        for target, belt in bands(len(image), rows):
            image[target] += light[belt]
        for target, belt in bands(len(image), layout.edge_rows):
            image[target] *= 1-holes[belt, :, None]
        return actual_image, imprint, holes
    dose, holes, glow = _strip_fields(border, layout, factory_label(border, config.film), with_glow=True)
    lamp = np.asarray(border.factory_light_color_rgb, np.float32)*(1.8*2**border.factory_exposure_ev)
    for target, belt in bands(len(image), layout.edge_rows):
        if border.factory_mark_type in ("hard", "laser"):
            image[target] += dose[belt, :, None]*lamp
        if glow is not None:
            image[target] += glow[belt, :, None]*(border.rebate_glow*REBATE_STRAY_RGB)
        image[target] *= 1-holes[belt, :, None]
    return actual_image, imprint, holes


def punch_latent(state, holes, start=0, full_height=None, *, vertical=False, edge_rows=None):
    count = state.halide.shape[0]
    if edge_rows is None:
        edge_rows = (len(holes)//2,)*2
    def clear(target, air):
        if state.non_imaging_pools is not None:
            if not np.any(air):
                return
            from .film_process.non_imaging import expand_pools
            expand_pools(state)
        for field in (state.halide, state.developability, state.original_developability, state.coupler,
                      state.non_imaging_pools, *(state.bath_dyes or {}).values()):
            if field is not None:
                field[target][air] = 0.
    if vertical:
        width = state.halide.shape[1]
        for target, belt in bands(width, edge_rows):
            air = np.rot90(holes[belt, start:start+count], -1) >= 1.
            clear((slice(None), slice(width-target.stop, width-target.start)), air)
    else:
        for target, belt in bands(full_height or count, edge_rows):
            a, b = max(start, target.start), min(start+count, target.stop)
            if a < b:
                offset = belt.start-target.start
                clear(slice(a-start,b-start), holes[a+offset:b+offset] >= 1.)
    return state


def _printed_support(window, pattern, target, material, intact, density):
    """Recover the print only where emulsion was lost but the support remains."""
    from .roll_coating import sample_field
    for local, u, v in window.blocks(target.start, target.stop-target.start):
        y, x = np.nonzero((intact[local] < 1.) & (material[local] > 0.))
        if not len(y):
            continue
        if density is None:
            density = np.zeros((*intact.shape, 3), np.float32)
        density[local][y, x] += sample_field(u[0, x], v[y, 0], pattern, "base")
    return density


def finish_strip(medium, config, border, dose, holes, layout):
    """Retain the developed strip; remove punched support and etched emulsion."""
    etched = border.factory_mark_type == "laser_etched"
    ink = border.factory_mark_type == "ink"
    if not etched and not ink and not layout.sprocket_holes:
        return medium
    support = None
    print_window = None
    from .formed_film_border import sprocket_wear_field
    edge_rows = layout.edge_rows
    wear = sprocket_wear_field(border, holes, edge_rows=edge_rows, layout=layout)
    if etched or wear is not None:
        from .film_process.integration import _base_and_mask_density
        base, _ = _base_and_mask_density(config.film)
        model = medium.metadata["film_process_model"]
        remaining = model["pool_totals"]["auxiliary_remaining"]
        support = np.asarray(base) + np.asarray(config.film.auxiliary_layer_density_rgb)*remaining
        if model.get("artwork_base") == "printed_support_v1":
            from .roll_coating import RollWindow
            print_window = RollWindow.from_record(model["roll_window"])
            if print_window.vertical:
                # Match the rotated view used by strip() without rotating a full print raster.
                print_window = replace(print_window, vertical=False,
                                       height=print_window.width, width=print_window.height)
    optical = medium.optical_density_rgb.copy()
    fields = {}
    for name in ("density_cmy", "density_grain"):
        array = getattr(medium, name)
        if array.size:
            fields[name] = array.copy()
    spectrum = medium.spectral_medium
    components = coverage = covered = surface = None
    if spectrum is not None:
        components = spectrum.component_amounts.copy()
        if spectrum.post_process_density_rgb is not None:
            surface = spectrum.post_process_density_rgb.copy()
        elif ink:
            surface = np.zeros_like(optical)
        if spectrum.covered_density_rgb is not None:
            covered = spectrum.covered_density_rgb.copy()
        if etched or wear is not None:
            if covered is None and surface is not None and medium.colored_coupler_amounts is not None:
                rows_spec = medium.metadata["film_process_model"]["colored_coupler_layers"]
                covered = medium.colored_coupler_amounts @ np.asarray([r["density_rgb"] for r in rows_spec], np.float32)
                surface -= covered
            coverage = (np.ones(optical.shape[:2], np.float32) if spectrum.emulsion_coverage is None
                        else spectrum.emulsion_coverage.copy())
    def strip(array):
        return np.rot90(array) if border.transport_axis == "vertical" else array
    if medium.colored_coupler_amounts is not None:
        fields["colored_coupler_amounts"] = medium.colored_coupler_amounts.copy()
    passive = medium.non_imaging_pools
    dyes = {key: pool.copy() for key, pool in (medium.bath_dyes or {}).items()}
    if passive is not None:
        from .film_process.non_imaging import optical_density
        passive = np.broadcast_to(passive, (*medium.frame_shape[:2], *passive.shape[2:])).copy()
        fields["non_imaging_pools"] = passive
    for target, belt in bands(len(strip(optical)), edge_rows):
        material = 1-holes[belt]
        intact = 1-np.clip(dose[belt], 0, 1) if etched else 1.
        if wear is not None:
            intact = intact*(1-wear[belt])
        if ink:
            pigment = ink_density(dose[belt],border.factory_ink_transmission_rgb)
            strip(optical)[target] += pigment
            if surface is not None:
                strip(surface)[target] += pigment
        passive_density = None
        if passive is not None:
            pools = strip(passive)[target]
            passive_density = optical_density(pools, medium.metadata["film_process_model"]["non_imaging_layers"])
            pools *= material[..., None, None]
        if etched or wear is not None:
            if print_window is not None:
                passive_density = _printed_support(print_window, model["halide_pattern"], target,
                                                   material, intact, passive_density)
            bare = support if passive_density is None else support + passive_density
            strip(optical)[target] = mix_density(strip(optical)[target], bare, intact)
            if coverage is not None:
                strip(coverage)[target] *= intact
        strip(optical)[target] = mix_density(strip(optical)[target], 0., material)
        for pool in dyes.values():
            strip(pool)[target] *= (material*intact)[..., None]
        for name, array in fields.items():
            if name == "non_imaging_pools":
                continue
            strip(array)[target] *= (material*intact)[..., None]
        if components is not None:
            strip(components)[target] *= material[..., None]
        if surface is not None:
            strip(surface)[target] *= (material*intact)[..., None]
            if passive_density is not None:
                strip(surface)[target] += passive_density * (material*(1-intact))[..., None]
        if covered is not None:
            strip(covered)[target] *= material[..., None]
    if spectrum is not None:
        fields["spectral_medium"] = replace(spectrum, component_amounts=components,
            post_process_density_rgb=surface, covered_density_rgb=covered,
            emulsion_coverage=spectrum.emulsion_coverage if coverage is None else coverage)
    return replace(medium, optical_density_rgb=optical, bath_dyes=dyes or None, **fields)


def _blank_belts(border, layout, film):
    label = factory_label(border, film)
    if border.edge_optics is not None:
        from .edge_optics import transport_fields
        _, holes, light, rows = transport_fields(border, layout, label)
        # Match the incident-light coverage used by expose_strip before the
        # physical holes are cleared in the unexposed slot's material pools.
        for target, belt in bands(len(light), layout.edge_rows):
            light[target] *= 1-holes[belt, :, None]
        return holes, light, rows
    dose, holes, glow = _strip_fields(border, layout, label, with_glow=True)
    if border.factory_mark_type in ("hard", "laser"):
        lamp = np.asarray(border.factory_light_color_rgb, np.float32)*(1.8*2**border.factory_exposure_ev)
        light = dose[..., None]*lamp
    else:
        light = np.zeros((*dose.shape, 3), np.float32)
    if glow is not None:
        light += glow[..., None]*(border.rebate_glow*REBATE_STRAY_RGB)
    return holes, light, layout.edge_rows


def expose_preflashed_blank(blank, border, film):
    """Expose the factory pattern and any rebate lamp on an otherwise unused slot."""
    from .film_border import resolve_film_border_layout
    from .film_process.integration import _exposure_material, _material_latent_state
    from .roll_coating import sample_field
    window = blank.roll_window
    holes = belt_light = None
    if border is not None:
        layout = resolve_film_border_layout(border, blank.halide.shape, formed_shape=True, strip_coordinates=True)
        holes, belt_light, light_rows = _blank_belts(border, layout, film)
    material = _exposure_material(film)
    for rows, u, v in window.blocks(0, window.height):
        length = rows.stop-rows.start
        light = np.zeros((length, window.width, 3), np.float32)
        if belt_light is not None:
            if window.vertical:
                strip = np.rot90(light)
                for target, belt in bands(len(strip), light_rows):
                    strip[target] = belt_light[belt, rows]
            else:
                for target, belt in bands(window.height, light_rows):
                    a, b = max(rows.start, target.start), min(rows.stop, target.stop)
                    if a < b:
                        offset = belt.start-target.start
                        light[a-rows.start:b-rows.start] = belt_light[a+offset:b+offset]
        factory = window.flash(film.halide_pattern, u, v)
        active = np.any(light > 0, axis=-1) | np.any(factory > 0, axis=-1)
        if active.any():
            state = _material_latent_state(light, film, material, roll_window=window, row_start=rows.start,
                                           factory_dose=factory)
            blank.developability[rows][active] = state.developability[active]
    if holes is not None:
        punch_latent(blank, holes, vertical=window.vertical, edge_rows=layout.edge_rows)


def expose_unused_plate(blank, border, film):
    """An unused roll slot has its own factory number on unphotographed emulsion."""
    from .engine import expose_linear_to_latent
    from .film_border import resolve_film_border_layout
    from film_foundry.model.config import DarkroomConfig
    layout = resolve_film_border_layout(border, blank.halide.shape, formed_shape=True, strip_coordinates=True)
    holes, light, light_rows = _blank_belts(border, layout, film)
    if np.any(light):
        stock = DarkroomConfig(film=film, enable_grain=False, enable_halation=False, enable_mtf=False)
        stamp = expose_linear_to_latent(light, stock, np.random.default_rng(0))
        developability = np.rot90(blank.developability) if border.transport_axis == "vertical" else blank.developability
        for target, belt in bands(len(developability), light_rows):
            active = np.any(light[belt] > 0, axis=-1)
            developability[target][active] = stamp.developability[belt][active]
    punch_latent(blank, holes, vertical=border.transport_axis == "vertical", edge_rows=layout.edge_rows)
