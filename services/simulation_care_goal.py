"""Solo, goal-based virtual care. No I/O and no access to hidden random choices.

This is a bounded receding growth-preparation policy, not a global minimum-cost proof.
"""
from itertools import combinations
from services.simulation_lifecycle import ITEMS, Lifecycle


def required_energy_until(life: Lifecycle, until: float) -> float:
    """Energy now to reach the next planned visit with a low-energy reserve
    and pass any intervening growth checks. Return the uncapped requirement.
    Forecast assumes each check passes; actual progression is authoritative.
    """
    if until <= life.hour or life.ready_at is not None or life.failed_at is not None:
        return 0.0
    hour, phase, check = life.hour, life.phase, life.next_check
    consumed, required = 0.0, 0.0
    # At most six growth checks can occur before departure.
    while check is not None and check <= until:
        consumed += (check-hour)*life.config.phases[phase-1].decay_per_hour
        required = max(required, consumed+life.config.required_energy)
        if phase == 6:
            return required
        hour, phase = check, phase+1
        check = hour+life.config.phases[phase-1].days*24
    consumed += (until-hour)*life.config.phases[phase-1].decay_per_hour
    # The existing low-energy threshold is a safety floor: below it the model
    # restricts available actions. This is not an arbitrary fixed target.
    return max(required, consumed+life.config.low_energy)


def goal_action(life: Lifecycle, available, inventory, prices, tokens: int,
                attempts: int, target: float):
    """Find a low-cost affordable subset for this visit, then return only its
    first action. Replan after actual care. Cost counts only newly bought items.
    Recovery uses a conservative non-or-worst-match estimate plus a tie-break
    based on expected recovery; never inspect or advance the random generator.
    """
    deficit = target-life.energy
    if deficit <= 0 or attempts <= 0:
        return None
    phase = life.config.phases[life.phase-1]
    open_choice = life.choice_until <= life.hour
    matched = phase.care(0, 'matched')
    candidates = []
    for action in available:
        item = ITEMS[action]
        if item is None or inventory.get(item,0)>0:
            cost = 0
        elif item in prices:
            cost = prices[item]
        else:
            continue
        if cost > tokens:
            continue
        normal = phase.care(0, 'food_water' if action in ('feed','water') else 'other')
        if open_choice and len(available)==1:
            lower = expected = matched
        elif open_choice:
            lower = min(normal,matched)
            expected = normal+(matched-normal)/len(available)
        else:
            lower = expected = normal
        if expected > 0:
            candidates.append((action,cost,lower,expected))
    best, best_key = None, None
    # At most 6 available actions, at most 63 subsets; no repeated action
    # within a visit (cooldowns are positive).
    for size in range(1,min(attempts,len(candidates))+1):
        for plan in combinations(candidates,size):
            cost = sum(x[1] for x in plan)
            if cost > tokens:
                continue
            lower = sum(x[2] for x in plan)
            expected = sum(x[3] for x in plan)
            if lower >= deficit:
                key = (0,cost,size,lower-deficit,-expected)
            elif expected >= deficit:
                key = (1,cost,size,-lower,expected-deficit)
            else:
                key = (2,-lower,-expected,cost,size)
            if best_key is None or key < best_key:
                best, best_key = plan, key
    if best is None:
        return None
    # Try free/owned care before purchasing if the plan has a spare attempt.
    # This may make a subsequent purchase unnecessary; replan afterwards.
    spare_free=[x for x in candidates if x[1]==0 and x not in best]
    if len(best)<attempts and spare_free and any(x[1]>0 for x in best):
        first=min(spare_free,key=lambda x:(-x[2],-x[3],x[0]))
    else:
        first=min(best,key=lambda x:(x[1]!=0,-x[2],-x[3],x[1],x[0]))
    return first[0],first[1]


# Bounded preparation window; future recovery is discounted because the model
# cannot guarantee action availability, matching choices or user affordability.
PREPARATION_HOURS = 72
FUTURE_RECOVERY_CREDIT = 0.8


def growth_prepared_energy(life: Lifecycle, visit_times, index: int, end: float,
                           attempts: int, purchasable) -> float:
    """Receding forecast: prepare for the next growth check across several
    visits, rather than requiring a last-minute jump from the low-energy floor.

    Use known scheduled visits strictly before the check (checks precede care
    at the same hour), model conservative cooldown-limited recovery capacity,
    discount uncertain future recovery, and propagate the required energy
    backwards. This estimates a target only; it never grants energy or funds.
    """
    now, check = life.hour, life.next_check
    until = visit_times[index] if index<len(visit_times) else end
    immediate = required_energy_until(life,until)
    if check is None or check<=until or check>end or check-now>PREPARATION_HOURS:
        return immediate
    phase = life.config.phases[life.phase-1]
    matched = phase.care(0,'matched')
    gains = {a:min(matched,phase.care(0,'food_water' if a in ('feed','water') else 'other'))
             for a,item in ITEMS.items() if item is None or item in purchasable}
    # The present visit may use any action; assume all are on cooldown until
    # now+cooldown. Do not assume a hidden matching choice or emergency reset.
    ready = {a:max(now+life.config.cooldown_hours,life.cooldowns.get(a,0)) for a in gains}
    forecasts=[]
    cursor=index
    while cursor<len(visit_times) and visit_times[cursor]<check:
        at=visit_times[cursor]
        cursor+=1
        usable=sorted((a for a in gains if ready[a]<=at and gains[a]>0),
                      key=lambda a:(-gains[a],a))[:attempts]
        for a in usable:
            ready[a]=at+life.config.cooldown_hours
        forecasts.append((at,FUTURE_RECOVERY_CREDIT*sum(gains[a] for a in usable)))
    required, at = life.config.required_energy, check
    for previous,credit in reversed(forecasts):
        needed_after=required+(at-previous)*phase.decay_per_hour
        required=max(life.config.low_energy,needed_after-credit)
        at=previous
    return max(immediate,required+(at-now)*phase.decay_per_hour)
