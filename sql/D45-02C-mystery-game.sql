-- sql/D45-02C-mystery-game.sql
-- Install the engine disabled; a verified 30-scene bank is required to enable.
BEGIN;

DO $$
BEGIN
 IF md5(replace(pg_get_functiondef('public.d26_assign_today(bigint,integer)'::regprocedure), E'\r\n', E'\n')) <> '970f8918c7f76e590909c8122db37793'
 OR md5(replace(pg_get_functiondef('public.d26_complete_photo(bigint,bigint,text)'::regprocedure), E'\r\n', E'\n')) <> 'f5265776226c71274f7bb2a70d93edc7' THEN
  RAISE EXCEPTION 'D26 function baseline mismatch';
 END IF;
END; $$;

CREATE TABLE public.d45_mystery_game_settings (
 singleton boolean PRIMARY KEY CHECK(singleton),
 enabled boolean NOT NULL DEFAULT false,
 four_seconds integer NOT NULL CHECK(four_seconds BETWEEN 30 AND 600),
 five_seconds integer NOT NULL CHECK(five_seconds BETWEEN 30 AND 600),
 retry_minutes integer NOT NULL CHECK(retry_minutes BETWEEN 30 AND 720),
 version integer NOT NULL CHECK(version > 0),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(four_seconds <= five_seconds)
);
INSERT INTO public.d45_mystery_game_settings(singleton,four_seconds,five_seconds,retry_minutes,version)
VALUES(true,180,240,180,1);

CREATE FUNCTION public.d45_mystery_valid_targets(p_targets jsonb) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,public AS $$
DECLARE t jsonb; a jsonb; b jsonb; ids text[] := '{}'; id text;
 x1 integer; x2 integer; y1 integer; y2 integer;
BEGIN
 IF jsonb_typeof(p_targets) IS DISTINCT FROM 'array' THEN RETURN false; END IF;
 IF jsonb_array_length(p_targets) NOT BETWEEN 4 AND 5 THEN RETURN false; END IF;
 FOR t IN SELECT value FROM jsonb_array_elements(p_targets) LOOP
  IF jsonb_typeof(t) IS DISTINCT FROM 'object' THEN RETURN false; END IF;
  IF (SELECT count(*) FROM jsonb_object_keys(t))<>7 OR NOT (t ?& ARRAY['id','ko','en','x1','y1','x2','y2']) THEN RETURN false; END IF;
  IF jsonb_typeof(t->'id') IS DISTINCT FROM 'string' OR jsonb_typeof(t->'ko') IS DISTINCT FROM 'string' OR jsonb_typeof(t->'en') IS DISTINCT FROM 'string' THEN RETURN false; END IF;
  id:=t->>'id';
  IF id !~ '^[a-z][a-z0-9_]{0,31}$' OR id=ANY(ids) OR length(trim(t->>'ko')) NOT BETWEEN 1 AND 60 OR length(trim(t->>'en')) NOT BETWEEN 1 AND 60 THEN RETURN false; END IF;
  ids:=array_append(ids,id);
  IF EXISTS(SELECT 1 FROM unnest(ARRAY['x1','y1','x2','y2']) AS e(k) WHERE jsonb_typeof(t->k) IS DISTINCT FROM 'number' OR (t->>k) !~ '^[0-9]{1,5}$') THEN RETURN false; END IF;
  x1:=(t->>'x1')::integer; x2:=(t->>'x2')::integer; y1:=(t->>'y1')::integer; y2:=(t->>'y2')::integer;
  IF x1<0 OR y1<0 OR x2>10000 OR y2>10000 OR x2-x1 NOT BETWEEN 100 AND 1600 OR y2-y1 NOT BETWEEN 100 AND 1600 THEN RETURN false; END IF;
 END LOOP;
 FOR a IN SELECT value FROM jsonb_array_elements(p_targets) LOOP
  FOR b IN SELECT value FROM jsonb_array_elements(p_targets) LOOP
   IF a->>'id'<>b->>'id' AND (a->>'x1')::int <= (b->>'x2')::int AND (b->>'x1')::int <= (a->>'x2')::int
      AND (a->>'y1')::int <= (b->>'y2')::int AND (b->>'y1')::int <= (a->>'y2')::int THEN RETURN false; END IF;
  END LOOP;
 END LOOP;
 RETURN true;
END; $$;

