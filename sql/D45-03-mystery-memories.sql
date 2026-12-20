-- sql/D45-03-mystery-memories.sql
-- Apply once after D45-02E-1. No existing photos, rewards, scenes or game assignments are edited.
BEGIN;
LOCK TABLE public.d45_mystery_game_settings IN ACCESS EXCLUSIVE MODE;
LOCK TABLE public.d26_mystery_prompts IN SHARE ROW EXCLUSIVE MODE;
DO $guard$
BEGIN
 IF (SELECT md5(replace(prosrc,E'\r\n',E'\n')) FROM pg_proc
      WHERE oid='public.d45_mystery_play_v1(bigint,integer,text,date,integer,integer,integer)'::regprocedure)
    IS DISTINCT FROM 'f15b1b9f8220da69f49592ec45468090' THEN
  RAISE EXCEPTION 'D45-02E-1 function baseline mismatch';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM public.d45_mystery_game_settings
  WHERE singleton AND enabled AND version=2 AND four_seconds=180 AND five_seconds=240 AND retry_minutes=180) THEN
  RAISE EXCEPTION 'Game settings changed since inventory; review before applying';
 END IF;
 IF (SELECT array_agg(id ORDER BY id) FROM public.d26_mystery_prompts)
      IS DISTINCT FROM ARRAY(SELECT generate_series(1,60))
 OR (SELECT array_agg(title_en ORDER BY id) FROM public.d26_mystery_prompts)
      IS DISTINCT FROM ARRAY['Today, Me','A Favorite Bite','Coffee Pause','A Walk With Me','A Café Moment','What I Wore','Morning Face','Evening Me','In the Sunlight','Rainy Day','My Sky','A Little Flower','Beside a Tree','My Shadow','Through the Window','A Book Near Me','A Song for Today','Hands at Work','A Moment of Rest','A Glass of Water','My Color','Where My Shoes Go','A Small Treat','My Desk Today','A Tidy Corner','Something on the Way','My Favorite Spot','A Hint of a Smile','In My Pocket','A Familiar Scent','Warm Hands','A Little Movement','At My Table','Made by Me','An Everyday Helper','A Companion','A Trace of Family','Thinking of a Friend','Somewhere New','A Local Place','A Pool of Light','Shadows and Shapes','Seasonal Colors','The Beginning','The Closing Scene','Something I Love Doing','An Old Memory','A Small Brave Step','A Quiet Moment','While I Wait','A Little Joy','Something I Care For','Ordinary Beauty','My Footsteps','Changing Sky','One Small Win','Words to Keep','A Choice I Made','A Moment of Thanks','Just As I Am']::text[] THEN
  RAISE EXCEPTION 'Prompt inventory changed; review before applying';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM public.mystery_operating_settings WHERE key='default' AND activity_reward_tokens>0) THEN
  RAISE EXCEPTION 'Missing mystery reward settings';
 END IF;
END;
$guard$;

ALTER TABLE public.d45_mystery_games ADD COLUMN wrong_seconds integer NOT NULL DEFAULT 0
 CHECK(wrong_seconds IN (0,5,10));
ALTER TABLE public.d26_mystery_entries ADD COLUMN is_favorite boolean NOT NULL DEFAULT false;
ALTER TABLE public.d26_mystery_prompts ADD COLUMN album_theme text NOT NULL DEFAULT 'everyday'
 CHECK(album_theme IN ('self','people','nature','everyday','joy','memory'));

UPDATE public.d26_mystery_prompts SET album_theme='self' WHERE id IN (1,4,6,7,8,14,18,22,28,31,32,48,54,56,58,60);
UPDATE public.d26_mystery_prompts SET album_theme='people' WHERE id IN (36,37,38);
UPDATE public.d26_mystery_prompts SET album_theme='nature' WHERE id IN (9,10,11,12,13,15,26,39,41,42,43,53,55);
UPDATE public.d26_mystery_prompts SET album_theme='joy' WHERE id IN (2,3,5,17,19,21,23,27,46,49,51,59);
UPDATE public.d26_mystery_prompts SET album_theme='memory' WHERE id IN (30,47,57);

