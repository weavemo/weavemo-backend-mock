import pytest
from services.simulation_run import Scenario, run_scenario

def test_repeat():
    b=Scenario(user_count=3,hours=168)
    assert run_scenario(b)==run_scenario(b)

def test_accounting():
    r=run_scenario(Scenario(user_count=4,hours=240))
    assert r['economy']['reconciled']
    assert sum(r['collection_histogram'])==4
    assert r['acquisitions']==r['failures']+r['settlements']+r['pending']

def test_partial_day():
    assert run_scenario(Scenario(user_count=2,hours=8))['visits']==2

def test_neglect():
    assert run_scenario(Scenario(profile='neglect'))['acquisitions']==0

def test_limit():
    with pytest.raises(ValueError): run_scenario(Scenario(user_count=10000,hours=8760))

def test_strict():
    with pytest.raises(ValueError): Scenario(user_count=True)

def test_extra():
    with pytest.raises(ValueError): Scenario(publish=True)

def test_intermittent():
    assert run_scenario(Scenario(user_count=1,hours=168,profile='intermittent'))['visits']==3
