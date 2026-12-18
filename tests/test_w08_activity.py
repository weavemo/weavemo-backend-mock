import pytest
from services.simulation_activity import ActivityRunner, ActivityPolicy
from test_w08_collection import setup

def make(policy=ActivityPolicy(),tokens=100,**kwargs):
    s,c,r=setup(tokens,**kwargs)
    return s,c,ActivityRunner(c,r.egg,r.growth,2,3,policy=policy,**kwargs)

def test_egg_ledger():
    s,c,r=make(); c.schedule(1,0); r.advance(1)
    assert r.economy.summary()['spent']==10 and r.economy.summary()['reconciled']

def test_free():
    s,c,r=make(free_first=True); c.schedule(1,0); r.advance(1)
    assert not r.economy.entries

def test_rewards():
    s,c,r=make(ActivityPolicy(5,1,2,2,3),purchase=False)
    for h in (1,2,25): c.schedule(h,0)
    r.advance(25)
    assert s.users[0].tokens==110 and r.economy.points[0]==2

def test_care_purchase():
    s,c,r=make(ActivityPolicy(care_prices=(('companion_food',3),)))
    c.schedule(1,0); c.schedule(4,0); r.advance(4)
    assert r.economy.summary()['spent']==13 and r.economy.summary()['reconciled']

def test_no_money():
    s,c,r=make(tokens=0); c.schedule(1,0); r.advance(1)
    assert not r.economy.entries and not r.states[0].acquisitions

def test_invalid():
    with pytest.raises(ValueError): ActivityPolicy(care_prices=(('bad',1),))

def test_isolation():
    s,c,r=make(ActivityPolicy(daily_tokens=5),purchase=False); c.schedule(1,0); r.advance(1)
    assert s.users[1].tokens==0

def test_chunk():
    a,c,r=make(ActivityPolicy(3,2,2,5,1)); b,d,t=make(r.policy)
    for h in (1,4,25,49): c.schedule(h,0); d.schedule(h,0)
    r.advance(50); t.advance(24); t.advance(26)
    assert a.users==b.users and r.economy.entries==t.economy.entries
