# services/simulation_journey.py
"""Read-only, optimistic fixed-mood journey projection from operating settings.

One lifecycle visits one destination (five gates, six distance-3 legs).
Each verified gate departure resets the travel cursor; any unused distance
at a gate is discarded. No live routes, puzzles, failures or boosts are run.
"""
from fractions import Fraction
from math import ceil, isfinite
from services.world_simulation import integer, MAX_HOURS


def journey_plan(model, energy, settings):
    if model == 'legacy':
        return dict(model='legacy', projected_hours=3, source='illustrative',
                    puzzle_failure_modelled=False, friend_help=False)
    if model != 'solo_operating':
        raise ValueError('invalid virtual journey model')
    try:
        integer(energy, 1, 5)
        if not isinstance(settings, dict):
            raise ValueError('operating journey configuration required')
        journey = settings['journey']
        hours = integer(journey['travel_hours'], 1, MAX_HOURS)
        divisor = journey['energy_divisor']
        if type(divisor) not in (int, float) or not isfinite(divisor) or divisor <= 0:
            raise ValueError('invalid energy divisor')
        ticks = ceil(3 * Fraction(str(divisor)) / energy)
        duration = integer(6 * ticks * hours, 1, MAX_HOURS)
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError('invalid simulation journey settings: ' + str(exc)) from exc
    return dict(model='solo_operating', source='operating_read',
                travel_hours=hours, energy_divisor=divisor, fixed_mood_energy=energy,
                distance_per_leg=3, leg_count=6, gate_count=5,
                travel_ticks_per_leg=ticks, projected_hours=duration,
                gate_departure_resets_cursor=True,
                immediate_correct_puzzles=True, immediate_departure=True,
                immediate_arrival_settlement=True,
                puzzle_duration_modelled=False, puzzle_failure_modelled=False,
                friend_help=False, social_time_reductions=False,
                restoration_spending_modelled=False, decoration_spending_modelled=False,
                destination_availability_modelled=False)
