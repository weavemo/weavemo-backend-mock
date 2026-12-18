"""Pure growth calculations; lifecycle scheduling is handled separately."""
from dataclasses import dataclass
from math import isfinite, ceil


def number(value, low, high):
    if type(value) not in (int, float) or not isfinite(value) or not low <= value <= high:
        raise ValueError('invalid growth parameter')
    return value


@dataclass(frozen=True)
class GrowthPhase:
    days: int
    decay_per_hour: float
    matched_recovery: float
    food_water_recovery: float
    other_recovery: float

    @classmethod
    def from_settings(cls, days, decay, matched, food_water, other,
                      days_pct=100, decay_pct=100, recovery_pct=100):
        number(days, 1, 365)
        if type(days) is not int:
            raise ValueError('days must be integer')
        number(decay, 0.000001, 100)
        for value in (matched, food_water, other):
            number(value, 0, 100)
        for value in (days_pct, decay_pct, recovery_pct):
            number(value, 1, 500)
        return cls(ceil(days * days_pct / 100), decay * decay_pct / 100,
                   matched * recovery_pct / decay_pct,
                   food_water * recovery_pct / decay_pct,
                   other * recovery_pct / decay_pct)

    def energy_after(self, energy, hours):
        number(energy, 0, 100)
        number(hours, 0, 365 * 24)
        return max(0.0, energy - self.decay_per_hour * hours)

    def care(self, energy, kind):
        number(energy, 0, 100)
        rates = {'matched': self.matched_recovery,
                 'food_water': self.food_water_recovery,
                 'other': self.other_recovery}
        if kind not in rates:
            raise ValueError('unknown care category')
        return min(100.0, energy + rates[kind] * self.decay_per_hour / 3)

    def eligible(self, elapsed_hours, energy, required_energy):
        number(elapsed_hours, 0, 365 * 24)
        number(energy, 0, 100)
        number(required_energy, 1, 100)
        return elapsed_hours >= self.days * 24 and energy >= required_energy
