# services/simulation_defaults.py
"""Versioned, provisional simulation-only defaults; never publish to live settings."""
from services.simulation_egg import SPECIES


def _default_v2():
    return {'version': 2, 'status': 'provisional', 'overrides': {
        'egg': {'base_token_price':100,'price_increment_per_collected_species':20,
                'max_token_price':300,'duplicate_weight_multiplier':0.5,
                'uncollected_weight_multiplier':2.0,'free_claim_enabled':False,
                'purchase_enabled':False,'weights':{s:{'enabled':True,'base_weight':1} for s in sorted(SPECIES)}},
        'growth': {'phase_days':[1]*6,'phase_decay_rates':[0.5]*6,'initial_energy':100,
                   'growth_required_energy':50,'low_energy_threshold':20,'matched_recovery':30,
                   'food_water_recovery':20,'other_recovery':10,'care_cooldown_hours':4,'choice_interval_hours':8},
        'difficulty': {k:[100]*10 for k in ('days_pct','decay_pct','recovery_pct','hatch_pct')},
        'exchange': {'points_per_token':12,'max_tokens_per_exchange':100,'is_enabled':True},
        'mystery': {'activity_reward_tokens':0}},
        'scenario': {'initial_tokens':0,'initial_points':0,'daily_points':60,'care_target':90,'egg_reserve':100},
        'unverified_sections':['xp','journey','hatch','shop','care_prices','codex','restoration','decoration','community','premium','collection'],
        'reviewed_fields': {'exchange.points_per_token': {
            'value':12,'status':'approved_baseline',
            'basis':'W08-09G: 150-day and 180-day solo two-lifecycle virtual comparisons',
            'scope':'exchange rate only; not a live publication'}},
        'notes':'12:1 is the reviewed exchange baseline. Other values remain illustrative or provisional; loading the full draft does not reproduce the operating-settings studies. Unverified sections retain current settings.'}

def default_profile(*, version=3):
    """Current default profile, or the historical v2 for reproducible tests.

    v3 captures the reviewed rates and observed operating configuration.
    It is not a publication, a live read, or a claim of full model fidelity.
    """
    profile = _default_v2()
    if version == 2:
        return profile
    if version != 3:
        raise ValueError('unsupported default profile version')

    profile['version'] = 3
    overrides = profile['overrides']
    overrides['growth'] = {
        'phase_days': [14, 10, 7, 5, 5, 4],
        'phase_decay_rates': [3, 2.25, 1.75, 1.5, 1, 0.75],
        'initial_energy': 85, 'growth_required_energy': 70,
        'low_energy_threshold': 30, 'matched_recovery': 20,
        'food_water_recovery': 9, 'other_recovery': 4.5,
        'care_cooldown_hours': 5, 'choice_interval_hours': 5,
    }
    tiers = [100, 120, 135, 150, 165, 180, 195, 210, 225, 240]
    overrides['difficulty'] = {
        'days_pct': list(tiers), 'hatch_pct': list(tiers),
        'decay_pct': [100]*10, 'recovery_pct': [100]*10,
    }
    overrides['exchange']['max_tokens_per_exchange'] = 1000
    overrides['mystery']['activity_reward_tokens'] = 2
    profile['reference_defaults'] = {
        'xp': {'mood_xp':21,'action_xp':15,'journal_xp':20,
               'daily_xp_cap':175,'xp_per_level':100,'max_level':10},
        'journey': {'puzzle_minutes':[6,8,10,15,20],'cooldown_minutes':480,
                    'like_minutes':60,'encouragement_minutes':120,
                    'comment_minutes':180,'travel_hours':24,'energy_divisor':3},
        'care_prices': [
            {'key':key,'token_price':price,'is_enabled':True}
            for key,price in (
                ('companion_food',1),('companion_toy',1),('companion_treat',1),
                ('cozy_blanket',1),('fresh_water',1),('warming_lamp',8))
        ],
    }
    profile['reference_sources'] = {
        'exchange': {'stage':'W08-09G-2C','status':'approved_baseline'},
        'egg': {'stage':'W08-09G-3C','status':'approved_baseline','config_version':2},
        **{name:{'stage':'W08-09G-4A','status':'observed_operating','config_version':rev}
           for name,rev in (('growth',3),('difficulty',1),('mystery',1),('xp',2),('journey',3))},
        'care_prices': {'stage':'W08-09G-4A','status':'observed_operating'},
    }
    profile['reviewed_fields']['egg'] = {
        'value': {'base_token_price':100,'price_increment_per_collected_species':20,
                  'max_token_price':300,'duplicate_weight_multiplier':0.5,
                  'uncollected_weight_multiplier':2,'species_weight':1},
        'status':'approved_baseline','basis':'W08-09G-3C',
        'scope':'price and species weight; acquisition stays disabled'}
    profile['unverified_sections'] = ['hatch','shop','point_rewards','codex',
        'restoration','decoration','community','premium','collection','system']
    profile['notes'] = (
        'v3 replaces illustrative settings with reviewed egg/exchange and observed '
        'operating growth, difficulty and mystery. XP, journey and care prices '
        'are reference-only; execution uses current operating values for these '
        'domains. Scenario presets remain illustrative. Default draft acquisition '
        'flags remain off in this draft. No DB publication and no assurance of '
        'full model fidelity or approval of unverified domains.')
    return profile
