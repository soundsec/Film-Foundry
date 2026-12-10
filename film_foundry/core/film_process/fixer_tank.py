"""One well-mixed constant-volume fixing bath, with mass expressed as Ag."""
import math

import numpy as np


def fix_in_tank(state, rate, tank, pool_changes, balance, interaction=None, non_imaging_rate=None):
    interaction = interaction or {}
    pools = {'halide': state.halide}
    if state.bleached_halide is not None:
        pools['bleached_halide'] = state.bleached_halide
    if non_imaging_rate is not None:
        if np.size(non_imaging_rate) > 1:
            from .non_imaging import expand_pools
            expand_pools(state)
        pools['non_imaging_salt'] = state.non_imaging_pools[..., 1]
    pixels = math.prod(state.halide.shape[:-1])
    mg_per_unit = tank['film_area_m2'] * tank['mg_ag_m2_per_pool_unit'] / pixels
    volume = tank['volume_l']
    starting = volume * tank['initial_mg_ag_l']
    discharged = tank['exchange_l'] * tank['initial_mg_ag_l']
    before_film = (volume - tank['exchange_l']) * tank['initial_mg_ag_l']
    available = max(0., volume * tank['capacity_mg_ag_l'] - before_film)
    pickup = {key: value / 1000. * tank['film_area_m2']
              for key, value in interaction.get('pickup_ml_m2', {}).items()}
    pickup_l = sum(pickup.values())
    if pickup_l > volume:
        raise ValueError('Material pickup exceeds the physical fixer volume; check film area and mL/m²')
    factors = interaction.get('conversion_factors', {})

    # A single capacity factor applies to all layers and both silver salts.
    # Buffer the reductions so a spatial contact mask costs no extra full frame.
    def chunks(name, pool, access):
        pool_rate = non_imaging_rate if name == 'non_imaging_salt' else rate
        with np.nditer([pool, pool_rate], flags=['external_loop', 'buffered'],
                       op_flags=[[access], ['readonly']], buffersize=65536) as pieces:
            for part, local_rate in pieces:
                yield part, local_rate * factors[name] if name in factors else local_rate

    copies = {name: pixels // math.prod(pool.shape[:-1]) for name, pool in pools.items()}
    demand = sum(copies[name] * float(np.sum(part * local_rate, dtype=np.float64))
                 for name, pool in pools.items() for part, local_rate in chunks(name, pool, 'readonly'))
    demand_mg = demand * mg_per_unit
    scale = min(1., available / demand_mg) if demand_mg else 1.
    transfers = {}
    for name, pool in pools.items():
        amount = 0.
        if scale:
            for part, local_rate in chunks(name, pool, 'readwrite'):
                before = part.astype(np.float64)
                part -= (part * local_rate) * scale
                amount += float(np.sum(before - part))
        transfers[name] = amount * copies[name]
    if pool_changes is not None:
        pool_changes.update({name: -amount for name, amount in transfers.items()})
    transferred = sum(transfers.values())
    if balance is not None:
        final = before_film + transferred * mg_per_unit
        balance.update(initial_ag_mg=starting, discharged_ag_mg=discharged,
                       pre_film_ag_mg=before_film, requested_ag_mg=demand_mg,
                       halide_ag_mg=transfers['halide'] * mg_per_unit,
                       bleached_halide_ag_mg=transfers.get('bleached_halide', 0.) * mg_per_unit,
                       final_ag_mg=final, final_mg_ag_l=final / volume,
                       capacity_factor=scale)
        if non_imaging_rate is not None:
            balance['non_imaging_salt_ag_mg'] = transfers['non_imaging_salt'] * mg_per_unit
        if pickup:
            concentration = final / volume
            balance.update(post_fix_ag_mg=final, pickup_l=pickup_l, pickup_ag_mg=concentration * pickup_l,
                           final_volume_l=volume-pickup_l, final_ag_mg=concentration * (volume-pickup_l))
            for name, litres in pickup.items():
                balance[f'{name}_pickup_ag_mg'] = concentration * litres
            if pickup_l == volume:
                balance['final_mg_ag_l'] = None  # No working liquid remains.
    return transferred
