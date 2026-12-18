from services.simulation_run import Scenario, run_scenario

def test_phase_diagnostics_reconcile():
    result = run_scenario(Scenario(user_count=3,hours=168,initial_tokens=1000,adaptive=True,care_per_visit=3))
    d = result['diagnostics']
    assert sum(d['lifecycle_snapshot'].values()) == 3
    assert sum(d['phase_care_cost'].values()) == d['care_spent']
    assert sum(d['phase_care_count'].values()) == sum(d['care_actions'].values())
    assert sum(d['income_by_source'].values()) == result['economy']['issued']
    assert sum(d['spending_by_source'].values()) == result['economy']['spent']
    assert d['adult_reached'] == d.get('journey_started',0)

def test_no_activity_phase_diagnostics():
    d = run_scenario(Scenario(user_count=2,hours=24,profile='neglect'))['diagnostics']
    assert d['lifecycle_snapshot']['idle'] == 2
    assert all(v is None for v in d['phase_mean_hours'].values())
    assert d['adult_rate_pct'] is None
