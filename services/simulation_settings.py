"""Read-only operating configuration validation for the virtual runner."""
from services.simulation_egg import EggConfig
from services.simulation_growth import GrowthPhase, number
from services.simulation_lifecycle import LifecycleConfig
from services.world_simulation import integer, MAX_BALANCE

SECTIONS = ('egg','growth','difficulty','exchange','mystery','journey','xp')

def validate_settings(values, *, execution=False):
    section = "egg"
    try:
        e = values['egg']['settings']
        egg = None
        for flag in ('free_claim_enabled','purchase_enabled'):
            if type(e[flag]) is not bool: raise ValueError('invalid egg flag')
        active = e['free_claim_enabled'] or e['purchase_enabled']
        if active or not execution:
            egg = EggConfig(e['base_token_price'], e['price_increment_per_collected_species'], e['max_token_price'], e['duplicate_weight_multiplier'], e['uncollected_weight_multiplier'], tuple((r['species_key'],r['base_weight'],r['enabled']) for r in values['egg']['weights']))
        section = 'growth/difficulty'
        if execution and not active:
            section = 'exchange/mystery'
            return validate_economy(values, execution)
        g,d = values['growth'],values['difficulty']
        for k in ('days_pct','decay_pct','recovery_pct','hatch_pct'):
            if len(d[k]) != 10 or d[k][0] != 100: raise ValueError('invalid difficulty tiers')
            for v in d[k]: number(v,1,500)
        if len(g['phase_days']) != 6 or len(g['phase_decay_rates']) != 6: raise ValueError('invalid growth phases')
        for tier in range(10):
            phases=tuple(GrowthPhase.from_settings(days,decay,g['matched_recovery'],g['food_water_recovery'],g['other_recovery'],d['days_pct'][tier],d['decay_pct'][tier],d['recovery_pct'][tier]) for days,decay in zip(g['phase_days'],g['phase_decay_rates']))
            LifecycleConfig(phases,g['initial_energy'],g['growth_required_energy'],g['low_energy_threshold'],g['care_cooldown_hours'],g['choice_interval_hours'])
        section = 'exchange/mystery'
        validate_economy(values, execution)
        return egg
    except (KeyError,TypeError,ValueError,OverflowError) as exc:
        raise ValueError(f'invalid simulation settings [{section}]: {exc}') from exc

def validate_economy(values, execution):
    x=values['exchange']
    if type(x['is_enabled']) is not bool: raise ValueError('invalid exchange.is_enabled')
    if x['is_enabled'] or not execution:
        integer(x['points_per_token'],1,MAX_BALANCE)
        integer(x['max_tokens_per_exchange'],1,MAX_BALANCE)
    integer(values['mystery']['settings']['activity_reward_tokens'],0,MAX_BALANCE)
    return None

def read_settings(read_section):
    values={section:read_section(section)['value'] for section in SECTIONS}
    return values
