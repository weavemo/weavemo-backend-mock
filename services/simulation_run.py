# services/simulation_run.py
"""Bounded scenario runner. Defaults are illustrative, not production settings."""
from typing import Literal
from math import ceil
from collections import Counter
from services.simulation_settings import validate_settings
from services.simulation_lifecycle import ITEMS
from pydantic import BaseModel, ConfigDict, Field, model_validator
from services.world_simulation import Simulation
from services.simulation_clock import EventClock
from services.simulation_egg import EggConfig, SPECIES
from services.simulation_growth import GrowthPhase
from services.simulation_lifecycle import LifecycleConfig
from services.simulation_activity import ActivityRunner, ActivityPolicy
from services.simulation_journey import journey_plan
from services.simulation_post_arrival import PostArrivalPlan, PostArrivalStudy

PROFILES = {'active': (7,10,13,17,21), 'regular': (8,20), 'light': (12,), 'intermittent': (12,), 'neglect': ()}
GROWTH_VISITS = {"active":8,"regular":4,"light":2,"intermittent":1,"neglect":0}
class Scenario(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    user_count: int = Field(default=100, ge=1, le=10000)
    hours: int = Field(default=168, ge=1, le=8760)
    seed: int = Field(default=42, ge=0, le=2**32-1)
    profile: Literal['active','regular','light','intermittent','neglect'] = 'regular'
    adaptive: bool = False
    growth_visits: int | None = Field(default=None, ge=0, le=12)
    care_per_visit: int = Field(default=1, ge=1, le=6)
    daily_points: int | None = Field(default=None, ge=0, le=175)
    initial_points: int = Field(default=0, ge=0, le=1000000)
    exchange_mode: Literal["auto","needed","save"] = "auto"
    care_target: int | None = Field(default=None, ge=1, le=100)
    care_strategy: Literal['fixed','growth_goal'] = 'fixed'
    egg_reserve: int = Field(default=0, ge=0, le=1000000)
    initial_tokens: int = Field(default=100, ge=0, le=1000000)
    travel_model: Literal['legacy','solo_operating'] = 'legacy'
    journey_energy: int = Field(default=3, ge=1, le=5)
    post_arrival: PostArrivalPlan | None = None

    @model_validator(mode='after')
    def post_arrival_conditions(self):
        if self.post_arrival is not None:
            if self.travel_model!='solo_operating' or self.exchange_mode!='auto':
                raise ValueError('post-arrival study requires operating solo travel and auto exchange')
        return self

class OperatingRunner(ActivityRunner):
    def __init__(self, *args, tiers, hatch_pct, **kwargs):
        super().__init__(*args, **kwargs)
        self.tiers, self.hatch_pct = tiers, hatch_pct

    def growth_for(self, settlements):
        return self.tiers[min(9, settlements)]

    def hatch_for(self, settlements):
        return ceil(self.hatch_hours * self.hatch_pct[min(9, settlements)] / 100)


def run_scenario(body: Scenario, settings=None, products=()):
    slots=PROFILES[body.profile]
    days=(body.hours+23)//24
    extra_count = GROWTH_VISITS[body.profile] if body.growth_visits is None else body.growth_visits
    extra_slots = tuple(1 + (i*23)//max(1,extra_count-1) for i in range(extra_count)) if body.adaptive else ()
    all_slots = sorted(set(slots) | set(extra_slots))
    if body.user_count*days*max(1,len(all_slots))*body.care_per_visit>250000:
        raise ValueError('scenario work limit exceeded')
    travel = journey_plan(body.travel_model, body.journey_energy, settings)
    journey_hours = travel['projected_hours']
    sim=Simulation(body.user_count,body.seed)
    for u in sim.users: u.tokens=body.initial_tokens
    clock=EventClock(sim)
    egg=EggConfig(10,5,100,.1,2,tuple((s,1,True) for s in sorted(SPECIES)))
    growth=LifecycleConfig((GrowthPhase.from_settings(1,.5,30,20,10),)*6,100,50,20,4,8)
    runner=ActivityRunner(clock,egg,growth,2,journey_hours,free_first=True,policy=ActivityPolicy(5,2,5,2,1))
    if settings is not None:
        configured_egg=validate_settings(settings, execution=True)
        egg=configured_egg or egg
        g,d=settings['growth'],settings['difficulty']
        tiers=(growth,)*10 if configured_egg is None else tuple(LifecycleConfig(tuple(GrowthPhase.from_settings(days,decay,g['matched_recovery'],g['food_water_recovery'],g['other_recovery'],d['days_pct'][t],d['decay_pct'][t],d['recovery_pct'][t]) for days,decay in zip(g['phase_days'],g['phase_decay_rates'])),g['initial_energy'],g['growth_required_energy'],g['low_energy_threshold'],g['care_cooldown_hours'],g['choice_interval_hours']) for t in range(10))
        x=settings['exchange']; e=settings['egg']['settings']
        prices=tuple((p['care_item_key'],p['token_price']) for p in products if p.get('category')=='care' and p.get('is_enabled') is True and p.get('care_item_key') in ITEMS.values() and p.get('care_item_key') is not None)
        runner=OperatingRunner(clock,egg,tiers[0],2,journey_hours,free_first=e['free_claim_enabled'],purchase=e['purchase_enabled'],policy=ActivityPolicy(5,2,x['points_per_token'] if x['is_enabled'] else 1,x['max_tokens_per_exchange'] if x['is_enabled'] else 0,settings['mystery']['settings']['activity_reward_tokens'],prices),tiers=tiers,hatch_pct=d['hatch_pct'] if configured_egg is not None else [100]*10)
    if body.post_arrival is not None:
        if settings is None or not runner.free_first or not runner.purchase or not x['is_enabled']:
            raise ValueError('post-arrival study requires virtual free first egg, paid eggs and enabled exchange')
        runner.post_arrival_study=PostArrivalStudy(body.post_arrival,runner)
    runner.care_per_visit = body.care_per_visit
    runner.daily_points=body.daily_points
    runner.exchange_mode=body.exchange_mode
    runner.care_target=body.care_target
    runner.care_strategy=body.care_strategy
    if body.care_strategy=='growth_goal':
        # Same schedule as the runner, while a companion is growing.
        runner.goal_visit_times=tuple(day*24+h for day in range(days) for h in all_slots
            if day*24+h<=body.hours and
            ((h in slots and (body.profile!='intermittent' or day%7 in (0,3,5))) or h in extra_slots))
        runner.goal_end_hour=body.hours
    runner.egg_reserve=body.egg_reserve
    runner.economy.points=[body.initial_points]*body.user_count
    visits=0
    for day in range(days):
        end=min(body.hours,(day+1)*24)
        if not body.adaptive:
            if body.profile!='intermittent' or day%7 in (0,3,5):
                for h in slots:
                    if day*24+h<=end:
                        for uid in range(body.user_count): clock.schedule(day*24+h,uid); visits+=1
            runner.advance(end-sim.elapsed_hours)
        else:
            for h in all_slots:
                at=day*24+h
                if at>end: break
                # Advance lifecycle before deciding whether an extra visit is needed.
                runner.advance(at-sim.elapsed_hours)
                normal=h in slots and (body.profile!='intermittent' or day%7 in (0,3,5))
                for uid,c in enumerate(runner.states):
                    if normal or (h in extra_slots and (c.hatch_at is not None or c.life is not None)):
                        runner._visit(uid,at); visits+=1
            if end>sim.elapsed_hours: runner.advance(end-sim.elapsed_hours)
    counts={s:sum(s in u.species for u in sim.users) for s in sorted(SPECIES)}
    histogram=[sum(len(u.species)==n for u in sim.users) for n in range(11)]
    acquired=sum(c.acquisitions for c in runner.states)
    failed=sum(c.failures for c in runner.states)
    settled=sum(c.settlements for c in runner.states)
    diagnostics = dict(runner.diagnostics)
    diagnostics.update(initial_points=body.initial_points*body.user_count, points_earned=runner.points_earned if body.daily_points is not None else None, points_exchanged=runner.points_exchanged, points_reconciled=(body.initial_points*body.user_count+runner.points_earned-runner.points_exchanged==sum(runner.economy.points)) if body.daily_points is not None else None)
    diagnostics.update(failure_by_phase={str(i):runner.failure_phases[i] for i in range(1,7)},
                       care_actions={a:runner.care_actions[a] for a in ITEMS},
                       mean_failed_post_hatch_hours=runner.survival_hours/failed if failed else None,
                       egg_spent=sum(c.spent for c in runner.states),
                       care_spent=sum(-e.delta for e in runner.economy.entries if e.source.startswith('care_purchase:')),
                       hatch_failure_modelled=False, journey_failure_modelled=False,
                       enabled_care_prices=dict(runner.policy.care_prices))
    if body.care_strategy=='growth_goal':
        count=runner.diagnostics['goal_care_visits']
        diagnostics.update(care_strategy='growth_goal', friend_help_modelled=False,
            goal_mean_target=runner.diagnostics['goal_target_sum']/count if count else None,
            **{k:runner.diagnostics[k] for k in ('goal_care_visits','goal_unreachable_visits',
                'goal_target_unmet_visits','goal_paid_actions','goal_no_purchase_actions','goal_free_actions')})
    active = Counter(c.life.phase for c in runner.states if c.life is not None)
    income, spending = Counter(), Counter()
    for entry in runner.economy.entries:
        (income if entry.delta > 0 else spending)[entry.source] += abs(entry.delta)
    diagnostics.update(
        active_phase_counts={str(i):active[i] for i in range(1,7)},
        phase_completed={str(i):runner.phase_completed[i] for i in range(1,7)},
        phase_mean_hours={str(i):runner.phase_hours[i]/runner.phase_completed[i] if runner.phase_completed[i] else None for i in range(1,7)},
        phase_retries={str(i):runner.phase_retries[i] for i in range(1,7)},
        phase_care_cost={str(i):runner.phase_cost[i] for i in range(1,7)},
        phase_care_recovery={str(i):runner.phase_recovery[i] for i in range(1,7)},
        phase_care_count={str(i):runner.phase_care_count[i] for i in range(1,7)},
        phase_mean_energy={str(i):sum(c.life.energy for c in runner.states if c.life is not None and c.life.phase==i)/active[i] if active[i] else None for i in range(1,7)},
        lifecycle_snapshot=dict(idle=sum(c.species is None for c in runner.states), hatching=sum(c.hatch_at is not None for c in runner.states), growing=sum(active.values()), journey=sum(c.journey_at is not None for c in runner.states)),
        adult_reached=runner.phase_completed[6],
        adult_timing=runner.adult_timing(),
        journey_projection=travel,
        wallet_milestones=runner.wallet_milestones(),
        adult_rate_pct=100*runner.phase_completed[6]/acquired if acquired else None,
        settlement_rate_pct=100*settled/acquired if acquired else None,
        shortfall_users=len(runner.first_shortfall),
        mean_first_shortfall_hour=sum(runner.first_shortfall.values())/len(runner.first_shortfall) if runner.first_shortfall else None,
        mean_max_item_shortfall=sum(runner.max_shortfall.values())/len(runner.max_shortfall) if runner.max_shortfall else None,
        income_by_source=dict(income), spending_by_source=dict(spending))
    if runner.post_arrival_study is not None:
        diagnostics['post_arrival_study']=runner.post_arrival_study.summary()
    return {'diagnostics':diagnostics,'scenario':body.model_dump(),'settings_source':'operating_read' if settings is not None else 'illustrative_defaults','visits':visits,'acquisitions':acquired,'failures':failed,'settlements':settled,'pending':acquired-failed-settled,'species_counts':counts,'collection_histogram':histogram,'economy':runner.economy.summary()}
