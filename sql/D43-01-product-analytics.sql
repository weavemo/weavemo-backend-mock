-- sql/D43-01-product-analytics.sql
-- Product analytics: read existing committed domain records, store only
-- coarse foreground UI events. All dates are UTC; no content or media fields.
BEGIN;

CREATE TABLE public.d43_ui_events (
    user_id bigint NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    event_day date NOT NULL,
    event_name text NOT NULL CHECK (
        event_name IN ('return','world','egg_tapped','egg_cracked')
    ),
    first_seen_at timestamptz NOT NULL,
    PRIMARY KEY (user_id, event_day, event_name),
    CHECK (event_day = (first_seen_at AT TIME ZONE 'UTC')::date)
);
CREATE INDEX d43_ui_events_day_idx ON public.d43_ui_events(event_day);
ALTER TABLE public.d43_ui_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.d43_ui_events FROM PUBLIC, anon, authenticated, service_role;

CREATE TABLE public.d43_retention_state (
    singleton boolean PRIMARY KEY CHECK (singleton),
    last_pruned_day date NOT NULL
);
INSERT INTO public.d43_retention_state VALUES (true, DATE '1970-01-01');
ALTER TABLE public.d43_retention_state ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.d43_retention_state FROM PUBLIC, anon, authenticated, service_role;

-- Physical deletion on first eligible ingest each UTC day, or when run by
-- the service-only maintenance job. No business table is pruned.
CREATE FUNCTION public.d43_prune_ui_events_v1()
RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    v_day date := (clock_timestamp() AT TIME ZONE 'UTC')::date;
    v_removed bigint := 0;
BEGIN
    UPDATE public.d43_retention_state
    SET last_pruned_day = v_day
    WHERE singleton AND last_pruned_day < v_day;
    IF FOUND THEN
        DELETE FROM public.d43_ui_events
        WHERE event_day < v_day - 89;
        GET DIAGNOSTICS v_removed = ROW_COUNT;
    END IF;
    RETURN v_removed;
END;
$$;
REVOKE ALL ON FUNCTION public.d43_prune_ui_events_v1()
FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.d43_prune_ui_events_v1() TO service_role;

CREATE FUNCTION public.d43_record_ui_event_v1(p_user_id bigint, p_event_name text)
RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    v_now timestamptz := clock_timestamp();
    v_day date := (v_now AT TIME ZONE 'UTC')::date;
    v_recorded boolean;
BEGIN
    IF p_user_id IS NULL OR p_user_id <= 0 OR p_event_name IS NULL
       OR p_event_name NOT IN ('return','world','egg_tapped','egg_cracked') THEN
        RAISE EXCEPTION 'invalid analytics event' USING ERRCODE = '22023';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM public.users WHERE id = p_user_id) THEN
        RAISE EXCEPTION 'invalid analytics user' USING ERRCODE = '22023';
    END IF;

    -- These are observations, not proof of hatching, and cannot grant rewards.
    IF p_event_name IN ('egg_tapped','egg_cracked') AND NOT EXISTS (
        SELECT 1 FROM public.companion_lifecycles
        WHERE user_id = p_user_id AND stage = 'egg'
    ) THEN
        RAISE EXCEPTION 'invalid analytics state' USING ERRCODE = '22023';
    END IF;

    INSERT INTO public.d43_ui_events(user_id, event_day, event_name, first_seen_at)
    VALUES (p_user_id, v_day, p_event_name, v_now)
    ON CONFLICT (user_id, event_day, event_name) DO NOTHING;
    v_recorded := FOUND;
    IF EXISTS (
        SELECT 1 FROM public.d43_retention_state
        WHERE singleton AND last_pruned_day < v_day
    ) THEN
        PERFORM public.d43_prune_ui_events_v1();
    END IF;
    RETURN jsonb_build_object('ok', true, 'recorded', v_recorded);
END;
$$;
REVOKE ALL ON FUNCTION public.d43_record_ui_event_v1(bigint,text)
FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.d43_record_ui_event_v1(bigint,text) TO service_role;

-- No raw event endpoint or grant. Only grouped counts leave this function.
-- Historical server metrics describe surviving authoritative records, not an
-- immutable audit log. No copy/backfill of user data is performed.
CREATE FUNCTION public.d43_admin_metrics_v1(p_start_day date, p_end_day date)
RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public
AS $$
DECLARE
    v_today date := (statement_timestamp() AT TIME ZONE 'UTC')::date;
    v_start timestamptz;
    v_end timestamptz;
