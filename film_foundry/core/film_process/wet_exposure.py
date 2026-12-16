"""Directional printing light at a process boundary, in physical coating order."""
from dataclasses import dataclass

import numpy as np

from film_foundry.contracts.data_kernel import SMITS_EXPOSURE_MODEL_ID
from film_foundry.contracts.spectral_optics import post_process_rgb_weights
from ..computation_control import checkpoint
from ..spectral_exposure import map_spectral_coefficients
from .coatings import optical_path, received_light
from .non_imaging import optical_density


@dataclass(frozen=True, slots=True)
class WetLayer:
    coating_id: str
    # Empty for an inventory-bearing filter. Fixed filters and support are
    # already included in the incident RGB and receptor spectral response.
    incident_rgb: tuple[float, ...] = ()
    response: tuple[float, ...] = ()


@dataclass(frozen=True, slots=True)
class WetLightPath:
    layers: tuple[WetLayer, ...]
    model: str
    intensity: float
    surface_side: str | None = None


@dataclass(frozen=True, slots=True)
class LineLightPath(WetLightPath):
    wavelength_nm: float = 550.


@dataclass(frozen=True, slots=True)
class SpectrumLightPath(WetLightPath):
    wavelengths_nm: tuple[float, ...] = ()


def _line_layers(film, side, wave):
    from ..base_optics import base_and_mask_density as _base_and_mask_density
    basis = np.asarray(post_process_rgb_weights(wave))
    rows = film.coating_stack["layers"]
    support, _ = _base_and_mask_density(film)
    gain = 1.
    if side == "base" and not any(row["kind"] == "support" for row in rows):
        gain = 10. ** -np.dot(support, basis)
    for row in (reversed(rows) if side == "base" else rows):
        if "non_imaging" in row:
            yield WetLayer(row["id"])
            continue
        kind = row["kind"]
        transmission = 10. ** -np.dot(support if kind == "support" else row["density_rgb"], basis)
        curve = row.get("spectrum")
        if kind == "filter" and curve:
            transmission = np.interp(wave, *np.asarray(curve).T, left=0., right=0.)
        if kind == "emulsion":
            band = row.get("band_nm")
            record = "RGB".index(row["record"]) if film.effective_record_count > 1 else 0
            profile = film.spectral_exposure_profile
            if curve:
                nm, values = np.asarray(curve).T
                area = np.dot(np.diff(nm), (values[1:] + values[:-1]) * .5)
                response = (np.interp(wave, nm, values, left=0., right=0.) * values.max() / area
                            if area > 0 else 0.)
            elif band:
                response = 1. / (band[1] - band[0])
            elif profile is not None and "sensitivity_rgb" not in row:
                indices = (0,) if profile.layer_count == 1 else (
                    range(profile.layer_count) if film.effective_record_count == 1 else (record,))
                response = np.mean([np.interp(wave, profile.wavelengths_nm, profile.layer_sensitivity[i],
                                              left=0., right=0.) * profile.layer_gain[i] for i in indices])
            else:
                response = received_light(basis.reshape(1, 1, 3), film, row, film.effective_record_count, record).item()
            if band and not band[0] <= wave <= band[1]:
                response = 0.
            yield WetLayer(row["id"], (gain * np.sqrt(transmission),), (response * 2.**row["speed_ev"],))
        gain *= transmission


