from services.simulation_collection import CollectionRunner
from services.simulation_egg import EggConfig, SPECIES
from services.simulation_clock import EventClock
from services.world_simulation import Simulation
from services.simulation_growth import GrowthPhase
from services.simulation_lifecycle import LifecycleConfig

def setup(tokens=100, rate=.01, **kwargs):
    sim=Simulation(2,42); sim.users[0].tokens=tokens
    clock=EventClock(sim)
    egg=EggConfig(10,5,100,.1,2,tuple((s,1,True) for s in sorted(SPECIES)))
    growth=LifecycleConfig((GrowthPhase.from_settings(1,rate,30,20,10),)*6,100,50,20,4,8)
    return sim,clock,CollectionRunner(clock,egg,growth,2,3,**kwargs)

def test_purchase_and_busy():
    s,c,r=setup(); c.schedule(1,0); c.schedule(2,0); r.advance(2)
    assert s.users[0].tokens==90 and r.states[0].acquisitions==1 and not s.users[0].species

def test_hatch():
    s,c,r=setup(); c.schedule(1,0); r.advance(3); assert r.states[0].life.hour==3

def test_settlement():
    s,c,r=setup(); c.schedule(1,0); r.advance(149); assert not s.users[0].species
    r.advance(1); assert len(s.users[0].species)==1 and r.states[0].settlements==1

def test_repeat_price():
    s,c,r=setup(); c.schedule(1,0); c.schedule(151,0); r.advance(151); assert s.users[0].tokens==75

def test_insufficient():
    s,c,r=setup(0); c.schedule(1,0); r.advance(1); assert r.states[0].acquisitions==0

def test_free_once():
    s,c,r=setup(0,free_first=True,purchase=False); c.schedule(1,0); c.schedule(151,0); r.advance(151); assert r.states[0].acquisitions==1 and r.states[0].spent==0

def test_failure():
    s,c,r=setup(rate=10); c.schedule(1,0); r.advance(30); assert r.states[0].failures==1 and not s.users[0].species

def test_isolation():
    s,c,r=setup(); c.schedule(1,0); r.advance(150); assert not s.users[1].species and r.states[1].acquisitions==0

def test_chunk():
    a,c,r=setup(); b,d,t=setup(); c.schedule(1,0); d.schedule(1,0); r.advance(150); t.advance(80); t.advance(70); assert a.users==b.users and r.states==t.states
