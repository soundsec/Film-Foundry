"""Portable explicit bath capability, independent of UI and recipe filenames."""
import math
from film_foundry.contracts.bath_domains import BATH_DOMAINS
from film_foundry.contracts.photochemistry import action_for_reagent

MODEL='bath_solution_v1'
MODEL_V2='bath_solution_v2'
MODEL_V3='bath_solution_v3'
MODEL_V4='bath_solution_v4'
DEVELOPING_ACTIONS=('develop_silver','develop_color')
FORMATION_RANGES={'granularity_factor':(0.,4.),'grain_radius_factor':(.25,4.),
                  'grain_clumping_factor':(.25,4.),'chemical_fog_factor':(0.,4.)}
FORMATION_DEFAULTS={key:1. for key in FORMATION_RANGES}
COUPLED_ACTIONS=('bleach_silver','develop_silver')
ACTIONS=tuple(key for key in BATH_DOMAINS if key not in ('activate_remaining_halide','destroy_dye'))
RANGES={'rate_per_minute':(0.,20.),'q10':(.1,5.),'reference_temperature_c':(0.,60.),
        'activity_remaining':(0.,1.),'hardener_g_l':(0.,100.),'hardener_activity_remaining':(0.,1.)}
DEFAULTS={'rate_per_minute':.5,'q10':2.,'reference_temperature_c':20.,'activity_remaining':1.,'hardener_g_l':0.}
CONCENTRATION_ORDER_RANGE = (.25, 4.)
FIX_TARGETS = ('halide', 'bleached_halide', 'non_imaging_salt')

def validate_solution(value,action=None):
    if value is None:return None
    if not isinstance(value,dict):raise ValueError('Invalid bath solution')
    if action is None:
        action = action_for_reagent(value.get('reagent')) if value.get('model') == MODEL_V4 else value.get('action')
    if action not in ACTIONS:raise ValueError('This step does not accept a bath solution')
    allowed={'model','action','concentration_order',*RANGES}
    if action == 'fix_halide':
        allowed.add('fix_targets')
    version = value.get('model')
    if version in (MODEL_V2,MODEL_V3,MODEL_V4):allowed.add('secondary')
    if version in (MODEL_V3,MODEL_V4):allowed.add('formation_response')
    if version == MODEL_V4:
        allowed.add('reagent')
        if value.get('reagent') == 'thiosulfate_fixer':
            allowed.add('fixer_tank')
        if value.get('reagent') == 'cd_3':
            allowed.add('reversal_carry')
        if action_for_reagent(value.get('reagent')) != action:
            raise ValueError('Working-bath reagent does not supply the requested action')
    if set(value)-allowed:raise ValueError('Unknown bath solution fields')
    declared = value.get('action', action if version == MODEL_V4 else None)
    if version not in (MODEL,MODEL_V2,MODEL_V3,MODEL_V4) or declared!=action:raise ValueError('Bath solution model/action mismatch')
    result={'model':MODEL,'action':action,**DEFAULTS,**value}
    if result['hardener_g_l'] and 'hardener_activity_remaining' not in result:
        result['hardener_activity_remaining'] = result['activity_remaining']
    if 'concentration_order' in value:
        order = value['concentration_order']
        low, high = CONCENTRATION_ORDER_RANGE
        if type(order) not in (int, float) or not low <= order <= high:
            raise ValueError(f'concentration_order must be between {low} and {high}')
        if order == 1:
            result.pop('concentration_order')
    if 'fix_targets' in value:
        targets = value['fix_targets']
        if (not isinstance(targets, (list, tuple)) or not targets
                or any(t not in FIX_TARGETS for t in targets) or len(set(targets)) != len(targets)):
            raise ValueError('Choose one or more distinct fixing targets')
        result['fix_targets'] = [t for t in FIX_TARGETS if t in targets]
        if len(targets) == len(FIX_TARGETS):
            result.pop('fix_targets')
    if 'fixer_tank' in value:
        result['fixer_tank'] = validate_fixer_tank(value['fixer_tank'])
    if 'reversal_carry' in value:
        result['reversal_carry'] = validate_reversal_carry(value['reversal_carry'])
    for key,(low,high) in RANGES.items():
        if key == 'hardener_activity_remaining' and key not in result:
            continue
        number=result[key]
        if isinstance(number,bool) or not isinstance(number,(int,float)) or not math.isfinite(number) or not low<=number<=high:
            raise ValueError(f'{key} must be finite between {low} and {high}')
        result[key]=float(number)
    if value['model']==MODEL_V2 or 'secondary' in value:
        secondary=value.get('secondary')
        secondary_fields = {'action', 'concentration_order', 'fix_targets', *(key for key in RANGES if not key.startswith('hardener_'))}
        if version == MODEL_V4:
            secondary_fields.add('reagent')
            if not isinstance(secondary,dict) or action_for_reagent(secondary.get('reagent')) != 'fix_halide':
                raise ValueError('The second working-bath component must supply fixing')
        if action not in COUPLED_ACTIONS or not isinstance(secondary,dict) or set(secondary)-secondary_fields or secondary.get('action', 'fix_halide' if version == MODEL_V4 else None)!='fix_halide':
            raise ValueError('v2 supports silver development/fixing or silver bleach/fixing in one bath')
        checked=validate_solution({'model':MODEL_V4 if version == MODEL_V4 else MODEL,**secondary},'fix_halide')
        result['secondary']={key:val for key,val in checked.items() if key not in ('model','hardener_g_l')}
    if version==MODEL_V3 or 'formation_response' in value:
        response=value.get('formation_response')
        if action not in DEVELOPING_ACTIONS or not isinstance(response,dict) or set(response)-set(FORMATION_RANGES):
            raise ValueError('v3 requires a development formation_response')
        response={**FORMATION_DEFAULTS,**response}
        for key,(low,high) in FORMATION_RANGES.items():
            number=response[key]
            if isinstance(number,bool) or not isinstance(number,(int,float)) or not math.isfinite(number) or not low<=number<=high:
                raise ValueError(f'{key} must be finite between {low} and {high}')
            response[key]=float(number)
        result['formation_response']=response
    return result


