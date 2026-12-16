"""Form optical grain from each developed coating, before combining its grain delta."""
from dataclasses import replace

import numpy as np

from .computation_control import checkpoint
from .density_grain import apply_density_grain
from .film_process.coatings import emulsions, record_indices
from .film_process.local_grain import LocalGrainResponse
from .film_process.formation_history import NAMES
from .silver_grain import apply_metallic_silver_grain, local_silver_parameters


def _seed(frame_seed, coating_id):
    return np.random.SeedSequence([int(frame_seed), *coating_id.encode("utf8")])


class BathRecordGrain:
    """One RGB noise field shared by external dyes in the same physical record."""

    def __init__(self, film, indices, responses):
        self.film = film
        self.indices = indices
        self.responses = responses
        self.factors = None

    @classmethod
    def for_program(cls, film, program):
        # Mixed stock/bath and split records retain the independent-coating path.
        if not film.ordered_coatings or film.effective_record_count != 3:
            return None
        rows = emulsions(film)
        indices = record_indices(rows, 3)
        if sorted(indices) != [0, 1, 2] or any(row["amount"] != 1. for row in rows):
            return None
        responses = {}
        for step in program.steps:
            if step.action.value != "develop_color":
                continue
            if step.bath_coupler is None:
                return None
            key = step.bath_coupler.product.key
            response = step.formation_response
            # Only a product with an unambiguous formation response can be
            # resolved from its retained inventory after multiple contacts.
            if key in responses and responses[key] != response:
                return None
            responses[key] = response
        return cls(film, indices, responses) if responses else None

    def resolve(self, pools, chemistry, mass, coating=None):
        from .film_process.formation_history import material_development
        base = material_development(chemistry)
        factors = {key: tuple(getattr(self.responses[key] or base, name) for name in NAMES[:3])
                   for key in pools}
        local = None
        if len(set(factors.values())) == 1:
            base = replace(base, **dict(zip(NAMES[:3], next(iter(factors.values())))))
        else:
            # Retained-mass weighting. No product gains the texture of a
            # neighbouring bath merely because it was developed later.
            moments = []
            for j in range(3):
                field = np.zeros_like(mass)
                for key, pool in pools.items():
                    if coating is None:
                        for i, record in enumerate(self.indices):
                            field[..., record] += pool[..., i] * factors[key][j]
                    else:
                        field += pool[..., coating] * factors[key][j]
                np.divide(field, mass, out=field, where=mass>0)
                moments.append(field)
            local = LocalGrainResponse("dye", *moments, mass)
        self.factors = factors
        return base, local

    def form(self, pools, chemistry, rng, **settings):
        mass = np.zeros_like(next(iter(pools.values())), dtype=np.float32)
        for pool in pools.values():
            for i, record in enumerate(self.indices):
                mass[..., record] += pool[..., i]
        base, local = self.resolve(pools, chemistry, mass)
        span = np.maximum(np.subtract(self.film.density_max, self.film.density_min,
                                      dtype=np.float32) * base.d_max_factor, 1e-6)
        floor = np.asarray(self.film.density_min, np.float32) + base.d_min_shift
        source = mass * span
        source += floor
        self.delta = apply_density_grain(source, self.film, chemistry, rng,
            development_override=base, local_response=local,
            consume_input_as_effective_delta=True, **settings)
        self.delta /= span
        self.mass = mass

    def bath_dye_grain(self, pools):
        # A dye may occur in several coatings. Conserve each coating's
        # retained quantity separately, then project the product just once.
        for record in self.indices:
            total = self.mass[..., record]
            change = self.delta[..., record]
            np.divide(change, total, out=change, where=total>0)
            change += 1.
            np.maximum(change, 0., out=change)
        for key, pool in pools.items():
            checkpoint()
            change = np.zeros(pool.shape[:2], np.float32)
            for i, record in enumerate(self.indices):
                original = pool[..., i]
                target = original.sum(dtype=np.float64)
                if target <= 0:
                    continue
                varied = original * self.delta[..., record]
                total = varied.sum(dtype=np.float64)
                if total > 0.:
                    varied *= target / total
                    varied -= original
                    change += varied
            yield key, change


