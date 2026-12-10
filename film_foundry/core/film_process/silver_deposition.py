"""Local deposition with constant iodide and conserved dissolved + metallic silver."""
import numpy as np


def _fixed_sites(silver, dissolved, exposure):
    return dissolved * -np.expm1(-silver * exposure)


def _growing_sites(silver, dissolved, exposure):
    # Integrate dM/dt = k M (T-M), T = M+D. Zero initial sites stay zero.
    z = (silver + dissolved) * exposure
    denominator = silver + dissolved * np.exp(-z)
    share = np.divide(silver, denominator, out=np.zeros_like(silver), where=denominator > 0.)
    return dissolved * share * -np.expm1(-z)


DEPOSITION_SOLVERS = {"fixed_sites_v1": _fixed_sites, "growing_sites_v1": _growing_sites}


def deposit(silver, dissolved, exposure, solver, atol):
    if solver != "bounded_sites_v1":
        return DEPOSITION_SOLVERS[solver](silver, dissolved, exposure), 0
    # The true site inventory can exceed the frozen value by at most D.
    # The frozen-site loss underestimates deposition by <= D * min(1, k dt D).
    refine = (silver > 0.) & (dissolved * np.minimum(1., exposure * dissolved) > atol)
    count = int(np.count_nonzero(refine))
    if count == silver.size:
        return _growing_sites(silver, dissolved, exposure), count
    result = _fixed_sites(silver, dissolved, exposure)
    if count:
        result[refine] = _growing_sites(silver[refine], dissolved[refine], exposure[refine])
    return result, count