BEGIN
    IF p_start_day IS NULL OR p_end_day IS NULL
       OR p_start_day > p_end_day OR p_end_day > v_today
       OR p_start_day < v_today - 89 OR p_end_day - p_start_day > 30 THEN
        RAISE EXCEPTION 'invalid analytics range' USING ERRCODE = '22023';
    END IF;
    v_start := p_start_day::timestamp AT TIME ZONE 'UTC';
    v_end := (p_end_day + 1)::timestamp AT TIME ZONE 'UTC';

    RETURN (
        WITH event_names(name) AS (
            VALUES ('signup'),('mood'),('world'),('post'),('friend'),('return'),
                   ('egg_created'),('egg_tapped'),('egg_cracked'),('egg_hatched'),
                   ('companion_cared'),('item_purchased'),('mystery_claimed')
        ), source_events(user_id, name, source_key, occurred_at) AS (
            SELECT id, 'signup', id::text, created_at AT TIME ZONE 'UTC'
            FROM public.users
            WHERE created_at >= p_start_day::timestamp
              AND created_at < (p_end_day + 1)::timestamp
            UNION ALL
            SELECT user_id, 'mood', id::text, recorded_at AT TIME ZONE 'UTC'
            FROM public.moods
            WHERE recorded_at >= p_start_day::timestamp
              AND recorded_at < (p_end_day + 1)::timestamp
            UNION ALL
            SELECT user_id, 'post', id::text, created_at AT TIME ZONE 'UTC'
            FROM public.posts
            WHERE created_at >= p_start_day::timestamp
              AND created_at < (p_end_day + 1)::timestamp
            UNION ALL
            SELECT user_low_id, 'friend', id::text, accepted_at
            FROM public.friendships
            WHERE status = 'accepted' AND accepted_at >= v_start AND accepted_at < v_end
            UNION ALL
            SELECT user_high_id, 'friend', id::text, accepted_at
            FROM public.friendships
            WHERE status = 'accepted' AND accepted_at >= v_start AND accepted_at < v_end
            UNION ALL
            SELECT user_id, 'egg_created', id::text, created_at
            FROM public.companion_lifecycles
            WHERE created_at >= v_start AND created_at < v_end
            UNION ALL
            SELECT user_id, 'egg_hatched', id::text, hatched_at
            FROM public.companion_lifecycles
            WHERE hatched_at >= v_start AND hatched_at < v_end
            UNION ALL
            SELECT user_id, 'companion_cared', request_id::text, created_at
            FROM public.companion_energy_requests
            WHERE created_at >= v_start AND created_at < v_end
              AND action IN ('feed','water','play','sleep','comfort','praise')
              AND result->'ok' = 'true'::jsonb AND result->'completed' = 'true'::jsonb
            UNION ALL
            SELECT buyer_id, 'item_purchased', 'shop:' || id::text, created_at
            FROM public.shop_orders
            WHERE created_at >= v_start AND created_at < v_end
            UNION ALL
            SELECT user_id, 'item_purchased', 'companion:' || request_id::text, created_at
            FROM public.companion_shop_bulk_requests
            WHERE created_at >= v_start AND created_at < v_end
              AND result->'ok' = 'true'::jsonb
            UNION ALL
            SELECT user_id, 'item_purchased', 'egg:' || id::text, created_at
            FROM public.world_egg_acquisitions
            WHERE acquisition_type = 'purchase'
              AND created_at >= v_start AND created_at < v_end
            UNION ALL
            SELECT user_id, 'mystery_claimed', id::text, completed_at
            FROM public.d26_mystery_entries
            WHERE completed_at >= v_start AND completed_at < v_end
            UNION ALL
            SELECT user_id, event_name, event_day::text, first_seen_at
            FROM public.d43_ui_events
            WHERE event_day BETWEEN p_start_day AND p_end_day
        ), unique_events AS (
            SELECT user_id, name, source_key, min(occurred_at) AS occurred_at
            FROM source_events
            WHERE user_id IS NOT NULL AND source_key IS NOT NULL AND occurred_at IS NOT NULL
            GROUP BY user_id, name, source_key
        ), dated_events AS (
            SELECT user_id, name, occurred_at,
                   (occurred_at AT TIME ZONE 'UTC')::date AS event_day
            FROM unique_events
        ), days AS (
            SELECT p_start_day + n AS day
            FROM generate_series(0, p_end_day - p_start_day) AS n
        ), day_counts AS (
            SELECT event_day, name, count(*) AS events, count(DISTINCT user_id) AS users
            FROM dated_events GROUP BY event_day, name
        ), day_active AS (
            SELECT event_day, count(DISTINCT user_id) AS dau
            FROM dated_events WHERE name = 'return' GROUP BY event_day
        ), daily AS (
            SELECT d.day, coalesce(a.dau,0) AS dau,
                jsonb_object_agg(e.name, jsonb_build_object(
                    'events', coalesce(c.events,0), 'users', coalesce(c.users,0)
                )) AS events
            FROM days d CROSS JOIN event_names e
            LEFT JOIN day_counts c ON c.event_day = d.day AND c.name = e.name
            LEFT JOIN day_active a ON a.event_day = d.day
            GROUP BY d.day,a.dau
        ), period_counts AS (
            SELECT name, count(*) AS events, count(DISTINCT user_id) AS users
            FROM dated_events GROUP BY name
        ), totals AS (
            SELECT jsonb_object_agg(e.name, jsonb_build_object(
                'events', coalesce(c.events,0), 'users', coalesce(c.users,0)
            )) AS events
            FROM event_names e LEFT JOIN period_counts c ON c.name = e.name
        ), signup_cohort AS (
            SELECT user_id, occurred_at FROM unique_events WHERE name = 'signup'
        ), cohort_flags AS (
            SELECT s.user_id,
                bool_or(e.name = 'mood') AS mood,
                bool_or(e.name = 'world') AS world,
                bool_or(e.name = 'post') AS post,
                bool_or(e.name = 'friend') AS friend,
                bool_or(e.name = 'return' AND e.event_day >
                    (s.occurred_at AT TIME ZONE 'UTC')::date) AS returned_later
            FROM signup_cohort s
            LEFT JOIN dated_events e ON e.user_id = s.user_id AND e.occurred_at >= s.occurred_at
            GROUP BY s.user_id
        ), egg_cohort AS (
            SELECT id,user_id,created_at,hatched_at
            FROM public.companion_lifecycles
            WHERE created_at >= v_start AND created_at < v_end
        ), egg_flags AS (
            SELECT c.id,
                coalesce(c.hatched_at >= c.created_at AND c.hatched_at < v_end,false) AS hatched,
                coalesce(c.hatched_at >= c.created_at AND c.hatched_at < v_end,false)
                AND EXISTS (
                    SELECT 1 FROM public.companion_energy_requests r
                    WHERE r.user_id = c.user_id AND r.lifecycle_id = c.id
                      AND r.created_at >= c.hatched_at AND r.created_at < v_end
                      AND r.action IN ('feed','water','play','sleep','comfort','praise')
                      AND r.result->'ok' = 'true'::jsonb
                      AND r.result->'completed' = 'true'::jsonb
                ) AS cared
            FROM egg_cohort c
        )
        SELECT jsonb_build_object(
            'ok', true,
            'start_day', p_start_day,
            'end_day', p_end_day,
            'timezone', 'UTC',
            'active_users', (SELECT count(DISTINCT user_id) FROM dated_events WHERE name = 'return'),
            'days', (SELECT jsonb_agg(jsonb_build_object(
                'day', day, 'dau', dau, 'events', events
            ) ORDER BY day) FROM daily),
            'totals', (SELECT events FROM totals),
            'signup_cohort', (SELECT jsonb_build_object(
                'signed_up', count(*),
                'mood_users', count(*) FILTER (WHERE mood),
                'world_users', count(*) FILTER (WHERE world),
                'post_users', count(*) FILTER (WHERE post),
                'friend_users', count(*) FILTER (WHERE friend),
                'returned_later_users', count(*) FILTER (WHERE returned_later)
            ) FROM cohort_flags),
            'egg_funnel', (SELECT jsonb_build_object(
                'created', count(*),
                'hatched', count(*) FILTER (WHERE hatched),
                'cared', count(*) FILTER (WHERE cared)
            ) FROM egg_flags)
        )
    );
