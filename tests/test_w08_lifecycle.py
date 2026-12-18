import pytest
from random import Random
from services.simulation_growth import GrowthPhase
from services.simulation_lifecycle import LifecycleConfig, Lifecycle, LifecycleRunner
from services.simulation_clock import EventClock
from services.world_simulation import Simulation

def config(rate=1, energy=100, required=50, low=20, offset=0):
    return LifecycleConfig((GrowthPhase.from_settings(1,rate,30,20,10),)*6,energy,required,low,4,8,offset)

def test_phase_transition():
    s=Lifecycle(config()); s.advance_to(24); assert s.phase==2 and s.energy==76

def test_zero_before_check():
    s=Lifecycle(config(5)); s.advance_to(24); assert s.failed_at==20 and s.phase==1

def test_zero_at_check():
    s=Lifecycle(config(4,96)); s.advance_to(24); assert s.failed_at==24

def test_retry_midnight():
    s=Lifecycle(config(required=90,offset=-420)); s.advance_to(24); assert s.next_check==31 and s.retries==1

def test_ready_then_decay():
    s=Lifecycle(config(.1)); s.advance_to(144); assert s.ready_at==144 and s.next_check is None; s.advance_to(145); assert s.energy<86

def test_inventory_and_cooldown():
    s=Lifecycle(config()); s.advance_to(10); inv={'companion_food':2}; assert s.care('feed',inv,Random(1)); assert inv['companion_food']==1; assert not s.care('feed',inv,Random(1)); assert inv['companion_food']==1

def test_missing_inventory():
    s=Lifecycle(config()); assert not s.care('feed',{},Random(1)); assert s.choice_until==0

def test_low_energy_emergency():
    s=Lifecycle(config(1,10)); s.cooldowns={'feed':4,'water':5}; assert s.available()==['feed']; assert s.emergency_used; s.cooldowns['feed']=4; assert s.available()==[]

def test_runner():
    sim=Simulation(2,1); clock=EventClock(sim); clock.schedule(2,0); runner=LifecycleRunner(clock,config()); runner.advance(3); assert runner.states[0].care_count==1 and runner.states[1].care_count==0; assert all(s.hour==3 for s in runner.states)

def test_failed_no_care():
    s=Lifecycle(config(10)); s.advance_to(12); assert not s.care('sleep',{},Random(1))

def test_chunk_equivalence():
    a=Lifecycle(config()); b=Lifecycle(config()); a.advance_to(48); b.advance_to(12); b.advance_to(48); assert a.phase==b.phase and a.energy==pytest.approx(b.energy)
