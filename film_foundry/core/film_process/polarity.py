"""Classify a custom bath sequence on a neutral exposure wedge of its stock."""
import numpy as np

from .integration import (
    develop_bw_negative_reduced, develop_bw_reversal_reduced,
    develop_color_negative_reduced, develop_color_reversal_reduced,
)
from .recipe import resolve_program_key
from ..formation_observer import observe
from ..implementation_plan import resolve_implementation_plan


def material_response_polarity(config):
    plan = resolve_implementation_plan(config)
    if plan.basic_formation_only:
        from ..basic_formation import basic_formation_config
        config, _ = basic_formation_config(config)
    recipe = config.chemistry
    # Physical contact and pattern geometry can give different areas different
    # curves. A single homogeneous reference strip cannot describe this case.
    events = (recipe.process_events or {}).get("events", ())
    terminal_surface = {"silver_bath", "contaminate", "wash", "harden", "temperature"}
    if any(event["kind"] != "wash" for event in events) and any(
        event["kind"] not in terminal_surface or event.get("after_bath") or event.get("before_bath")
        for event in events
    ):
        return {"model": "material_wedge_v1", "response": "unassessed_with_operations_or_pattern"}

    levels = np.geomspace(.001, 1., 17, dtype=np.float32)
    wedge = np.broadcast_to(levels[None, :, None], (1, len(levels), 3)).copy()
    key = resolve_program_key(recipe, mode=config.mode, material_process=config.film.medium_process,
                              coupled_intervals=plan.coupled_intervals)
    develop = {"bw_negative": develop_bw_negative_reduced, "bw_reversal": develop_bw_reversal_reduced,
               "color_negative": develop_color_negative_reduced, "color_reversal": develop_color_reversal_reduced}[key]
    with observe(None):
        strip = develop(wedge, config.film, recipe, coupled_intervals=plan.coupled_intervals,
                        film_side=config.exposure.film_side, exposure_duration_seconds=config.exposure.duration_seconds,
                        retain_latent_fraction=False, retain_process_state=False,
                        retain_grain_moments=plan.local_grain_response_enabled)
    density = strip.optical_density_rgb[0]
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
