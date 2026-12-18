"""Virtual post-hatch lifecycle; no database or real clock access."""
from dataclasses import dataclass, field
from math import floor, isfinite
from services.simulation_growth import GrowthPhase, number
from services.simulation_clock import EventClock
from services.world_simulation import MAX_HOURS, integer

ITEMS = dict(feed='companion_food', water='fresh_water', play='companion_toy', praise='companion_treat', comfort='cozy_blanket', sleep=None)

@dataclass(frozen=True)
class LifecycleConfig:
    phases: tuple[GrowthPhase, ...]
    initial_energy: float
    required_energy: float
    low_energy: float
    cooldown_hours: float
    choice_hours: float
    tz_offset_min: int = 0

    def __post_init__(self):
        if len(self.phases) != 6 or any(not isinstance(p, GrowthPhase) or not isfinite(p.decay_per_hour) or p.decay_per_hour <= 0 or p.days < 1 for p in self.phases):
            raise ValueError('six valid phases required')
        number(self.initial_energy, 1, 100)
        number(self.required_energy, 1, 100)
        number(self.low_energy, 1, self.required_energy)
        number(self.cooldown_hours, .01, 168)
        number(self.choice_hours, .01, 168)
        integer(self.tz_offset_min, -840, 840)

@dataclass
class Lifecycle:
    config: LifecycleConfig
    hour: float = 0
    phase: int = 1
    energy: float = field(init=False)
    next_check: float | None = field(init=False)
    failed_at: float | None = None
    ready_at: float | None = None
    cooldowns: dict = field(default_factory=dict)
    choice_until: float = 0
    emergency_used: bool = False
    retries: int = 0
    care_count: int = 0

    def __post_init__(self):
        self.energy = self.config.initial_energy
        self.next_check = self.hour + self.config.phases[0].days * 24

    def advance_to(self, target):
        number(target, self.hour, MAX_HOURS)
        if self.failed_at is not None:
            return
        while self.hour < target:
            p = self.config.phases[self.phase-1]
            boundary = min(target, self.next_check if self.next_check is not None else target)
            zero = self.hour + self.energy / p.decay_per_hour
            if zero <= boundary:
                self.hour = self.failed_at = zero
                self.energy = 0
                return
            self.energy = p.energy_after(self.energy, boundary-self.hour)
            self.hour = boundary
            if boundary == self.next_check:
                if self.energy >= self.config.required_energy:
                    if self.phase == 6:
                        self.ready_at = boundary
                        self.next_check = None
                    else:
                        self.phase += 1
                        self.next_check = boundary + self.config.phases[self.phase-1].days*24
                else:
                    offset = self.config.tz_offset_min / 60
                    self.next_check = (floor((boundary+offset)/24)+1)*24-offset
                    self.retries += 1

    def available(self):
        if self.failed_at is not None:
            return []
        low = self.energy < self.config.low_energy
        if low and not self.emergency_used and all(self.cooldowns.get(a,0)>self.hour for a in ('feed','water')):
            action = min(('feed','water'), key=lambda a:self.cooldowns[a])
            self.cooldowns.pop(action)
            self.emergency_used = True
        return sorted(a for a in ITEMS if (not low or a in ('feed','water')) and self.cooldowns.get(a,0)<=self.hour)

    def care(self, action, inventory, rng):
        available = self.available()
        if action not in available:
            return False
        item = ITEMS[action]
        if item and inventory.get(item,0)<1:
            return False
        matched = False
        if self.choice_until <= self.hour:
            matched = action == rng.choice(available)
            self.choice_until = self.hour+self.config.choice_hours
        kind = 'matched' if matched else 'food_water' if action in ('feed','water') else 'other'
        self.energy = self.config.phases[self.phase-1].care(self.energy,kind)
        if item:
            inventory[item] -= 1
        self.cooldowns[action] = self.hour+self.config.cooldown_hours
        self.care_count += 1
        return True

class LifecycleRunner:
    def __init__(self, clock: EventClock, config: LifecycleConfig):
        self.clock = clock
        self.states = [Lifecycle(config, clock.simulation.elapsed_hours) for _ in clock.simulation.users]

    def advance(self, hours):
        events = self.clock.advance(hours)
        sim = self.clock.simulation
        for event in events:
            state = self.states[event.user_id]
            state.advance_to(event.hour)
            if event.kind == 'visit':
                inventory = sim.users[event.user_id].inventory
                choices = [a for a in state.available() if ITEMS[a] is None or inventory.get(ITEMS[a],0)>0]
                if choices:
                    state.care(sim.random.choice(choices),inventory,sim.random)
        for state in self.states:
            state.advance_to(sim.elapsed_hours)
