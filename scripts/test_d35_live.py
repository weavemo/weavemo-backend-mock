# scripts/test_d35_live.py
import sys
from pathlib import Path
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from db.database import get_supabase
from routers.comments import create_comment
from routers.comments_actions import delete_comment


def main():
    db = get_supabase()
    auth_ids, ids, posts = [], [], []
    run = uuid4().hex[:12]
    def check(label, actual, expected):
        if actual != expected:
            raise AssertionError(f'{label}: expected {expected}, got {actual}')
        print(f'PASS {label}', flush=True)
    def user(i):
        email = f'd35-{run}-{i}@example.com'
        auth = db.auth.admin.create_user({'email': email, 'password': uuid4().hex+'Aa1!', 'email_confirm': True}).user
        auth_ids.append(str(auth.id))
        rows = db.table('users').select('id').eq('auth_uid', str(auth.id)).execute().data
        if not rows:
            rows = db.table('users').insert({'auth_uid':str(auth.id),'email':email,'nickname':f'd35-{run}-{i}'}).execute().data
        uid = rows[0]['id']; ids.append(uid)
        db.table('users').update({'plan':'premium'}).eq('id',uid).execute()
        return uid
    def post(uid):
        p = db.table('posts').insert({'user_id':uid,'title':'D35 temporary test','content':run,'category':'share','visibility':'public','is_anon':False}).execute().data[0]['id']
        posts.append(p); return p
    def comment(uid,p,cheer=False):
        return create_comment(p, {'content':'D35 '+run,'isEncouragement':cheer}, current_user={'user_id':uid,'plan':'premium'},supabase=db)['id']
    def points(uid,key):
        rows=db.table('point_transactions').select('amount').eq('user_id',uid).eq('reward_rule_key',key).execute().data
        return sum(r['amount'] for r in rows)
    def count(p):
        return db.table('posts').select('comments_count').eq('id',p).execute().data[0]['comments_count']
    try:
        a,b,c,d,e=[user(i) for i in range(5)]
        pa,pb,pc,pd,pe=[post(u) for u in (a,b,c,d,e)]
        cs=[comment(a,pb) for _ in range(3)]
        check('normal comment daily cap',points(a,'community_comment'),20)
        check('three comments counted',count(pb),3)
        for _ in range(2):
            delete_comment(cs[0],current_user={'user_id':a},supabase=db)
            check('idempotent deletion count',count(pb),2)
        comment(a,pa,True)
        check('self encouragement no reward',points(a,'encouragement_sent'),0)
        barrier=Barrier(4)
        def simultaneous(_):
            barrier.wait(timeout=20)
            return comment(a,pb,True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(simultaneous,range(4)))
        check('concurrent same pair sender reward',points(a,'encouragement_sent'),5)
        check('concurrent same pair recipient reward',points(b,'encouragement_received'),5)
        check('concurrent comment count',count(pb),6)
        for p in (pc,pd,pe): comment(a,p,True)
        check('four distinct recipients',points(a,'encouragement_sent'),20)
        # A fifth recipient requires another isolated account.
        f=user(5); pf=post(f)
        comment(a,pf,True)
        check('sender daily cap',points(a,'encouragement_sent'),20)
        comment(c,pb,True); comment(d,pb,True)
        check('recipient daily cap',points(b,'encouragement_received'),10)
        check('encouragement excluded from normal reward',points(a,'community_comment'),20)
        print('D35 LIVE CHECKS PASSED',flush=True)
    finally:
        errors=[]
        for p in reversed(posts):
            try:
                db.table('comments').delete().eq('post_id',p).execute()
                db.table('posts').delete().eq('id',p).execute()
            except Exception as exc: errors.append(('post',p,type(exc).__name__))
        for uid in reversed(ids):
            try: db.table('users').delete().eq('id',uid).execute()
            except Exception as exc: errors.append(('user',uid,type(exc).__name__))
        for aid in reversed(auth_ids):
            try:
                db.table('users').delete().eq('auth_uid',aid).execute()
                db.auth.admin.delete_user(aid)
            except Exception as exc: errors.append(('auth',aid,type(exc).__name__))
        for aid in auth_ids:
            try:
                if db.table('users').select('id').eq('auth_uid',aid).execute().data:
                    errors.append(('remaining profile',aid))
            except Exception as exc: errors.append(('verify',aid,type(exc).__name__))
        if errors: raise RuntimeError(f'CLEANUP INCOMPLETE: {errors}')
        print('CLEANUP: profile removal verified; auth delete requests succeeded',flush=True)

if __name__ == '__main__':
    if '--confirm-live' not in sys.argv:
        raise SystemExit('Use --confirm-live to create and remove temporary live DB accounts.')
    main()
