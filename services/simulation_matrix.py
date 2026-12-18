# services/simulation_matrix.py
"""Bounded read-only economic matrix. No writes, no automatic recommendation."""
from copy import deepcopy
from itertools import product
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from services.simulation_compare import apply_draft
from services.simulation_run import Scenario, PROFILES, GROWTH_VISITS, run_scenario
from services.simulation_settings import validate_settings
from services.simulation_care_goal import PREPARATION_HOURS, FUTURE_RECOVERY_CREDIT

MAX_MATRIX_WORK = 1_500_000
MAX_CASES = 30
PointLevel = Annotated[int, Field(ge=0, le=175)]
ExchangeRate = Annotated[int, Field(ge=1, le=1000)]

class MatrixRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    scenario: Scenario = Field(default_factory=lambda: Scenario(
        user_count=100,hours=720,seed=42,profile='regular',adaptive=True,
        growth_visits=4,care_per_visit=3,daily_points=60,initial_points=0,
        initial_tokens=0,care_target=90,egg_reserve=100,exchange_mode='auto'))
    point_levels: list[PointLevel] = Field(default_factory=lambda:[60,120,175],min_length=1,max_length=6)
    exchange_rates: list[ExchangeRate] = Field(default_factory=lambda:[30,25,20,15,10],min_length=1,max_length=5)
    egg_mode: Literal['as_configured','free_only','free_and_paid'] = 'free_only'
    draft: dict[str,dict[str,Any]] = Field(default_factory=dict)

    @model_validator(mode='after')
    def bounded_work(self):
        if len(set(self.point_levels))!=len(self.point_levels) or len(set(self.exchange_rates))!=len(self.exchange_rates):
            raise ValueError('matrix levels and rates must be unique')
        if self.scenario.post_arrival is not None and self.egg_mode!='free_and_paid':
            raise ValueError('post-arrival matrix requires free_and_paid virtual egg mode')
        cases=len(self.point_levels)*len(self.exchange_rates)
        work=estimate_case_work(self.scenario)
        if cases>MAX_CASES or work>250000 or work*cases>MAX_MATRIX_WORK:
            raise ValueError('matrix work limit exceeded')
        return self

