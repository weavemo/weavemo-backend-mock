from copy import deepcopy
import pytest
from services.simulation_compare import Comparison, compare
from services.simulation_run import Scenario
from test_w08_settings import fixture

def test_species_virtual_enable():
    v=fixture()
    for r in v['egg']['weights']: r.update(enabled=False,base_weight=None)
    before=deepcopy(v)
    weights={r['species_key']:{'enabled':True,'base_weight':1} for r in v['egg']['weights']}
    result=compare(Comparison(scenario=Scenario(user_count=2,hours=24),draft={'egg':{'purchase_enabled':True,'weights':weights}}),v)
    assert result['current']['acquisitions']==0 and result['draft']['acquisitions']==2
    assert v==before

@pytest.mark.parametrize('weights',[{'unknown':{'enabled':True}},{'swan':{'enabled':1}},{'swan':{'base_weight':-1}},{'swan':{'species_key':'owl'}}])
def test_invalid_species(weights):
    with pytest.raises(ValueError): compare(Comparison(scenario=Scenario(user_count=1),draft={'egg':{'weights':weights}}),fixture())
