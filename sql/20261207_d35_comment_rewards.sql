-- sql/20261207_d35_comment_rewards.sql
BEGIN;
LOCK TABLE public.comments IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE public.posts IN SHARE ROW EXCLUSIVE MODE;
CREATE OR REPLACE FUNCTION public.d35_comment_effects_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, public AS $$
DECLARE
  author_id bigint;
  vis text;
  day_key date;
  event_id bigint;
  beneficiary bigint;
  counterpart bigint;
  rule_key text;
  grant_id bigint;
  result jsonb;
  ts timestamptz := clock_timestamp();
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.content <> '[deleted]' THEN
      UPDATE public.posts SET comments_count = greatest(0,coalesce(comments_count,0)-1) WHERE id=OLD.post_id;
    END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF OLD.content <> '[deleted]' AND NEW.content = '[deleted]' THEN
      UPDATE public.posts SET comments_count = greatest(0,coalesce(comments_count,0)-1) WHERE id=NEW.post_id;
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.content = '[deleted]' THEN RAISE EXCEPTION 'Reserved content'; END IF;
  SELECT user_id, visibility INTO author_id, vis FROM public.posts WHERE id=NEW.post_id FOR UPDATE;
  IF NOT FOUND OR vis NOT IN ('public','friends','private') OR vis IS NULL THEN RAISE EXCEPTION 'Post unavailable'; END IF;
  IF author_id <> NEW.user_id AND (vis='private' OR EXISTS (SELECT 1 FROM public.user_blocks WHERE (blocker_id=author_id AND blocked_id=NEW.user_id) OR (blocker_id=NEW.user_id AND blocked_id=author_id)) OR (vis='friends' AND NOT EXISTS (SELECT 1 FROM public.friendships WHERE user_low_id=least(author_id,NEW.user_id) AND user_high_id=greatest(author_id,NEW.user_id) AND status='accepted'))) THEN RAISE EXCEPTION 'Post unavailable'; END IF;
  UPDATE public.posts SET comments_count=coalesce(comments_count,0)+1 WHERE id=NEW.post_id;
  IF NOT coalesce(NEW.is_encouragement,false) THEN
    INSERT INTO public.quest_activity_events(user_id,activity_source,source_id,occurred_at) VALUES(NEW.user_id,'community_comment',NEW.id::text,ts) RETURNING id INTO event_id;
    PERFORM public.grant_activity_points(NEW.user_id,event_id,-420);
    RETURN NEW;
  END IF;
  IF NEW.is_anon THEN RAISE EXCEPTION 'Encouragement cannot be anonymous'; END IF;
  IF author_id=NEW.user_id THEN RETURN NEW; END IF;
  day_key := ((ts AT TIME ZONE 'UTC') - interval '7 hours')::date;
  -- Lock both users in deterministic order before granting either reward.
  PERFORM id FROM public.users WHERE id IN (author_id,NEW.user_id) ORDER BY id FOR UPDATE;
  INSERT INTO public.social_reward_pairs(sender_id,recipient_id,sender_local_date,recipient_local_date)
  VALUES(NEW.user_id,author_id,day_key,day_key) ON CONFLICT DO NOTHING;
  IF NOT FOUND THEN RETURN NEW; END IF;
  FOR beneficiary,counterpart,rule_key IN SELECT NEW.user_id,author_id,'encouragement_sent'::text UNION ALL SELECT author_id,NEW.user_id,'encouragement_received'::text LOOP
    INSERT INTO public.social_reward_grants(beneficiary_id,counterpart_id,reward_key,reward_local_date)
    VALUES(beneficiary,counterpart,rule_key,day_key) ON CONFLICT DO NOTHING RETURNING id INTO grant_id;
    IF FOUND THEN
      INSERT INTO public.quest_activity_events(user_id,activity_source,source_id,occurred_at) VALUES(beneficiary,rule_key,'social:'||grant_id::text,ts) RETURNING id INTO event_id;
      result := public.grant_activity_points(beneficiary,event_id,-420);
      IF coalesce((result->>'points_gained')::integer,0)=0 THEN
        DELETE FROM public.social_reward_grants WHERE id=grant_id;
      END IF;
    END IF;
  END LOOP;
  RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION public.d35_comment_effects_v1() FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.d35_comment_effects_v1() TO service_role;
DROP TRIGGER IF EXISTS d35_comment_effects ON public.comments;
CREATE TRIGGER d35_comment_effects AFTER INSERT OR UPDATE OF content OR DELETE ON public.comments FOR EACH ROW EXECUTE FUNCTION public.d35_comment_effects_v1();
UPDATE public.posts p SET comments_count=(SELECT count(*) FROM public.comments c WHERE c.post_id=p.id AND c.content <> '[deleted]');
COMMIT;
