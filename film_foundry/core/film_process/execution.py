"""Run an ordered reaction program and publish its material boundaries."""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from ..computation_control import checkpoint
from ..execution_topology import reference_execution_enabled
from .model import FilmProcessState, ReducedFilmMaterial
from .program_model import (
    CompatibilityProfile, FilmProcessAction, FilmProcessProgram, FilmProcessResult,
    FilmProcessStep, FilmProcessStepReport,
)


def apply_process_program(
    material: ReducedFilmMaterial,
    latent_state: FilmProcessState,
    program: FilmProcessProgram,
    compatibility: CompatibilityProfile | None = None,
    *,
    consume_latent_state: bool = False,
    transfer_final_pool_ownership: bool = False,
    local_development_rate: object | None = None,
    validate_each_step: bool = True,
    process_run=None,
) -> FilmProcessResult:
    """Apply a process program.

    Public callers retain the historical non-mutating default.  Internal
    formation adapters may explicitly consume a state they have just created,
    avoiding a complete duplicate of every full-resolution material pool.
    Such single-owner callers may additionally transfer the terminal pool
    buffers into the immutable final medium.  That opt-in makes the matching
    arrays in ``result.state`` read-only; disabling it restores the historical
    copied finalization path.  Public callers retain per-step validation by
    default.  The closed internal formation adapter may instead validate only
    the already-checked input and final state; its bounded operators cannot be
    externally mutated between steps, so this only merges redundant full-frame
    reductions and does not relax either system boundary.
    """
    from . import operators

    if transfer_final_pool_ownership and not consume_latent_state:
        raise ValueError(
            "transfer_final_pool_ownership requires consume_latent_state=True"
        )
    if reference_execution_enabled():
        # Developer A/B mode restores the copied state/finalization topology.
        # This deliberately changes only buffer ownership: the same program,
        # operators, validation boundaries, values, and trace remain active.
        consume_latent_state = False
        transfer_final_pool_ownership = False
    compatibility = compatibility or CompatibilityProfile()
    from .substances import DyeProduct
    products = {key: (latent_state.bath_dye_spectra or {}).get(key, DyeProduct(key, rgb))
                for key, rgb in (latent_state.bath_dye_absorption or {}).items()}
    for step in program.steps:
        if step.printing_light is not None:
            raise ValueError("Printing light requires a resolved physical coating stack")
        if step.bath_coupler is not None:
            product = step.bath_coupler.product
            if products.setdefault(product.key, product) != product:
                raise ValueError("Conflicting absorption for one dye product ID")
    if material.time_response is not None:
        compatibility=replace(compatibility,time_response=material.time_response)
    validator=getattr(local_development_rate,'validate_program',None)
    if callable(validator):validator(program)
    binding = process_run.bind(material, program, compatibility, latent_state.halide.shape) if process_run is not None else None
    resumed = process_run.resume if process_run is not None else None
    state = resumed.state.copy() if resumed is not None else latent_state if consume_latent_state else latent_state.copy()
    state.chemical_fog_susceptibility = material.chemical_fog_susceptibility
    # Older latent files used 1 for an absent mask. Only a registered optical
    # source can supply this reduced pool (including a spectrum-only mask).
    if not material.masking_couplers and (material.masking_coupler_density_rgb is None or not np.any(material.masking_coupler_density_rgb)):
        from ..base_optics import spectral_mask_present
        if not spectral_mask_present(state.spectral_material_profile):
            state.masking_coupler_remaining = 0.
    state.validate()
    cursor = resumed.next_step if resumed is not None else 0
    wet = False
    for previous in program.steps[:cursor]:
        wet = previous.pore_liquor_after(wet)
    if (state.pore_iodide is not None) != wet:
        raise ValueError("Pore liquor inventory does not match the preceding silver contact")
    for key, density in (state.bath_dye_absorption or {}).items():
        product = (state.bath_dye_spectra or {}).get(key, DyeProduct(key, density))
        if key in products and product != products[key]:
            raise ValueError("Bath dye identity conflicts with the current inventory")
    if material.non_imaging_layers or state.non_imaging_pools is not None:
        from .non_imaging import validate_pools
        validate_pools(state.non_imaging_pools, state.halide.shape[:2], material.non_imaging_layers)
    if (state.coupler is None) != (state.dye is None):
        raise ValueError("coupler and dye pools must be paired")
    if (material.coupler_capacity is not None
            and any(value > 0.0 for value in material.coupler_capacity)
            and (state.coupler is None or state.dye is None)):
        raise ValueError("coupler-bearing material requires coupler and dye pools")
    reports: list[FilmProcessStepReport] = list(resumed.trace) if resumed is not None else []
    first_step = resumed.next_step if resumed is not None else 0
    surface=getattr(local_development_rate,'surface_session',None) if process_run is not None and process_run.include_surface else None
    if process_run is not None and process_run.include_surface and surface is None:
        raise ValueError('Surface continuation requires a film surface provider')
    if surface is not None:
        if resumed is not None and resumed.surface is None:raise ValueError('Missing surface checkpoint')
        surface.bind(program,None if resumed is None else resumed.surface,first_step)
    inhibitor=getattr(local_development_rate,'inhibitor_session',None) if process_run is not None and process_run.include_inhibitor else None
    if process_run is not None and process_run.include_inhibitor and inhibitor is None:
        raise ValueError('Inhibitor continuation requires a film contact provider')
    if inhibitor is not None:
        if resumed is not None and resumed.inhibitor is None:raise ValueError('Missing inhibitor checkpoint')
        inhibitor.bind(program,None if resumed is None else resumed.inhibitor,first_step)
    if process_run is not None:
        process_run.at_boundary(state, first_step, reports, binding, validated=True,surface=surface,inhibitor=inhibitor)
    for index in range(first_step, len(program.steps)):
        checkpoint()
        step = program.steps[index]
        if surface is not None:surface.before_step(index)
        if inhibitor is not None:inhibitor.before_step(index)
        bath_index=index if step.bath_index is None else step.bath_index
        fixing_resolver=getattr(local_development_rate,'fixing_before_step',None)
        premature_fix=fixing_resolver(bath_index) if callable(fixing_resolver) and step.bath_entry else None
        if premature_fix is not None:
            incident_step=FilmProcessStep(FilmProcessAction.FIX_HALIDE,strength=1.,label=f'fixer_contact_before_bath_{bath_index+1}')
            removed=operators._apply_step(state,incident_step,compatibility,bath_contact=premature_fix)
            reports.append(FilmProcessStepReport(label=incident_step.label,action=incident_step.action.value,
                reacted_amount=float(removed),strength=1.,developability_gamma=1.,highlight_compensation=0.))
        contact_resolver=getattr(local_development_rate,'contact_for_step',None)
        contact=contact_resolver(index,step) if callable(contact_resolver) else None
        effective, step, response_record = operators._pair_response(compatibility, step, state.halide.shape[-1])
        track_pools = (
            response_record is not None or step.bath_coupler is not None or step.nucleator_dose is not None or step.front_depth is not None
            or step.silver_contact is not None or step.action == FilmProcessAction.WASH_PORE_LIQUOR
            or step.fix_targets is not None or step.unconditioned_bleach_fraction is not None
            or step.action in (FilmProcessAction.CONDITION_SILVER, FilmProcessAction.BLEACH_MASK_DYE,
                               FilmProcessAction.SILVER_DYE_BLEACH)
            or (state.non_imaging_pools is not None and step.action in
                (FilmProcessAction.BLEACH_SILVER, FilmProcessAction.REMOVE_SILVER, FilmProcessAction.FIX_HALIDE))
        )
        changes = {} if track_pools else None
        trace_coupling = bool(material.masking_couplers and step.action == FilmProcessAction.DEVELOP_COLOR
                              and (step.bath_coupler is None or step.bath_coupler.coupling_model == "shared_inventory_v1"))
        if trace_coupling:
            changes = {} if changes is None else changes
            before_coupling = state.coupler.sum(axis=(0, 1), dtype=np.float64)
        fixer_balance = {"source_bath": bath_index + 1} if step.fixer_tank is not None else None
        reacted = operators._apply_step(
            state,
            step,
            effective,
            local_development_rate=local_development_rate,
            bath_contact=contact,
            resolved=True,
            pool_changes=changes,
            fixer_balance=fixer_balance,
            material=material,
        )
        if changes is not None:
            if trace_coupling:
                from .masking import shares
                formed = before_coupling - state.coupler.sum(axis=(0, 1), dtype=np.float64)
                colored = formed * shares(material.masking_couplers, state.masking_coupler_remaining)
                for i, amount in enumerate(formed):
                    changes[f"image_dye_formed_layer_{i}"] = float(amount)
                    changes[f"colored_coupler_used_layer_{i}"] = float(colored[i])
            if step.silver_contact is None and step.action in (FilmProcessAction.DEVELOP_SILVER, FilmProcessAction.DEVELOP_COLOR):
                changes.update(halide=-reacted, metallic_silver=reacted)
            elif step.action == FilmProcessAction.BLEACH_SILVER:
                image_amount = reacted + changes.get("non_imaging_silver", 0.)
                changes.update(metallic_silver=-image_amount, bleached_halide=image_amount)
            elif step.action == FilmProcessAction.REMOVE_SILVER:
                changes["metallic_silver"] = -(reacted + changes.get("non_imaging_silver", 0.))
        if validate_each_step:
            state.validate()
        reports.append(
            FilmProcessStepReport(
                label=step.label or f"step_{index + 1}",
                action=step.action.value,
                material_response=response_record,
                bath_dye_product=step.bath_coupler.product.key if step.bath_coupler else None,
                pool_changes=changes,
                fixer_balance=fixer_balance,
                reversal_transfer=step.reversal_transfer,
                reacted_amount=float(reacted),
                strength=float(step.strength),
                developability_gamma=float(step.developability_gamma),
                highlight_compensation=float(step.highlight_compensation),
                dye_destruction_basis=(
                    str(step.dye_destruction_basis)
                    if step.action == FilmProcessAction.DESTROY_DYE
                    else ""
                ),
            )
        )
        if process_run is not None:
            if surface is not None:surface.after_step(index)
            if inhibitor is not None:inhibitor.after_step(index)
            process_run.at_boundary(state, index + 1, reports, binding, validated=validate_each_step,surface=surface,inhibitor=inhibitor)
    if not validate_each_step:
        state.validate()
    capture=getattr(local_development_rate,'capture_coverage',None)
    if callable(capture):capture(state.emulsion_coverage)
    return FilmProcessResult(
        final_medium=operators._finalize(
            material,
            state,
            program,
            transfer_pool_ownership=transfer_final_pool_ownership,
        ),
        state=state,
        trace=tuple(reports),
    )