INSERT INTO public.d26_mystery_prompts(id,album_theme,title_ko,title_en,instruction_ko,instruction_en,reflection_ko,reflection_en,reward_tokens,active,draw_weight) OVERRIDING SYSTEM VALUE
 SELECT v.id,v.album_theme,v.title_ko,v.title_en,v.instruction_ko,v.instruction_en,v.reflection_ko,v.reflection_en,ms.activity_reward_tokens,true,1
 FROM (VALUES
 (61,'people','함께한 식탁','At the Same Table','가족이나 소중한 사람과 함께한 식탁을 찍어보세요. 혼자라면 오늘의 식탁이나 누군가를 떠올리는 자리를 담아도 좋아요.','Capture a meal with family or someone dear. If alone, your own table or a place that reminds you of them is fine.','함께 나누고 싶은 이야기는 무엇인가요?','What story would you like to share?'),
 (62,'people','우리의 한 장','A Photo Together','가족, 친구 또는 소중한 사람과 함께 사진을 남겨보세요. 함께하지 못한다면 그 사람을 떠올리는 물건을 찍어도 좋아요.','Take a photo with family, a friend, or someone dear. If apart, photograph something that reminds you of them.','이 사람과 기억하고 싶은 순간은?','What moment with this person would you like to remember?'),
 (63,'people','나란히 걷는 길','Side by Side','누군가와 나란히 걷는 모습이나 두 사람의 발걸음을 담아보세요. 혼자라면 함께 걷고 싶은 길을 찍어보세요.','Capture a walk together or two sets of footsteps. If alone, photograph a path you would like to share.','누구와 어떤 길을 걷고 싶나요?','Who would you like to walk with, and where?'),
 (64,'people','우리만의 웃음','Our Shared Smile','친구나 가족과 웃었던 순간을 함께 담아보세요. 혼자라면 즐거운 대화를 떠올리는 물건도 괜찮아요.','Capture a shared smile with a friend or family member. If alone, an object recalling a joyful conversation is fine.','오늘 기억하고 싶은 웃음은?','Which smile would you like to remember today?'),
 (65,'people','함께하는 일상','Ordinary Together','소중한 사람이나 반려동물과 보내는 평범한 순간을 찍어보세요. 혼자라면 나에게 편안함을 주는 것과 함께 찍어보세요.','Photograph an ordinary moment with someone dear or a pet. If alone, include something that brings you comfort.','평범한 순간이 특별해진 이유는?','What made this ordinary moment special?'),
 (66,'self','오늘의 나와 하늘','Me Beneath the Sky','오늘의 하늘과 함께 내 모습을 남겨보세요. 얼굴 대신 손, 뒷모습이나 그림자도 좋아요.','Capture yourself beneath today’s sky. A hand, silhouette, or shadow is welcome instead of your face.','오늘의 하늘에게 어떤 말을 하고 싶나요?','What would you say to today’s sky?'),
 (67,'self','거울 속의 작은 변화','A Little Change','거울 속의 나 또는 오늘 달라진 옷차림이나 작은 소지품을 담아보세요.','Capture yourself in a mirror, or a detail of an outfit or object that has changed today.','요즘 나에게 어떤 변화가 있나요?','What has been changing for you lately?'),
 (68,'self','나와 소중한 물건','Me and My Keepsake','나에게 의미 있는 물건과 함께 사진을 찍어보세요. 손과 물건만 담아도 좋아요.','Take a photo with an object that means something to you. Your hand and the object are enough.','이 물건에 담긴 이야기는?','What story does this object hold?'),
 (69,'nature','계절과 나','Me in This Season','계절을 느낄 수 있는 풍경과 내 모습을 함께 남겨보세요. 풍경이나 손만 찍어도 좋아요.','Photograph yourself in a scene that captures the season. A landscape or your hand is fine too.','이번 계절에 기억하고 싶은 것은?','What would you like to remember about this season?'),
 (70,'joy','오늘의 작은 축하','A Small Celebration','혼자 또는 누군가와 오늘의 작은 성취를 축하하는 장면을 담아보세요.','Capture a small celebration of something you did today, alone or with someone else.','무엇을 축하하고 싶나요?','What would you like to celebrate?'),
 (71,'memory','다시 보고 싶은 장면','A Moment to Revisit','훗날 다시 보고 싶은 오늘의 모습이나 장소를 사진에 남겨보세요.','Photograph a moment or place from today that you would like to revisit someday.','미래의 나에게 남기고 싶은 말은?','What would you like to tell your future self?'),
 (72,'people','멀리 있어도 가까이','Close From Afar','멀리 있는 소중한 사람을 생각하며 내 모습이나 함께한 기억의 물건을 찍어보세요.','Thinking of someone dear who is far away, photograph yourself or an object from a shared memory.','오늘 누구에게 마음을 전하고 싶나요?','Whom would you like to send a thought to today?'),
 (73,'self','엉뚱한 표정','A Silly Face','오늘 가장 엉뚱하고 재미있는 표정으로 셀피를 찍어보세요. 얼굴 대신 손으로 표정을 그려도 좋아요.','Take a selfie with your silliest expression. You can make a face with your hands instead.','이 표정에 어떤 제목을 붙이고 싶나요?','What title would you give this expression?'),
 (74,'self','소품과 한 컷','A Prop and a Pose','모자, 안경, 컵처럼 주변 소품 하나와 재미있는 포즈로 셀피를 찍어보세요. 손과 소품만 담아도 좋아요.','Take a playful selfie with a nearby prop, such as a hat, glasses or mug. Just your hands and the prop are fine.','오늘의 나를 어떤 모습으로 기억하고 싶나요?','How would you like to remember yourself today?'),
 (75,'people','우리의 똑같은 포즈','Matching Poses','가족이나 친구와 같은 포즈를 취하며 사진을 찍어보세요. 혼자라면 물건이나 그림의 포즈를 따라 해도 좋아요.','Take a photo striking the same pose as family or a friend. If alone, imitate an object or a picture.','함께 웃게 된 이유는 무엇인가요?','What made you laugh together?'),
 (76,'self','영화 속 주인공','The Main Character','오늘의 일상을 영화의 한 장면처럼 연출하고 내 모습을 담아보세요. 실루엣이나 손만 찍어도 좋아요.','Stage an everyday scene like a movie still and include yourself. A silhouette or hand is welcome.','오늘의 영화 제목은 무엇인가요?','What would you name today’s movie?'),
 (77,'people','함께 만든 웃긴 장면','A Funny Scene Together','소중한 사람과 재미있는 얼굴이나 손동작을 만들어 사진을 찍어보세요. 혼자라면 나만의 재치 있는 포즈를 만들어보세요.','Make a funny face or gesture together with someone dear. If alone, invent a witty pose of your own.','이 사진을 다시 보면 무엇이 떠오를까요?','What will this photo remind you of later?'),
 (78,'joy','오늘의 기분을 포즈로','Mood in a Pose','기쁜 날이든 다른 기분이든 오늘의 마음을 재미있는 표정이나 포즈로 셀피에 담아보세요. 얼굴 대신 손짓도 좋아요.','Whether cheerful or not, capture your mood with a playful expression or pose. A hand gesture works too.','이 포즈가 오늘의 마음을 어떻게 표현하나요?','How does this pose express your mood today?')
 ) AS v(id,album_theme,title_ko,title_en,instruction_ko,instruction_en,reflection_ko,reflection_en)
 CROSS JOIN public.mystery_operating_settings ms WHERE ms.key='default';

