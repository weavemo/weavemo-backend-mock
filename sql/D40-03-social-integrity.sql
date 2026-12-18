-- sql/D40-03-social-integrity.sql
-- Apply before deploying the matching backend router changes.
-- New service-role-only RPCs; do not modify existing reward/world triggers.
BEGIN;

CREATE OR REPLACE FUNCTION public.d40_community_interaction_v1(
    p_actor bigint, p_post_id bigint, p_action text, p_viewed_on date
)
RETURNS jsonb
LANGUAGE plpgsql
SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_post public.posts%ROWTYPE;
    v_liked boolean;
    v_count bigint;
BEGIN
    IF p_actor IS NULL OR p_actor <= 0 OR p_post_id IS NULL OR p_post_id <= 0
       OR p_action IS NULL OR p_action NOT IN ('view','like','unlike')
       OR (p_action = 'view' AND p_viewed_on IS NULL)
       OR (p_action <> 'view' AND p_viewed_on IS NOT NULL) THEN
        RAISE EXCEPTION 'invalid_interaction';
    END IF;

    -- Serialize writes/counts for this post, including view and like retries.
    SELECT * INTO v_post FROM public.posts WHERE id = p_post_id FOR UPDATE;
    IF NOT FOUND OR v_post.visibility IS NULL
       OR v_post.visibility NOT IN ('public','friends','private') THEN
        RAISE EXCEPTION 'post_not_available';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.users WHERE id = p_actor) THEN
        RAISE EXCEPTION 'post_not_available';
    END IF;
    IF v_post.user_id <> p_actor THEN
        IF v_post.visibility = 'private'
           OR EXISTS (
               SELECT 1 FROM public.user_blocks b
               WHERE (b.blocker_id = p_actor AND b.blocked_id = v_post.user_id)
                  OR (b.blocker_id = v_post.user_id AND b.blocked_id = p_actor)
           )
           OR (v_post.visibility = 'friends' AND NOT EXISTS (
               SELECT 1 FROM public.friendships f
               WHERE f.user_low_id = least(p_actor, v_post.user_id)
                 AND f.user_high_id = greatest(p_actor, v_post.user_id)
                 AND f.status = 'accepted'
           )) THEN
            RAISE EXCEPTION 'post_not_available';
        END IF;
    END IF;

    IF p_action = 'view' THEN
        INSERT INTO public.post_views(user_id, post_id, viewed_on)
        VALUES (p_actor, p_post_id, p_viewed_on)
        ON CONFLICT (user_id, post_id, viewed_on) DO NOTHING;
        IF FOUND THEN
            UPDATE public.posts SET view_count = coalesce(view_count, 0) + 1
            WHERE id = p_post_id RETURNING * INTO v_post;
        END IF;
        v_post.view_count := coalesce(v_post.view_count, 0);
        SELECT EXISTS (
            SELECT 1 FROM public.post_likes
            WHERE user_id = p_actor AND post_id = p_post_id
        ) INTO v_liked;
        RETURN jsonb_build_object(
            'post_id', p_post_id::text, 'post', to_jsonb(v_post),
            'liked', v_liked
        );
    END IF;

    IF p_action = 'like' THEN
        INSERT INTO public.post_likes(user_id, post_id)
        VALUES (p_actor, p_post_id)
        ON CONFLICT (user_id, post_id) DO NOTHING;
        v_liked := true;
    ELSE
        DELETE FROM public.post_likes WHERE user_id = p_actor AND post_id = p_post_id;
        v_liked := false;
    END IF;
    -- The post lock stays held until commit; no stale Python count overwrite.
    SELECT count(*) INTO v_count FROM public.post_likes WHERE post_id = p_post_id;
    UPDATE public.posts SET likes_count = v_count WHERE id = p_post_id;
    RETURN jsonb_build_object('post_id', p_post_id::text, 'liked', v_liked,
                              'likes_count', v_count);
END;
$function$;

CREATE OR REPLACE FUNCTION public.d40_create_community_post_v1(
    p_actor bigint, p_category text, p_title text, p_content text,
    p_is_anon boolean, p_visibility text
)
RETURNS jsonb
LANGUAGE plpgsql
SET search_path TO 'pg_catalog', 'public'
SET TimeZone TO 'UTC'
AS $function$
DECLARE
    v_post public.posts%ROWTYPE;
    v_event bigint;
    v_reward jsonb;
    v_now timestamptz;
