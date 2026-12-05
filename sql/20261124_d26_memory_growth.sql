-- sql/20261124_d26_memory_growth.sql
-- Apply AFTER 20261124_daily_mystery_d26.sql. Safe to re-run.
ALTER TABLE public.d26_mystery_prompts
 ADD COLUMN IF NOT EXISTS reflection_ko text,
 ADD COLUMN IF NOT EXISTS reflection_en text;
ALTER TABLE public.d26_mystery_entries
 ADD COLUMN IF NOT EXISTS reflection_note text;
ALTER TABLE public.d26_mystery_entries
 DROP CONSTRAINT IF EXISTS d26_reflection_note_length;
ALTER TABLE public.d26_mystery_entries
 ADD CONSTRAINT d26_reflection_note_length CHECK (char_length(reflection_note) <= 500);

-- All 60 prompts are individually authored. Existing assignment IDs stay unchanged.
WITH content(id,title_ko,title_en,instruction_ko,instruction_en,reflection_ko,reflection_en) AS (
 VALUES
(1,'오늘의 나','Today, Me','오늘의 나를 셀피로 남겨보세요. 얼굴이 부담스럽다면 손이나 그림자도 좋아요.','Take a selfie today. Your hand or shadow is fine too.','지금 나에게 필요한 것은 무엇일까요?','What do I need today?'),
(2,'좋아하는 음식','A Favorite Bite','오늘 먹는 음식과 함께 사진을 남겨보세요.','Photograph yourself with a meal you enjoy.','오늘 나를 돌봐준 작은 것은 무엇인가요?','What small thing nourished me today?'),
(3,'커피 한 잔의 여유','Coffee Pause','커피나 좋아하는 음료를 마시는 순간을 담아보세요.','Capture yourself enjoying coffee or another favorite drink.','오늘 잠시 쉬어갈 수 있었나요?','Did I find a moment to pause today?'),
(4,'산책하는 나','A Walk With Me','걷는 나의 모습이나 발걸음을 사진으로 남겨보세요.','Photograph yourself walking, or just your footsteps.','걷는 동안 어떤 생각이 떠올랐나요?','What came to mind while walking?'),
(5,'카페의 한 순간','A Café Moment','카페에 있다면 나와 그 공간을, 아니라면 집의 아늑한 자리를 담아보세요.','Capture yourself at a café, or a cozy spot at home.','나에게 편안한 공간은 어디인가요?','Where do I feel at ease?'),
(6,'오늘의 옷차림','What I Wore','오늘의 옷차림을 거울이나 부분 사진으로 기록해보세요.','Record your outfit in a mirror or a detail photo.','오늘 나는 어떤 모습으로 하루를 시작했나요?','How did I show up today?'),
(7,'아침의 표정','Morning Face','아침의 나를 셀피로 남겨보세요. 늦게 일어났어도 괜찮아요.','Take a morning selfie, even if you woke up late.','오늘 아침 나의 기분은 어땠나요?','How did I feel this morning?'),
(8,'저녁의 나','Evening Me','하루를 마무리하는 내 모습을 사진에 담아보세요.','Capture yourself as the day winds down.','오늘 하루에서 기억하고 싶은 것은?','What do I want to remember from today?'),
(9,'햇살 아래','In the Sunlight','햇살이 닿는 나 또는 주변의 한 부분을 찍어보세요.','Photograph yourself or something nearby in sunlight.','오늘 내 마음을 밝힌 것은 무엇인가요?','What brightened my day?'),
(10,'비 오는 날','Rainy Day','비가 오면 빗방울을, 오지 않으면 물의 반짝임을 담아보세요.','Capture raindrops, or the shimmer of water if it is dry.','오늘의 날씨는 내 마음과 닮았나요?','Did the weather match my mood?'),
(11,'내가 보는 하늘','My Sky','오늘 올려다본 하늘을 담아보세요.','Photograph the sky you looked up at today.','언제 마지막으로 하늘을 올려다봤나요?','When did I last look up?'),
(12,'작은 꽃','A Little Flower','눈에 띄는 꽃 한 송이나 식물의 색을 기록해보세요.','Record a flower or a colorful plant.','작은 아름다움을 놓치지 않았나요?','What small beauty did I notice?'),
(13,'나무와 함께','Beside a Tree','나무 곁에 서거나 나무를 바라보는 순간을 남겨보세요.','Photograph a moment beside a tree or looking at one.','나는 어디에서 안정감을 느끼나요?','Where do I feel grounded?'),
(14,'나의 그림자','My Shadow','바닥이나 벽에 비친 내 그림자를 담아보세요.','Capture your shadow on a wall or the ground.','보이지 않아도 내 곁에 있는 것은?','What stays with me even when unseen?'),
(15,'창밖 풍경','Through the Window','오늘 바라본 창밖 풍경을 기록해보세요.','Photograph a view through a window.','잠시 멈춰 바라본 것은 무엇인가요?','What did I pause to look at?'),
(16,'좋아하는 책','A Book Near Me','책 한 권과 함께 나의 시간을 사진으로 남겨보세요.','Photograph a book that is part of your day.','요즘 어떤 이야기가 나를 끌어당기나요?','What story draws me in lately?'),
(17,'나의 음악','A Song for Today','오늘 듣는 음악과 연결된 장면을 찍어보세요.','Photograph a moment connected to music you heard today.','오늘의 기분을 닮은 노래는?','What song matches my mood?'),
(18,'일하는 손','Hands at Work','무언가를 하는 내 손을 찍어보세요.','Photograph your hands doing something.','오늘 나는 무엇을 해냈나요?','What did I accomplish today?'),
(19,'쉬는 시간','A Moment of Rest','잠깐 쉬는 나의 자리나 모습을 기록해보세요.','Capture yourself or your space during a break.','쉬는 것을 스스로 허락했나요?','Did I allow myself to rest?'),
(20,'물 한 잔','A Glass of Water','물을 마시는 순간이나 물컵을 사진으로 남겨보세요.','Capture a glass of water or yourself drinking it.','오늘 몸을 어떻게 돌봤나요?','How did I care for my body today?'),
(21,'내가 좋아하는 색','My Color','오늘 눈에 들어온 좋아하는 색을 담아보세요.','Photograph a color you love today.','이 색이 나에게 주는 느낌은?','How does this color make me feel?'),
(22,'편안한 신발','Where My Shoes Go','오늘 신고 나간 신발이나 발걸음을 기록해보세요.','Photograph your shoes or where they took you.','오늘 나는 어디까지 걸어왔나요?','How far did I come today?'),
(23,'작은 간식','A Small Treat','나를 위한 작은 간식과 함께 사진을 남겨보세요.','Photograph a little treat you enjoyed.','오늘 나에게 준 작은 선물은?','What small gift did I give myself?'),
(24,'내 책상','My Desk Today','오늘의 책상이나 작업 공간을 찍어보세요.','Photograph your desk or workspace today.','이 공간에서 나는 무엇을 만들고 있나요?','What am I creating here?'),
(25,'정리한 공간','A Tidy Corner','조금 정리한 자리나 소중한 구석을 남겨보세요.','Capture a corner you tidied or cherish.','작은 변화가 내게 준 기분은?','How did a small change feel?'),
(26,'길 위의 발견','Something on the Way','이동 중 발견한 작은 장면을 담아보세요.','Capture something you noticed along your route.','평소 놓쳤던 것은 무엇인가요?','What did I usually overlook?'),
(27,'나만의 자리','My Favorite Spot','집이나 밖에서 좋아하는 자리를 사진에 담아보세요.','Photograph a spot you like, indoors or out.','왜 이 자리가 나에게 특별할까요?','Why is this place special to me?'),
(28,'웃음의 흔적','A Hint of a Smile','미소 짓는 나 또는 미소를 만든 것을 담아보세요.','Capture your smile or something that made you smile.','오늘 웃을 수 있었던 순간은?','What made me smile today?'),
(29,'오늘의 소지품','In My Pocket','오늘 자주 사용한 물건 하나를 사진으로 남겨보세요.','Photograph an object you used often today.','이 물건은 내 하루를 어떻게 도왔나요?','How did this object help me today?'),
(30,'좋아하는 향기','A Familiar Scent','좋아하는 향기를 떠올리게 하는 물건을 찍어보세요.','Photograph something that reminds you of a scent you love.','어떤 기억이 떠올랐나요?','What memory came back?'),
(31,'따뜻한 손','Warm Hands','따뜻함을 느끼는 손이나 장갑을 사진에 담아보세요.','Capture your hands, gloves, or something warm.','오늘 내게 따뜻했던 것은?','What felt warm today?'),
(32,'가벼운 운동','A Little Movement','몸을 움직인 순간이나 운동화를 담아보세요.','Capture a moment of movement or your exercise shoes.','움직이고 나니 기분이 달라졌나요?','Did moving change how I felt?'),
(33,'오늘의 식탁','At My Table','오늘의 식탁을 사진으로 남겨보세요.','Photograph your table at mealtime.','이 식사를 가능하게 한 것은 무엇일까요?','What made this meal possible?'),
(34,'내가 만든 것','Made by Me','직접 만들거나 손본 무언가를 기록해보세요.','Photograph something you made or fixed.','나는 무엇을 만들어낼 수 있나요?','What can I create?'),
(35,'고마운 물건','An Everyday Helper','오늘 나를 도와준 물건을 찍어보세요.','Photograph an object that helped you today.','당연하게 여긴 편리함은 무엇인가요?','What convenience do I take for granted?'),
(36,'반려동물 또는 친구','A Companion','반려동물, 친구 또는 함께한 물건을 담아보세요.','Capture a pet, a friend, or an object that kept you company.','오늘 누구와 연결되어 있다고 느꼈나요?','Who or what made me feel connected?'),
(37,'가족의 흔적','A Trace of Family','가족을 떠올리게 하는 물건이나 공간을 담아보세요.','Photograph something that reminds you of family.','떠오르는 따뜻한 기억은?','What warm memory comes to mind?'),
(38,'친구 생각','Thinking of a Friend','친구를 떠올리게 하는 장소나 물건을 찍어보세요.','Capture something that reminds you of a friend.','누구에게 안부를 전하고 싶나요?','Who would I like to check in on?'),
(39,'새로운 장소','Somewhere New','처음 가본 곳이나 새롭게 본 익숙한 곳을 담아보세요.','Capture somewhere new or see a familiar place anew.','새롭게 발견한 것은 무엇인가요?','What did I discover?'),
(40,'가게 앞에서','A Local Place','동네 가게나 자주 가는 장소의 한 장면을 찍어보세요.','Photograph a local shop or familiar place.','이 동네에서 내가 좋아하는 것은?','What do I love about my neighborhood?'),
(41,'오늘의 빛','A Pool of Light','실내외에서 마음에 든 빛의 모양을 담아보세요.','Capture a patch of light you liked.','이 빛이 머문 순간은 어땠나요?','What was this moment like?'),
(42,'작은 그림자','Shadows and Shapes','흥미로운 그림자나 모양을 사진으로 남겨보세요.','Photograph an interesting shadow or shape.','다르게 바라보니 무엇이 보이나요?','What appears when I look differently?'),
(43,'계절의 색','Seasonal Colors','지금 계절을 느끼게 하는 색을 담아보세요.','Capture a color that feels like this season.','지금의 계절은 나에게 어떤 의미인가요?','What does this season mean to me?'),
(44,'하루의 시작','The Beginning','오늘 하루가 시작되는 장면을 남겨보세요.','Photograph a scene that marks the start of your day.','오늘 바라는 작은 일은 무엇인가요?','What small thing do I hope for today?'),
(45,'하루의 끝','The Closing Scene','오늘의 마지막 풍경을 담아보세요.','Capture a scene from the end of your day.','오늘 잘 견뎌낸 것은 무엇인가요?','What did I make it through today?'),
(46,'나의 취미','Something I Love Doing','좋아하는 취미와 관련된 순간을 사진에 담아보세요.','Photograph a moment connected to a hobby.','이 활동이 나에게 주는 것은?','What does this activity give me?'),
(47,'소중한 기억','An Old Memory','오래 간직한 물건이나 사진을 다시 찍어보세요.','Photograph a keepsake or an old photo.','그때의 나에게 해주고 싶은 말은?','What would I tell my past self?'),
(48,'오늘의 작은 용기','A Small Brave Step','오늘 시도한 작은 일의 흔적을 남겨보세요.','Capture a trace of something you tried today.','내가 용기를 낸 순간은?','When was I brave today?'),
(49,'고요한 순간','A Quiet Moment','조용함을 느끼는 장소나 순간을 담아보세요.','Capture a moment or place that feels quiet.','고요함 속에서 무엇이 들리나요?','What do I notice in the quiet?'),
(50,'기다리는 시간','While I Wait','무언가를 기다리는 동안 본 풍경을 담아보세요.','Capture a view while waiting for something.','기다림 속에서도 발견한 것은?','What did I notice while waiting?'),
(51,'나를 웃게 한 것','A Little Joy','오늘 조금이라도 즐거웠던 것을 담아보세요.','Photograph something that brought a little joy.','작은 즐거움이 있었나요?','Was there a little joy today?'),
(52,'내가 돌보는 것','Something I Care For','돌보는 식물, 물건 또는 공간을 사진에 담아보세요.','Photograph a plant, object, or space you care for.','돌봄은 나에게 어떤 의미인가요?','What does caring mean to me?'),
(53,'평범한 풍경','Ordinary Beauty','매일 보던 평범한 풍경을 새롭게 찍어보세요.','Photograph an ordinary scene in a new way.','익숙해서 놓친 아름다움은?','What beauty had become invisible?'),
(54,'오늘의 발자국','My Footsteps','발이 닿은 장소나 신발을 기록해보세요.','Record a place your feet touched or your shoes.','오늘 나는 어떤 길을 선택했나요?','What path did I choose today?'),
(55,'하늘의 변화','Changing Sky','시간에 따라 달라지는 하늘을 사진에 담아보세요.','Photograph the sky as it changes.','나에게도 변화가 일어나고 있나요?','How am I changing?'),
(56,'나의 작은 성취','One Small Win','오늘 끝낸 일의 결과나 흔적을 남겨보세요.','Capture a trace of something you finished today.','오늘 스스로 칭찬할 일은?','What can I praise myself for today?'),
(57,'기억하고 싶은 말','Words to Keep','마음에 남은 문장이나 손글씨를 사진에 담아보세요.','Photograph words or handwriting that stayed with you.','왜 이 말이 내 마음에 남았나요?','Why did these words stay with me?'),
(58,'내가 고른 길','A Choice I Made','오늘 스스로 선택한 무언가를 사진에 담아보세요.','Photograph something you chose for yourself today.','내 선택을 존중하고 있나요?','Am I honoring my choices?'),
(59,'감사의 순간','A Moment of Thanks','오늘 고맙게 느껴진 것을 사진에 담아보세요.','Photograph something you feel thankful for, if anything.','감사하지 않은 날이어도 괜찮아요. 지금 마음은 어떤가요?','It is okay not to feel grateful. How do I feel?'),
(60,'있는 그대로의 나','Just As I Am','꾸미지 않은 지금의 나 또는 내 공간을 남겨보세요.','Capture yourself or your space just as it is.','오늘의 나를 어떤 말로 안아줄까요?','What kind words can I offer myself?')
)
UPDATE public.d26_mystery_prompts p SET
 title_ko=c.title_ko,title_en=c.title_en,
 instruction_ko=c.instruction_ko,instruction_en=c.instruction_en,
 reflection_ko=c.reflection_ko,reflection_en=c.reflection_en
