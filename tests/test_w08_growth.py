import pytest
from services.simulation_growth import GrowthPhase


def phase(**kwargs):
    return GrowthPhase.from_settings(3, 2, 30, 15, 6, **kwargs)


def test_duration():
    assert phase(days_pct=150).days == 5


def test_decay():
    assert phase(decay_pct=150).energy_after(90, 10) == 60


def test_floor():
    assert phase().energy_after(10, 10) == 0


@pytest.mark.parametrize('kind,expected', [('matched', 20), ('food_water', 10), ('other', 4)])
def test_care(kind, expected):
    assert phase().care(0, kind) == expected


def test_recovery_multiplier():
    assert phase(decay_pct=200, recovery_pct=150).care(0, 'matched') == 30


def test_cap():
    assert phase().care(99, 'matched') == 100


@pytest.mark.parametrize('hours,energy,expected', [(71,100,False),(72,49,False),(72,50,True)])
def test_eligibility(hours, energy, expected):
    assert phase().eligible(hours, energy, 50) is expected


@pytest.mark.parametrize('value', [True, 0, float('nan'), 501])
def test_invalid_multiplier(value):
    with pytest.raises(ValueError):
        phase(decay_pct=value)