-- If id is backed by a sequence, move it forward, never backward.
DO $seq$
DECLARE seq regclass; last_id bigint;
BEGIN
 seq:=pg_get_serial_sequence('public.d26_mystery_prompts','id')::regclass;
 IF seq IS NOT NULL THEN
  EXECUTE format('SELECT last_value FROM %s',seq) INTO last_id;
  EXECUTE format('ALTER SEQUENCE %s RESTART WITH %s',seq,greatest(last_id+1,79));
 END IF;
END;
$seq$;

-- Existing settings stay enabled and retain the three-hour retry rule.
-- Existing rows retain their original timer and zero penalty.
UPDATE public.d45_mystery_game_settings SET four_seconds=90,five_seconds=120,
 version=version+1,updated_at=clock_timestamp() WHERE singleton;

CREATE FUNCTION public.d45_mystery_play_v2(
 p_user_id bigint,p_tz_offset_min integer,p_action text,
 p_local_date date DEFAULT NULL,p_attempt integer DEFAULT NULL,p_x integer DEFAULT NULL,p_y integer DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE a jsonb; cfg public.d45_mystery_game_settings%ROWTYPE;
 g public.d45_mystery_games%ROWTYPE; s public.d45_mystery_scenes%ROWTYPE;
 v_entry bigint; v_date date; v_slot integer; v_now timestamptz; v_hit text;
 v_targets jsonb; v_seconds integer; v_penalty integer:=0;
BEGIN
 IF p_user_id IS NULL OR p_user_id<=0 OR p_tz_offset_min IS NULL OR p_tz_offset_min NOT BETWEEN -840 AND 840
 OR p_action IS NULL OR p_action NOT IN ('status','start','find') THEN RAISE EXCEPTION 'Invalid game request'; END IF;
 IF p_action='find' THEN
  IF p_local_date IS NULL OR p_attempt IS NULL OR p_attempt<=0 OR p_x IS NULL OR p_x NOT BETWEEN 0 AND 10000 OR p_y IS NULL OR p_y NOT BETWEEN 0 AND 10000 THEN RAISE EXCEPTION 'Invalid guess'; END IF;
 ELSIF p_attempt IS NOT NULL OR p_x IS NOT NULL OR p_y IS NOT NULL OR (p_action='start' AND p_local_date IS NULL) OR (p_action='status' AND p_local_date IS NOT NULL) THEN RAISE EXCEPTION 'Unexpected game fields'; END IF;
 -- Lock order: existing D26 user row, then settings, then game row.
 a:=public.d26_assign_today(p_user_id,p_tz_offset_min);
 SELECT * INTO STRICT cfg FROM public.d45_mystery_game_settings WHERE singleton FOR SHARE;
 v_now:=clock_timestamp();
 IF NOT cfg.enabled THEN RETURN jsonb_build_object('ok',true,'enabled',false,'phase','legacy','server_now',v_now,'mission',a); END IF;
 IF a->'completed'='true'::jsonb THEN RETURN jsonb_build_object('ok',true,'enabled',true,'phase','completed','server_now',v_now,'mission',a); END IF;
 IF (SELECT count(*) FROM public.d45_mystery_scenes)<>30 THEN RAISE EXCEPTION 'Scene bank incomplete'; END IF;
 v_entry:=(a->>'id')::bigint; v_date:=(a->>'local_date')::date;
 -- Fixed slot cycle: any 30 consecutive dates use 30 different scenes.
 v_slot:=mod(mod(v_date-DATE '2026-01-01',30)+30,30)+1;
 SELECT * INTO STRICT s FROM public.d45_mystery_scenes WHERE slot=v_slot;
 v_seconds:=CASE jsonb_array_length(s.targets) WHEN 4 THEN cfg.four_seconds ELSE cfg.five_seconds END;
 INSERT INTO public.d45_mystery_games(entry_id,scene_slot,seconds,retry_minutes,wrong_seconds)
 VALUES(v_entry,v_slot,v_seconds,cfg.retry_minutes,CASE jsonb_array_length(s.targets) WHEN 4 THEN 5 ELSE 10 END) ON CONFLICT(entry_id) DO NOTHING;
 SELECT * INTO STRICT g FROM public.d45_mystery_games WHERE entry_id=v_entry FOR UPDATE;
 SELECT * INTO STRICT s FROM public.d45_mystery_scenes WHERE slot=g.scene_slot;
 v_now:=clock_timestamp();
 IF g.phase='active' AND v_now>=g.deadline THEN
  UPDATE public.d45_mystery_games SET phase='failed',retry_at=g.deadline+make_interval(mins=>g.retry_minutes)
  WHERE entry_id=v_entry RETURNING * INTO g;
 END IF;
 IF p_action='start' AND p_local_date=v_date AND (g.phase='ready' OR (g.phase='failed' AND v_now>=g.retry_at)) THEN
  UPDATE public.d45_mystery_games SET phase='active',attempt=attempt+1,
    found='{}',deadline=v_now+make_interval(secs=>seconds),retry_at=NULL,last_guess_at=NULL,solved_at=NULL
  WHERE entry_id=v_entry RETURNING * INTO g;
 ELSIF p_action='find' AND p_local_date=v_date AND g.phase='active' AND g.attempt=p_attempt THEN
  IF g.last_guess_at IS NULL OR v_now>=g.last_guess_at+interval '180 milliseconds' THEN
   SELECT t->>'id' INTO v_hit FROM jsonb_array_elements(s.targets) AS e(t)
   WHERE p_x BETWEEN (t->>'x1')::integer AND (t->>'x2')::integer
    AND p_y BETWEEN (t->>'y1')::integer AND (t->>'y2')::integer
   LIMIT 1;
   -- The whole target rectangle is a safe hit, even if previously found.
   IF v_hit IS NULL THEN
    v_penalty:=g.wrong_seconds;
    UPDATE public.d45_mystery_games SET last_guess_at=v_now,
     deadline=greatest(v_now,g.deadline-make_interval(secs=>v_penalty))
    WHERE entry_id=v_entry RETURNING * INTO g;
   ELSIF NOT (v_hit=ANY(g.found)) THEN
    UPDATE public.d45_mystery_games SET last_guess_at=v_now,
     found=array_append(d45_mystery_games.found,v_hit)
    WHERE entry_id=v_entry RETURNING * INTO g;
   ELSE
    UPDATE public.d45_mystery_games SET last_guess_at=v_now
    WHERE entry_id=v_entry RETURNING * INTO g;
   END IF;
   IF g.deadline<=v_now THEN
    UPDATE public.d45_mystery_games SET phase='failed',
     retry_at=g.deadline+make_interval(mins=>g.retry_minutes)
    WHERE entry_id=v_entry RETURNING * INTO g;
   ELSIF cardinality(g.found)=jsonb_array_length(s.targets) THEN
    UPDATE public.d45_mystery_games SET phase='solved',solved_at=v_now
    WHERE entry_id=v_entry RETURNING * INTO g;
   END IF;
  END IF;
 END IF;
 SELECT jsonb_agg(jsonb_build_object('id',t->>'id','ko',t->>'ko','en',t->>'en') ORDER BY ord)
 INTO v_targets FROM jsonb_array_elements(s.targets) WITH ORDINALITY AS e(t,ord);
 IF g.phase='solved' THEN
  SELECT jsonb_build_object('id',e.id,'local_date',e.local_date,'title_ko',p.title_ko,'title_en',p.title_en,
   'instruction_ko',p.instruction_ko,'instruction_en',p.instruction_en,'reflection_ko',p.reflection_ko,
   'reflection_en',p.reflection_en,'reward_tokens',e.assigned_reward_tokens,'completed',e.completed_at IS NOT NULL,'has_photo',e.storage_path IS NOT NULL)
  INTO STRICT a FROM public.d26_mystery_entries e JOIN public.d26_mystery_prompts p ON p.id=e.prompt_id
  WHERE e.id=v_entry AND e.user_id=p_user_id;
 ELSE a:=NULL; END IF;
 RETURN jsonb_build_object('ok',true,'enabled',true,'phase',g.phase,'server_now',v_now,
 'local_date',v_date,'attempt',g.attempt,'seconds',g.seconds,'retry_minutes',g.retry_minutes,
 'deadline',g.deadline,'retry_at',g.retry_at,'image_path',CASE WHEN g.phase='active' THEN s.image_path ELSE NULL END,
 'targets',v_targets,'found',to_jsonb(g.found),'mission',a,
 'wrong_seconds',g.wrong_seconds,'penalty_applied',v_penalty);
END; $$;

REVOKE ALL ON FUNCTION public.d45_mystery_play_v2(bigint,integer,text,date,integer,integer,integer)
 FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.d45_mystery_play_v2(bigint,integer,text,date,integer,integer,integer)
 TO service_role;

-- Older deployed servers keep their exact v1 response contract.
CREATE OR REPLACE FUNCTION public.d45_mystery_play_v1(
 p_user_id bigint,p_tz_offset_min integer,p_action text,
 p_local_date date DEFAULT NULL,p_attempt integer DEFAULT NULL,p_x integer DEFAULT NULL,p_y integer DEFAULT NULL
) RETURNS jsonb LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,public AS $v1$
 SELECT public.d45_mystery_play_v2(p_user_id,p_tz_offset_min,p_action,p_local_date,p_attempt,p_x,p_y)
   - 'wrong_seconds' - 'penalty_applied'
$v1$;
-- CREATE OR REPLACE preserves the restricted v1 RPC grants and existing triggers.
-- Test both difficulties in a subtransaction. Test state is always rolled back.
-- Account 4 was the designated D45-02E test account. Nothing is paid or uploaded here.
DO $test$
DECLARE
 v_user bigint:=4; v_entry bigint; v_date date; a jsonb; r jsonb; before_at timestamptz;
 n integer; slot_no integer; penalty integer; t jsonb; x integer; y integer; target_id text;
BEGIN
 IF NOT EXISTS(SELECT 1 FROM public.users WHERE id=v_user) THEN
  RAISE EXCEPTION 'D45 test account 4 missing';
 END IF;
 IF (SELECT count(*) FROM public.d26_mystery_prompts)<>78 OR
    (SELECT count(*) FROM public.d26_mystery_prompts WHERE id BETWEEN 61 AND 78 AND active)<>18 THEN
  RAISE EXCEPTION 'Prompt bank incomplete';
 END IF;
 IF has_function_privilege('anon','public.d45_mystery_play_v2(bigint,integer,text,date,integer,integer,integer)','EXECUTE')
 OR has_function_privilege('authenticated','public.d45_mystery_play_v2(bigint,integer,text,date,integer,integer,integer)','EXECUTE')
 OR NOT has_function_privilege('service_role','public.d45_mystery_play_v2(bigint,integer,text,date,integer,integer,integer)','EXECUTE') THEN
  RAISE EXCEPTION 'Mystery RPC grants mismatch';
 END IF;
 BEGIN
  a:=public.d26_assign_today(v_user,0);
  v_entry:=(a->>'id')::bigint; v_date:=(a->>'local_date')::date;
  -- Temporary fixture only; existing account content is restored by the subtransaction.
  UPDATE public.d26_mystery_entries SET completed_at=NULL,token_transaction_id=NULL,storage_path=NULL
   WHERE id=v_entry AND user_id=v_user;
  DELETE FROM public.d45_mystery_games WHERE entry_id=v_entry;
  r:=public.d45_mystery_play_v2(v_user,0,'status');
  n:=jsonb_array_length(r->'targets');
  IF r->>'phase' IS DISTINCT FROM 'ready' OR n NOT IN (4,5) OR
   (r->>'seconds')::integer IS DISTINCT FROM (CASE WHEN n=4 THEN 90 ELSE 120 END)
   OR (r->>'wrong_seconds')::integer IS DISTINCT FROM (CASE WHEN n=4 THEN 5 ELSE 10 END) THEN
   RAISE EXCEPTION 'New game does not use the new settings';
  END IF;
  FOR n IN 4..5 LOOP
   slot_no:=n-3; penalty:=CASE WHEN n=4 THEN 5 ELSE 10 END;
   UPDATE public.d45_mystery_games SET scene_slot=slot_no,seconds=CASE WHEN n=4 THEN 90 ELSE 120 END,
    wrong_seconds=penalty,attempt=0,phase='ready',found='{}',deadline=NULL,retry_at=NULL,last_guess_at=NULL,solved_at=NULL
    WHERE entry_id=v_entry;
   r:=public.d45_mystery_play_v2(v_user,0,'start',v_date);
   IF r->>'phase' IS DISTINCT FROM 'active' THEN RAISE EXCEPTION 'Start failed'; END IF;
   before_at:=(r->>'deadline')::timestamptz;
   -- (0,0) is outside every registered target rectangle.
   r:=public.d45_mystery_play_v2(v_user,0,'find',v_date,1,0,0);
   IF (r->>'penalty_applied')::integer IS DISTINCT FROM penalty
    OR (r->>'deadline')::timestamptz IS DISTINCT FROM before_at-make_interval(secs=>penalty)
    OR jsonb_array_length(r->'found') IS DISTINCT FROM 0 THEN
    RAISE EXCEPTION 'Incorrect wrong-tap deduction';
   END IF;
   before_at:=(r->>'deadline')::timestamptz;
   r:=public.d45_mystery_play_v2(v_user,0,'status');
   IF (r->>'deadline')::timestamptz IS DISTINCT FROM before_at OR
      (r->>'penalty_applied')::integer IS DISTINCT FROM 0 THEN
    RAISE EXCEPTION 'Refresh must not restart or deduct time';
   END IF;
   SELECT targets->0 INTO STRICT t FROM public.d45_mystery_scenes WHERE slot=slot_no;
   x:=((t->>'x1')::integer+(t->>'x2')::integer)/2;
   y:=((t->>'y1')::integer+(t->>'y2')::integer)/2;
   target_id:=t->>'id';
   UPDATE public.d45_mystery_games SET last_guess_at=clock_timestamp()-interval '1 second' WHERE entry_id=v_entry;
   r:=public.d45_mystery_play_v2(v_user,0,'find',v_date,1,x,y);
   IF NOT coalesce((r->'found') ? target_id,false) OR
    (r->>'penalty_applied')::integer IS DISTINCT FROM 0 OR
    (r->>'deadline')::timestamptz IS DISTINCT FROM before_at THEN
    RAISE EXCEPTION 'Correct find deducted time';
   END IF;
   UPDATE public.d45_mystery_games SET last_guess_at=clock_timestamp()-interval '1 second' WHERE entry_id=v_entry;
   r:=public.d45_mystery_play_v2(v_user,0,'find',v_date,1,x,y);
   IF jsonb_array_length(r->'found') IS DISTINCT FROM 1 OR
     (r->>'penalty_applied')::integer IS DISTINCT FROM 0 OR
     (r->>'deadline')::timestamptz IS DISTINCT FROM before_at THEN
    RAISE EXCEPTION 'Already-found object deducted time';
   END IF;
   -- A stale attempt cannot consume time, even on a wrong coordinate.
   r:=public.d45_mystery_play_v2(v_user,0,'find',v_date,2,0,0);
   IF (r->>'deadline')::timestamptz IS DISTINCT FROM before_at THEN
    RAISE EXCEPTION 'Stale attempt changed deadline';
   END IF;
   UPDATE public.d45_mystery_games SET deadline=clock_timestamp()+interval '2 seconds',
    last_guess_at=clock_timestamp()-interval '1 second' WHERE entry_id=v_entry;
   r:=public.d45_mystery_play_v2(v_user,0,'find',v_date,1,0,0);
   IF r->>'phase' IS DISTINCT FROM 'failed' OR (r->>'retry_at')::timestamptz
    IS DISTINCT FROM (r->>'deadline')::timestamptz+interval '180 minutes' THEN
    RAISE EXCEPTION 'Penalty did not expire and lock attempt';
   END IF;
   r:=public.d45_mystery_play_v2(v_user,0,'start',v_date);
   IF r->>'phase' IS DISTINCT FROM 'failed' THEN RAISE EXCEPTION 'Retry bypassed'; END IF;
   UPDATE public.d45_mystery_games SET deadline=clock_timestamp()-interval '181 minutes',
    retry_at=clock_timestamp()-interval '1 minute' WHERE entry_id=v_entry;
   r:=public.d45_mystery_play_v2(v_user,0,'start',v_date);
   IF r->>'phase' IS DISTINCT FROM 'active' OR (r->>'attempt')::integer IS DISTINCT FROM 2
    OR jsonb_array_length(r->'found') IS DISTINCT FROM 0
    OR r->>'image_path' IS DISTINCT FROM '/mystery-scenes/garden-'||lpad(slot_no::text,3,'0')||'.webp'
    THEN RAISE EXCEPTION 'Retry did not preserve scene and reset attempt'; END IF;
   r:=public.d45_mystery_play_v1(v_user,0,'status');
   IF r ? 'wrong_seconds' OR r ? 'penalty_applied' THEN RAISE EXCEPTION 'Legacy contract changed'; END IF;
  END LOOP;
  RAISE SQLSTATE 'ZX450' USING MESSAGE='Verified; roll back temporary test fixture';
 EXCEPTION WHEN SQLSTATE 'ZX450' THEN NULL;
 END;
END;
$test$;

NOTIFY pgrst, 'reload schema';
COMMIT;
SELECT 'D45-03 PASS' AS final_status, enabled,four_seconds,five_seconds,retry_minutes,version,
 (SELECT count(*) FROM public.d26_mystery_prompts) AS prompts
 FROM public.d45_mystery_game_settings WHERE singleton;