CREATE TABLE public.d45_mystery_scenes (
 slot integer PRIMARY KEY CHECK(slot BETWEEN 1 AND 30),
 scene_key text NOT NULL UNIQUE CHECK(scene_key ~ '^[a-z][a-z0-9_-]{0,39}$'),
 image_path text NOT NULL UNIQUE CHECK(image_path ~ '^/mystery-scenes/garden-[0-9]{3}[.]webp$'),
 targets jsonb NOT NULL CHECK(public.d45_mystery_valid_targets(targets)),
 CHECK(jsonb_array_length(targets)=CASE WHEN mod(slot,2)=1 THEN 4 ELSE 5 END)
);
-- Reviewed 30-scene bank. Odd slots are medium; even slots are hard.
INSERT INTO public.d45_mystery_scenes(slot,scene_key,image_path,targets) VALUES
(1,'victorian_conservatory','/mystery-scenes/garden-001.webp','[{"id":"key","ko":"열쇠","en":"Key","x1":1000,"y1":8480,"x2":2070,"y2":9360},{"id":"watch","ko":"회중시계","en":"Pocket watch","x1":8400,"y1":2810,"x2":9160,"y2":4060},{"id":"gem","ko":"푸른 보석","en":"Blue gem","x1":5060,"y1":8140,"x2":5540,"y2":8670},{"id":"feather","ko":"깃털","en":"Feather","x1":8550,"y1":7110,"x2":9500,"y2":7900}]'::jsonb),
(2,'scholars_library','/mystery-scenes/garden-002.webp','[{"id":"watch","ko":"회중시계","en":"Pocket watch","x1":967,"y1":6611,"x2":1381,"y2":7330},{"id":"rabbit","ko":"도자기 토끼","en":"Porcelain rabbit","x1":1050,"y1":1390,"x2":1409,"y2":2256},{"id":"feather_brooch","ko":"파란 깃털 브로치","en":"Blue feather brooch","x1":8564,"y1":3103,"x2":9261,"y2":3821},{"id":"green_flask","ko":"초록색 유리병","en":"Green glass flask","x1":8992,"y1":5525,"x2":9296,"y2":6436},{"id":"crescent","ko":"나무 초승달","en":"Wooden crescent moon","x1":8840,"y1":589,"x2":9296,"y2":1308}]'::jsonb),
(3,'orchid_conservatory','/mystery-scenes/garden-003.webp','[{"id":"watering_can","ko":"황동 물뿌리개","en":"Brass watering can","x1":1961,"y1":5064,"x2":3218,"y2":6372},{"id":"fan","ko":"붉은 부채","en":"Red folding fan","x1":6961,"y1":6409,"x2":8198,"y2":7670},{"id":"bird","ko":"흰 새 조각상","en":"White bird statue","x1":884,"y1":1022,"x2":1588,"y2":2053},{"id":"notebook","ko":"가죽 수첩","en":"Leather notebook","x1":7093,"y1":4512,"x2":7866,"y2":5442}]'::jsonb),
(4,'antique_curiosity_shop','/mystery-scenes/garden-004.webp','[{"id":"key","ko":"황동 열쇠","en":"Brass key","x1":1485,"y1":7238,"x2":2203,"y2":7661},{"id":"shell","ko":"푸른 조개 펜던트","en":"Blue shell pendant","x1":1651,"y1":1123,"x2":1989,"y2":1648},{"id":"stamp","ko":"붉은 봉인 도장","en":"Red wax seal stamp","x1":6996,"y1":4613,"x2":7597,"y2":5184},{"id":"frog","ko":"녹색 개구리 조각","en":"Green frog figurine","x1":8709,"y1":2339,"x2":9275,"y2":2947},{"id":"sailboat","ko":"작은 범선 모형","en":"Miniature sailboat","x1":8591,"y1":6823,"x2":9185,"y2":7726}]'::jsonb),
(5,'sunset_ruins','/mystery-scenes/garden-005.webp','[{"id":"horseshoe","ko":"말발굽","en":"Horseshoe","x1":981,"y1":7937,"x2":1699,"y2":9088},{"id":"lantern","ko":"구리 랜턴","en":"Copper lantern","x1":8246,"y1":4392,"x2":8736,"y2":5709},{"id":"cup","ko":"남색 찻잔","en":"Navy teacup","x1":4869,"y1":5645,"x2":5566,"y2":6262},{"id":"handkerchief","ko":"레이스 손수건","en":"Lace handkerchief","x1":8633,"y1":599,"x2":9620,"y2":2136}]'::jsonb),
(6,'moonlight_music_salon','/mystery-scenes/garden-006.webp','[{"id":"bird","ko":"황금빛 새 장식","en":"Golden bird ornament","x1":1298,"y1":838,"x2":1720,"y2":1271},{"id":"knight","ko":"검은 체스 나이트","en":"Black chess knight","x1":919,"y1":4392,"x2":1229,"y2":5018},{"id":"lorgnette","ko":"손잡이 안경","en":"Lorgnette","x1":3108,"y1":7873,"x2":4399,"y2":8536},{"id":"jewelry_box","ko":"푸른 보석함","en":"Blue jewelry box","x1":8640,"y1":7965,"x2":9261,"y2":8665},{"id":"white_apple","ko":"흰 사과 장식","en":"White ceramic apple","x1":8895,"y1":2541,"x2":9185,"y2":2974}]'::jsonb),
(7,'venetian_balcony','/mystery-scenes/garden-007.webp','[{"id":"marble","ko":"초록 유리구슬","en":"Green glass marble","x1":1167,"y1":5737,"x2":1430,"y2":6105},{"id":"compass","ko":"황동 나침반","en":"Brass compass","x1":8515,"y1":7661,"x2":9164,"y2":8444},{"id":"fish_charm","ko":"은빛 물고기 장식","en":"Silver fish charm","x1":9137,"y1":1842,"x2":9378,"y2":2670},{"id":"dice","ko":"흰 주사위","en":"White die","x1":4620,"y1":4558,"x2":4820,"y2":4807}]'::jsonb),
(8,'forest_herbalist','/mystery-scenes/garden-008.webp','[{"id":"acorn","ko":"도토리 펜던트","en":"Acorn pendant","x1":1001,"y1":1225,"x2":1319,"y2":1786},{"id":"safety_pin","ko":"황금빛 안전핀","en":"Golden safety pin","x1":1291,"y1":6897,"x2":1588,"y2":7551},{"id":"mouse","ko":"회색 쥐 조각","en":"Grey mouse figurine","x1":8287,"y1":3582,"x2":8826,"y2":4208},{"id":"green_bead","ko":"초록 유리구슬","en":"Green glass bead","x1":8681,"y1":8462,"x2":8895,"y2":8766},{"id":"shell","ko":"작은 흰 조개","en":"Small pale shell","x1":8633,"y1":1188,"x2":9026,"y2":1519}]'::jsonb),
(9,'autumn_tea_courtyard','/mystery-scenes/garden-009.webp','[{"id":"crane","ko":"도자기 종이학 모양 장식","en":"Ceramic origami crane","x1":1291,"y1":8076,"x2":1789,"y2":8692},{"id":"coin","ko":"구멍 난 동전","en":"Coin with square hole","x1":8557,"y1":5442,"x2":9040,"y2":5801},{"id":"pouch","ko":"비단 주머니","en":"Silk pouch","x1":6657,"y1":2007,"x2":7224,"y2":2799},{"id":"comb","ko":"옻칠 빗","en":"Lacquered comb","x1":8073,"y1":7864,"x2":8812,"y2":8471}]'::jsonb),
(10,'cartographers_observatory','/mystery-scenes/garden-010.webp','[{"id":"spiral_shell","ko":"나선형 조개","en":"Spiral seashell","x1":546,"y1":6372,"x2":829,"y2":6759},{"id":"pawn","ko":"아이보리색 체스 폰","en":"Ivory chess pawn","x1":9171,"y1":4236,"x2":9503,"y2":4890},{"id":"crescent","ko":"은빛 초승달 장식","en":"Silver crescent charm","x1":2645,"y1":4843,"x2":2901,"y2":5230},{"id":"stamp","ko":"검은 손잡이 도장","en":"Black handled stamp","x1":8301,"y1":6934,"x2":8646,"y2":7698},{"id":"sealed_scroll","ko":"붉은 봉인 두루마리","en":"Red-sealed scroll","x1":8750,"y1":2081,"x2":9876,"y2":2606}]'::jsonb),
(11,'lighthouse_cottage','/mystery-scenes/garden-011.webp','[{"id":"anchor","ko":"황동 닻 펜던트","en":"Brass anchor pendant","x1":1243,"y1":6869,"x2":1699,"y2":7634},{"id":"spoon","ko":"은색 숟가락","en":"Silver spoon","x1":2997,"y1":2422,"x2":3343,"y2":3085},{"id":"bobber","ko":"빨간 줄무늬 낚시찌","en":"Red striped fishing float","x1":9530,"y1":3646,"x2":9876,"y2":4162},{"id":"seahorse","ko":"푸른 해마 장식","en":"Blue seahorse figurine","x1":3488,"y1":4484,"x2":3874,"y2":5516}]'::jsonb),
(12,'watchmakers_workshop','/mystery-scenes/garden-012.webp','[{"id":"butterfly","ko":"파란 나비 브로치","en":"Blue butterfly brooch","x1":1022,"y1":1022,"x2":1430,"y2":1575},{"id":"thimble","ko":"은빛 골무","en":"Silver thimble","x1":711,"y1":7587,"x2":1077,"y2":8223},{"id":"elephant","ko":"나무 코끼리","en":"Wooden elephant","x1":6844,"y1":4319,"x2":7597,"y2":5092},{"id":"button","ko":"빨간 단추","en":"Red button","x1":9026,"y1":7762,"x2":9392,"y2":8122},{"id":"star","ko":"초록 유리 별","en":"Green glass star","x1":8667,"y1":1777,"x2":9019,"y2":2247}]'::jsonb),
(13,'andalusian_courtyard','/mystery-scenes/garden-013.webp','[{"id":"bell","ko":"황동 종","en":"Brass bell","x1":711,"y1":1676,"x2":1084,"y2":2192},{"id":"heart","ko":"붉은 유리 하트","en":"Red glass heart","x1":4012,"y1":8794,"x2":4406,"y2":9190},{"id":"book","ko":"녹색 책","en":"Green book","x1":8032,"y1":5460,"x2":8529,"y2":6280},{"id":"feather","ko":"흰 깃털","en":"White feather","x1":7728,"y1":7357,"x2":8294,"y2":7781}]'::jsonb),
(14,'art_restorer_studio','/mystery-scenes/garden-014.webp','[{"id":"beetle","ko":"황금빛 딱정벌레 브로치","en":"Golden beetle brooch","x1":566,"y1":948,"x2":884,"y2":1446},{"id":"green_cube","ko":"초록 유리 정육면체","en":"Green glass cube","x1":1727,"y1":7901,"x2":2203,"y2":8527},{"id":"ribbon_spool","ko":"붉은 리본 실패","en":"Red ribbon spool","x1":7583,"y1":6777,"x2":8191,"y2":7597},{"id":"rose","ko":"은색 장미 펜던트","en":"Silver rose pendant","x1":8584,"y1":4917,"x2":8985,"y2":5396},{"id":"owl","ko":"도자기 부엉이","en":"Porcelain owl","x1":8412,"y1":1602,"x2":8695,"y2":2155}]'::jsonb),
(15,'alpine_chalet','/mystery-scenes/garden-015.webp','[{"id":"sled","ko":"작은 썰매 모형","en":"Miniature sled","x1":988,"y1":1372,"x2":1713,"y2":1915},{"id":"mitten","ko":"빨간 벙어리장갑","en":"Red mitten","x1":7914,"y1":8195,"x2":8881,"y2":9254},{"id":"snowflake","ko":"은빛 눈송이 펜던트","en":"Silver snowflake pendant","x1":9095,"y1":3600,"x2":9475,"y2":4107},{"id":"thread","ko":"파란 실타래","en":"Blue thread spool","x1":988,"y1":6750,"x2":1312,"y2":7256}]'::jsonb),
(16,'silk_merchants_bazaar','/mystery-scenes/garden-016.webp','[{"id":"scissors","ko":"황금빛 가위 장식","en":"Golden scissors charm","x1":677,"y1":1169,"x2":1008,"y2":1952},{"id":"elephant","ko":"아이보리색 코끼리","en":"Ivory-colored elephant","x1":988,"y1":5939,"x2":1830,"y2":6832},{"id":"carved_ball","ko":"아이보리색 조각 구슬","en":"Ivory-colored carved ball","x1":1098,"y1":7145,"x2":1554,"y2":7735},{"id":"bird_pin","ko":"초록색 새 브로치","en":"Green bird brooch","x1":8619,"y1":7164,"x2":9268,"y2":7901},{"id":"tassel","ko":"붉은 술 장식","en":"Red tassel","x1":8847,"y1":1501,"x2":9247,"y2":2477}]'::jsonb),
(17,'forgotten_woodland_chapel','/mystery-scenes/garden-017.webp','[{"id":"key","ko":"녹슨 열쇠","en":"Rusty key","x1":1326,"y1":8849,"x2":2099,"y2":9309},{"id":"lantern","ko":"은빛 랜턴","en":"Silver lantern","x1":8722,"y1":3140,"x2":9171,"y2":4144},{"id":"butterfly","ko":"푸른 나비 장식","en":"Blue butterfly ornament","x1":8522,"y1":7928,"x2":9061,"y2":8462},{"id":"music","ko":"접힌 악보","en":"Folded sheet music","x1":2238,"y1":5543,"x2":2921,"y2":6169}]'::jsonb),
(18,'perfumers_apothecary','/mystery-scenes/garden-018.webp','[{"id":"heart","ko":"분홍색 하트 유리병","en":"Pink heart-shaped glass bottle","x1":1326,"y1":6096,"x2":1789,"y2":6823},{"id":"swallow","ko":"흰 제비 조각","en":"White swallow figurine","x1":1809,"y1":930,"x2":2417,"y2":1713},{"id":"snail","ko":"청동 달팽이","en":"Bronze snail","x1":8066,"y1":3867,"x2":8633,"y2":4355},{"id":"fish_bottle","ko":"코발트색 물고기 유리병","en":"Cobalt fish-shaped bottle","x1":8633,"y1":1059,"x2":9261,"y2":1823},{"id":"locket","ko":"은빛 타원형 펜던트","en":"Silver oval pendant","x1":8280,"y1":6648,"x2":8750,"y2":7192}]'::jsonb),
(19,'moroccan_rooftop','/mystery-scenes/garden-019.webp','[{"id":"dice","ko":"호박색 주사위","en":"Amber-colored die","x1":518,"y1":8831,"x2":801,"y2":9236},{"id":"perfume","ko":"호박색 향수병","en":"Amber perfume bottle","x1":6865,"y1":5562,"x2":7348,"y2":6621},{"id":"cup","ko":"초록색 찻잔","en":"Green teacup","x1":1209,"y1":4144,"x2":1740,"y2":4595},{"id":"shell","ko":"흰 조개껍데기","en":"White seashell","x1":9296,"y1":8435,"x2":9606,"y2":8831}]'::jsonb),
(20,'mineral_specimen_room','/mystery-scenes/garden-020.webp','[{"id":"cube","ko":"파란 유리 정육면체","en":"Blue glass cube","x1":1499,"y1":5046,"x2":1872,"y2":5516},{"id":"owl","ko":"청동 부엉이","en":"Bronze owl","x1":8709,"y1":1464,"x2":9047,"y2":2247},{"id":"earring","ko":"진주 귀걸이","en":"Pearl earring","x1":8080,"y1":7302,"x2":8522,"y2":7689},{"id":"thimble","ko":"호박색 골무","en":"Amber-colored thimble","x1":1485,"y1":7366,"x2":1913,"y2":8039},{"id":"maple_pin","ko":"붉은 단풍잎 브로치","en":"Red maple leaf brooch","x1":9019,"y1":4613,"x2":9475,"y2":5166}]'::jsonb),
(21,'riverside_flower_workshop','/mystery-scenes/garden-021.webp','[{"id":"dragonfly","ko":"청동 잠자리 브로치","en":"Bronze dragonfly brooch","x1":960,"y1":1013,"x2":1685,"y2":1823},{"id":"scissors","ko":"녹색 손잡이 가위","en":"Green-handled scissors","x1":518,"y1":4208,"x2":849,"y2":4715},{"id":"bottle","ko":"연보라색 유리병","en":"Lavender glass bottle","x1":6851,"y1":4696,"x2":7196,"y2":5764},{"id":"heart","ko":"나무 하트","en":"Wooden heart","x1":8964,"y1":8904,"x2":9309,"y2":9392}]'::jsonb),
(22,'ocean_liner_cabin','/mystery-scenes/garden-022.webp','[{"id":"dolphin","ko":"은빛 돌고래 장식","en":"Silver dolphin ornament","x1":732,"y1":2044,"x2":1236,"y2":2413},{"id":"cat","ko":"검은 고양이 조각","en":"Black cat figurine","x1":8308,"y1":2523,"x2":8798,"y2":3462},{"id":"seal","ko":"붉은 밀랍 봉인","en":"Red wax seal","x1":1354,"y1":7514,"x2":1789,"y2":7891},{"id":"dice","ko":"초록색 주사위","en":"Green die","x1":7838,"y1":7661,"x2":8163,"y2":8103},{"id":"gear","ko":"황동 톱니바퀴","en":"Brass gear","x1":8860,"y1":1575,"x2":9185,"y2":1952}]'::jsonb),
(23,'autumn_railway_station','/mystery-scenes/garden-023.webp','[{"id":"whistle","ko":"황동 호루라기","en":"Brass whistle","x1":1409,"y1":5313,"x2":1934,"y2":5709},{"id":"tag","ko":"푸른 수하물 이름표","en":"Blue luggage tag","x1":8156,"y1":8352,"x2":8612,"y2":9033},{"id":"train","ko":"빨간 기차 모형","en":"Red toy train","x1":2127,"y1":1455,"x2":2735,"y2":1897},{"id":"mirror","ko":"접이식 거울","en":"Folding mirror","x1":8619,"y1":5046,"x2":9399,"y2":5939}]'::jsonb),
(24,'lace_and_bookbindery','/mystery-scenes/garden-024.webp','[{"id":"dragonfly","ko":"황금빛 잠자리 브로치","en":"Golden dragonfly brooch","x1":884,"y1":4632,"x2":1492,"y2":5138},{"id":"awl","ko":"아이보리 손잡이 송곳","en":"Ivory-handled awl","x1":684,"y1":7514,"x2":1796,"y2":8085},{"id":"beetle","ko":"녹색 딱정벌레 단추","en":"Green beetle-shaped button","x1":8895,"y1":6483,"x2":9254,"y2":6915},{"id":"thimble","ko":"은빛 골무","en":"Silver thimble","x1":8860,"y1":3490,"x2":9164,"y2":3959},{"id":"heart","ko":"나무 하트 도장","en":"Wooden heart stamp","x1":8964,"y1":893,"x2":9316,"y2":1298}]'::jsonb),
(25,'harbor_market','/mystery-scenes/garden-025.webp','[{"id":"seahorse","ko":"청동 해마 장식","en":"Bronze seahorse charm","x1":953,"y1":8361,"x2":1250,"y2":9180},{"id":"marble","ko":"노란 유리구슬","en":"Yellow glass marble","x1":2783,"y1":4669,"x2":3052,"y2":5037},{"id":"cat","ko":"흰 고양이 조각","en":"White cat figurine","x1":8736,"y1":2265,"x2":9240,"y2":3149},{"id":"fish","ko":"은빛 물고기 장식","en":"Silver fish pendant","x1":8909,"y1":6565,"x2":9164,"y2":7247}]'::jsonb),
(26,'moonlit_treasure_room','/mystery-scenes/garden-026.webp','[{"id":"bee","ko":"청동 벌 브로치","en":"Bronze bee brooch","x1":546,"y1":635,"x2":1285,"y2":1206},{"id":"dice","ko":"보라색 주사위","en":"Purple die","x1":1140,"y1":7716,"x2":1547,"y2":8287},{"id":"cameo","ko":"타원형 카메오 펜던트","en":"Oval cameo pendant","x1":6989,"y1":5387,"x2":7438,"y2":6105},{"id":"turtle","ko":"초록 거북이 조각","en":"Green turtle figurine","x1":8743,"y1":635,"x2":9565,"y2":1252},{"id":"leaf","ko":"구리색 단풍잎 브로치","en":"Copper maple leaf brooch","x1":8785,"y1":7919,"x2":9351,"y2":8435}]'::jsonb),
(27,'lakeside_tea_pavilion','/mystery-scenes/garden-027.webp','[{"id":"bell","ko":"구리 종","en":"Copper bell","x1":919,"y1":1271,"x2":1312,"y2":1832},{"id":"plum","ko":"보라색 자두","en":"Purple plum","x1":953,"y1":9227,"x2":1209,"y2":9576},{"id":"frog","ko":"돌 개구리 조각","en":"Stone frog figurine","x1":7293,"y1":4917,"x2":7901,"y2":5442},{"id":"tassel","ko":"초록 비단 술","en":"Green silk tassel","x1":7956,"y1":7762,"x2":8722,"y2":8545}]'::jsonb),
(28,'automaton_attic','/mystery-scenes/garden-028.webp','[{"id":"crown","ko":"은빛 왕관","en":"Silver crown","x1":1367,"y1":8260,"x2":1782,"y2":8757},{"id":"bishop","ko":"검은 체스 비숍","en":"Black chess bishop","x1":1091,"y1":1888,"x2":1402,"y2":2808},{"id":"rabbit","ko":"흰 도자기 토끼","en":"White porcelain rabbit","x1":8481,"y1":1436,"x2":8895,"y2":2081},{"id":"acorn","ko":"녹색 유리 도토리","en":"Green glass acorn","x1":8301,"y1":8029,"x2":8736,"y2":8619},{"id":"star","ko":"붉은 별 장식","en":"Red star ornament","x1":7099,"y1":4153,"x2":7383,"y2":4613}]'::jsonb),
(29,'rose_garden_after_rain','/mystery-scenes/garden-029.webp','[{"id":"butterfly","ko":"청동 나비 장식","en":"Bronze butterfly ornament","x1":1257,"y1":8637,"x2":1941,"y2":9401},{"id":"marble","ko":"연파랑 유리구슬","en":"Pale blue glass marble","x1":7742,"y1":5120,"x2":7983,"y2":5414},{"id":"key","ko":"은빛 열쇠","en":"Silver key","x1":1250,"y1":1169,"x2":1581,"y2":1906},{"id":"pear","ko":"흰 도자기 배","en":"White ceramic pear","x1":8522,"y1":7468,"x2":9102,"y2":8499}]'::jsonb),
(30,'palace_archivists_room','/mystery-scenes/garden-030.webp','[{"id":"star","ko":"황금빛 별 펜던트","en":"Golden star charm","x1":642,"y1":930,"x2":877,"y2":1308},{"id":"eye","ko":"눈 모양 푸른 브로치","en":"Blue eye-shaped brooch","x1":863,"y1":7413,"x2":1278,"y2":7762},{"id":"stamp","ko":"붉은 밀랍 도장","en":"Red wax seal stamp","x1":4489,"y1":6860,"x2":5304,"y2":7514},{"id":"bird","ko":"은빛 새 조각","en":"Silver bird figurine","x1":8764,"y1":2099,"x2":9261,"y2":2532},{"id":"pyramid","ko":"초록 유리 피라미드","en":"Green glass pyramid","x1":7977,"y1":6657,"x2":8577,"y2":7449}]'::jsonb);

