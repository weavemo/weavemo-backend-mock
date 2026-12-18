import copy
import pytest
from services.simulation_settings import read_settings, validate_settings, SECTIONS
from services.simulation_egg import SPECIES

def fixture():
    return dict(egg=dict(settings=dict(base_token_price=10,price_increment_per_collected_species=5,max_token_price=100,duplicate_weight_multiplier=.1,uncollected_weight_multiplier=2,free_claim_enabled=False,purchase_enabled=False),weights=[dict(species_key=s,base_weight=1,enabled=True) for s in sorted(SPECIES)]),growth=dict(phase_days=[1]*6,phase_decay_rates=[.5]*6,matched_recovery=30,food_water_recovery=20,other_recovery=10,initial_energy=100,growth_required_energy=50,low_energy_threshold=20,care_cooldown_hours=4,choice_interval_hours=8),difficulty={k:[100]*10 for k in ('days_pct','decay_pct','recovery_pct','hatch_pct')},exchange=dict(points_per_token=5,max_tokens_per_exchange=2,is_enabled=False),mystery=dict(settings=dict(activity_reward_tokens=1)),journey={},xp={})

def test_read_only():
    v=fixture(); original=copy.deepcopy(v); calls=[]
    def read(s):
        calls.append(s); return {'value':v[s]}
    assert read_settings(read)==original==v
    assert calls==list(SECTIONS)

@pytest.mark.parametrize('section,key,value',[('growth','phase_days',[1]),('difficulty','days_pct',[100]*9),('exchange','points_per_token',0),('exchange','is_enabled',1),('growth','initial_energy',None)])
def test_invalid(section,key,value):
    v=fixture(); v[section][key]=value
    with pytest.raises(ValueError): validate_settings(v)

def test_unconfigured_egg():
    v=fixture(); v['egg']['settings']['base_token_price']=None
    with pytest.raises(ValueError): validate_settings(v)
