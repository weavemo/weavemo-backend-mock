-- sql/D42-01-moment-frames.sql
-- Additive migration only. No data copying, storage bucket changes or economy writes.
BEGIN;
CREATE TABLE public.world_moment_frames (
    owner_id bigint NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    destination text NOT NULL CHECK (destination IN (
        'airplane','station','cruise','barn','lighthouse','hanok','observatory','windmill'
    )),
    post_id bigint NOT NULL REFERENCES public.posts(id) ON DELETE CASCADE,
    PRIMARY KEY (owner_id, destination)
);
ALTER TABLE public.world_moment_frames ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.world_moment_frames FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.world_moment_frames TO service_role;
COMMIT;
