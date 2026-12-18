import pytest
from services.world_simulation import Simulation, MAX_BALANCE
from services.simulation_economy import Economy

def setup():
    s=Simulation(2); s.users[0].tokens=100; return s,Economy(s)

def test_ledger():
    s,e=setup(); e.post(0,'reward',20); e.post(0,'egg',30*-1); assert e.summary()==dict(initial=100,issued=20,spent=30,net=-10,current=90,reconciled=True,points=0,supply_change_pct=-10)

def test_insufficient():
    s,e=setup()
    with pytest.raises(ValueError): e.post(0,'egg',-101)
    assert not e.entries and s.users[0].tokens==100

def test_daily():
    s,e=setup(); assert e.reward_points(0,0,'mood',10,1); assert not e.reward_points(0,0,'mood',10,1); assert e.reward_points(0,1,'mood',10,1); assert e.points==[20,0]

def test_exchange():
    s,e=setup(); e.reward_points(0,0,'mood',20,1); assert e.exchange(0,2,10,3); assert e.points==[0,0] and s.users[0].tokens==102

def test_exchange_insufficient():
    s,e=setup(); assert not e.exchange(0,2,10,3); assert not e.entries

def test_exchange_overflow():
    s,e=setup(); s.users[0].tokens=MAX_BALANCE; e.reward_points(0,0,'mood',20,1)
    with pytest.raises(ValueError): e.exchange(0,2,10,3)
    assert e.points[0]==20 and not e.entries

def test_external_change():
    s,e=setup(); s.users[0].change_tokens(1); assert not e.summary()['reconciled']

def test_zero_initial():
    e=Economy(Simulation(1)); assert e.summary()['supply_change_pct'] is None

@pytest.mark.parametrize('uid,delta', [(-1,1),(2,1),(0,True),(0,0)])
def test_invalid(uid,delta):
    s,e=setup()
    with pytest.raises(ValueError): e.post(uid,'test',delta)
    assert not e.entries
