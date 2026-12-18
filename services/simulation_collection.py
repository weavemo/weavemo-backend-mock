# services/simulation_collection.py
"""Virtual acquisition cycle. Hatch and journey durations are scenario inputs."""
from dataclasses import dataclass
from collections import Counter
from math import ceil
from statistics import mean, median
from services.simulation_egg import EggConfig
from services.simulation_lifecycle import Lifecycle, LifecycleConfig, ITEMS
from services.world_simulation import integer, MAX_HOURS

@dataclass
class Cycle:
    species: str | None = None
    hatch_at: int | None = None
    life: Lifecycle | None = None
    journey_at: float | None = None
    free_used: bool = False
    acquisitions: int = 0
    failures: int = 0
    settlements: int = 0
    spent: int = 0
    born_at: float | None = None
    phase_started: float | None = None
    acquired_at: float | None = None
    adult_wallet: int | None = None

def _duration_days(hours):
    """Descriptive statistics for completed lifecycles only; nearest-rank P90."""
    values = sorted(v / 24 for v in hours)
    if not values:
        return dict(min=None, mean=None, median=None, p90=None, max=None)
    return dict(min=values[0], mean=mean(values), median=median(values),
                p90=values[ceil(.9 * len(values)) - 1], max=values[-1])

def _wallet_distribution(amounts):
    """WVMO distribution, per completed event; never use cutoff wallet balances."""
    values = sorted(amounts)
    if not values:
        return dict(sample_count=0, min=None, mean=None, median=None,
                    p10=None, p90=None, max=None)
    n = len(values)
    return dict(sample_count=n, min=values[0], mean=mean(values), median=median(values),
                p10=values[ceil(.1*n)-1], p90=values[ceil(.9*n)-1], max=values[-1])


