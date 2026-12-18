from services.simulation_run import Scenario,run_scenario

def test_daily_points_once_even_with_extra_visits():
    r=run_scenario(Scenario(user_count=2,hours=72,adaptive=True,growth_visits=8,daily_points=175,initial_points=25,exchange_mode='save'))
    assert r['economy']['points']==1100
    assert r['diagnostics']['points_reconciled']

def test_exchange_preserves_remainder():
    r=run_scenario(Scenario(user_count=1,hours=72,daily_points=60,initial_points=3))
    assert r['diagnostics']['points_reconciled']
    assert r['economy']['points']%5==3

def test_no_visits_no_rewards():
    r=run_scenario(Scenario(user_count=1,hours=72,profile='neglect',daily_points=175,initial_points=25))
    assert r['economy']['points']==25
