from services.simulation_run import Scenario, run_scenario

def test_diagnostics_reconcile():
    r=run_scenario(Scenario(user_count=10,hours=720))
    d=r['diagnostics']
    assert sum(d['failure_by_phase'].values())==r['failures']
    assert d['egg_spent']+d['care_spent']==r['economy']['spent']
    assert d.get('hatched',0)<=r['acquisitions']
    assert d['hatch_failure_modelled'] is False
    assert d['journey_failure_modelled'] is False

def test_no_activity():
    d=run_scenario(Scenario(user_count=1,hours=24,profile='neglect'))['diagnostics']
    assert d['mean_failed_post_hatch_hours'] is None
    assert sum(d['care_actions'].values())==0