FROM content c WHERE p.id=c.id;

-- Cosmetic awards: no XP or token changes. One durable grant per user/milestone.
CREATE TABLE IF NOT EXISTS public.d26_memory_awards (
 user_id bigint NOT NULL REFERENCES public.users(id),
 milestone integer NOT NULL CHECK (milestone IN (1,7,30,100,365)),
 reward_key text NOT NULL,
 granted_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(user_id,milestone)
);
ALTER TABLE public.d26_memory_awards ENABLE ROW LEVEL SECURITY;

CREATE OR REPLACE FUNCTION public.d26_grant_memory_awards()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,public AS $$
DECLARE v_count integer;
BEGIN
 IF NEW.completed_at IS NOT NULL AND (TG_OP='INSERT' OR OLD.completed_at IS NULL) THEN
  SELECT count(*) INTO v_count FROM public.d26_mystery_entries
  WHERE user_id=NEW.user_id AND completed_at IS NOT NULL;
  INSERT INTO public.d26_memory_awards(user_id,milestone,reward_key)
  SELECT NEW.user_id, m.n, m.reward_key
  FROM (VALUES (1,'first_memory_badge'),(7,'memory_album_cover'),
               (30,'memory_photo_frame'),(100,'memory_rare_skin'),
               (365,'memory_year_badge')) AS m(n,reward_key)
  WHERE v_count >= m.n
  ON CONFLICT(user_id,milestone) DO NOTHING;
 END IF;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS d26_memory_award_trigger ON public.d26_mystery_entries;
