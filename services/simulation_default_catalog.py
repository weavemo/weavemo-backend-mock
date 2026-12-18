# services/simulation_default_catalog.py
"""Read-only review catalog. Current references are not approved defaults.

No user data, audit records, mutations, or live activation are included.
Only the versioned simulation overrides may be loaded into a simulation draft.
"""
from copy import deepcopy
from datetime import datetime, timezone
from services.simulation_defaults import default_profile
from services.simulation_settings import SECTIONS

# Only shared application configuration tables; never user inventories/wallets.
TABLE_FIELDS = {
    'companion_thermal_settings': 'key,max_blankets,blanket_min_efficiency,blanket_wear_active_ms,base_display_duration_ms,warm_display_duration_ms',
    'companion_growth_settings': 'key,required_active_ms,display_duration_ms,hatch_species_key',
    'point_reward_rules': 'key,point_amount,daily_limit,is_enabled',
}
CATALOG_RPCS = {
    'shop': 'admin_shop_catalog',
    'collection': 'admin_collection_catalog',
    'premium': 'admin_premium_catalog',
    'codex': 'admin_world_codex_catalog_v1',
    'restoration': 'get_world_restoration_config_v2',
    'system': 'admin_system_catalog',
}
SHOP_FIELDS = ('key','category','subcategory','name_ko','name_en','token_price',
    'care_item_key','reward_item_id','destination','ownership_type','max_quantity',
    'is_giftable','is_special','is_enabled','available_from','available_until',
    'sort_order','config_version')

def _mapping(value):
    if not isinstance(value, dict) or not value:
        raise ValueError('missing configuration object')
    return value

def _rows(value):
    if not isinstance(value, list) or any(not isinstance(row,dict) for row in value):
        raise ValueError('invalid configuration list')
    return value

def _select(row, keys):
    return {k:deepcopy(row[k]) for k in keys if k in row}

def _value(payload):
    payload = _mapping(payload)
    if payload.get('ok') is not True:
        raise ValueError('configuration read failed')
    return _mapping(payload.get('value'))

def _restoration(payload):
    # Existing restoration GET returns config/version directly. The RPC may
    # wrap those values in value; never mistake an error for a configuration.
    payload = _mapping(payload)
    if payload.get('ok') is False:
        raise ValueError('configuration read failed')
    value = _mapping(payload.get('value',payload))
    config = _mapping(value.get('config'))
    return {'config_version': value.get('config_version'), 'config': deepcopy(config)}

def build_default_catalog(read_section, read_rpc, read_table, *, propagate=()):
    """Readers are fixed server-side callbacks. One failing domain stays visible."""
    profile = default_profile()
    overrides = profile['overrides']
    references = profile['reference_defaults']
    areas = {}
    cached = {}

    def read_once(key, fn):
        if key not in cached:
            try:
                cached[key] = ('available', fn())
            except propagate:
                raise
            except Exception:
                # Do not expose upstream exception strings/credentials.
                cached[key] = ('unavailable', None)
        status, value = cached[key]
        if status != 'available':
            raise ValueError('source unavailable')
        return value

    def section(name):
        return read_once(('section',name),lambda:_value(read_section(name)))

    def catalog(name):
        return read_once(('rpc',name),lambda:_restoration(read_rpc(CATALOG_RPCS[name]))
            if name=='restoration' else _value(read_rpc(CATALOG_RPCS[name])))

    def table(name):
        return read_once(('table',name),lambda:_rows(read_table(name,TABLE_FIELDS[name])))

    def add(name, source, reader, *, default=None, default_source=None, modeled=False, coverage=None):
        try:
            current = deepcopy(reader())
            read_status = 'available' if current is not None else 'unavailable'
        except propagate:
            raise
        except Exception:
            current,read_status = None,'unavailable'
        # Empty lists are valid current snapshots. Missing values never become 0.
        candidate = deepcopy(default) if default is not None else deepcopy(current)
        status = 'provisional_default' if default is not None else (
            'current_reference' if read_status=='available' else 'unavailable')
        areas[name] = dict(status=status, read_status=read_status, source=source,
            default_source=default_source if default is not None else None,
            current=current, default=deepcopy(default), review_candidate=candidate,
            simulation_override=modeled, coverage=coverage)

    for name in SECTIONS:
        baseline = overrides.get(name)
        origin = f"default_v{profile['version']}" if baseline is not None else None
        if name in references:
            baseline,origin=references[name],f"default_v{profile['version']}_operating_reference"
        add(name,'admin_operating_read:'+name,lambda name=name:section(name),
            default=baseline, default_source=origin, modeled=name in overrides,
            coverage='configuration_only' if name in ('journey','xp') else None)

    add('hatch','companion_thermal_settings + companion_growth_settings',
        lambda:{'thermal':table('companion_thermal_settings'),
                'legacy_growth':table('companion_growth_settings')},
        coverage='thermal_and_legacy_hatch_configuration')
    add('point_rewards','point_reward_rules',lambda:table('point_reward_rules'))

    def products():
        return [_select(r,SHOP_FIELDS) for r in _rows(catalog('shop')['products'])]

    add('shop','admin_shop_catalog',products,coverage='registered_products')
    add('care_prices','admin_shop_catalog',lambda:[r for r in products() if r.get('category')=='care'],
        default=references['care_prices'],
        default_source=f"default_v{profile['version']}_operating_reference",
        coverage='registered_care_products; current prices used by simulator')
    add('decoration','admin_shop_catalog',lambda:[r for r in products() if r.get('category')=='decoration'],
        coverage='registered_decoration_products')
    add('collection','admin_collection_catalog',
        lambda:{'settings':_mapping(catalog('collection')['settings']),
                'fragments':[_select(r,('id','drop_weight')) for r in _rows(catalog('collection')['fragments'])]},
        coverage='collection_settings_and_fragment_weights')
    add('codex','admin_world_codex_catalog_v1',
        lambda:[_select(r,('reward_key','required_species','required_destinations','token_amount',
            'reward_item_ids','badge_ids','decor_rewards','is_enabled','config_version'))
            for r in _rows(catalog('codex')['rules'])],
        coverage='reward_rules_only; no claims')
    def features():
        return [_select(r,('feature_key','premium_required','config_version'))
            for r in _rows(catalog('premium')['features'])]
    add('premium','admin_premium_catalog',features,coverage='feature_access_rules')
    add('community','admin_premium_catalog',lambda:[r for r in features()
        if str(r.get('feature_key','')).startswith('community_')],
        coverage='community_access_only; moderation policy not exposed')
    add('restoration','get_world_restoration_config_v2',lambda:catalog('restoration'),
        coverage='restoration_config')
    add('system','admin_system_catalog',lambda:_mapping(catalog('system')['world_v2']),
        coverage='world_v2_activation_status_only; no audit')
    return dict(version=profile['version'], status='provisional',
        captured_at=datetime.now(timezone.utc).isoformat(), atomic_snapshot=False,
        live_write=False, areas=areas, scenario=deepcopy(profile['scenario']),
        reviewed_fields=deepcopy(profile['reviewed_fields']), notes=profile['notes'],
        reference_sources=deepcopy(profile['reference_sources']),
        unverified_sections=deepcopy(profile['unverified_sections']),
        executable_overrides=deepcopy(overrides),
        counts={s:sum(a['status']==s for a in areas.values()) for s in
            ('provisional_default','current_reference','unavailable')},
        unavailable_reads=[k for k,a in areas.items() if a['read_status']!='available'])
