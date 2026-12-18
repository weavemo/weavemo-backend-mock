"""Read-only virtual egg pricing and weighted draws; no production acquisition."""
from dataclasses import dataclass
from math import isfinite, fsum
from services.world_simulation import MAX_BALANCE, integer

SPECIES = frozenset('swan owl chick parrot peacock ostrich dodo pearl_bird teal_bird eagle'.split())

def bounded(v, lo, hi):
    if type(v) not in (int, float) or not isfinite(v) or not lo <= v <= hi:
        raise ValueError('invalid numeric setting')
    return v

@dataclass(frozen=True)
class EggConfig:
    base: int
    increment: int
    maximum: int
    duplicate: float
    uncollected: float
    weights: tuple[tuple[str, float, bool], ...]

    def __post_init__(self):
        integer(self.base, 1, MAX_BALANCE)
        integer(self.increment, 0, MAX_BALANCE)
        integer(self.maximum, self.base, MAX_BALANCE)
        bounded(self.duplicate, .0001, 1)
        bounded(self.uncollected, 1, 100)
        if len(self.weights) != 10 or {r[0] for r in self.weights} != SPECIES:
            raise ValueError('ten unique species required')
        for _, weight, enabled in self.weights:
            if type(enabled) is not bool:
                raise ValueError('invalid enabled flag')
            if enabled:
                bounded(weight, .0001, 1e6)
            elif weight is not None:
                bounded(weight, 0, 1e6)
        if not any(r[2] for r in self.weights):
            raise ValueError('no enabled species')

    def price(self, collected):
        self.validate_collected(collected)
        return min(self.maximum, self.base + self.increment * len(collected))

    @staticmethod
    def validate_collected(collected):
        if not isinstance(collected, (set, frozenset)) or not collected <= SPECIES:
            raise ValueError('invalid settled species')

    def effective(self, collected):
        self.validate_collected(collected)
        result = [(s, w * (self.duplicate if s in collected else self.uncollected)) for s,w,e in self.weights if e]
        bounded(fsum(w for _,w in result), 1e-12, 1e9)
        return result

    def probabilities(self, collected):
        rows = self.effective(collected)
        total = fsum(w for _,w in rows)
        return {s:w/total for s,w in rows}

    def draw(self, collected, rng):
        rows = self.effective(collected)
        target = bounded(rng.random(), 0, 1) * fsum(w for _,w in rows)
        cumulative = 0
        for s,w in rows:
            cumulative += w
            if target < cumulative:
                return s
        return rows[-1][0]