def bind_wet_light(film, rgb, side, wavelength_nm=None, spectrum=None):
    """Bind the lamp to static optics only. Inventories are read when it fires."""
    if side not in ("emulsion", "base") or not film.physical_coating_optics:
        raise ValueError("Printing requires an incident side and a physical coating stack")
    from film_foundry.contracts.carbon_backing import validate_carbon_backing
    backing = validate_carbon_backing(film.carbon_backing)
    surface = side if backing and backing["initial_mg_m2"] > 0 and backing["density_per_mg_m2"] > 0 else None
    if spectrum is not None:
        axis, density = map(np.asarray, spectrum)
        # Trapezoidal weights include bin width on an irregular wavelength grid.
        widths = .5 * (np.diff(axis, prepend=axis[0]) + np.diff(axis, append=axis[-1]))
        doses = widths * density
        total = float(doses.sum())
        if not np.isfinite(total):
            raise ValueError("Integrated printing dose must be finite")
        active = doses > 0
        wave = tuple(map(float, axis[active]))
        layers = []
        for group in zip(*(_line_layers(film, side, nm) for nm in wave)):
            row = group[0]
            if row.response:
                layers.append(WetLayer(row.coating_id, tuple(r.incident_rgb[0] for r in group),
                                       tuple(r.response[0] * w for r, w in zip(group, doses[active] / total))))
            else:
                layers.append(row)
        return SpectrumLightPath(tuple(layers), "spectrum", total, surface, wave)
    if wavelength_nm is not None:
        return LineLightPath(tuple(_line_layers(film, side, wavelength_nm)), "line", float(max(rgb)),
                             surface, wavelength_nm)
    profile = film.spectral_exposure_profile
    model = profile.model if profile is not None else "rgb"
    # Values at the generating colors are the exact coefficients of the
    # existing piecewise-linear Smits response, including mixed-color lamps.
    basis = np.eye(3, dtype=np.float32)
    if model == SMITS_EXPOSURE_MODEL_ID:
        basis = np.vstack((np.ones((1, 3), np.float32), 1. - basis, basis))
    receptors = {}
    intensity = float(max(rgb))
    relative = np.asarray(rgb, np.float64) / (intensity or 1.)
    layers = film.coating_stack["layers"]
    if side == "base" and not any(row["kind"] == "support" for row in layers):
        # An explicit support is already included at its position in optical_path.
        from ..base_optics import base_and_mask_density as _base_and_mask_density
        support, _ = _base_and_mask_density(film)
        relative *= np.power(10., -np.asarray(support, np.float32))
    for row, gain in optical_path(film, side, live_filters=True):
        count = film.effective_record_count
        record = "RGB".index(row["record"]) if count > 1 else 0
        response = received_light(basis[None, ...], film, row, count, record).ravel()
        receptors[row["id"]] = WetLayer(row["id"], tuple(map(float, relative * gain)),
                                        tuple(map(float, response * 2.**row["speed_ev"])))
    path = tuple(receptors[row["id"]] if row["kind"] == "emulsion" else WetLayer(row["id"])
                 for row in (reversed(layers) if side == "base" else layers)
                 if row["kind"] == "emulsion" or "non_imaging" in row)
    return WetLightPath(path, model, intensity, surface)