class CollectionRunner:
    def __init__(self, clock, egg: EggConfig, growth: LifecycleConfig, hatch_hours: int, journey_hours: int, *, free_first=False, purchase=True):
        self.clock, self.egg, self.growth = clock, egg, growth
        self.hatch_hours = integer(hatch_hours, 1, MAX_HOURS)
        self.journey_hours = integer(journey_hours, 1, MAX_HOURS)
        if type(free_first) is not bool or type(purchase) is not bool:
            raise ValueError('invalid acquisition flags')
        self.free_first, self.purchase = free_first, purchase
        self.diagnostics = Counter()
        self.failure_phases = Counter()
        self.care_actions = Counter()
        self.survival_hours = 0.0
        self.phase_completed = Counter()
        self.phase_hours = Counter()
        self.adult_completion_hours = []
        self.adult_wallet_samples = []
        self.arrival_wallet_samples = []
        self.journey_wallet_gains = []
        self.egg_to_arrival_hours = []
        self.phase_retries = Counter()
        self.phase_recovery = Counter()
        self.phase_care_count = Counter()
        self.phase_cost = Counter()
        self.first_shortfall = {}
        self.max_shortfall = {}
        self.states = [Cycle() for _ in clock.simulation.users]

    def adult_timing(self):
        """Egg-to-adult, post-hatch and excess above configured minimum."""
        samples = self.adult_completion_hours
        return dict(sample_count=len(samples),
                    egg_to_adult_days=_duration_days(x[0] for x in samples),
                    post_hatch_days=_duration_days(x[1] for x in samples),
                    extra_growth_days=_duration_days(x[2] for x in samples))

    def wallet_milestones(self):
        """Adult readiness and virtual arrival, before any same-hour visit reward."""
        return dict(adult_tokens=_wallet_distribution(self.adult_wallet_samples),
                    arrival_tokens=_wallet_distribution(self.arrival_wallet_samples),
                    journey_net_tokens=_wallet_distribution(self.journey_wallet_gains),
                    egg_to_arrival_days=_duration_days(self.egg_to_arrival_hours))

    # Read-only study hooks; the default runner intentionally does nothing.
    def _on_egg(self, uid, hour, price):
        pass

    def _on_adult(self, uid, hour):
        pass

    def _on_settlement(self, uid, hour):
        pass

    def growth_for(self, settlements):
        return self.growth

    def hatch_for(self, settlements):
        return self.hatch_hours

    def _clear(self, c):
        c.species = c.hatch_at = c.life = c.journey_at = None
        c.acquired_at = c.adult_wallet = None

    def _advance(self, uid, hour):
        c = self.states[uid]
        u = self.clock.simulation.users[uid]
        if c.hatch_at is not None and c.hatch_at <= hour:
            c.life = Lifecycle(self.growth_for(c.settlements), c.hatch_at)
            c.born_at = c.phase_started = c.hatch_at
            self.diagnostics["hatched"] += 1
            c.hatch_at = None
        if c.life is not None:
            # Stop at each growth check so departure occurs at readiness, not at next visit.
            while c.life.hour < hour and c.life.ready_at is None and c.life.failed_at is None:
                phase, retries = c.life.phase, c.life.retries
                c.life.advance_to(min(hour, c.life.next_check))
                self.phase_retries[phase] += c.life.retries - retries
                if c.life.phase != phase or c.life.ready_at is not None:
                    self.phase_completed[phase] += 1
                    self.phase_hours[phase] += c.life.hour - c.phase_started
                    c.phase_started = c.life.hour
            if c.life.failed_at is not None:
                self.failure_phases[c.life.phase] += 1
                self.diagnostics["energy_failures"] += 1
                self.survival_hours += c.life.failed_at - c.born_at
                c.failures += 1
                self._clear(c)
            elif c.life.ready_at is not None:
                self.diagnostics["journey_started"] += 1
                # Capture readiness at the final growth check, not settlement or cutoff.
                growth_hours = c.life.ready_at - c.born_at
                minimum_hours = sum(p.days * 24 for p in c.life.config.phases)
                self.adult_completion_hours.append((c.life.ready_at - c.acquired_at,
                    growth_hours, max(0.0, growth_hours - minimum_hours)))
                c.adult_wallet = u.tokens
                self.adult_wallet_samples.append(u.tokens)
                self._on_adult(uid, c.life.ready_at)
                c.journey_at = c.life.ready_at + self.journey_hours
                c.life = None
        if c.journey_at is not None and c.journey_at <= hour:
            self.arrival_wallet_samples.append(u.tokens)
            self.journey_wallet_gains.append(u.tokens - c.adult_wallet)
            self.egg_to_arrival_hours.append(c.journey_at - c.acquired_at)
            u.species.add(c.species)
            c.settlements += 1
            self._on_settlement(uid, c.journey_at)
            self._clear(c)

    def _charge(self, uid, price):
        self.clock.simulation.users[uid].change_tokens(-price)

    def _visit(self, uid, hour):
        c = self.states[uid]
        sim = self.clock.simulation
        u = sim.users[uid]
        if c.species is None:
            free = self.free_first and not c.free_used
            if not free and not self.purchase:
                return
            price = 0 if free else self.egg.price(u.species)
            if u.tokens < price:
                return
            species = self.egg.draw(u.species, sim.random)
            self._charge(uid, price)
            c.species, c.hatch_at = species, hour + self.hatch_for(c.settlements)
            c.acquired_at = hour
            c.free_used |= free
            c.acquisitions += 1
            c.spent += price
            self._on_egg(uid, hour, price)
        elif c.life is not None:
            choices = [a for a in c.life.available() if ITEMS[a] is None or u.inventory.get(ITEMS[a],0)>0]
            if choices:
                action = sim.random.choice(choices)
                before = c.life.energy
                if c.life.care(action, u.inventory, sim.random):
                    self.phase_recovery[c.life.phase] += c.life.energy - before
                    self.phase_care_count[c.life.phase] += 1
                    self.care_actions[action] += 1
            else:
                self.diagnostics["visits_without_available_care"] += 1

    def advance(self, hours):
        for event in self.clock.advance(hours):
            self._advance(event.user_id, event.hour)
            if event.kind == 'visit':
                self._visit(event.user_id, event.hour)
        for uid in range(len(self.states)):
            self._advance(uid, self.clock.simulation.elapsed_hours)
