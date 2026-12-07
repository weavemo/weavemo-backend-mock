-- sql/20261207_d37_sanctuary_visits.sql

BEGIN;

CREATE TABLE IF NOT EXISTS public.sanctuary_visit_settings (
    user_id bigint PRIMARY KEY
        REFERENCES public.users(id) ON DELETE CASCADE,
    allow_friends boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.sanctuary_visit_settings
    ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.sanctuary_visit_settings
    FROM PUBLIC, anon, authenticated;

GRANT SELECT, INSERT, UPDATE, DELETE
    ON TABLE public.sanctuary_visit_settings
    TO service_role;

CREATE OR REPLACE FUNCTION public.get_sanctuary_visit_v1(
    p_visitor bigint,
    p_owner bigint
)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path TO 'pg_catalog', 'public'
AS $function$
    SELECT jsonb_build_object(
        'owner_id', u.id::text,
        'nickname', u.nickname,
        'destination', a.destination_key,
        'region', a.region,
        'decor_state', d.state
    )
    FROM public.users u
    JOIN public.sanctuary_visit_settings s
        ON s.user_id = u.id
       AND s.allow_friends = true
    JOIN public.adventure_arrivals a
        ON a.user_id = u.id
       AND a.decision = 'settled'
       AND a.discovered_at IS NOT NULL
    LEFT JOIN public.decor_cabins d
        ON d.user_id = u.id
       AND d.destination = a.destination_key
    WHERE u.id = p_owner
      AND p_visitor <> p_owner
      AND EXISTS (
          SELECT 1
          FROM public.friendships f
          WHERE f.user_low_id = LEAST(p_visitor, p_owner)
            AND f.user_high_id = GREATEST(p_visitor, p_owner)
            AND f.status = 'accepted'
      )
      AND NOT EXISTS (
          SELECT 1
          FROM public.user_blocks b
          WHERE
              (b.blocker_id = p_visitor
               AND b.blocked_id = p_owner)
              OR
              (b.blocker_id = p_owner
               AND b.blocked_id = p_visitor)
      )
    ORDER BY a.region DESC
    LIMIT 1;
$function$;

REVOKE ALL ON FUNCTION
    public.get_sanctuary_visit_v1(bigint, bigint)
    FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION
    public.get_sanctuary_visit_v1(bigint, bigint)
    TO service_role;

COMMIT;
