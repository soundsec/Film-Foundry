"""Application aliases for the shared control policy."""
from film_foundry.core.process_controls import condition_driven_config,RAW_CONDITIONS,RAW_CHEMISTRY,BATH_ACTIONS


def editable_bath_rows(config, program):
    """Retain authored stage identity when presenting a native sequence as a draft.

    Custom sequences recalculate kinetics from their per-bath conditions. This
    is a starting template, not a serialization of every native operator.
    """
    from copy import deepcopy
    from film_foundry.core.process_operations import source_bath_rows
    from film_foundry.core.film_process.recipe import _base_program_from_develop_recipe
    rows = deepcopy(source_bath_rows(config, program))
    if config.chemistry.coating_program is not None:
        for row, stage in zip(rows, config.chemistry.coating_program['sequence'], strict=True):
            row['label'] = stage.get('bath') or stage['light']
        return rows
    if config.chemistry.process_steps is not None:
        return rows
    native = _base_program_from_develop_recipe(config.chemistry, mode=config.mode,
                                              material_process=config.film.medium_process)
    if len(rows) != len(native.steps) or any(row['action'] != step.action.value for row, step in zip(rows, native.steps)):
        raise ValueError('Native bath sequence cannot be mapped to an editable template')
    for row, step in zip(rows, native.steps):
        row.setdefault('label', step.label)
        if step.action.value == 'destroy_dye':
            row['dye_destruction_basis'] = step.dye_destruction_basis
            if step.dye_destruction_basis == 'explicit':
                row['strength'] = step.strength
    return rows


def remap_bath_events(events, sources):
    """Map old 1-based source positions to a new order. None denotes a new bath."""
    from copy import deepcopy
    positions = {old: new for new, old in enumerate(sources, 1) if old is not None}
    result = deepcopy(events)
    for event in result:
        for key in ('bath', 'before_bath', 'after_bath'):
            bath = event.get(key)
            if bath:  # after_bath=0 stays at the end of the entire program.
                if bath not in positions:
                    raise ValueError(f'Operation still attached to bath {bath}')
                event[key] = positions[bath]
    return result


def swap_coating_stages(recipe, first, second):
    """Swap two 1-based source positions, retaining each stage's incident and bath settings."""
    sequence = list(recipe.coating_program['sequence'])
    if not 1 <= min(first, second) <= max(first, second) <= len(sequence):
        raise ValueError('Unknown coating process stage')
    sequence[first-1], sequence[second-1] = sequence[second-1], sequence[first-1]
    positions = {first: second, second: first}
    for row in (recipe.process_events or {}).get('events', ()):
        for field in ('bath', 'before_bath', 'after_bath'):
            if row.get(field) in positions:
                row[field] = positions[row[field]]
    for row in recipe.bath_overrides or ():
        row['bath'] = positions.get(row['bath'], row['bath'])
    recipe.coating_program['sequence'] = sequence
