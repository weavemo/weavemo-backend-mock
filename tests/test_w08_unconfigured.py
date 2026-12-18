import pytest
from test_w08_settings import fixture
from services.simulation_settings import read_settings
from services.simulation_run import Scenario, run_scenario
from services.simulation_compare import Comparison, compare

def incomplete():
    v=fixture()
    v['egg']['settings']['base_token_price']=None
    v['growth']['phase_days']=None
    v['exchange']['points_per_token']=None
    return v

def test_read_incomplete():
    v=incomplete()
    assert read_settings(lambda s:{'value':v[s]})==v

def test_disabled_run():
    r=run_scenario(Scenario(user_count=2,hours=24),incomplete())
    assert r['acquisitions']==0

def test_active_requires_configuration():
    v=incomplete(); v['egg']['settings']['purchase_enabled']=True
    with pytest.raises(ValueError,match='egg'):
        run_scenario(Scenario(user_count=2),v)

def test_virtual_override():
    v=fixture(); v['egg']['settings']['base_token_price']=None
    r=compare(Comparison(scenario=Scenario(user_count=2,hours=24),draft={'egg':{'base_token_price':10,'purchase_enabled':True}}),v)
    assert r['current']['acquisitions']==0 and r['draft']['acquisitions']==2
    assert v['egg']['settings']['base_token_price'] is None
