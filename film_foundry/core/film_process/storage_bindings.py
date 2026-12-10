"""Prepare native inputs from a reference lot and one absolute dark-storage projection."""
from copy import deepcopy
from math import log

from film_foundry.contracts.bath_solution import validate_solution
from film_foundry.contracts.coating_stack import validate_stack
from . import dye_archive


def _resolved(projection, lot, stage):
    if projection.lot != lot or projection.stage != stage:
        raise ValueError(f"Storage record does not belong to {stage} lot {lot}")
    for loss in projection.losses:
        if loss.integrated_loss is None:
            raise ValueError(f"Unresolved storage for {loss.component.location}/{loss.component.quantity}"
                             f" in segments {loss.unresolved_segments}")
    return projection.losses


def prepare_stock_stack(reference_stack, lot, projection):
    stack = validate_stack(reference_stack)
    if not stack or stack.get("mode", "ordered") != "ordered":
        raise ValueError("Resolving individual emulsions requires an ordered stack")
    layers = {row["id"]: row for row in stack["layers"] if row["kind"] == "emulsion"}
    for loss in _resolved(projection, lot, "unexposed_stock"):
        binding = loss.component
        if binding.location not in layers or binding.quantity != "relative_sensitivity":
            raise ValueError(f"Unknown emulsion response {binding.location}/{binding.quantity}")
        layers[binding.location]["speed_ev"] -= loss.integrated_loss / log(2.)
    return validate_stack(stack)


def prepare_working_bath(reference_bath, bath_id, lot, projection):
    """Project a single bottle; its sequence and other bottles belong to the caller."""
    bath = deepcopy(reference_bath)
    for loss in _resolved(projection, lot, "stored_solution"):
        component = loss.component
        if component.location != bath_id:
            raise ValueError(f"Component does not belong to working bath {bath_id}")
        if ("product" in bath and component.quantity == f"coupler_for:{bath['product']}"
                and "equivalents_per_pixel" in bath):
            field = "equivalents_per_pixel"
        elif component.quantity == "active_nucleator_dose" and "nucleator_dose" in bath:
            field = "nucleator_dose"
        else:
            raise ValueError(f"Unbound working-bath quantity {component.quantity}")
        bath[field] *= loss.remaining_fraction
    return bath


def prepare_reagent_solution(reference_solution, bath_id, lot, projection):
    """Resolve named primary and secondary reagent activities for ordinary bath kinetics."""
    solution = validate_solution(deepcopy(reference_solution))
    if not solution or "reagent" not in solution:
        raise ValueError("A solution with registered reagent identities is required")
    components = {row["reagent"]: row for row in (solution, solution.get("secondary")) if row}
    for loss in _resolved(projection, lot, "stored_solution"):
        binding = loss.component
        if binding.location == bath_id and binding.quantity == 'hardener' and solution['hardener_g_l']:
            solution['hardener_activity_remaining'] *= loss.remaining_fraction
            continue
        if binding.location != bath_id or binding.quantity not in components:
            raise ValueError(f"Unknown reagent binding {binding.location}/{binding.quantity}")
        row = components[binding.quantity]
        row["activity_remaining"] *= loss.remaining_fraction
    return validate_solution(solution)


def project_formed_dyes(reference_medium, lot, projection):
    """Return detached per-product inventories in the archived layer coordinates."""
    info = dye_archive.declaration(reference_medium)
    if info is None:
        raise ValueError("A declared bath dye inventory is required")
    dye_archive.validate_header(info)
    dye_archive.archive_fields(reference_medium)  # Refuse partial/header-only loads.
    coating_ids = info["layer_ids"]
    pools = reference_medium.bath_dyes
    bindings = []
    for loss in _resolved(projection, lot, "formed_medium"):
        component = loss.component
        if component.location not in coating_ids or component.quantity not in pools:
            raise ValueError(f"Unknown dye binding {component.location}/{component.quantity}")
        bindings.append((component.quantity, coating_ids.index(component.location), loss.remaining_fraction))
    derived = {key: pool.copy() for key, pool in pools.items()}
    for key, layer, survival in bindings:
        derived[key][..., layer] *= survival
    return derived