CREATE TABLE public.d45_mystery_games (
 entry_id bigint PRIMARY KEY REFERENCES public.d26_mystery_entries(id) ON DELETE CASCADE,
 scene_slot integer NOT NULL REFERENCES public.d45_mystery_scenes(slot),
 seconds integer NOT NULL CHECK(seconds BETWEEN 30 AND 600),
 retry_minutes integer NOT NULL CHECK(retry_minutes BETWEEN 30 AND 720),
 attempt integer NOT NULL DEFAULT 0 CHECK(attempt>=0),
 phase text NOT NULL DEFAULT 'ready' CHECK(phase IN ('ready','active','failed','solved')),
 found text[] NOT NULL DEFAULT '{}',
 deadline timestamptz,
 retry_at timestamptz,
 last_guess_at timestamptz,
 solved_at timestamptz,
 CHECK((phase='ready' AND attempt=0 AND deadline IS NULL AND retry_at IS NULL AND solved_at IS NULL)
 OR (phase='active' AND attempt>0 AND deadline IS NOT NULL AND retry_at IS NULL AND solved_at IS NULL)
 OR (phase='failed' AND attempt>0 AND deadline IS NOT NULL AND retry_at IS NOT NULL AND solved_at IS NULL)
 OR (phase='solved' AND attempt>0 AND deadline IS NOT NULL AND retry_at IS NULL AND solved_at IS NOT NULL))
);

