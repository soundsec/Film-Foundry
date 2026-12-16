"""Silver development with separately registered dissolved silver and iodide exchange.

Adjacent contacts can exchange pore liquor. Each layer has the same normalized
liquid volume during contact; both mobile species leave with the drained share.
"""
from dataclasses import asdict, dataclass
from math import isfinite

import numpy as np

from ..computation_control import checkpoint
from .silver_deposition import DEPOSITION_SOLVERS, deposit


@dataclass(frozen=True, slots=True)
class SilverWorkingSolution:
    direct_per_s: float
    dissolve_per_s: float
    deposit_per_s_per_silver: float
    iodide_half_inhibition: float
    exchange_per_s: float
    deposition_reductant: str | None = None
    reference_temperature_c: float | None = None
    q10: float | None = None
    nucleator_half_doses_per_s: float = 0.
    silver_exchange_per_s: float = 0.

    def __post_init__(self):
        if self.deposition_reductant not in (None, "color_developer", "nonchromogenic_reductant"):
            raise ValueError("Unknown reductant for dissolved silver")
        for rate in (self.direct_per_s, self.dissolve_per_s, self.deposit_per_s_per_silver,
                     self.exchange_per_s, self.iodide_half_inhibition, self.nucleator_half_doses_per_s, self.silver_exchange_per_s):
            if type(rate) not in (float, int) or not isfinite(rate) or rate < 0:
                raise ValueError("Silver contact coefficients must be finite and nonnegative")
        if self.iodide_half_inhibition == 0:
            raise ValueError("Half-inhibition concentration must be positive")
        if self.reference_temperature_c is not None and (
                type(self.reference_temperature_c) not in (int, float) or not 0 <= self.reference_temperature_c <= 60):
            raise ValueError("Invalid silver solution reference temperature")
        if self.q10 is not None and (self.reference_temperature_c is None or type(self.q10) not in (int, float)
                                     or not .1 <= self.q10 <= 5):
            raise ValueError("A bath Q10 needs a reference temperature and a factor between 0.1 and 5")

    def rate_scale(self, temperature):
        if self.reference_temperature_c is None:
            return 1.
        if temperature is None:
            raise ValueError("Set bath conditions for temperature-referenced rates")
        if temperature == self.reference_temperature_c:
            return 1.
        if self.q10 is None:
            raise ValueError("Changing this solution's temperature requires a registered thermal response")
        return self.q10 ** ((temperature - self.reference_temperature_c) / 10.)


def _finite_exchange(layers, rate, dt):
    # Closed ends, equal volumes: exp(-k dt B.T B), B the adjacent difference.
    edges = np.diff(np.eye(layers), axis=0)
    values, vectors = np.linalg.eigh(edges.T @ edges)
    values[0] = 0.0  # The constant mode conserves the total inventory exactly.
    matrix = (vectors * np.exp(-rate * dt * values)) @ vectors.T
    if np.any(matrix < 0.):
        # Roundoff in distant-layer transitions can otherwise create a negative
        # inventory in an initially iodide-free layer. Preserve closed-end mass.
        np.maximum(matrix, 0., out=matrix)
        np.fill_diagonal(matrix, 0.)
        np.fill_diagonal(matrix, 1. - matrix.sum(axis=1))
    return lambda inventory: inventory @ matrix


def _equilibrated_exchange(layers, rate, dt):
    return lambda inventory: inventory.mean(axis=-1, keepdims=True)


IODIDE_TRANSPORT = {
    "adjacent_exchange_v1": _finite_exchange,
    "equilibrated_layers_v1": _equilibrated_exchange,
}


