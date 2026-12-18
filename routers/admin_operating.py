# routers/admin_operating.py
from typing import Any, Literal
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict
from db.database import get_supabase
from dependencies.admin import require_admin
from routers.world_restoration import identity, rpc, HEADERS
router = APIRouter(prefix='/admin/operating')
class Publication(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected: dict[str, Any]
    value: dict[str, Any]
@router.get('/{section}')
def read(section: Literal['egg','exchange','xp','growth','difficulty','journey','mystery','audit'], response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db,'admin_operating_read',{'p_admin_id':identity(user),'p_section':section})
@router.post('/{section}')
def publish(section: Literal['egg','exchange','xp','growth','difficulty','journey','mystery'], body: Publication, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db,'admin_operating_publish',{'p_admin_id':identity(user),'p_section':section,'p_expected':body.expected,'p_value':body.value})

# Shop management: use the existing authenticated admin router.
from fastapi import HTTPException
from pydantic import Field, StrictBool

class ShopSave(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['store', 'draft']
    expected: int = Field(strict=True, ge=0, le=2147483646)
    value: dict[str, Any]

class ShopVersion(BaseModel):
    model_config = ConfigDict(extra='forbid')
    key: str = Field(pattern=r'^[a-z][a-z0-9_]{0,127}$')
    expected: int = Field(strict=True, ge=1, le=2147483646)

class ShopCare(ShopVersion):
    price: int = Field(strict=True, ge=1, le=2147483647)
    enabled: StrictBool

class ShopLinks(BaseModel):
    model_config = ConfigDict(extra='forbid')
    key: str = Field(pattern=r'^[a-z][a-z0-9_]{0,127}$')
    expected: list[dict[str, Any]]
    stores: list[str]

class ShopActivation(ShopVersion):
    enabled: StrictBool
    restoration_version: int | None = Field(default=None, strict=True, ge=1, le=2147483646)
    restoration_config: dict[str, Any] | None = None

@router.get('/shop/catalog')
def shop_catalog(response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db, 'admin_shop_catalog', {'p_admin_id': identity(user)})

@router.post('/shop/save')
def shop_save(body: ShopSave, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db, 'admin_shop_save', {'p_admin_id': identity(user), 'p_kind': body.kind, 'p_expected': body.expected, 'p_value': body.value})

@router.post('/shop/register')
def shop_register(body: ShopVersion, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db, 'admin_shop_register_product', {'p_admin_id': identity(user), 'p_key': body.key, 'p_expected': body.expected})

@router.post('/shop/care')
def shop_care(body: ShopCare, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db, 'admin_shop_update_care', {'p_admin_id': identity(user), 'p_key': body.key, 'p_expected': body.expected, 'p_price': body.price, 'p_enabled': body.enabled})

@router.post('/shop/links')
def shop_links(body: ShopLinks, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db, 'admin_shop_set_links', {'p_admin_id': identity(user), 'p_key': body.key, 'p_expected': body.expected, 'p_stores': body.stores})

@router.post('/shop/activation')
def shop_activation(body: ShopActivation, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    # Fail closed until the actual asset storage/manifest verifier is connected.
    # Never accept a client-supplied assets_verified flag.
    if body.enabled:
        raise HTTPException(409, {'reason': 'asset_verifier_not_configured'}, headers=HEADERS)
    return rpc(db, 'admin_shop_activate_product', {'p_admin_id': identity(user), 'p_key': body.key, 'p_expected': body.expected, 'p_assets_verified': False, 'p_enabled': False, 'p_restoration_version': body.restoration_version, 'p_restoration_config': body.restoration_config})


class CollectionSave(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected: int = Field(strict=True, ge=1, le=2147483646)
    value: dict[str, Any]

@router.get('/collection/catalog')
def collection_catalog(response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db,'admin_collection_catalog',{'p_admin_id':identity(user)})

@router.post('/collection/save')
def collection_save(body: CollectionSave, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db,'admin_collection_save',{'p_admin_id':identity(user),'p_expected':body.expected,'p_value':body.value})


class PremiumSave(BaseModel):
    model_config = ConfigDict(extra='forbid')
    feature_key: Literal['community_post','community_comment','community_image','analysis_30day','weekly_detail','premium_collection']
    expected: int = Field(strict=True, ge=1, le=2147483646)
    premium_required: StrictBool

@router.get('/premium/catalog')
def premium_catalog(response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db, 'admin_premium_catalog', {'p_admin_id': identity(user)})

@router.post('/premium/save')
def premium_save(body: PremiumSave, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db, 'admin_premium_save', {'p_admin_id': identity(user), 'p_feature_key': body.feature_key, 'p_expected': body.expected, 'p_premium_required': body.premium_required})


class SystemSave(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected: str = Field(min_length=20, max_length=64)
    enabled: StrictBool

@router.get('/system/catalog')
def system_catalog(response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db, 'admin_system_catalog', {'p_admin_id': identity(user)})

@router.post('/system/save')
def system_save(body: SystemSave, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    from datetime import datetime
    response.headers.update(HEADERS)
    try:
        stamp = datetime.fromisoformat(body.expected.replace('Z', '+00:00'))
        if stamp.utcoffset() is None:
            raise ValueError('timezone required')
    except ValueError:
        raise HTTPException(422, {'reason': 'invalid_expected_timestamp'}, headers=HEADERS)
    return rpc(db, 'admin_system_save', {'p_admin_id': identity(user), 'p_expected': body.expected, 'p_enabled': body.enabled})

from typing import Annotated
from pydantic import field_validator, model_validator

CodexUUID = Annotated[str, Field(
    strict=True,
    pattern=r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
)]
CodexBadgeID = Annotated[int, Field(
    strict=True, ge=1, le=9007199254740991
)]

class CodexDecor(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_key: str = Field(min_length=1, max_length=200)
    quantity: int = Field(strict=True, ge=1, le=99)

class CodexValue(BaseModel):
    model_config = ConfigDict(extra='forbid')
    token_amount: int = Field(strict=True, ge=0, le=9007199254740991)
    reward_item_ids: list[CodexUUID]
    badge_ids: list[CodexBadgeID]
    decor_rewards: list[CodexDecor]
    is_enabled: Literal[False]

    @field_validator('is_enabled', mode='before')
    @classmethod
    def strictly_disabled(cls, value):
        if value is not False:
            raise ValueError('Activation is blocked')
        return value

    @model_validator(mode='after')
    def unique_rewards(self):
        items = [x.lower() for x in self.reward_item_ids]
        if len(items) != len(set(items)):
            raise ValueError('Duplicate reward item')
        if len(self.badge_ids) != len(set(self.badge_ids)):
            raise ValueError('Duplicate badge')
        keys = [x.product_key for x in self.decor_rewards]
        if len(keys) != len(set(keys)):
            raise ValueError('Duplicate decor reward')
        return self

class CodexSave(ShopVersion):
    value: CodexValue

@router.get('/codex/catalog')
def codex_catalog(response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db, 'admin_world_codex_catalog_v1', {'p_admin_id': identity(user)})

@router.post('/codex/save')
def codex_save(body: CodexSave, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    return rpc(db, 'admin_world_codex_save_v1', {'p_admin_id': identity(user), 'p_reward_key': body.key, 'p_expected_version': body.expected, 'p_value': body.value.model_dump()})

# W08-07A: isolated scenario execution; no production settings or writes.
from services.simulation_run import Scenario, run_scenario

@router.post('/simulation/run')
def simulation_run(body: Scenario, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    try:
        values = read_settings(lambda section: rpc(db, 'admin_operating_read', {'p_admin_id': identity(user), 'p_section': section}))
        catalog = rpc(db, 'admin_shop_catalog', {'p_admin_id': identity(user)})
        return run_scenario(body, values, catalog['value']['products'])
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, {'reason': str(exc)}, headers=HEADERS) from exc

# W08-07B-1: read-only configuration inspection; execution unchanged.
from services.simulation_settings import read_settings
from services.simulation_defaults import default_profile

@router.get('/simulation/settings')
def simulation_settings(response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    try:
        values = read_settings(lambda section: rpc(db, 'admin_operating_read', {'p_admin_id': identity(user), 'p_section': section}))
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, {'reason': 'missing_or_invalid_simulation_settings', 'detail': str(exc)}, headers=HEADERS) from exc
    return {'ok': True, 'settings': values, 'default_profile': default_profile(), 'settings_source': 'operating_read', 'atomic_snapshot': False}

from services.simulation_compare import Comparison, compare

@router.post('/simulation/compare')
def simulation_compare(body: Comparison, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    try:
        values = read_settings(lambda section: rpc(db, 'admin_operating_read', {'p_admin_id': identity(user), 'p_section': section}))
        catalog = rpc(db, 'admin_shop_catalog', {'p_admin_id': identity(user)})
        return compare(body, values, catalog['value']['products'])
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, {'reason': str(exc)}, headers=HEADERS) from exc


# W08-08G-5B: separately requested, read-only default review catalog.
from services.simulation_default_catalog import build_default_catalog

@router.get('/simulation/default-catalog')
def simulation_default_catalog(response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    admin_id = identity(user)

    def read_table(name, fields):
        return db.table(name).select(fields).execute().data

    # Preserve authentication/authorization errors; represent other upstream
    # read errors as unavailable separately so one failed area is visible.
    def read_rpc(name, args=None):
        try:
            return rpc(db, name, {'p_admin_id': admin_id, **(args or {})})
        except HTTPException as exc:
            if exc.status_code in (401,403):
                raise
            raise ValueError('configuration read failed') from exc

    return {'ok': True, 'catalog': build_default_catalog(
        lambda name: read_rpc('admin_operating_read', {'p_section':name}),
        read_rpc, read_table, propagate=(HTTPException,))}

# W08-08H-1: bounded virtual economic matrix on one read-only settings snapshot.
from services.simulation_matrix import MatrixRequest, run_matrix

@router.post('/simulation/matrix')
def simulation_matrix(body: MatrixRequest, response: Response, db=Depends(get_supabase), user=Depends(require_admin)):
    response.headers.update(HEADERS)
    try:
        admin_id=identity(user)
        settings=read_settings(lambda section:rpc(db,'admin_operating_read',{'p_admin_id':admin_id,'p_section':section}))
        catalog=rpc(db,'admin_shop_catalog',{'p_admin_id':admin_id})
        return run_matrix(body,settings,catalog['value']['products'])
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, {'reason':str(exc)}, headers=HEADERS) from exc

# W08-09G-5C: independently stored reference defaults, no live publications.
from routers.admin_reference_defaults import router as reference_defaults_router
router.include_router(reference_defaults_router)
