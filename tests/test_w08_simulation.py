import pytest
from services.world_simulation import Simulation, MAX_HOURS, MAX_BALANCE

@pytest.mark.parametrize('count', [0, -1, 10001, True, 1.5, '1'])
def test_invalid_count(count):
    with pytest.raises(ValueError):
        Simulation(count)

def test_isolation():
    a, b = Simulation(2), Simulation(2)
    a.users[0].inventory['food'] = 1
    a.users[0].species.add('owl')
    a.users[0].change_tokens(10)
    assert not a.users[1].inventory and not b.users[0].inventory
    assert not a.users[1].species and not b.users[0].species
    assert b.snapshot()['tokens'] == 0

def test_seed():
    a, b = Simulation(1, 42), Simulation(1, 42)
    assert [a.random.random() for _ in range(20)] == [b.random.random() for _ in range(20)]

def test_clock():
    a = Simulation(1)
    a.advance_clock(MAX_HOURS)
    with pytest.raises(ValueError):
        a.advance_clock(1)
    assert a.elapsed_hours == MAX_HOURS

@pytest.mark.parametrize('hours', [0, -1, True, 1.5])
def test_invalid_clock(hours):
    with pytest.raises(ValueError):
        Simulation(1).advance_clock(hours)

def test_wallet():
    u = Simulation(1).users[0]
    with pytest.raises(ValueError):
        u.change_tokens(-1)
    u.change_tokens(MAX_BALANCE)
    with pytest.raises(ValueError):
        u.change_tokens(1)
    assert u.tokens == MAX_BALANCE
    u.change_tokens(-MAX_BALANCE)
    assert u.tokens == 0