def validate_reversal_carry(value):
    keys = {'source_mmol_l', 'retained_ml_m2', 'half_activation_umol_m2', 'wash_exchange_s'}
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError('Expected reversal bath concentration, pickup, half-activation dose and wash exchange time')
    for key, number in value.items():
        if isinstance(number, bool) or not isinstance(number, (float, int)) or not math.isfinite(number) or number < 0:
            raise ValueError(f'{key} must be a finite nonnegative number')
    if min(value['half_activation_umol_m2'], value['wash_exchange_s']) <= 0:
        raise ValueError('Half-activation dose and wash exchange time must be positive')
    if not math.isfinite(value['source_mmol_l'] * value['retained_ml_m2']):
        raise ValueError('Reversal agent pickup is out of range')
    return dict(value)


def validate_fixer_tank(value):
    required = {'volume_l', 'capacity_mg_ag_l', 'initial_mg_ag_l',
                'film_area_m2', 'mg_ag_m2_per_pool_unit'}
    if not isinstance(value, dict) or not required <= value.keys() <= required | {'exchange_l'}:
        raise ValueError('Invalid finite fixer tank fields')
    tank = {'exchange_l': 0., **value}
    for key, number in tank.items():
        if isinstance(number, bool) or not isinstance(number, (float, int)) or not math.isfinite(number) or number < 0:
            raise ValueError(f'{key} must be a finite nonnegative number')
    if min(tank[k] for k in ('volume_l', 'film_area_m2', 'mg_ag_m2_per_pool_unit')) <= 0:
        raise ValueError('Finite fixing requires positive volume, film area and silver calibration')
    if tank['exchange_l'] > tank['volume_l']:
        raise ValueError('Fixer exchange exceeds the tank volume')
    quantities = (tank['volume_l'] * tank['capacity_mg_ag_l'], tank['volume_l'] * tank['initial_mg_ag_l'],
                  tank['film_area_m2'] * tank['mg_ag_m2_per_pool_unit'])
    if not all(math.isfinite(q) for q in quantities):
        raise ValueError('Finite fixer mass is out of range')
    return tank


def has_finite_fixer(recipe):
    overrides = recipe.bath_overrides or ()
    if any('fixer_tank' in row['solution'] for row in overrides):
        return True
    replaced = {row['bath'] for row in overrides}
    return any(bath not in replaced and 'fixer_tank' in (row.get('solution') or {})
               for bath, row in enumerate(recipe.process_steps or (), start=1))

def reaction_capability(solution,action):
    """Resolve one declared component as a v1 scalar rate definition."""
    clean=validate_solution(solution)
    if action==clean['action']:
        return {key:value for key,value in clean.items() if key in ('action','concentration_order','fix_targets',*RANGES)} | {'model':MODEL}
    if clean.get('secondary',{}).get('action')==action:
        secondary = {k:v for k,v in clean['secondary'].items() if k != 'reagent'}
        return validate_solution({'model':MODEL,**secondary},action)
    raise ValueError('Reaction is not declared by this solution')