CREATE TABLE public.d45_mystery_game_audit (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 admin_id bigint NOT NULL REFERENCES public.users(id),
 before_value jsonb NOT NULL,
 after_value jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

ALTER TABLE public.d45_mystery_game_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.d45_mystery_scenes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.d45_mystery_games ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.d45_mystery_game_audit ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.d45_mystery_game_settings,public.d45_mystery_scenes,public.d45_mystery_games,public.d45_mystery_game_audit FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON SEQUENCE public.d45_mystery_game_audit_id_seq FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.d45_mystery_enabled_v1() RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
 SELECT coalesce((SELECT enabled FROM public.d45_mystery_game_settings WHERE singleton),false)
$$;

CREATE FUNCTION public.d45_mystery_scene_guard_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
BEGIN
 PERFORM 1 FROM public.d45_mystery_game_settings WHERE singleton FOR UPDATE;
 IF public.d45_mystery_enabled_v1() THEN RAISE EXCEPTION 'Active scene bank is immutable'; END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER d45_scene_guard BEFORE INSERT OR UPDATE OR DELETE ON public.d45_mystery_scenes
FOR EACH ROW EXECUTE FUNCTION public.d45_mystery_scene_guard_v1();

CREATE FUNCTION public.d45_mystery_activation_guard_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
BEGIN
 IF NEW.enabled AND (SELECT count(*) FROM public.d45_mystery_scenes)<>30 THEN
  RAISE EXCEPTION '30 reviewed scenes required';
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER d45_activation_guard BEFORE UPDATE OF enabled ON public.d45_mystery_game_settings
FOR EACH ROW EXECUTE FUNCTION public.d45_mystery_activation_guard_v1();

-- Use the account time zone while this game is enabled; legacy D26 is unchanged while disabled.
CREATE FUNCTION public.d45_mystery_account_offset_v1(p_user_id bigint) RETURNS integer
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE v_zone text; v_now timestamptz:=statement_timestamp();
BEGIN
 SELECT z.zone INTO v_zone FROM public.users u
 CROSS JOIN LATERAL (VALUES (u.notification_timezone,1),(u.timezone::text,2),('UTC'::text,3)) z(zone,priority)
 WHERE u.id=p_user_id AND EXISTS(SELECT 1 FROM pg_timezone_names n WHERE n.name=z.zone)
 ORDER BY z.priority LIMIT 1;
 IF v_zone IS NULL THEN RAISE EXCEPTION 'Invalid user time zone'; END IF;
 RETURN (extract(epoch FROM ((v_now AT TIME ZONE v_zone)-(v_now AT TIME ZONE 'UTC')))/60)::int;
END; $$;

CREATE FUNCTION public.d45_mystery_photo_allowed_v1(p_entry_id bigint) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
 SELECT NOT public.d45_mystery_enabled_v1() OR EXISTS(
  SELECT 1 FROM public.d45_mystery_games g WHERE g.entry_id=p_entry_id AND g.phase='solved'
 )
$$;

CREATE FUNCTION public.d45_mystery_photo_guard_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
BEGIN
 IF NEW.completed_at IS NULL THEN RETURN NEW; END IF;
 IF TG_OP='UPDATE' THEN
  IF OLD.completed_at IS NOT NULL THEN RETURN NEW; END IF;
 END IF;
 IF NOT public.d45_mystery_photo_allowed_v1(NEW.id) THEN
  RAISE EXCEPTION 'Mystery puzzle required';
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER d45_photo_guard BEFORE INSERT OR UPDATE OF completed_at ON public.d26_mystery_entries
FOR EACH ROW EXECUTE FUNCTION public.d45_mystery_photo_guard_v1();

-- Existing functions, preserving assignment and payment logic while feature is disabled.
CREATE OR REPLACE FUNCTION public.d26_assign_today(p_user_id bigint, p_tz_offset_min integer)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE v_date date; v_row public.d26_mystery_entries%ROWTYPE; v_prompt public.d26_mystery_prompts%ROWTYPE;
BEGIN
 IF p_tz_offset_min IS NULL OR p_tz_offset_min NOT BETWEEN -840 AND 840 THEN RAISE EXCEPTION 'Invalid offset'; END IF;
 PERFORM 1 FROM public.users WHERE id=p_user_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'User not found'; END IF;
 IF public.d45_mystery_enabled_v1() THEN
  p_tz_offset_min:=public.d45_mystery_account_offset_v1(p_user_id);
  v_date:=((clock_timestamp() AT TIME ZONE 'UTC')+make_interval(mins=>p_tz_offset_min))::date;
 ELSE
  v_date:=((now() AT TIME ZONE 'UTC')+make_interval(mins=>p_tz_offset_min))::date;
 END IF;
 SELECT * INTO v_row FROM public.d26_mystery_entries WHERE user_id=p_user_id AND local_date=v_date;
 IF NOT FOUND THEN
  PERFORM 1 FROM public.mystery_operating_settings WHERE key='default' FOR SHARE;
  WITH candidates AS (SELECT p.id, sum(p.draw_weight) OVER (ORDER BY p.id) AS cumulative, sum(p.draw_weight) OVER () AS total FROM public.d26_mystery_prompts p WHERE p.active)
  SELECT p.* INTO v_prompt FROM candidates c JOIN public.d26_mystery_prompts p ON p.id=c.id
  WHERE c.cumulative > mod(abs(hashtextextended(p_user_id::text||v_date::text,0)::numeric),c.total) ORDER BY c.id LIMIT 1;
  IF NOT FOUND THEN RAISE EXCEPTION 'No active prompts'; END IF;
  INSERT INTO public.d26_mystery_entries(user_id,local_date,tz_offset_min,prompt_id,assigned_reward_tokens)
  VALUES(p_user_id,v_date,p_tz_offset_min,v_prompt.id,v_prompt.reward_tokens) RETURNING * INTO v_row;
 END IF;
 SELECT * INTO v_prompt FROM public.d26_mystery_prompts WHERE id=v_row.prompt_id;
 IF v_row.completed_at IS NULL AND NOT public.d45_mystery_photo_allowed_v1(v_row.id) THEN
  RETURN jsonb_build_object('id',v_row.id,'local_date',v_row.local_date,
   'title_ko','','title_en','','instruction_ko','','instruction_en','',
   'reflection_ko','','reflection_en','','reward_tokens',0,'completed',false,'has_photo',false);
 END IF;
 RETURN jsonb_build_object('id',v_row.id,'local_date',v_row.local_date,'title_ko',v_prompt.title_ko,
 'title_en',v_prompt.title_en,'instruction_ko',v_prompt.instruction_ko,
 'instruction_en',v_prompt.instruction_en,
 'reflection_ko',v_prompt.reflection_ko,'reflection_en',v_prompt.reflection_en,'reward_tokens',v_row.assigned_reward_tokens,
 'completed',v_row.completed_at IS NOT NULL,'has_photo',v_row.storage_path IS NOT NULL);
END $function$;

CREATE OR REPLACE FUNCTION public.d26_complete_photo(p_user_id bigint, p_entry_id bigint, p_storage_path text)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE v_row public.d26_mystery_entries%ROWTYPE; v_reward bigint; v_before bigint; v_after bigint; v_tx bigint;
BEGIN
 PERFORM 1 FROM public.users WHERE id=p_user_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'User not found'; END IF;
 SELECT * INTO v_row FROM public.d26_mystery_entries WHERE id=p_entry_id AND user_id=p_user_id FOR UPDATE;
 IF NOT FOUND THEN RETURN jsonb_build_object('ok',false,'reason','not_found'); END IF;
 IF v_row.completed_at IS NOT NULL THEN
  RETURN jsonb_build_object('ok',true,'replayed',true,'tokens',0);
 END IF;
 IF NOT public.d45_mystery_photo_allowed_v1(v_row.id) THEN RETURN jsonb_build_object('ok',false,'reason','puzzle_required'); END IF;
 IF p_storage_path IS NULL OR p_storage_path NOT LIKE p_user_id::text||'/'||p_entry_id::text||'/%'
 OR length(p_storage_path)>300 THEN RETURN jsonb_build_object('ok',false,'reason','invalid_path'); END IF;
 v_reward:=v_row.assigned_reward_tokens;
 INSERT INTO public.user_token_wallets(user_id,balance) VALUES(p_user_id,0) ON CONFLICT(user_id) DO NOTHING;
 SELECT balance INTO v_before FROM public.user_token_wallets WHERE user_id=p_user_id FOR UPDATE;
 IF v_before > 9007199254740991-v_reward THEN RETURN jsonb_build_object('ok',false,'reason','balance_limit'); END IF;
 v_after:=v_before+v_reward;
 INSERT INTO public.token_transactions(user_id,source,source_id,amount,balance_before,balance_after)
 VALUES(p_user_id,'daily_mystery','assignment:'||p_entry_id::text,v_reward,v_before,v_after)
 RETURNING id INTO v_tx;
 UPDATE public.user_token_wallets SET balance=v_after WHERE user_id=p_user_id;
 UPDATE public.d26_mystery_entries SET storage_path=p_storage_path,completed_at=now(),token_transaction_id=v_tx
 WHERE id=p_entry_id;
 RETURN jsonb_build_object('ok',true,'replayed',false,'tokens',v_reward,'balance',v_after);
END $function$;

-- All game mutations are serialized by the existing D26 user lock, then the game row.
CREATE FUNCTION public.d45_mystery_play_v1(
 p_user_id bigint,p_tz_offset_min integer,p_action text,
 p_local_date date DEFAULT NULL,p_attempt integer DEFAULT NULL,p_x integer DEFAULT NULL,p_y integer DEFAULT NULL
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE a jsonb; cfg public.d45_mystery_game_settings%ROWTYPE;
 g public.d45_mystery_games%ROWTYPE; s public.d45_mystery_scenes%ROWTYPE;
 v_entry bigint; v_date date; v_slot integer; v_now timestamptz; v_hit text;
 v_targets jsonb; v_seconds integer;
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
 INSERT INTO public.d45_mystery_games(entry_id,scene_slot,seconds,retry_minutes)
 VALUES(v_entry,v_slot,v_seconds,cfg.retry_minutes) ON CONFLICT(entry_id) DO NOTHING;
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
    AND NOT ((t->>'id')=ANY(g.found)) LIMIT 1;
   UPDATE public.d45_mystery_games SET last_guess_at=v_now,
    found=CASE WHEN v_hit IS NULL THEN d45_mystery_games.found ELSE array_append(d45_mystery_games.found,v_hit) END
   WHERE entry_id=v_entry RETURNING * INTO g;
   IF cardinality(g.found)=jsonb_array_length(s.targets) THEN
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
 'targets',v_targets,'found',to_jsonb(g.found),'mission',a);
END; $$;

CREATE FUNCTION public.d45_mystery_admin_read_v1(p_admin_id bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE cfg public.d45_mystery_game_settings%ROWTYPE;
BEGIN
 IF NOT EXISTS(SELECT 1 FROM public.app_admins WHERE user_id=p_admin_id) THEN RETURN jsonb_build_object('ok',false,'reason','admin_required'); END IF;
 SELECT * INTO STRICT cfg FROM public.d45_mystery_game_settings WHERE singleton;
 RETURN jsonb_build_object('ok',true,'settings',to_jsonb(cfg)-'singleton','scene_count',(SELECT count(*) FROM public.d45_mystery_scenes),'required_scenes',30);
END; $$;

CREATE FUNCTION public.d45_mystery_admin_save_v1(p_admin_id bigint,p_expected integer,p_four integer,p_five integer,p_retry integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE before_cfg public.d45_mystery_game_settings%ROWTYPE; after_cfg public.d45_mystery_game_settings%ROWTYPE;
BEGIN
 IF NOT EXISTS(SELECT 1 FROM public.app_admins WHERE user_id=p_admin_id) THEN RETURN jsonb_build_object('ok',false,'reason','admin_required'); END IF;
 IF p_expected IS NULL OR p_four IS NULL OR p_five IS NULL OR p_retry IS NULL OR
 p_four NOT BETWEEN 30 AND 600 OR p_five NOT BETWEEN 30 AND 600 OR
 p_four>p_five OR p_retry NOT BETWEEN 30 AND 720 THEN RETURN jsonb_build_object('ok',false,'reason','invalid_settings'); END IF;
 SELECT * INTO STRICT before_cfg FROM public.d45_mystery_game_settings WHERE singleton FOR UPDATE;
 IF before_cfg.version<>p_expected THEN RETURN jsonb_build_object('ok',false,'reason','version_conflict'); END IF;
 IF (before_cfg.four_seconds,before_cfg.five_seconds,before_cfg.retry_minutes)
    IS DISTINCT FROM (p_four,p_five,p_retry) THEN
  UPDATE public.d45_mystery_game_settings SET four_seconds=p_four,five_seconds=p_five,retry_minutes=p_retry,
   version=version+1,updated_at=clock_timestamp() WHERE singleton RETURNING * INTO after_cfg;
  INSERT INTO public.d45_mystery_game_audit(admin_id,before_value,after_value) VALUES(p_admin_id,to_jsonb(before_cfg),to_jsonb(after_cfg));
 END IF;
 RETURN public.d45_mystery_admin_read_v1(p_admin_id);
END; $$;

REVOKE ALL ON FUNCTION public.d45_mystery_valid_targets(jsonb),public.d45_mystery_enabled_v1(),
 public.d45_mystery_scene_guard_v1(),public.d45_mystery_activation_guard_v1(),
 public.d45_mystery_account_offset_v1(bigint),public.d45_mystery_photo_allowed_v1(bigint),
 public.d45_mystery_photo_guard_v1(),public.d45_mystery_play_v1(bigint,integer,text,date,integer,integer,integer),
 public.d45_mystery_admin_read_v1(bigint),public.d45_mystery_admin_save_v1(bigint,integer,integer,integer,integer)
 FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.d45_mystery_play_v1(bigint,integer,text,date,integer,integer,integer),
 public.d45_mystery_admin_read_v1(bigint),public.d45_mystery_admin_save_v1(bigint,integer,integer,integer,integer) TO service_role;

DO $$
BEGIN
 IF public.d45_mystery_enabled_v1() OR (SELECT count(*) FROM public.d45_mystery_scenes)<>30
 OR (SELECT count(*) FROM public.d45_mystery_scenes WHERE jsonb_array_length(targets)=4)<>15
 OR (SELECT count(*) FROM public.d45_mystery_scenes WHERE jsonb_array_length(targets)=5)<>15 THEN RAISE EXCEPTION 'D45 initial guard failed'; END IF;
 IF has_table_privilege('anon','public.d45_mystery_scenes','SELECT') OR has_table_privilege('authenticated','public.d45_mystery_scenes','SELECT')
 OR has_function_privilege('authenticated','public.d45_mystery_play_v1(bigint,integer,text,date,integer,integer,integer)','EXECUTE')
 OR NOT has_function_privilege('service_role','public.d45_mystery_play_v1(bigint,integer,text,date,integer,integer,integer)','EXECUTE') THEN RAISE EXCEPTION 'D45 privilege guard failed'; END IF;
 BEGIN
   DELETE FROM public.d45_mystery_scenes WHERE slot=30;
   UPDATE public.d45_mystery_game_settings SET enabled=true WHERE singleton;
   RAISE EXCEPTION 'D45 activation should have failed' USING ERRCODE='XX001';
 EXCEPTION WHEN raise_exception THEN
   IF SQLERRM <> '30 reviewed scenes required' THEN RAISE; END IF;
 END;
 -- The rollback of the preceding subtransaction restores the deleted scene.
 IF (SELECT count(*) FROM public.d45_mystery_scenes)<>30 OR public.d45_mystery_enabled_v1() THEN
  RAISE EXCEPTION 'D45 rollback guard failed';
 END IF;
END; $$;
COMMIT;
SELECT 'D45-02C INSTALLED_DISABLED' AS final_status,enabled,four_seconds,five_seconds,retry_minutes,
 (SELECT count(*) FROM public.d45_mystery_scenes) AS registered_scenes,30 AS required_scenes
FROM public.d45_mystery_game_settings WHERE singleton;
