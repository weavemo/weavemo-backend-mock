from services.simulation_run import Scenario, run_scenario, OperatingRunner
from test_w08_settings import fixture

def test_disabled_acquisition():
    r=run_scenario(Scenario(user_count=2,hours=24),fixture())
    assert r['acquisitions']==0 and r['settings_source']=='operating_read'

def test_enabled_acquisition():
    v=fixture(); v['egg']['settings']['purchase_enabled']=True
    r=run_scenario(Scenario(user_count=2,hours=24),v)
    assert r['acquisitions']==2 and r['economy']['spent']==20

def test_tier_cap():
    r=object.__new__(OperatingRunner); r.tiers=tuple(range(10)); r.hatch_pct=[100]*9+[200]; r.hatch_hours=2
    assert r.growth_for(0)==0 and r.growth_for(1)==1 and r.growth_for(20)==9 and r.hatch_for(20)==4