class CoatingGrain:
    def __init__(self, shape, film, emulsion_product, silver_enabled):
        self.shape = tuple(shape)
        self.film = film
        self.rows = emulsions(film)
        self.indices = record_indices(self.rows, film.effective_record_count)
        self.product = emulsion_product
        self.pools = {emulsion_product: {}}
        self.local = {}
        self.coverage = None
        self.external_grain = None
        self.bath_response = None
        if silver_enabled:
            self.pools["silver"] = {}

    def capture(self, state, start):
        """Copy retained optical sources before the tile's chemical state is released."""
        if state.bath_dyes and state.emulsion_coverage is not None:
            if self.coverage is None:
                self.coverage = np.ones(self.shape, np.float32)
            self.coverage[start:start + state.halide.shape[0]] = state.emulsion_coverage
        for product, fields in self.pools.items():
            pool = state.dye if product == "dye" else state.metallic_silver
            if pool is None:
                continue
            for i in range(len(self.rows)):
                mass = pool[..., i]
                if not np.any(mass):
                    continue
                if i not in fields:
                    fields[i] = np.zeros(self.shape, np.float32)
                target = fields[i][start:start+mass.shape[0]]
                if state.emulsion_coverage is None:
                    target[:] = mass
                else:
                    np.divide(mass, state.emulsion_coverage, out=target, where=state.emulsion_coverage>0)
                history = state.formation_history
                if history is not None and f"{product}_grain_factor" in history:
                    key = product, i
                    if key not in self.local:
                        self.local[key] = [np.ones(self.shape,np.float32) for _ in NAMES[:3]]
                    for name, field in zip(NAMES[:3], self.local[key]):
                        part = field[start:start+mass.shape[0]]
                        np.divide(history[f"{product}_{name}"][...,i], mass, out=part, where=mass>0)

    def response(self, product, i):
        factors = self.local.get((product,i))
        if factors is not None:
            return LocalGrainResponse(product,*factors,self.pools[product][i])

    def emulsion_grain(self, formed, film, chemistry, rng, *, consume_input_as_effective_delta, **settings):
        development = settings.get("development_override")
        if development is None:
            from .development import build_effective_development
            development = build_effective_development(chemistry)
        # Work at unit coating amount so splitting a layer does not multiply
        # the frame variance: independent variances scale with coated amount.
        dmin = np.asarray(film.density_min, np.float32) + development.d_min_shift
        density_range = (np.asarray(film.density_max, np.float32) - np.asarray(film.density_min, np.float32)) * development.d_max_factor
        delta = np.zeros_like(formed)
        seed = rng.integers(2**32, dtype=np.uint32)
        # A coating can retain both incorporated and bath-formed dye.
        if self.product == "dye":
            self.external_grain = (seed, dmin, density_range, chemistry, settings)
        mono = film.effective_record_count == 1
        for i, row in enumerate(self.rows):
            mass = self.pools[self.product].get(i)
            if mass is None:
                continue
            checkpoint()
            record = self.indices[i]
            amount = row["amount"]
            optical_mass = mass * np.float32(density_range[record])
            source = np.empty_like(formed)
            source[:] = (optical_mass / amount)[..., None]
            source += dmin
            options = dict(settings)
            local = self.response(self.product,i)
            if local is not None:
                options["local_response"] = local
            work = apply_density_grain(source, film, chemistry, np.random.default_rng(_seed(seed,row["id"])),
                                       consume_input_as_effective_delta=True, **options)
            noise = work[...,record]
            noise *= np.sqrt(amount)
            np.maximum(noise, -optical_mass, out=noise)
            noise[mass <= 0] = 0.
            if mono:
                delta += noise[...,None]
            else:
                delta[...,record] += noise
            del source, work, noise
        delta += formed
        np.maximum(delta, 0., out=delta)
        if consume_input_as_effective_delta:
            delta -= formed
        return delta

    def bath_dye_grain(self, pools):
        """Redistribute each retained external product within its own coating."""
        if not pools or self.external_grain is None:
            return
        seed, dmin, density_range, chemistry, settings = self.external_grain
        options = dict(settings, local_response=None, product_support=None)
        for i, row in enumerate(self.rows):
            checkpoint()
            record = self.indices[i]
            span = density_range[record]
            mass = sum(pool[..., i] for pool in pools.values())
            if span <= 0 or not np.any(mass):
                continue
            covered_mass = mass.copy()
            if self.coverage is not None:
                np.divide(mass, self.coverage, out=covered_mass, where=self.coverage > 0)
            source = np.broadcast_to((covered_mass * (span / row["amount"]))[..., None],
                                     (*self.shape, 3)).copy()
            source += dmin
            if self.bath_response is not None:
                options["development_override"], options["local_response"] = self.bath_response.resolve(
                    pools, chemistry, mass, coating=i)
            noise = apply_density_grain(source, self.film, chemistry,
                                        np.random.default_rng(_seed(seed, row["id"])),
                                        consume_input_as_effective_delta=True, **options)[..., record]
            noise *= np.sqrt(row["amount"]) / span
            multiplier = np.zeros_like(mass)
            np.divide(noise, covered_mass, out=multiplier, where=covered_mass > 0)
            np.maximum(multiplier + 1., 0., out=multiplier)
            for key, pool in pools.items():
                original = pool[..., i]
                redistributed = original * multiplier
                total = redistributed.sum(dtype=np.float64)
                if total <= 0:
                    continue
                redistributed *= original.sum(dtype=np.float64) / total
                redistributed -= original
                if self.coverage is not None:
                    np.divide(redistributed, self.coverage, out=redistributed, where=self.coverage > 0)
                yield key, redistributed

    def silver_grain(self, target, silver_density, plan):
        """Use the same layer-specific silver fields for RGB and spectral media."""
        fields = self.pools.get("silver", {})
        if not fields or plan is None:
            return False
        scale = np.zeros_like(silver_density)
        for field in fields.values():
            scale += field
        np.divide(silver_density, scale, out=scale, where=scale>0)
        applied = False
        for i,field in fields.items():
            local = self.response("silver",i)
            child = replace(plan, seed=int(_seed(plan.seed,self.rows[i]["id"]).generate_state(1)[0]),
                            local_parameters=plan.local_parameters if local is None else local_silver_parameters(self.film,local))
            for start in range(0,self.shape[0],plan.tile_rows):
                checkpoint()
                rows = slice(start,start+plan.tile_rows)
                mass = scale[rows] * field[rows]
                if target.ndim == 3:
                    applied |= apply_metallic_silver_grain(target[rows], mass, child, row_offset=start)
                else:
                    rgb = np.zeros((*mass.shape,3),np.float32)
                    applied |= apply_metallic_silver_grain(rgb, mass, child, row_offset=start)
                    target[rows] += rgb[...,0]
        return applied