def estimate_case_work(body):
    # Matches the runner's distinct slot work bound, including partial days.
    count=GROWTH_VISITS[body.profile] if body.growth_visits is None else body.growth_visits
    extra=tuple(1+(i*23)//max(1,count-1) for i in range(count)) if body.adaptive else ()
    slots=set(PROFILES[body.profile])|set(extra)
    return body.user_count*((body.hours+23)//24)*max(1,len(slots))*body.care_per_visit

def _summary(result, points, rate):
    d,e=result['diagnostics'],result['economy']
    n=result['scenario']['user_count']
    acquired=result['acquisitions']
    income=d['income_by_source']
    snapshot=d['lifecycle_snapshot']
    return {
        'daily_points':points,'points_per_token':rate,'user_count':n,
        'visits':result['visits'],'acquisitions':acquired,'hatched':d.get('hatched',0),
        'failures':result['failures'],'pending':result['pending'],
        'adult_reached':d['adult_reached'],'settlements':result['settlements'],
        'adult_timing':d['adult_timing'],
        'wallet_milestones':d['wallet_milestones'],
        **({'post_arrival_study':d['post_arrival_study']} if 'post_arrival_study' in d else {}),
        'failure_rate_pct':100*result['failures']/acquired if acquired else None,
        'adult_rate_pct':d['adult_rate_pct'],'settlement_rate_pct':d['settlement_rate_pct'],
        'shortfall_users':d['shortfall_users'],'shortfall_user_pct':100*d['shortfall_users']/n,
        'mean_first_shortfall_hour':d['mean_first_shortfall_hour'],
        'reserve_waits':d.get('acquisition_reserve_waits',0),
        'points_earned':d['points_earned'],'points_exchanged':d['points_exchanged'],
        'points_remaining':e['points'],'exchange_tokens':income.get('exchange',0),
        'activity_tokens':income.get('daily_activity',0),
        'egg_spent':d['egg_spent'],'care_spent':d['care_spent'],
        'issued':e['issued'],'spent':e['spent'],'current_tokens':e['current'],
        'mean_tokens_per_user':e['current']/n,'mean_care_spent_per_user':d['care_spent']/n,
        'mean_exchange_tokens_per_user':income.get('exchange',0)/n,
        'mean_points_remaining_per_user':e['points']/n,
        'token_reconciled':e['reconciled'],'points_reconciled':d['points_reconciled'],
        'active_hatching':snapshot['hatching'],'active_growing':snapshot['growing'],
        'active_journey':snapshot['journey'],'active_phase_counts':d['active_phase_counts'],
        'failure_by_phase':d['failure_by_phase'],
        'phase_care_cost':d['phase_care_cost'],
        'growth_check_delays':sum(d['phase_retries'].values()),
        **({k:d[k] for k in ('goal_care_visits','goal_mean_target','goal_unreachable_visits',
            'goal_target_unmet_visits','goal_paid_actions','goal_no_purchase_actions','goal_free_actions')}
            if result['scenario']['care_strategy']=='growth_goal' else {}),
    }

def run_matrix(body: MatrixRequest, settings, products=()):
    # Revalidate if a Python caller bypassed normal model construction.
    body=MatrixRequest.model_validate(body.model_dump())
    current=deepcopy(settings)
    virtual=apply_draft(current,body.draft)
    egg=virtual['egg']['settings']
    if body.egg_mode!='as_configured':
        egg['free_claim_enabled']=True
        egg['purchase_enabled']=body.egg_mode=='free_and_paid'
    # These are matrix-controlled parameters, never published to the DB.
    virtual['exchange']['is_enabled']=True
    rows=[]
    products=tuple(deepcopy(tuple(products)))
    for points,rate in product(body.point_levels,body.exchange_rates):
        params=deepcopy(virtual)
        params['exchange']['points_per_token']=rate
        validate_settings(params,execution=True)
        scenario=body.scenario.model_copy(update={'daily_points':points})
        result=run_scenario(scenario,params,products)
        rows.append(_summary(result,points,rate))
    # Explicitly distinguish no acquisition from zero observed failures.
    return {
        'ok':True,'settings_source':'virtual_matrix','atomic_snapshot':False,'live_write':False,
        'scenario':body.scenario.model_dump(exclude={'daily_points'}),
        'journey_projection':result['diagnostics']['journey_projection'],
        'point_levels':list(body.point_levels),'exchange_rates':list(body.exchange_rates),
        'egg_mode':body.egg_mode,'draft':deepcopy(body.draft),
        'current_flags':{k:current['egg']['settings'][k] for k in ('free_claim_enabled','purchase_enabled')},
        'current_exchange':{k:current['exchange'][k] for k in ('points_per_token','is_enabled','max_tokens_per_exchange')},
        'virtual_flags':{k:egg[k] for k in ('free_claim_enabled','purchase_enabled')},
        'virtual_exchange_enabled':True,
        'virtual_exchange_limit':virtual['exchange']['max_tokens_per_exchange'],
        'case_count':len(rows),'estimated_work':estimate_case_work(body.scenario)*len(rows),
        **({'goal_policy':{'version':2,'preparation_hours':PREPARATION_HOURS,
                          'future_recovery_credit':FUTURE_RECOVERY_CREDIT,'friend_help':False}}
            if body.scenario.care_strategy=='growth_goal' else {}),
        'rows':rows,
        'limitations':[
            'virtual settings only; the operating snapshot is not atomic',
            'daily points are scenario inputs, not guaranteed earned XP',
            'extra visits can change reward timing; care decisions remain simplified',
            'hatch and journey failure models are not included',
            'wallet milestones are per completed event, before any same-time visit reward; arrival gain uses matching lifecycles',
            *(['operating solo journey is optimistic: fixed mood, six legs, immediate correct puzzles and departure, immediate arrival/settlement; puzzle time, boosts and destination availability are not modeled',
               'hatch duration remains simplified']
              if body.scenario.travel_model=='solo_operating' else []),
            *(['post-arrival budgets are hypothetical single purchases on visits, restoration then decoration then one paid egg; no real products, restoration task durations, entitlements, or third egg or failure retries',
               'milestone spending and waiting are per person; first and second lifecycles are separated in post_arrival_study; aggregate lifecycle metrics include both']
              if body.scenario.post_arrival is not None else ['restoration and decoration spending are not modeled']),
            'failure and settlement rates are per acquisition, not per user',
            'adult timing is per completed lifecycle only; failed and still-growing lifecycles are excluded; P90 uses nearest rank',
            'shortfall counts are item affordability checks, not proof of failure cause',
            'same initial seed does not guarantee paired random draws after paths diverge',
            *(['solo growth goal prepares for checks within a bounded multi-visit window using conservative recovery credits; not a proven global minimum',
               'the existing low-energy threshold is the forecast safety floor; no friend assistance']
              if body.scenario.care_strategy=='growth_goal' else []),
        ],
    }