def expose_wet_state(state, material, path, rate, entry_density_rows=None):
    """Integrate wet OD to mid-emulsion and update readiness of surviving salt."""
    if not path.intensity:
        return 0.
    receptors = {name: i for i, name in enumerate(material.coating_ids or ())}
    filters = {spec["id"]: (i, spec) for i, spec in enumerate(material.non_imaging_layers or ())}
    if ({row.coating_id for row in path.layers if row.response} != receptors.keys()
            or {row.coating_id for row in path.layers if not row.response} != filters.keys()):
        raise ValueError("Wet light path and physical inventories name different coatings")
    scale = material.silver_density_per_layer or (1. / material.layer_count,) * material.layer_count
    matrix = (np.asarray(material.dye_absorption_matrix, np.float32)
              if state.dye is not None and material.dye_absorption_matrix is not None else None)
    line = isinstance(path, LineLightPath)
    broadband = isinstance(path, SpectrumLightPath)
    weights = np.asarray(post_process_rgb_weights(path.wavelength_nm), np.float32) if line else None
    if broadband:
        weights = np.asarray([post_process_rgb_weights(w) for w in path.wavelengths_nm], np.float32)
    products = []
    mask_rgb = None
    if material.masking_couplers:
        from .masking import shares
        mask_rgb = np.asarray([rgb for _, rgb in material.masking_couplers], np.float32)
        mask_rgb *= shares(material.masking_couplers, state.masking_coupler_remaining)[:, None]
        if line:
            mask_rgb = (mask_rgb @ weights)[:, None]
        elif broadband:
            mask_rgb = mask_rgb @ weights.T
    for key, pool in (state.bath_dyes or {}).items():
        rgb = np.asarray(state.bath_dye_absorption[key], np.float32)
        spectrum = (state.bath_dye_spectra or {}).get(key)
        absorption = rgb
        if line:
            absorption = spectrum.sample([path.wavelength_nm])[0] if spectrum is not None else rgb @ weights
        elif broadband:
            absorption = spectrum.sample(path.wavelengths_nm) if spectrum is not None else weights @ rgb
        products.append((pool, absorption))
    if line and matrix is not None:
        matrix = (weights @ matrix)[None, :]
    elif broadband and matrix is not None:
        matrix = weights @ matrix
    amount = 0.
    height, width = state.halide.shape[:2]
    # Absorption attenuates each incident channel independently. A single
    # RGB primary stays on its own axis through both RGB and Smits mappings.
    from ..execution_topology import reference_execution_enabled
    primary = {}
    if not (line or broadband or reference_execution_enabled()):
        for layer in path.layers:
            active = [i for i, value in enumerate(layer.incident_rgb) if value > 0.]
            if len(active) == 1:
                i = active[0]
                coefficient = layer.response[4+i if path.model == SMITS_EXPOSURE_MODEL_ID else i]
                primary[layer.coating_id] = i, np.float32(layer.incident_rgb[i]), np.float32(coefficient)
    channels = len(path.wavelengths_nm) if broadband else 1 if line else 3
    # If every receptor sees the same RGB primary, only its OD can affect dose.
    # Keep all physical layers, including their silver and the inventory-bearing filters.
    axes = {axis for axis, _, _ in primary.values()}
    primary_slice = None
    if len(axes) == 1 and len(primary) == len(receptors):
        axis_index = axes.pop()
        primary_slice = slice(axis_index, axis_index + 1)
        channels = 1
        if mask_rgb is not None:
            mask_rgb = mask_rgb[:, primary_slice]
        if matrix is not None:
            matrix = matrix[primary_slice]
        products = [(pool, absorption[primary_slice]) for pool, absorption in products]
    rows = min(128, max(1, 1000000 // (width * channels))) if broadband else 128
    for start in range(0, height, rows):
        checkpoint()
        block = slice(start, min(start + rows, height))
        carried_od = np.zeros((block.stop - start, width, channels), np.float32)
        if entry_density_rows is not None:
            carried_od[:] = entry_density_rows(start, block.stop)[..., None]
        for layer in path.layers:
            if not layer.response:
                i, spec = filters[layer.coating_id]
                pools = state.non_imaging_pools
                section = slice(None) if pools.shape[:2] == (1, 1) else block
                density = optical_density(pools[section, :, i:i+1], (spec,))
                if primary_slice is not None:
                    carried_od += density[..., primary_slice]
                elif broadband:
                    carried_od += density @ weights.T
                else:
                    carried_od += (density @ weights)[..., None] if line else density
                continue
            i = receptors[layer.coating_id]
            silver = state.metallic_silver[block, :, i, None] * scale[i]
            local_od = silver if primary_slice is not None else np.broadcast_to(silver, carried_od.shape).copy()
            if mask_rgb is not None:
                local_od += state.coupler[block, :, i, None] * mask_rgb[i]
            if matrix is not None:
                local_od += state.dye[block, :, i, None] * matrix[:, i]
            for pool, absorption in products:
                local_od += pool[block, :, i, None] * absorption
            if state.emulsion_coverage is not None:
                # Inventories are area averages; surviving grains share the
                # covered part of the pixel with the surviving image.
                coverage = state.emulsion_coverage[block, :, None]
                np.divide(local_od, coverage, out=local_od, where=coverage > 0.)
            axis = primary.get(layer.coating_id)
            if axis and axis[2] == 0.:
                carried_od += local_od
                continue
            layer_od, upstream_od = local_od, carried_od
            if axis:
                channel = 0 if primary_slice is not None else axis[0]
                layer_od, upstream_od = local_od[..., channel], carried_od[..., channel]
            incident = .5 * layer_od
            np.add(upstream_od, incident, out=incident)
            np.negative(incident, out=incident)
            np.power(10., incident, out=incident)
            if axis:
                incident *= axis[1]
                incident *= axis[2]
                dose = incident
            else:
                incident *= np.asarray(layer.incident_rgb, np.float32)
                response = np.asarray(layer.response, np.float32)[None, :]
                dose = map_spectral_coefficients(incident, response, path.model)[..., 0]
            activated = -np.expm1(-dose.astype(np.float64) * path.intensity)
            readiness = state.developability[block, :, i]
            halide = state.halide[block, :, i]
            delta = ((1. - readiness) * activated * rate[..., i]).astype(np.float32)
            delta[halide <= 0.] = 0.
            readiness += delta
            amount += np.sum(delta * halide, dtype=np.float64)
            carried_od += local_od
    return float(amount)
