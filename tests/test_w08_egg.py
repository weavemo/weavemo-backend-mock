from dataclasses import replace
from random import Random
import pytest
from services.simulation_egg import EggConfig, SPECIES

@pytest.fixture
def cfg():
    return EggConfig(100, 20, 200, .5, 2, tuple((s,1,True) for s in sorted(SPECIES)))

def test_price(cfg):
    assert cfg.price(set()) == 100
    assert cfg.price({'owl'}) == 120
    assert cfg.price(SPECIES) == 200

def test_equal(cfg):
    assert all(p == .1 for p in cfg.probabilities(set()).values())

def test_duplicate(cfg):
    p = cfg.probabilities({'owl'})
    assert p['swan'] == 4*p['owl']
    assert sum(p.values()) == pytest.approx(1)

def test_disabled(cfg):
    c = replace(cfg, weights=tuple((s,w,s!='owl') for s,w,e in cfg.weights))
    assert 'owl' not in c.probabilities(set())
    assert all(c.draw(set(),Random(i)) != 'owl' for i in range(100))

def test_seed(cfg):
    a,b = Random(42),Random(42)
    assert [cfg.draw(set(),a) for _ in range(100)] == [cfg.draw(set(),b) for _ in range(100)]

def test_no_mutation(cfg):
    collected={'owl'}
    cfg.draw(collected,Random(1))
    assert collected == {'owl'}

@pytest.mark.parametrize('changes',[{'base':0},{'increment':-1},{'maximum':99},{'duplicate':0},{'uncollected':101},{'duplicate':float('nan')},{'weights':()}])
def test_invalid(cfg,changes):
    with pytest.raises(ValueError): replace(cfg,**changes)

def test_unknown(cfg):
    with pytest.raises(ValueError): cfg.price({'unknown'})
