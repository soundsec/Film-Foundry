"""Classify a custom bath sequence on a neutral exposure wedge of its stock."""
from copy import deepcopy

import numpy as np

from .integration import (
    develop_bw_negative_reduced, develop_bw_reversal_reduced,
    develop_color_negative_reduced, develop_color_reversal_reduced,
)
from .recipe import resolve_program_key
from ..formation_observer import observe
from ..implementation_plan import resolve_implementation_plan


class _ObservedFixing:
    """Expose the actual frame's shared uptake fractions to the reference strip."""

    def __init__(self, balances):
        self.by_bath = {b['source_bath'] - 1: np.float32(b['capacity_factor']) for b in balances}
        self.surface = None

    def printing_density_rows(self, bath_index, side):
        return self.surface.printing_density_rows(bath_index, side)

    def rate_for_step(self, label, action):
        return None

    def contact_for_step(self, index, step):
        if step.action.value == "wash_pore_liquor":
            return self.surface.contact_for_step(index, step)
        if step.action.value == 'fix_halide':
            return self.by_bath.get(step.bath_index if step.bath_index is not None else index)
        return None


def material_response_polarity(config, process_trace=()):
    plan = resolve_implementation_plan(config)
    if plan.basic_formation_only:
        from ..basic_formation import basic_formation_config
        config, _ = basic_formation_config(config)
    recipe = config.chemistry
    from film_foundry.contracts.bath_solution import has_finite_fixer
    contact = None
    if has_finite_fixer(recipe):
        balances = [step['fixer_balance'] for step in process_trace if 'fixer_balance' in step]
        if not balances:
            return {"model": "material_wedge_v1", "response": "unassessed_with_scene_dependent_fixing"}
        # Reuse the actual frame's limitation. A second virtual tank filled
        # with just the wedge would see a different demand and response.
        contact = _ObservedFixing(balances)
        recipe = deepcopy(recipe)
        for rows in (recipe.process_steps, recipe.bath_overrides):
            for row in rows or ():
                if row.get('solution'):
                    row['solution'].pop('fixer_tank', None)
    # Physical contact and pattern geometry can give different areas different
    # curves. A single homogeneous reference strip cannot describe this case.
    events = (recipe.process_events or {}).get("events", ())
    terminal_surface = {"silver_bath", "contaminate", "wash", "harden", "temperature"}
    # Whole-film prehardening and washes share a single response across the wedge.
    # A full-area backing operation also has a single response. The strip
    # below propagates its remaining carbon through the actual printing light.
    def uniform(event):
        if event["kind"] in {"wash", "harden"}:
            return True
        return (event["kind"] in {"backing_condition", "backing_wash"}
                and not event.get("radius_mm") and not event.get("distribution_variation"))

    if config.film.halide_pattern or (not all(uniform(event) for event in events) and any(
        event["kind"] not in terminal_surface or event.get("after_bath") or event.get("before_bath")
        for event in events
    )):
        return {"model": "material_wedge_v1", "response": "unassessed_with_operations_or_pattern"}

    levels = np.geomspace(.001, 1., 17, dtype=np.float32)
    wedge = np.broadcast_to(levels[None, :, None], (1, len(levels), 3)).copy()
    from ..process_operations import BathContactRate, needs_printing_surface, needs_pore_wash_surface
    if needs_printing_surface(config) or needs_pore_wash_surface(config):
        surface = BathContactRate(config, wedge.shape)
        if contact is None:
            contact = surface
        else:
            contact.surface = surface
    key = resolve_program_key(recipe, mode=config.mode, material_process=config.film.medium_process,
                              coupled_intervals=plan.coupled_intervals)
    develop = {"bw_negative": develop_bw_negative_reduced, "bw_reversal": develop_bw_reversal_reduced,
               "color_negative": develop_color_negative_reduced, "color_reversal": develop_color_reversal_reduced}[key]
    with observe(None):
        strip = develop(wedge, config.film, recipe, coupled_intervals=plan.coupled_intervals,
                        local_development_rate=contact,
                        film_side=config.exposure.film_side, exposure_duration_seconds=config.exposure.duration_seconds,
                        retain_latent_fraction=False, retain_process_state=False,
                        retain_grain_moments=plan.local_grain_response_enabled)
    density = strip.optical_density_rgb[0]
    pools = strip.process_result.state.non_imaging_pools
    if pools is not None:
        from .non_imaging import layer_definitions, optical_density
        density = density + optical_density(pools, layer_definitions(config.film.coating_stack))[0]
    # Test excursions from all preceding extrema, including gradual reversals.
    rise = float(np.max(density - np.minimum.accumulate(density, axis=0)))
    fall = float(np.max(np.maximum.accumulate(density, axis=0) - density))
    tolerance = .005
    if rise <= tolerance and fall <= tolerance:
        response = "flat"
    elif fall <= tolerance:
        response = "negative"
    elif rise <= tolerance:
        response = "positive"
    else:
        response = "mixed"
    return {"model": "material_wedge_v1", "response": response, "exposures": levels.tolist(),
            "density_rgb": density.tolist(), "tolerance_d": tolerance}
