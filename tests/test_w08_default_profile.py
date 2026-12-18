# tests/test_w08_default_profile.py
from services.simulation_defaults import default_profile
from services.simulation_compare import ALLOWED
from services.simulation_egg import EggConfig


def test_default_profile_is_independent_and_supported():
    a,b=default_profile(),default_profile()
    for section, fields in a['overrides'].items():
        assert fields.keys() <= ALLOWED[section]
    a['overrides']['egg']['weights'].clear()
    assert len(b['overrides']['egg']['weights'])==10
    assert not b['overrides']['egg']['free_claim_enabled']
    assert not b['overrides']['egg']['purchase_enabled']
    assert b['status']=='provisional'
    e=b['overrides']['egg']
    EggConfig(e['base_token_price'],e['price_increment_per_collected_species'],e['max_token_price'],e['duplicate_weight_multiplier'],e['uncollected_weight_multiplier'],tuple((k,v['base_weight'],v['enabled']) for k,v in e['weights'].items()))

def test_v2_exchange_only_reviewed():
    a,b=default_profile(version=2),default_profile(version=2)
    assert a['version']==2
    assert a['status']=='provisional'
    assert a['overrides']['exchange']=={
        'points_per_token':12,'max_tokens_per_exchange':100,'is_enabled':True}
    assert set(a['reviewed_fields'])=={'exchange.points_per_token'}
    assert a['reviewed_fields']['exchange.points_per_token']['value']==12
    assert a['reviewed_fields']['exchange.points_per_token']['status']=='approved_baseline'
    assert a['overrides']['growth']['phase_days']==[1]*6
    assert a['overrides']['mystery']['activity_reward_tokens']==0
    assert a['overrides']['egg']['free_claim_enabled'] is False
    assert a['overrides']['egg']['purchase_enabled'] is False
    a['reviewed_fields']['exchange.points_per_token']['value']=99
    assert b['reviewed_fields']['exchange.points_per_token']['value']==12

def test_v3_operating_snapshot_and_reference_boundaries():
    from services.simulation_settings import validate_settings
    from services.simulation_compare import apply_draft
    a,b=default_profile(),default_profile()
    assert a['version']==3 and a['status']=='provisional'
    d=a['overrides']
    assert set(d)=={'egg','growth','difficulty','exchange','mystery'}
    assert d['growth']['phase_days']==[14,10,7,5,5,4]
    assert sum(d['growth']['phase_days'])==45
    assert d['growth']['phase_decay_rates']==[3,2.25,1.75,1.5,1,.75]
    assert (d['growth']['initial_energy'],d['growth']['growth_required_energy'])==(85,70)
    assert d['difficulty']['days_pct']==[100,120,135,150,165,180,195,210,225,240]
    assert d['difficulty']['hatch_pct']==d['difficulty']['days_pct']
    assert d['exchange']=={'points_per_token':12,'max_tokens_per_exchange':1000,'is_enabled':True}
    assert d['mystery']['activity_reward_tokens']==2
    assert d['egg']['free_claim_enabled'] is False
    assert d['egg']['purchase_enabled'] is False
    ref=a['reference_defaults']
    assert set(ref)=={'xp','journey','care_prices'}
    assert ref['xp']['daily_xp_cap']==175 and ref['xp']['mood_xp']==21
    assert ref['journey']['puzzle_minutes']==[6,8,10,15,20]
    assert sorted(row['token_price'] for row in ref['care_prices'])==[1,1,1,1,1,8]
    assert a['reference_sources']['growth']['status']=='observed_operating'
    assert a['reference_sources']['egg']['status']=='approved_baseline'
    # Construct the real RPC-style shape and validate every difficulty tier.
    e={k:v for k,v in d['egg'].items() if k!='weights'}
    settings={**d,'egg':{'settings':e,'weights':[
        {'species_key':k,**v} for k,v in d['egg']['weights'].items()]},
        'mystery':{'settings':d['mystery']},
        'xp':ref['xp'],'journey':ref['journey']}
    validate_settings(settings)
    virtual=apply_draft(settings,{'egg':{'free_claim_enabled':True}})
    validate_settings(virtual,execution=True)
    assert settings['egg']['settings']['free_claim_enabled'] is False
    assert virtual['egg']['settings']['free_claim_enabled'] is True
    a['reference_defaults']['care_prices'][0]['token_price']=99
    a['overrides']['difficulty']['days_pct'][0]=999
    assert b['reference_defaults']['care_prices'][0]['token_price']==1
    assert b['overrides']['difficulty']['days_pct'][0]==100
