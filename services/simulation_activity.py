# services/simulation_activity.py
"""Scenario-only activity rewards and purchases using a shared virtual ledger."""
from dataclasses import dataclass
from bisect import bisect_right
from services.simulation_care_goal import growth_prepared_energy, goal_action
from services.simulation_collection import CollectionRunner
from services.simulation_economy import Economy
from services.simulation_lifecycle import ITEMS
from services.world_simulation import integer, MAX_BALANCE

@dataclass(frozen=True)
class ActivityPolicy:
    points_per_visit: int = 0
    daily_limit: int = 0
    exchange_rate: int = 1
    exchange_limit: int = 0
    daily_tokens: int = 0
    care_prices: tuple = ()

    def __post_init__(self):
        for n in (self.points_per_visit,self.daily_limit,self.exchange_limit,self.daily_tokens):
            integer(n,0,MAX_BALANCE)
        integer(self.exchange_rate,1,MAX_BALANCE)
        seen=set()
        for item,price in self.care_prices:
            if item is None or item not in ITEMS.values() or item in seen:
                raise ValueError('invalid care item')
            seen.add(item)
            integer(price,1,MAX_BALANCE)

class ActivityRunner(CollectionRunner):
    def __init__(self,*args,policy: ActivityPolicy,**kwargs):
        super().__init__(*args,**kwargs)
        self.policy=policy
        self.economy=Economy(self.clock.simulation)
        self.rewarded=set()
        self.daily_points=None
        self.exchange_mode="auto"
        self.points_earned=0
        self.points_exchanged=0
        self.care_target=None
        self.care_strategy='fixed'
        self.goal_visit_times=()
        self.goal_end_hour=0
        self.egg_reserve=0
        self.post_arrival_study=None

    def _on_egg(self, uid, hour, price):
        if self.post_arrival_study is not None:
            self.post_arrival_study.on_egg(uid, hour, price)

    def _on_adult(self, uid, hour):
        if self.post_arrival_study is not None:
            self.post_arrival_study.on_adult(uid, hour)

    def _on_settlement(self, uid, hour):
        if self.post_arrival_study is not None:
            self.post_arrival_study.on_settlement(uid, hour)

    def _charge(self,uid,price):
        if price:
            self.economy.post(uid,'egg_purchase',-price)

    def _goal(self, life):
        i=bisect_right(self.goal_visit_times,life.hour)
        return growth_prepared_energy(life,self.goal_visit_times,i,self.goal_end_hour,
                                      getattr(self,'care_per_visit',1),dict(self.policy.care_prices))

    def _stop_target(self, life):
        return min(100,self._goal(life)) if self.care_strategy=='growth_goal' else self.care_target

    def _needed_tokens(self,uid):
        c=self.states[uid]
        u=self.clock.simulation.users[uid]
        if c.species is None:
            return self.egg_reserve + (0 if (self.free_first and not c.free_used) or not self.purchase else self.egg.price(u.species))
        if c.life is not None:
            target=self._stop_target(c.life)
            if target is not None and c.life.energy >= target:
                return 0
            return max((price for item,price in self.policy.care_prices if item in [ITEMS[a] for a in c.life.available()] and not u.inventory.get(item,0)),default=0)*getattr(self,"care_per_visit",1)
        return 0

    def _goal_care(self, uid, hour):
        life=self.states[uid].life
        u=self.clock.simulation.users[uid]
        prices=dict(self.policy.care_prices)
        raw=self._goal(life)
        target=min(100,raw)
        self.diagnostics['goal_care_visits'] += 1
        self.diagnostics['goal_target_sum'] += target
        if raw>100:
            self.diagnostics['goal_unreachable_visits'] += 1
        attempts=getattr(self,'care_per_visit',1)
        for index in range(attempts):
            if life.energy>=target:
                self.diagnostics['care_target_stops'] += 1
                break
            available=life.available()
            choice=goal_action(life,available,u.inventory,prices,u.tokens,attempts-index,target)
            if choice is None:
                # Count affordability only when care is still needed, and an
                # otherwise available item actually exceeds the wallet.
                blocked=[prices[ITEMS[a]]-u.tokens for a in available
                         if ITEMS[a] in prices and not u.inventory.get(ITEMS[a],0) and prices[ITEMS[a]]>u.tokens]
                if blocked:
                    self.diagnostics['unaffordable_care_item_checks'] += len(blocked)
                    self.first_shortfall.setdefault(uid,hour)
                    self.max_shortfall[uid]=max(self.max_shortfall.get(uid,0),max(blocked))
                self.diagnostics['visits_without_available_care'] += 1
                break
            action,cost=choice
            item=ITEMS[action]
            if cost:
                self.economy.post(uid,'care_purchase:'+item,-cost)
                self.phase_cost[life.phase] += cost
                u.inventory[item]=u.inventory.get(item,0)+1
                self.diagnostics['goal_paid_actions'] += 1
            before=life.energy
            if not life.care(action,u.inventory,self.clock.simulation.random):
                raise ValueError('goal care action became unavailable')
            if not cost:
                self.diagnostics['goal_no_purchase_actions'] += 1
            if item is None:
                self.diagnostics['goal_free_actions'] += 1
            self.phase_recovery[life.phase] += life.energy-before
            self.phase_care_count[life.phase] += 1
            self.care_actions[action] += 1
        if life.energy<target:
            self.diagnostics['goal_target_unmet_visits'] += 1

    def _visit(self,uid,hour):
        p=self.policy
        u=self.clock.simulation.users[uid]
        day=(hour-1)//24
        key=(uid,day)
        if self.daily_points is not None:
            if self.daily_points and self.economy.reward_points(uid,day,"daily_activity",self.daily_points,1):
                self.points_earned += self.daily_points
        elif p.points_per_visit and self.economy.points[uid]<=MAX_BALANCE-p.points_per_visit:
            self.economy.reward_points(uid,day,'visit',p.points_per_visit,p.daily_limit)
        if p.daily_tokens and key not in self.rewarded and u.tokens<=MAX_BALANCE-p.daily_tokens:
            self.economy.post(uid,'daily_activity',p.daily_tokens)
            self.rewarded.add(key)
        n=min(p.exchange_limit,self.economy.points[uid]//p.exchange_rate,MAX_BALANCE-u.tokens)
        if n and self.exchange_mode != "save" and (self.exchange_mode == "auto" or u.tokens < self._needed_tokens(uid)):
            if self.exchange_mode == "needed":
                n=min(n,self._needed_tokens(uid)-u.tokens)
            if self.economy.exchange(uid,n,p.exchange_rate,p.exchange_limit):
                self.points_exchanged += n*p.exchange_rate
        c=self.states[uid]
        if c.species is None and self.post_arrival_study is not None:
            if not self.post_arrival_study.permit_egg(uid,hour):
                return
        if c.species is None and (self.free_first and not c.free_used or self.purchase) and u.tokens < self._needed_tokens(uid):
            self.diagnostics["acquisition_reserve_waits"] += 1
            return
        if self.care_strategy=='growth_goal' and c.life is not None:
            self._goal_care(uid,hour)
            return
        for _ in range(getattr(self,"care_per_visit",1)):
            life=self.states[uid].life
            if life is not None:
                if self.care_target is not None and life.energy >= self.care_target:
                    self.diagnostics["care_target_stops"] += 1
                    break
                prices=dict(p.care_prices)
                for action in life.available():
                    item=ITEMS[action]
                    if item in prices and u.inventory.get(item,0)==0 and u.tokens<prices[item]:
                        self.diagnostics["unaffordable_care_item_checks"] += 1
                        self.first_shortfall.setdefault(uid, hour)
                        self.max_shortfall[uid] = max(self.max_shortfall.get(uid,0), prices[item]-u.tokens)
                    if item in prices and u.inventory.get(item,0)==0 and u.tokens>=prices[item]:
                        self.economy.post(uid,'care_purchase:'+item,-prices[item])
                        self.phase_cost[life.phase] += prices[item]
                        u.inventory[item]=1
                        break
            super()._visit(uid,hour)
            if life is None: break
