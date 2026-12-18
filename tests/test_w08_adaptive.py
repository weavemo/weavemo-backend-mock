import pytest
from services.simulation_run import Scenario, run_scenario

def test_adaptive_visits():
    a=run_scenario(Scenario(user_count=2,hours=48,adaptive=True,growth_visits=8))
    b=run_scenario(Scenario(user_count=2,hours=48))
    assert a['visits']>b['visits']
    assert a['economy']['reconciled']
    assert a==run_scenario(Scenario(user_count=2,hours=48,adaptive=True,growth_visits=8))

def test_adaptive_neglect():
    assert run_scenario(Scenario(user_count=2,hours=48,profile='neglect',adaptive=True,growth_visits=8))['visits']==0

def test_care_limit():
    with pytest.raises(ValueError): Scenario(care_per_visit=7)

def test_work_limit():
    with pytest.raises(ValueError): run_scenario(Scenario(user_count=10000,hours=720,adaptive=True,care_per_visit=6))
