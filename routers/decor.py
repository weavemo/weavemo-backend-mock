# routers/decor.py
"""Shared, server-validated restoration state for eight destinations.
No token debit or unlock purchase is performed by this module.
"""
from copy import deepcopy
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from db.database import get_supabase
from dependencies.auth import get_current_user
from routers.adventure import journey_public_state
from services.sanctuary_access import check_sanctuary_access

router = APIRouter()
DESTINATIONS = ('airplane','station','cruise','barn','lighthouse','hanok','observatory','windmill')
NAMES = ('오래된 비행기','오래된 기차역','크루즈 배','오래된 헛간','오래된 등대','오래된 한옥','오래된 천문대','오래된 풍차')
MATERIALS = {'oak','walnut','stone','cream','sage','blue','terracotta'}
KINDS = {'sofa','table','lamp','plant','chair','shelf'}
TASKS = ('clean','repair','remove','prime','finish')
ZONE_NAMES = ('입구','중앙','안쪽','확장 공간','야외 공간')

class Surface(BaseModel):
    id: str = Field(pattern=r'^[a-z0-9_-]{1,50}$')
    label: str = Field(min_length=1,max_length=60)
    category: Literal['floor','wall','ceiling','exterior']
    zone: str = Field(pattern=r'^zone-[1-5]$')
    material: Literal['oak','walnut','stone','cream','sage','blue','terracotta']
    tasks: dict[Literal['clean','repair','remove','prime','finish'],bool]

class Furniture(BaseModel):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,40}$')
    kind: Literal['sofa','table','lamp','plant','chair','shelf']
    x: float = Field(ge=2,le=98)
    y: float = Field(ge=2,le=98)
    rotation: int = Field(ge=0,le=359)
    zone: str = Field(pattern=r'^zone-[1-5]$')

class DecorState(BaseModel):
    version: Literal[2]
    destination: Literal['airplane','station','cruise','barn','lighthouse','hanok','observatory','windmill']
    surfaces: list[Surface] = Field(min_length=1,max_length=100)
    furniture: list[Furniture] = Field(max_length=80)
    unlockedZones: list[str] = Field(min_length=1,max_length=5)
    @model_validator(mode='after')
    def unique_ids(self):
        if len({s.id for s in self.surfaces})!=len(self.surfaces) or len({f.id for f in self.furniture})!=len(self.furniture):
            raise ValueError('Duplicate IDs')
        return self

def blueprint(destination):
    zones=[{'id':f'zone-{i}','label':name,'unlocked':i<=3} for i,name in enumerate(ZONE_NAMES,1)]
    surfaces=[]
    for i in range(1,6):
        for category,labels in (('floor',('왼쪽 바닥','중앙 바닥','오른쪽 바닥')),('wall',('왼쪽 벽','정면 벽','오른쪽 벽')),('ceiling',('천장',))):
            for j,label in enumerate(labels,1):
                surfaces.append({'id':f'z{i}-{category}-{j}','label':label,'category':category,'zone':f'zone-{i}', 'material':'oak' if category=='floor' else 'cream', 'tasks':{t:False for t in TASKS}})
    return {'destination':destination,'name':NAMES[DESTINATIONS.index(destination)],'zones':zones,'surfaces':surfaces,'furniture':sorted(KINDS)}

def default_state(destination):
    bp=blueprint(destination)
    return {'version':2,'destination':destination,'surfaces':deepcopy(bp['surfaces']),'furniture':[],'unlockedZones':['zone-1','zone-2','zone-3']}

def check_legacy_access(db,uid,destination):
    journey=journey_public_state(db,int(uid))
    index=DESTINATIONS.index(destination)+1
    if not journey or not journey.get('arrived') or int(journey.get('region',0))!=index:
        raise HTTPException(403,'Destination is not currently unlocked by the journey')


def check_access(db,uid,destination):
    return check_sanctuary_access(
        db, uid, destination, check_legacy_access
    )

def normalize_saved(raw,destination):
    if isinstance(raw,dict) and raw.get('version')==2:
        try:return DecorState.model_validate(raw).model_dump()
        except ValueError:pass
    if destination=='airplane' and isinstance(raw,dict) and 'floor' in raw:
        result=default_state(destination)
        for s in result['surfaces']:
            if s['zone']!='zone-1':continue
            idx=int(s['id'].split('-')[-1])-1
            if s['category']=='floor':
                old=raw.get('floor',{}).get(('front','middle','rear')[idx]);s['material']=old if old in MATERIALS else s['material']
            if s['category']=='wall':
                old=raw.get('walls',{}).get(('left','back','right')[idx]);s['material']=old if old in MATERIALS else s['material']
            if s['material']!=('oak' if s['category']=='floor' else 'cream'):
                s['tasks']={t:True for t in TASKS}
        for f in raw.get('furniture',[]):
            if isinstance(f,dict) and f.get('kind') in KINDS:
                result['furniture'].append({**f,'zone':'zone-1'})
        return DecorState.model_validate(result).model_dump()
    return default_state(destination)

@router.get('/{destination}')
def load(destination:Literal['airplane','station','cruise','barn','lighthouse','hanok','observatory','windmill'],db=Depends(get_supabase),user=Depends(get_current_user)):
    uid=user['user_id'];check_access(db,uid,destination)
    rows=db.table('decor_cabins').select('state').eq('user_id',uid).eq('destination',destination).limit(1).execute().data
    return {'state':normalize_saved(rows[0]['state'] if rows else None,destination),'blueprint':blueprint(destination)}

@router.put('/{destination}')
def save(destination:Literal['airplane','station','cruise','barn','lighthouse','hanok','observatory','windmill'],body:DecorState,db=Depends(get_supabase),user=Depends(get_current_user)):
    uid=user['user_id'];check_access(db,uid,destination)
    if body.destination!=destination:raise HTTPException(422,'Destination mismatch')
    bp=blueprint(destination);allowed={s['id']:s for s in bp['surfaces']}
    if {s.id for s in body.surfaces}!=set(allowed):raise HTTPException(422,'Surface list mismatch')
    if body.unlockedZones!=['zone-1','zone-2','zone-3']:
        raise HTTPException(422,'Zone unlocks require server-side progression')
    for s in body.surfaces:
        spec=allowed[s.id]
        if (s.zone,s.category,s.label)!=(spec['zone'],spec['category'],spec['label']):raise HTTPException(422,'Surface definition mismatch')
        if s.zone not in body.unlockedZones and (s.material!=spec['material'] or any(s.tasks.values())):
            raise HTTPException(422,'Locked zone edited')
        # Ordered restoration: cleaning -> repair -> removal -> primer -> finish
        steps=[s.tasks.get(t,False) for t in TASKS]
        if any(steps[i] and not all(steps[:i]) for i in range(1,len(steps))):raise HTTPException(422,'Restoration steps out of order')
        if s.material!=spec['material'] and not steps[-1]:raise HTTPException(422,'Finish required before material change')
    for f in body.furniture:
        if f.zone not in body.unlockedZones:raise HTTPException(422,'Furniture in locked zone')
    payload={'user_id':uid,'destination':destination,'state':body.model_dump()}
    db.table('decor_cabins').upsert(payload,on_conflict='user_id,destination').execute()
    return {'state':payload['state']}
