"""Uniform emulsion pickup from a reversal bath and release into E-6 color development."""
from dataclasses import replace
import math

from film_foundry.contracts.process_events import CONTACT_KINDS, validate_process_events
from film_foundry.core.film_process.operators import FilmProcessAction as Action


def attach_reversal_transfer(program, recipe):
    if not recipe.process_steps and not recipe.bath_overrides:
        return program
    # An override replaces the authored working solution for that bath.
    solutions = {i: row.get('solution') for i, row in enumerate(recipe.process_steps or ())}
    for row in recipe.bath_overrides or ():
        solutions[row['bath'] - 1] = row['solution']
    pairs = {i: sol['reversal_carry'] for i, sol in solutions.items() if sol and 'reversal_carry' in sol}
    if not pairs:
        return program
    from film_foundry.core.process_operations import wash_fraction
    events = (validate_process_events(recipe.process_events) or {}).get('events', ())
    steps = list(program.steps)
    entries = {(i if s.bath_index is None else s.bath_index): i
               for i, s in enumerate(steps) if s.bath_entry and s.process_event_index is None}
    # Work backwards so insertion never invalidates a later pair's indices.
    for target in sorted(pairs, reverse=True):
        source = target - 1
        if source not in entries or target not in entries:
            raise ValueError('E-6 carry requires a reversal bath immediately before CD-3 color development')
        first, second = entries[source], entries[target]
        pickup, developer = steps[first], steps[second]
        if pickup.action != Action.ACTIVATE_REMAINING_HALIDE or developer.action != Action.DEVELOP_COLOR or developer.reagent != 'cd_3':
            raise ValueError('E-6 carry requires a reversal bath immediately before CD-3 color development')
        if any(e['kind'] in CONTACT_KINDS and e['bath'] in (source + 1, target + 1) for e in events):
            raise ValueError('E-6 uniform pickup requires whole-film contact in the reversal and color baths')
        values = pairs[target]
        loaded = values['source_mmol_l'] * values['retained_ml_m2']  # mmol/L × mL/m² = µmol/m²
        received = loaded
        for event in events:
            if event['kind'] == 'wash' and event.get('after_bath') == source + 1:
                # The supplied exchange time describes this film and this agent.
                received *= 1. - wash_fraction(values, 0., event)
        fraction = -math.expm1(-math.log(2.) * (received / values['half_activation_umol_m2']))
        stages = dict(source_bath=source + 1, receiving_bath=target + 1)
        steps[first] = replace(pickup, action=Action.ABSORB_REVERSAL_AGENT, label='reversal_agent_pickup',
                               reversal_transfer={**stages, 'picked_up_umol_m2': loaded})
        activation = replace(pickup, bath_index=target, label='chemical_reversal_in_color_developer',
                             strength=pickup.strength * fraction, reversal_transfer={
                                 **stages, 'washed_out_umol_m2': loaded - received,
                                 'received_umol_m2': received, 'dose_response_fraction': fraction})
        steps[second:second + 1] = [activation, replace(developer, bath_entry=False)]
    return replace(program, steps=tuple(steps))
