# services/simulation_post_arrival.py
"""Optional first-arrival budget study. All debits use the isolated virtual ledger.

Budgets are hypothetical, one-time, all-or-nothing bundles, not a price catalog,
restoration engine, entitlement, or a live shop operation.
"""
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from services.simulation_collection import _duration_days, _wallet_distribution


class PostArrivalPlan(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True)
    restoration_budget: int = Field(ge=0, le=1_000_000)
    decoration_budget: int = Field(ge=0, le=1_000_000)


@dataclass
class Milestones:
    first_egg_at: float | None = None
    first_adult_at: float | None = None
    first_adult_wallet: int | None = None
    first_arrival_at: float | None = None
    first_arrival_wallet: int | None = None
    restored_at: float | None = None
    restored_wallet: int | None = None
    decorated_at: float | None = None
    decorated_wallet: int | None = None
    second_egg_at: float | None = None
    second_egg_price: int | None = None
    second_egg_wallet: int | None = None
    second_adult_at: float | None = None
    second_arrival_at: float | None = None


class PostArrivalStudy:
    def __init__(self, plan: PostArrivalPlan, runner):
        self.plan, self.runner = plan, runner
        self.rows = [Milestones() for _ in runner.states]

    def on_egg(self, uid, hour, price):
        c, m = self.runner.states[uid], self.rows[uid]
        wallet = self.runner.clock.simulation.users[uid].tokens
        if c.acquisitions == 1:
            m.first_egg_at = hour
        elif c.acquisitions == 2:
            m.second_egg_at, m.second_egg_price, m.second_egg_wallet = hour, price, wallet

    def on_adult(self, uid, hour):
        c, m = self.runner.states[uid], self.rows[uid]
        if c.acquisitions == 1:
            m.first_adult_at = hour
            m.first_adult_wallet = self.runner.clock.simulation.users[uid].tokens
        elif c.acquisitions == 2:
            m.second_adult_at = hour

    def on_settlement(self, uid, hour):
        c, m = self.runner.states[uid], self.rows[uid]
        if c.acquisitions == 1:
            m.first_arrival_at = hour
            m.first_arrival_wallet = self.runner.clock.simulation.users[uid].tokens
        elif c.acquisitions == 2:
            m.second_arrival_at = hour

    def permit_egg(self, uid, hour):
        """Called on an idle visit AFTER reward and auto-exchange, BEFORE buying an egg."""
        c, m = self.runner.states[uid], self.rows[uid]
        if c.acquisitions == 0:
            return True
        # One free lifecycle, then one paid lifecycle; no retry/third egg.
        if c.acquisitions != 1 or m.first_arrival_at is None:
            return False
        u = self.runner.clock.simulation.users[uid]
        if m.restored_at is None:
            cost = self.plan.restoration_budget
            if u.tokens < cost:
                return False
            if cost:
                self.runner.economy.post(uid, 'virtual_restoration_budget', -cost)
            m.restored_at, m.restored_wallet = hour, u.tokens
        if m.decorated_at is None:
            cost = self.plan.decoration_budget
            if u.tokens < cost:
                return False
            if cost:
                self.runner.economy.post(uid, 'virtual_decoration_budget', -cost)
            m.decorated_at, m.decorated_wallet = hour, u.tokens
        # Existing acquisition logic applies actual virtual egg price + reserve.
        return True

    def summary(self):
        rows = self.rows
        def count(field):
            return sum(getattr(m, field) is not None for m in rows)
        def wallet(field):
            return _wallet_distribution(getattr(m, field) for m in rows
                                        if getattr(m, field) is not None)
        def delay(start, end):
            return _duration_days(getattr(m, end)-getattr(m, start) for m in rows
                                  if getattr(m, end) is not None and getattr(m, start) is not None)
        first_arrived = count('first_arrival_at')
        restored = count('restored_at')
        decorated = count('decorated_at')
        second = count('second_egg_at')
        restoration_spent = sum(-e.delta for e in self.runner.economy.entries
                                if e.source=='virtual_restoration_budget')
        decoration_spent = sum(-e.delta for e in self.runner.economy.entries
                               if e.source=='virtual_decoration_budget')
        price = min(self.runner.egg.maximum, self.runner.egg.base + self.runner.egg.increment)
        second_spent = sum(m.second_egg_price or 0 for m in rows)
        return {
            'plan':self.plan.model_dump(),
            'virtual_budget_only':True,'max_acquisitions_per_user':2,
            'purchase_order':['restoration','decoration','second_egg'],
            'same_visit_purchases_allowed':True,
            'first_egg_users':count('first_egg_at'),
            'first_adult_users':count('first_adult_at'),
            'first_arrival_users':first_arrived,
            'first_failed_users':sum(c.acquisitions==1 and c.failures>0 for c in self.runner.states),
            'restoration_budget_completed_users':restored,
            'decoration_budget_completed_users':decorated,
            'second_egg_users':second,
            'second_adult_users':count('second_adult_at'),
            'second_arrival_users':count('second_arrival_at'),
            'second_failed_users':sum(c.acquisitions==2 and c.failures>0 for c in self.runner.states),
            'waiting_restoration_users':first_arrived-restored,
            'waiting_decoration_users':restored-decorated,
            'waiting_second_egg_users':decorated-second,
            'next_egg_price':price,
            'total_budget_and_second_egg_price':self.plan.restoration_budget+self.plan.decoration_budget+price,
            'egg_reserve_per_acquisition':self.runner.egg_reserve,
            'restoration_spent':restoration_spent,
            'decoration_spent':decoration_spent,
            'second_egg_spent':second_spent,
            'first_adult_wallet':wallet('first_adult_wallet'),
            'first_arrival_wallet':wallet('first_arrival_wallet'),
            'post_restoration_wallet':wallet('restored_wallet'),
            'post_decoration_wallet':wallet('decorated_wallet'),
            'post_second_egg_wallet':wallet('second_egg_wallet'),
            'first_arrival_to_restoration_days':delay('first_arrival_at','restored_at'),
            'first_arrival_to_decoration_days':delay('first_arrival_at','decorated_at'),
            'first_arrival_to_second_egg_days':delay('first_arrival_at','second_egg_at'),
            'first_egg_to_second_egg_days':delay('first_egg_at','second_egg_at'),
            'budget_reconciled':(
                restoration_spent==restored*self.plan.restoration_budget and
                decoration_spent==decorated*self.plan.decoration_budget and
                second_spent==second*price and
                second_spent==sum(-e.delta for e in self.runner.economy.entries if e.source=='egg_purchase') and
                count('first_egg_at')+second==sum(c.acquisitions for c in self.runner.states) and
                first_arrived+count('second_arrival_at')==sum(c.settlements for c in self.runner.states)
            ),
        }