@dataclass(frozen=True, slots=True)
class SilverContact:
    solution: SilverWorkingSolution
    seconds: float
    substeps: int
    transport: str
    retained_fraction: float = 0.
    deposition_solver: str | None = None
    deposition_atol: float | None = None
    bath_solver: str = "sequential_v1"

    def __post_init__(self):
        if self.bath_solver not in ("sequential_v1", "symmetric_v1"):
            raise ValueError("Choose a registered bath solver")
        if self.deposition_solver is None:
            solver = "growing_sites_v1" if self.bath_solver == "symmetric_v1" else "fixed_sites_v1"
            if self.deposition_atol is not None:
                solver = "bounded_sites_v1"
            object.__setattr__(self, "deposition_solver", solver)
        if not isinstance(self.deposition_solver, str):
            raise ValueError("Choose a registered deposition solver")
        if self.deposition_solver == "bounded_sites_v1":
            if type(self.deposition_atol) not in (float, int) or not isfinite(self.deposition_atol) or self.deposition_atol < 0:
                raise ValueError("Bounded deposition requires a nonnegative finite per-site absolute tolerance")
        elif self.deposition_solver not in DEPOSITION_SOLVERS or self.deposition_atol is not None:
            raise ValueError("Choose a registered deposition solver; tolerances apply to bounded deposition")
        if not isinstance(self.solution, SilverWorkingSolution) or self.transport not in IODIDE_TRANSPORT:
            raise ValueError("Choose a silver working solution and a registered iodide transport operator")
        if type(self.seconds) not in (int, float) or not isfinite(self.seconds) or self.seconds < 0:
            raise ValueError("Contact time must be finite and nonnegative")
        if type(self.substeps) is not int or self.substeps < 1:
            raise ValueError("Contact substeps must be a positive integer")
        if type(self.retained_fraction) not in (int, float) or not 0 <= self.retained_fraction <= 1:
            raise ValueError("The retained pore-liquid fraction must be in [0, 1]")

    def definition(self):
        record = asdict(self)
        if self.solution.deposition_reductant is None:
            record["solution"].pop("deposition_reductant")
        for field in ("reference_temperature_c", "q10"):
            if record["solution"][field] is None:
                del record["solution"][field]
        if not self.solution.nucleator_half_doses_per_s:
            del record["solution"]["nucleator_half_doses_per_s"]
        if not self.solution.silver_exchange_per_s:
            del record["solution"]["silver_exchange_per_s"]
        if self.bath_solver == "sequential_v1":
            record.pop("bath_solver")
            if self.deposition_solver == "fixed_sites_v1":
                record.pop("deposition_solver")
        if self.deposition_atol is None:
            record.pop("deposition_atol")
        if not self.retained_fraction:
            del record["retained_fraction"]
        return record


# Original Python recipe name, with full drainage as its default.
DrainedSilverContact = SilverContact


def wash_pore_liquor(state, fraction, changes):
    """Exchange the mobile contents of the wet pores with solute-free water."""
    if fraction is None or state.pore_dissolved_silver is None or state.pore_iodide is None:
        raise ValueError("A pore wash requires wet inventories and a water exchange fraction")
    fraction = np.asarray(fraction, dtype=np.float64)
    if (fraction.shape not in ((), state.halide.shape[:2])
            or not np.all((fraction >= 0.) & (fraction <= 1.))):
        raise ValueError("Invalid pore water exchange field")
    retained = (1. - fraction)[..., None]
    for name, pool in (("dissolved_silver", state.pore_dissolved_silver), ("iodide", state.pore_iodide)):
        before = pool.sum(axis=(0, 1), dtype=np.float64)
        np.multiply(pool, retained, out=pool)
        after = pool.sum(axis=(0, 1), dtype=np.float64)
        discharged = before - after
        if changes is not None:
            for suffix, totals in (("in", before), ("washed_out", discharged), ("retained", after)):
                key = f"{name}_{suffix}"
                changes[key] = float(totals.sum())
                for i, amount in enumerate(totals):
                    changes[f"{key}_layer_{i}"] = float(amount)
        if name == "dissolved_silver":
            silver_out = float(discharged.sum())
    return silver_out


def _dissolve(salt, ready, dissolved, share):
    amount = salt * share
    salt -= amount
    ready *= 1. - share
    dissolved += amount
    return amount


def _release(salt, ready, silver, dissolved, iodide, fraction, direct_share, solvent_share, *, reverse=False):
    if reverse:
        solubilized = _dissolve(salt, ready, dissolved, solvent_share)
    direct = ready * direct_share
    ready -= direct
    salt -= direct
    silver += direct
    if not reverse:
        solubilized = _dissolve(salt, ready, dissolved, solvent_share)
    iodide += (direct + solubilized) * fraction
    return direct


