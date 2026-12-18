"""Read-only paired scenarios; overrides never mutate operating configuration."""
from copy import deepcopy
from typing import Any
from pydantic import BaseModel, ConfigDict, Field
from services.simulation_run import Scenario, run_scenario
from services.simulation_settings import validate_settings
from services.simulation_egg import SPECIES, bounded

ALLOWED = {'egg': {'weights','base_token_price','price_increment_per_collected_species','max_token_price','duplicate_weight_multiplier','uncollected_weight_multiplier','free_claim_enabled','purchase_enabled'}, 'growth': {'phase_days','phase_decay_rates','initial_energy','growth_required_energy','low_energy_threshold','matched_recovery','food_water_recovery','other_recovery','care_cooldown_hours','choice_interval_hours'}, 'difficulty': {'days_pct','decay_pct','recovery_pct','hatch_pct'}, 'exchange': {'points_per_token','max_tokens_per_exchange','is_enabled'}, 'mystery': {'activity_reward_tokens'}}

class Comparison(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    scenario: Scenario
    draft: dict[str, dict[str, Any]] = Field(default_factory=dict)

def apply_draft(settings, overrides):
    """Build a detached virtual settings object using the existing allowlist."""
    draft = deepcopy(settings)
    for section, changes in overrides.items():
        if section not in ALLOWED or not changes.keys() <= ALLOWED[section]:
            raise ValueError('unsupported simulation override')
        for key, value in changes.items():
            if key in ('phase_days','phase_decay_rates','days_pct','decay_pct','recovery_pct','hatch_pct'):
                if not isinstance(value,list) or len(value) != (6 if section=='growth' else 10):
                    raise ValueError(f'invalid simulation override {section}.{key}')
        target = draft[section]['settings'] if section in ('egg','mystery') else draft[section]
        changes = deepcopy(changes)
        if section == 'egg' and 'weights' in changes:
            weights = changes.pop('weights')
            if not isinstance(weights, dict) or not weights.keys() <= SPECIES:
                raise ValueError('invalid species overrides')
            for key, row in weights.items():
                if not isinstance(row, dict) or not row.keys() <= {'enabled','base_weight'}:
                    raise ValueError('invalid species override fields')
                if 'enabled' in row and type(row['enabled']) is not bool:
                    raise ValueError('invalid species enabled flag')
                if 'base_weight' in row:
                    bounded(row['base_weight'], 0, 1e6)
            for row in draft['egg']['weights']:
                row.update(weights.get(row['species_key'], {}))
        target.update(changes)
    return draft

def compare(body, settings, products=()):
    current = deepcopy(settings)
    draft = apply_draft(current, body.draft)
    validate_settings(current, execution=True)
    validate_settings(draft, execution=True)
    a = run_scenario(body.scenario, current, products)
    b = run_scenario(body.scenario, draft, products)
    b['settings_source'] = 'virtual_draft'
    delta = {k:b[k]-a[k] for k in ('acquisitions','failures','settlements','pending')}
    delta['economy'] = {k:b['economy'][k]-a['economy'][k] for k in ('issued','spent','current','points')}
    delta['species_counts'] = {k:b['species_counts'][k]-v for k,v in a['species_counts'].items()}
    return {'current':a,'draft':b,'delta':delta,'atomic_snapshot':False,'overrides':deepcopy(body.draft)}