BEGIN
    IF p_actor IS NULL OR p_actor <= 0
       OR p_category IS NULL OR p_category NOT IN ('share','question','thanks')
       OR p_title IS NULL OR char_length(p_title) > 80
       OR p_content IS NULL OR char_length(p_content) > 2000 OR btrim(p_content) = ''
       OR p_is_anon IS NULL OR p_visibility IS NULL
       OR p_visibility NOT IN ('public','friends','private') THEN
        RAISE EXCEPTION 'invalid_community_post';
    END IF;
    -- Match the existing reward lock ordering for the actor.
    PERFORM 1 FROM public.users WHERE id = p_actor FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'post_not_available'; END IF;
    v_now := clock_timestamp();
    INSERT INTO public.posts(user_id, category, title, content, is_anon, visibility,
                             created_at, comments_count, likes_count, view_count)
    VALUES (p_actor, p_category, p_title, p_content, p_is_anon, p_visibility,
            v_now, 0, 0, 0) RETURNING * INTO v_post;

    INSERT INTO public.quest_activity_events(user_id, activity_source, source_id, occurred_at)
    VALUES (p_actor, 'community_post', v_post.id::text, v_now)
    RETURNING id INTO v_event;
    v_reward := public.grant_activity_points(p_actor, v_event, 0);
    IF v_reward IS NULL OR jsonb_typeof(v_reward) <> 'object'
       OR jsonb_typeof(v_reward->'points_gained') IS DISTINCT FROM 'number' THEN
        RAISE EXCEPTION 'invalid_community_reward_response';
    END IF;
    -- Zero from the existing daily limit/cap/disabled rule is legitimate.
    -- A missing rule or an unexpected failure must not silently lose a reward.
    IF (v_reward->>'points_gained')::numeric > 0 THEN
        IF v_reward->>'reason' IS DISTINCT FROM 'granted' THEN
            RAISE EXCEPTION 'invalid_community_reward_response';
        END IF;
    ELSIF (v_reward->>'points_gained')::numeric <> 0
       OR coalesce(v_reward->>'reason','') NOT IN
          ('daily_limit','daily_point_cap','rule_disabled','zero_reward') THEN
        RAISE EXCEPTION 'community_reward_not_available';
    END IF;
    RETURN jsonb_build_object('post', to_jsonb(v_post));
END;
$function$;

REVOKE ALL ON FUNCTION public.d40_community_interaction_v1(bigint,bigint,text,date)
    FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.d40_create_community_post_v1(bigint,text,text,text,boolean,text)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.d40_community_interaction_v1(bigint,bigint,text,date)
    TO service_role;
GRANT EXECUTE ON FUNCTION public.d40_create_community_post_v1(bigint,text,text,text,boolean,text)
    TO service_role;
-- Fail the migration if a client role could still invoke either service RPC.
DO $check$
DECLARE v_fn oid;
BEGIN
    FOR v_fn IN
        SELECT p.oid FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname='public' AND p.proname IN
            ('d40_community_interaction_v1','d40_create_community_post_v1')
    LOOP
        IF has_function_privilege('anon',v_fn,'EXECUTE')
           OR has_function_privilege('authenticated',v_fn,'EXECUTE')
           OR NOT has_function_privilege('service_role',v_fn,'EXECUTE') THEN
            RAISE EXCEPTION 'Unsafe D40 community RPC grants';
        END IF;
    END LOOP;
END;
$check$;
COMMIT;

-- Read-only installation/ACL status (including user-table exposure audit).
SELECT 'RPC' AS section, p.proname AS item,
       jsonb_build_object(
           'anon_execute', has_function_privilege('anon',p.oid,'EXECUTE'),
           'authenticated_execute', has_function_privilege('authenticated',p.oid,'EXECUTE'),
           'service_role_execute', has_function_privilege('service_role',p.oid,'EXECUTE')
       ) AS details
FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='public'
  AND p.proname IN ('d40_community_interaction_v1','d40_create_community_post_v1')
UNION ALL
-- The uploaded audit had RLS disabled on users; check effective grants, not data.
SELECT 'USERS_ACL', r.rolname,
       jsonb_build_object(
           'rls_enabled', c.relrowsecurity,
           'can_read_any_column', has_any_column_privilege(r.oid,c.oid,'SELECT'),
           'can_insert_any_column', has_any_column_privilege(r.oid,c.oid,'INSERT'),
           'can_update_any_column', has_any_column_privilege(r.oid,c.oid,'UPDATE'),
           'can_delete', has_table_privilege(r.oid,c.oid,'DELETE')
       )
FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
CROSS JOIN pg_roles r
WHERE n.nspname='public' AND c.relname='users'
  AND r.rolname IN ('anon','authenticated')
ORDER BY section,item;