END;
$$;
REVOKE ALL ON FUNCTION public.d43_admin_metrics_v1(date,date)
FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.d43_admin_metrics_v1(date,date) TO service_role;

-- Smoke checks before commit. Synthetic UI data uses an existing valid FK,
-- stays inside this savepoint, and is rolled back. No domain table is written.
SAVEPOINT d43_smoke;
DO $$
DECLARE
    v_uid bigint;
    v_today date := (clock_timestamp() AT TIME ZONE 'UTC')::date;
    v_first jsonb;
    v_second jsonb;
    v_metrics jsonb;
BEGIN
    IF has_table_privilege('anon','public.d43_ui_events','SELECT,INSERT,UPDATE,DELETE')
       OR has_table_privilege('authenticated','public.d43_ui_events','SELECT,INSERT,UPDATE,DELETE')
       OR has_table_privilege('service_role','public.d43_ui_events','SELECT,INSERT,UPDATE,DELETE')
       OR has_table_privilege('anon','public.d43_retention_state','SELECT,INSERT,UPDATE,DELETE')
       OR has_table_privilege('authenticated','public.d43_retention_state','SELECT,INSERT,UPDATE,DELETE')
       OR has_function_privilege('anon','public.d43_record_ui_event_v1(bigint,text)','EXECUTE')
       OR has_function_privilege('authenticated','public.d43_record_ui_event_v1(bigint,text)','EXECUTE')
       OR has_function_privilege('anon','public.d43_admin_metrics_v1(date,date)','EXECUTE')
       OR has_function_privilege('authenticated','public.d43_admin_metrics_v1(date,date)','EXECUTE')
       OR has_function_privilege('anon','public.d43_prune_ui_events_v1()','EXECUTE')
       OR has_function_privilege('authenticated','public.d43_prune_ui_events_v1()','EXECUTE')
       OR NOT has_function_privilege('service_role','public.d43_record_ui_event_v1(bigint,text)','EXECUTE')
       OR NOT has_function_privilege('service_role','public.d43_admin_metrics_v1(date,date)','EXECUTE') THEN
        RAISE EXCEPTION 'D43 privilege guard failed';
    END IF;
    SELECT id INTO v_uid FROM public.users ORDER BY id LIMIT 1;
    IF v_uid IS NOT NULL THEN
        INSERT INTO public.d43_ui_events(user_id,event_day,event_name,first_seen_at)
        VALUES (v_uid,v_today-90,'return',(v_today-90)::timestamp AT TIME ZONE 'UTC');
        v_first := public.d43_record_ui_event_v1(v_uid,'return');
        v_second := public.d43_record_ui_event_v1(v_uid,'return');
        IF (v_first->'recorded') IS DISTINCT FROM 'true'::jsonb OR (v_second->'recorded') IS DISTINCT FROM 'false'::jsonb
           OR EXISTS (SELECT 1 FROM public.d43_ui_events WHERE event_day < v_today-89) THEN
            RAISE EXCEPTION 'D43 dedup or retention guard failed';
        END IF;
    END IF;
    v_metrics := public.d43_admin_metrics_v1(v_today,v_today);
    IF (v_metrics->'ok') IS DISTINCT FROM 'true'::jsonb OR jsonb_array_length(v_metrics->'days') IS DISTINCT FROM 1
       OR NOT (v_metrics->'totals' ? 'egg_cracked') THEN
        RAISE EXCEPTION 'D43 metrics contract failed';
    END IF;
END;
$$;
ROLLBACK TO SAVEPOINT d43_smoke;
RELEASE SAVEPOINT d43_smoke;
COMMIT;

SELECT 'D43-03 PASS' AS final_status,
       (SELECT relrowsecurity FROM pg_class WHERE oid='public.d43_ui_events'::regclass) AS rls_enabled,
       has_table_privilege('anon','public.d43_ui_events','SELECT') AS anon_access,
       has_table_privilege('authenticated','public.d43_ui_events','SELECT') AS authenticated_access,
       has_function_privilege('service_role','public.d43_record_ui_event_v1(bigint,text)','EXECUTE') AS service_role_record,
       (SELECT count(*) FROM public.d43_ui_events) AS initial_ui_rows;
