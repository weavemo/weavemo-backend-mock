from services.simulation_run import Scenario, run_scenario

def test_reserve_blocks_free_egg():
    r=run_scenario(Scenario(user_count=1,hours=24,initial_tokens=0,egg_reserve=100,daily_points=0))
    assert r['acquisitions']==0
    assert r['diagnostics']['acquisition_reserve_waits']>0

def test_reserve_can_be_funded_by_exchange():
    r=run_scenario(Scenario(user_count=1,hours=24,initial_tokens=0,egg_reserve=2,initial_points=25,exchange_mode='needed'))
    assert r['acquisitions']==1
    assert r['economy']['reconciled']

def test_target_stops_care():
    r=run_scenario(Scenario(user_count=1,hours=24,care_target=1,care_per_visit=3))
    assert r['diagnostics']['care_target_stops']>0
    assert sum(r['diagnostics']['care_actions'].values())==0