CREATE TRIGGER d26_memory_award_trigger
 AFTER INSERT OR UPDATE OF completed_at ON public.d26_mystery_entries
 FOR EACH ROW EXECUTE FUNCTION public.d26_grant_memory_awards();

-- Backfill for already-completed albums.
INSERT INTO public.d26_memory_awards(user_id,milestone,reward_key)
SELECT counts.user_id,m.n,m.reward_key FROM (
 SELECT user_id,count(*) AS n FROM public.d26_mystery_entries
 WHERE completed_at IS NOT NULL GROUP BY user_id
) counts CROSS JOIN (VALUES
 (1,'first_memory_badge'),(7,'memory_album_cover'),
 (30,'memory_photo_frame'),(100,'memory_rare_skin'),
 (365,'memory_year_badge')) m(n,reward_key)
WHERE counts.n >= m.n
ON CONFLICT(user_id,milestone) DO NOTHING;

-- Refresh the existing assignment RPC to return optional reflection prompts.
CREATE OR REPLACE FUNCTION public.d26_assign_today(p_user_id bigint,p_tz_offset_min integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE v_date date; v_row public.d26_mystery_entries%ROWTYPE; v_prompt public.d26_mystery_prompts%ROWTYPE;
BEGIN
 IF p_tz_offset_min IS NULL OR p_tz_offset_min NOT BETWEEN -840 AND 840 THEN RAISE EXCEPTION 'Invalid offset'; END IF;
 PERFORM 1 FROM public.users WHERE id=p_user_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'User not found'; END IF;
 v_date:=((now() AT TIME ZONE 'UTC')+make_interval(mins=>p_tz_offset_min))::date;
 SELECT * INTO v_row FROM public.d26_mystery_entries WHERE user_id=p_user_id AND local_date=v_date;
 IF NOT FOUND THEN
  SELECT * INTO v_prompt FROM public.d26_mystery_prompts WHERE active=true
   ORDER BY id OFFSET (abs(hashtextextended(p_user_id::text||v_date::text,0)) %
      (SELECT count(*) FROM public.d26_mystery_prompts WHERE active=true)) LIMIT 1;
  IF NOT FOUND THEN RAISE EXCEPTION 'No active prompts'; END IF;
  INSERT INTO public.d26_mystery_entries(user_id,local_date,tz_offset_min,prompt_id)
  VALUES(p_user_id,v_date,p_tz_offset_min,v_prompt.id) RETURNING * INTO v_row;
 END IF;
 SELECT * INTO v_prompt FROM public.d26_mystery_prompts WHERE id=v_row.prompt_id;
 RETURN jsonb_build_object('id',v_row.id,'local_date',v_row.local_date,'title_ko',v_prompt.title_ko,
 'title_en',v_prompt.title_en,'instruction_ko',v_prompt.instruction_ko,
 'instruction_en',v_prompt.instruction_en,
 'reflection_ko',v_prompt.reflection_ko,'reflection_en',v_prompt.reflection_en,'reward_tokens',v_prompt.reward_tokens,
 'completed',v_row.completed_at IS NOT NULL,'has_photo',v_row.storage_path IS NOT NULL);
END $$;

