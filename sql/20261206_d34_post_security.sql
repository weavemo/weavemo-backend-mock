-- sql/20261206_d34_post_security.sql
-- D34: Community post security and media integrity.

BEGIN;

ALTER TABLE public.posts
ENABLE ROW LEVEL SECURITY;

REVOKE ALL PRIVILEGES ON TABLE public.posts
FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.guard_post_media_insert_v1()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    post_visibility text;
BEGIN
    SELECT visibility
    INTO post_visibility
    FROM public.posts
    WHERE id = NEW.post_id
    FOR UPDATE;

    IF NOT FOUND
       OR post_visibility IS NULL
       OR post_visibility NOT IN (
           'public', 'friends', 'private'
       )
    THEN
        RAISE EXCEPTION 'Post is no longer available'
            USING ERRCODE = '23514';
    END IF;

    RETURN NEW;
END;
$function$;

REVOKE ALL ON FUNCTION public.guard_post_media_insert_v1()
FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.guard_post_media_insert_v1()
TO service_role;

DROP TRIGGER IF EXISTS guard_post_media_insert
ON public.post_media;

CREATE TRIGGER guard_post_media_insert
BEFORE INSERT ON public.post_media
FOR EACH ROW
EXECUTE FUNCTION public.guard_post_media_insert_v1();

COMMIT;