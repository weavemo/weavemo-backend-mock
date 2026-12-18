import pytest
from services.world_simulation import Simulation, MAX_HOURS
from services.simulation_clock import EventClock

@pytest.mark.parametrize('hours',[1,24,168,720,MAX_HOURS])
def test_advance(hours):
    s=Simulation(1); c=EventClock(s)
    assert c.advance(hours)==[]
    assert s.elapsed_hours==hours

def test_order_and_once():
    c=EventClock(Simulation(2))
    a=c.schedule(3,1); b=c.schedule(1,0); d=c.schedule(3,0)
    assert c.advance(2)==[b]
    assert c.advance(1)==[a,d]
    assert c.advance(1)==[]

def test_duplicate():
    c=EventClock(Simulation(1)); c.schedule(1,0)
    with pytest.raises(ValueError): c.schedule(1,0)
    assert len(c.advance(1))==1

def test_past():
    c=EventClock(Simulation(1)); c.advance(2)
    with pytest.raises(ValueError): c.schedule(2,0)

def test_overflow_atomic():
    c=EventClock(Simulation(1)); e=c.schedule(1,0)
    with pytest.raises(ValueError): c.advance(MAX_HOURS+1)
    assert c.advance(1)==[e]

def test_weekly():
    c=EventClock(Simulation(1))
    assert c.schedule_visits(0,7,(8,20),(0,2,4))==6
    assert [e.hour for e in c.advance(168)]==[8,20,56,68,104,116]

def test_schedule_atomic():
    c=EventClock(Simulation(1)); c.schedule(20,0)
    with pytest.raises(ValueError): c.schedule_visits(0,1,(8,20))
    assert [e.hour for e in c.advance(24)]==[20]

def test_isolated():
    a=EventClock(Simulation(1)); b=EventClock(Simulation(1)); a.schedule(1,0)
    assert b.advance(1)==[]
    assert len(a.advance(1))==1