def _mix_pores(inventory, sections, transport, rate, dt):
    if not dt or not rate:
        return None
    kernels = [(s, IODIDE_TRANSPORT[transport](s.stop - s.start, rate, dt)) for s in sections]
    def mix():
        for section, kernel in kernels:
            inventory[..., section] = kernel(inventory[..., section])
    return mix


def develop_contact(state, material, contact, changes, *, color_oxidation=None, temperature=None, nucleator_dose=None):
    fraction = material.iodide_mole_fraction if material is not None else None
    if fraction is None or len(fraction) != state.halide.shape[-1]:
        raise ValueError("The silver contact requires iodide composition for each emulsion")
    solution = contact.solution
    dt = contact.seconds / contact.substeps * solution.rate_scale(temperature)
    symmetric = contact.bath_solver == "symmetric_v1"
    release_dt = .5 * dt if symmetric else dt
    layers = len(fraction)
    salt = state.halide.astype(np.float64)
    ready = salt * state.developability
    silver = state.metallic_silver.astype(np.float64)
    incoming_silver = state.pore_dissolved_silver
    incoming_iodide = state.pore_iodide
    iodide = np.zeros_like(salt) if incoming_iodide is None else incoming_iodide.astype(np.float64)
    dissolved = np.zeros_like(salt) if incoming_silver is None else incoming_silver.astype(np.float64)
    direct_share = -np.expm1(-solution.direct_per_s * release_dt)
    factors = 1. if material.dissolution_factors is None else np.asarray(material.dissolution_factors)
    solvent_share = -np.expm1(-solution.dissolve_per_s * release_dt * factors)
    receivers = [(j, material.coating_ids.index(s["deposition_pore"]))
                 for j, s in enumerate(material.non_imaging_layers) if "deposition_pore" in s]
    cuts = (0, *material.pore_barriers, layers)
    sections = [slice(start, end) for start, end in zip(cuts, cuts[1:])]
    mix_iodide = _mix_pores(iodide, sections, contact.transport, solution.exchange_per_s, release_dt)
    mix_silver = _mix_pores(dissolved, sections, contact.transport, solution.silver_exchange_per_s, release_dt)
    deposited_total = np.zeros(layers)
    direct_totals = np.zeros(layers) if color_oxidation is not None and changes is not None else None
    refined_sites = 0
    can_deposit = dt and solution.deposit_per_s_per_silver and (np.any(solvent_share) or incoming_silver is not None)
    surfaces = {}
    if receivers and can_deposit:
        from .non_imaging import expand_pools
        expand_pools(state)
        surfaces = {j: state.non_imaging_pools[..., j, 0].astype(np.float64) for j, _ in receivers}
    half_doses = solution.nucleator_half_doses_per_s * dt if nucleator_dose is None else nucleator_dose / contact.substeps
    nucleated = np.zeros(layers) if half_doses and changes is not None else None
    activation = None
    if half_doses and dt:
        activation = -np.expm1(-np.log(2.) * half_doses * np.asarray(state.chemical_fog_susceptibility)
                               * (.5 if symmetric else 1.))

    def nucleate():
        increment = np.maximum(salt - ready, 0.) * activation
        ready[:] += increment
        if nucleated is not None:
            nucleated[:] += increment.reshape(-1, layers).sum(axis=0)

    for _ in range(contact.substeps):
        checkpoint()
        if activation is not None:
            nucleate()
        direct = _release(salt, ready, silver, dissolved, iodide, fraction, direct_share, solvent_share)
        if mix_iodide:
            mix_iodide()
        if mix_silver:
            mix_silver()
        if color_oxidation is not None:
            color_oxidation += direct
            if direct_totals is not None:
                direct_totals += direct.reshape(-1, layers).sum(axis=0)
        if can_deposit:
            exposure = (solution.deposit_per_s_per_silver / (1. + iodide / solution.iodide_half_inhibition)) * dt
            # A finite local solute pool is shared by all metallic sites at the interface.
            sites = silver.copy() if receivers else silver
            for j, pore in receivers:
                sites[..., pore] += surfaces[j]
            deposited, refined = deposit(sites, dissolved, exposure, contact.deposition_solver, contact.deposition_atol)
            refined_sites += refined
            dissolved -= deposited
            if receivers:
                share = np.divide(deposited, sites, out=np.zeros_like(deposited), where=sites > 0.)
                for j, pore in receivers:
                    surfaces[j] += surfaces[j] * share[..., pore]
                emulsion_deposit = silver * share
            else:
                emulsion_deposit = deposited
            silver += emulsion_deposit
            if changes is not None:
                deposited_total += emulsion_deposit.reshape(-1, layers).sum(axis=0)
            if color_oxidation is not None and solution.deposition_reductant == "color_developer":
                color_oxidation += deposited
        if symmetric:
            if mix_iodide:
                mix_iodide()
            if mix_silver:
                mix_silver()
            direct = _release(salt, ready, silver, dissolved, iodide, fraction, direct_share, solvent_share,
                              reverse=True)
            if color_oxidation is not None:
                color_oxidation += direct
                if direct_totals is not None:
                    direct_totals += direct.reshape(-1, layers).sum(axis=0)
            if activation is not None:
                nucleate()
    if symmetric and contact.transport == "equilibrated_layers_v1":
        # The instantaneous-mixing constraint also holds at withdrawal.
        if mix_iodide:
            mix_iodide()
        if mix_silver:
            mix_silver()
    passive_gain = 0.
    for j, final in surfaces.items():
        pool = state.non_imaging_pools[..., j, 0]
        increment = float((final - pool).sum())
        passive_gain += increment
        pool[...] = final
        if changes is not None:
            changes[f"physical_silver_non_imaging_layer_{j}"] = increment
    if changes is not None and surfaces:
        changes["non_imaging_silver"] = passive_gain
    gained = silver - state.metallic_silver
    removed = state.halide - salt
    keep = contact.retained_fraction
    retained_silver = (dissolved * keep).astype(np.float32) if keep else None
    retained_iodide = (iodide * keep).astype(np.float32) if keep else None
    if changes is not None:
        if solution.nucleator_half_doses_per_s or nucleator_dose is not None:
            for i in range(layers):
                changes[f"nucleated_halide_layer_{i}"] = float(nucleated[i]) if nucleated is not None else 0.
        changes.update(halide=-float(removed.sum()), metallic_silver=float(gained.sum()))
        if contact.deposition_solver == "bounded_sites_v1":
            changes["deposition_refined_site_steps"] = refined_sites
        def record(name, amounts, share=1.):
            totals = amounts.reshape(-1, layers).sum(axis=0, dtype=np.float64) * share
            changes[name] = float(totals.sum())
            for i, amount in enumerate(totals):
                changes[f"{name}_layer_{i}"] = float(amount)

        for name, final, incoming, retained in (
                ("dissolved_silver", dissolved, incoming_silver, retained_silver),
                ("iodide", iodide, incoming_iodide, retained_iodide)):
            if incoming is not None:
                record(name + "_in", incoming)
            if retained is not None:
                record(name + "_retained", retained)
            record(name + "_out", final, 1. - keep)
        for name, totals in (("halide", -removed.reshape(-1, layers).sum(axis=0)),
                             ("metallic_silver", gained.reshape(-1, layers).sum(axis=0)),
                             ("physical_silver", deposited_total)):
            for i, amount in enumerate(totals):
                changes[f"{name}_layer_{i}"] = float(amount)
        if color_oxidation is not None:
            record("color_developer_oxidized", color_oxidation)
            for i, amount in enumerate(direct_totals):
                changes[f"direct_silver_layer_{i}"] = float(amount)
    state.halide[...] = salt
    state.pore_iodide = retained_iodide
    state.pore_dissolved_silver = retained_silver
    state.metallic_silver[...] = silver
    np.divide(ready, salt, out=state.developability, where=salt > 0.)
    state.developability[salt == 0.] = 0.
    return float(gained.sum()) + passive_gain
