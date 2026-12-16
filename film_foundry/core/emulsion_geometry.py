"""Optional dry coating model. Consume final material pools before they are released."""
from dataclasses import replace
import math

import numpy as np

from film_foundry.contracts.process_events import validate_process_response
from .formed_film_border import image_gate_rows

MODEL = "gelatin_layer_relaxation_v1"
# Hypothesis, in micrometres per unit of the reduced material pool.
VOLUME = dict(dye=1., metallic_silver=.18, halide=.50, bleached_halide=.50)


def read_geometry(data, metadata):
    record = metadata.get("film_process_model", {}).get("emulsion_geometry")
    if record is None and "emulsion_geometry" not in data.files:
        return None
    if (not isinstance(record, dict) or record.get("model") != MODEL
            or "emulsion_geometry" not in data.files):
        raise ValueError("Missing or incompatible emulsion geometry")
    return data["emulsion_geometry"]


class EmulsionGeometry:
    """Accumulate retained volume and restrained layer mismatch, in row order."""

    def __init__(self, shape, config):
        from film_foundry.contracts.relief_response import material_response
        self.response = material_response(config.film)
        self.config = config
        seconds = config.chemistry.emulsion_dry_s
        if type(seconds) not in (int, float) or not 0. <= seconds <= 86400.:
            raise ValueError("干燥时间须在 0–86400 秒范围内")
        self.field = np.empty((*shape[:2], 2), np.float32)
        self.next_row = 0

    def capture(self, state, start):
        height, width, count = state.halide.shape
        if start != self.next_row or width != self.field.shape[1]:
            raise ValueError("Non-contiguous coating inventory")
        self.next_row += height
        self.layers = count
        # Unit-area coating loads already contain removal/coverage. Conditioned
        # silver is a subset of metallic silver. Bath products are separate pools.
        total, stress = np.moveaxis(self.field[start:start+height], -1, 0)
        total.fill(0.)
        stress.fill(0.)
        for i in range(count):
            load = np.zeros_like(total)
            for name, factor in VOLUME.items():
                pool = getattr(state, name)
                if pool is not None:
                    load += factor * pool[..., i]
            for key in sorted(state.bath_dyes or {}):
                load += VOLUME["dye"] * state.bath_dyes[key][..., i]
            # Bonded layers resist differential free strain. Accumulate the
            # sum of squared departures from the common mean without a stack.
            if i:
                stress += (load - total/i)**2 * (i/(i+1))
            total += load
        np.sqrt(stress / count, out=stress)
        coverage = state.emulsion_coverage
        # Only the retained part displaces the surface. Gelatin coverage
        # remains physical even when dissolved image products have no relief.
        total *= self.response["retention"]
        stress *= self.response["retention"]
        total += self.response["layer_um"] * count * (
            1. if coverage is None else np.asarray(coverage).reshape(total.shape))

    def finish(self, medium, audit, program):
        from .process_operations import source_bath_rows, is_wet_source_bath
        if self.next_row != self.field.shape[0]:
            raise ValueError("乳剂几何需要逐层材料池 / Missing final layer pools")
        config = self.config
        response = validate_process_response(config.film.process_response)
        audit = audit or {}
        wet = audit.get("wet_seconds")
        source = "surface_history"
        if wet is None:
            rows = source_bath_rows(config, program)
            baths = [row for i, row in enumerate(rows)
                     if is_wet_source_bath(rows, i, config.chemistry.coating_program)]
            wet = 60. * (sum(row.get("time_min", config.chemistry.time_min) for row in baths)
                         if baths else config.chemistry.time_min)
            source = "bath_durations" if baths else "recipe_time"
        hard = float(audit.get("final_hardening_fraction", response["initial_hardening"]))
        dry = float(config.chemistry.emulsion_dry_s)
        uptake = -math.expm1(-wet / response["hydration_s"])
        swelling = .55 * (1.-hard) * uptake
        tau = self.response["drying_tau_s"]
        retained = math.exp(-dry / tau)
        shrinkage = swelling * (1.-retained)
        volume, mismatch = np.moveaxis(self.field, -1, 0)
        # The reversible water component decays. Mismatch under restraint
        # contributes residual compaction and a broader distribution of slopes.
        volume *= 1. + swelling * retained
        volume -= .35 * shrinkage * mismatch
        np.maximum(volume, 0., out=volume)
        mismatch *= .04 + .18 * shrinkage
        mismatch += min(1., self.response["roughness"] + .02 * hard)
        np.clip(mismatch, .025, 1., out=mismatch)

        field = self.field
        extended = field.shape[:2] != medium.frame_shape[:2]
        if extended:
            y0, y1, x0, x1 = image_gate_rows(medium)
            field = np.empty((*medium.frame_shape[:2], 2), np.float32)
            field[:] = (self.response["layer_um"]*self.layers*(1.+swelling*retained),
                        min(1., self.response["roughness"]+.02*hard))
            field[y0:y1, x0:x1] = self.field
        info = dict(model=MODEL, channels=["thickness_um", "ggx_alpha"], layers=self.layers,
                    wet_seconds=float(wet), wet_source=source, hardening=hard,
                    hydration_s=response["hydration_s"], dry_seconds=dry, dry_tau_s=tau,
                    uptake=uptake, residual_water_fraction=retained,
                    nominal_gelatin_um_per_layer=self.response["layer_um"],
                    relief_retention=self.response["retention"],
                    volume_um_per_equivalent=VOLUME.copy(), neutral_rebate=extended,
                    calibration="hypothesis")
        process = {**medium.metadata["film_process_model"], "emulsion_geometry": info}
        return replace(medium, emulsion_geometry=field,
                       metadata={**medium.metadata, "film_process_model": process})
