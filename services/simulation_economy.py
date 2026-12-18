"""Isolated virtual token/point ledger; no production writes."""
from dataclasses import dataclass
from services.world_simulation import integer, MAX_BALANCE

@dataclass(frozen=True)
class Entry:
    user_id: int
    source: str
    delta: int

class Economy:
    def __init__(self, simulation):
        self.simulation = simulation
        self.initial = sum(u.tokens for u in simulation.users)
        self.entries = []
        self.points = [0 for _ in simulation.users]
        self.daily = {}

    def post(self, uid, source, delta):
        integer(uid, 0, len(self.points)-1)
        integer(delta, -MAX_BALANCE, MAX_BALANCE)
        if not isinstance(source, str) or not source.strip() or not delta:
            raise ValueError('invalid entry')
        self.simulation.users[uid].change_tokens(delta)
        self.entries.append(Entry(uid, source, delta))

    def reward_points(self, uid, day, source, amount, daily_limit):
        integer(uid, 0, len(self.points)-1)
        integer(day, 0, 365)
        integer(amount, 1, MAX_BALANCE)
        integer(daily_limit, 0, MAX_BALANCE)
        if not isinstance(source, str) or not source.strip():
            raise ValueError('invalid source')
        key = (uid, day, source)
        count = self.daily.get(key, 0)
        if count >= daily_limit:
            return False
        self.points[uid] = integer(self.points[uid]+amount, 0, MAX_BALANCE)
        self.daily[key] = count+1
        return True

    def exchange(self, uid, tokens, rate, limit):
        integer(uid, 0, len(self.points)-1)
        integer(limit, 1, MAX_BALANCE)
        integer(tokens, 1, limit)
        integer(rate, 1, MAX_BALANCE)
        cost = integer(tokens*rate, 1, MAX_BALANCE)
        if self.points[uid] < cost:
            return False
        self.post(uid, 'exchange', tokens)
        self.points[uid] -= cost
        return True

    def summary(self):
        issued = sum(max(0,e.delta) for e in self.entries)
        spent = sum(max(0,-e.delta) for e in self.entries)
        current = sum(u.tokens for u in self.simulation.users)
        return dict(initial=self.initial, issued=issued, spent=spent, net=issued-spent,
                    current=current, reconciled=current==self.initial+issued-spent,
                    points=sum(self.points), supply_change_pct=(current-self.initial)*100/self.initial if self.initial else None)
