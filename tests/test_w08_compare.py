from copy import deepcopy
import pytest
from services.simulation_compare import Comparison, compare
from services.simulation_run import Scenario
from test_w08_settings import fixture

def test_same_settings():
    r=compare(Comparison(scenario=Scenario(user_count=2,hours=24)),fixture())
    assert r['delta']['acquisitions']==0
    assert all(v==0 for v in r['delta']['economy'].values())

def test_virtual_enable():
    v=fixture(); before=deepcopy(v)
    r=compare(Comparison(scenario=Scenario(user_count=2,hours=24),draft={'egg':{'purchase_enabled':True}}),v)
    assert r['current']['acquisitions']==0 and r['draft']['acquisitions']==2
    assert r['delta']['economy']['spent']==20 and v==before

@pytest.mark.parametrize('draft',[{'xp':{'x':1}},{'egg':{'purchase_enabled':1}},{'growth':{'phase_days':[]}}])
def test_invalid(draft):
    with pytest.raises(ValueError): compare(Comparison(scenario=Scenario(user_count=1),draft=draft),fixture())
