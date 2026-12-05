-- sql/20261204_adventure_daily_travel.sql
BEGIN;

ALTER TABLE public.adventure_journeys
     ADD COLUMN IF NOT EXISTS travel_cursor_at timestamptz;

CREATE OR REPLACE FUNCTION public.adventure_arrival_decide_v1(p_user_id bigint, p_action text)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
  j public.adventure_journeys%ROWTYPE;
  a public.adventure_arrivals%ROWTYPE;
  ts timestamptz := clock_timestamp();
  target_decision text;
BEGIN
  IF p_action NOT IN ('settle', 'continue') THEN
    RAISE EXCEPTION 'Invalid action';
  END IF;

  target_decision := CASE
    WHEN p_action = 'settle' THEN 'settled'
    ELSE 'continued'
  END;

  SELECT * INTO j
  FROM public.adventure_journeys
  WHERE user_id = p_user_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Journey not found';
  END IF;

  SELECT * INTO a
  FROM public.adventure_arrivals
  WHERE user_id = p_user_id
    AND region = j.region
  FOR UPDATE;

  IF NOT FOUND OR a.discovered_at IS NULL OR ts < a.due_at THEN
    RAISE EXCEPTION 'Arrival not ready';
  END IF;

  IF a.decision IS NOT NULL THEN
    IF a.decision <> target_decision THEN
      RAISE EXCEPTION 'Decision already final';
    END IF;

    RETURN jsonb_build_object(
      'decision', a.decision,
      'region', a.region,
      'destinationKey', a.destination_key
    );
  END IF;

  IF p_action = 'continue' AND j.region >= 8 THEN
    RAISE EXCEPTION 'No further region';
  END IF;

  UPDATE public.adventure_arrivals
  SET decision = target_decision,
      decided_at = ts
  WHERE user_id = p_user_id
    AND region = j.region;

  IF p_action = 'continue' THEN
    UPDATE public.adventure_journeys
    SET region = j.region + 1,
        distance = 0,
        started_at = ts,
        updated_at = ts
    WHERE user_id = p_user_id;

    INSERT INTO public.adventure_travel_permissions
      (user_id, region, allowed_distance)
    VALUES
      (p_user_id, j.region + 1, 3)
    ON CONFLICT (user_id, region) DO NOTHING;
  END IF;

  RETURN jsonb_build_object(
    'decision', target_decision,
    'region', a.region,
    'destinationKey', a.destination_key
  );
END;
$function$
;

CREATE OR REPLACE FUNCTION public.adventure_arrival_v1(p_user_id bigint, p_action text DEFAULT 'read'::text)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    j public.adventure_journeys%ROWTYPE;
    a public.adventure_arrivals%ROWTYPE;
    verified_count integer;
    chosen text;
    ts timestamptz := clock_timestamp();
BEGIN
    IF p_action <> 'read' THEN
        RAISE EXCEPTION 'Arrival decisions not enabled yet';
    END IF;

    SELECT * INTO j
    FROM public.adventure_journeys
    WHERE user_id = p_user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    -- Preserve previously discovered destinations.
    SELECT * INTO a
    FROM public.adventure_arrivals
    WHERE user_id = p_user_id
      AND region = j.region;

    IF a.discovered_at IS NOT NULL THEN
        RETURN jsonb_build_object(
            'region', a.region,
            'destinationKey', a.destination_key,
            'dueAt', a.due_at,
            'ready', true,
            'discovered', true,
            'decision', a.decision
        );
    END IF;

    SELECT count(DISTINCT gate) INTO verified_count
    FROM public.adventure_puzzle_progress
    WHERE user_id = p_user_id
      AND region = j.region
      AND gate BETWEEN 1 AND 5
      AND status = 'completed'
      AND verified_at IS NOT NULL;

    IF verified_count <> 5 THEN
        RETURN NULL;
    END IF;

    -- Arrival requires completion of the final travel segment.
    IF j.distance < 18 THEN
        RETURN jsonb_build_object(
            'region', j.region,
            'destinationKey', NULL,
            'dueAt', NULL,
            'ready', false,
            'discovered', false,
            'decision', NULL
        );
    END IF;

    IF a.user_id IS NULL THEN
        SELECT destination_key INTO chosen
        FROM public.adventure_available_destinations
        WHERE enabled = true
        ORDER BY destination_key
        LIMIT 1;

        IF chosen IS NULL THEN
            RAISE EXCEPTION 'No enabled destination';
        END IF;

        INSERT INTO public.adventure_arrivals (
            user_id,
            region,
            destination_key,
            due_at,
            discovered_at
        )
        VALUES (
            p_user_id,
            j.region,
            chosen,
            ts,
            ts
        )
        ON CONFLICT (user_id, region) DO NOTHING;
    END IF;

    UPDATE public.adventure_arrivals
    SET due_at = ts,
        discovered_at = ts
    WHERE user_id = p_user_id
      AND region = j.region
      AND discovered_at IS NULL;

    SELECT * INTO a
    FROM public.adventure_arrivals
    WHERE user_id = p_user_id
      AND region = j.region;

    RETURN jsonb_build_object(
        'region', a.region,
        'destinationKey', a.destination_key,
        'dueAt', a.due_at,
        'ready', true,
        'discovered', true,
        'decision', a.decision
    );
END;
$function$
;

CREATE OR REPLACE FUNCTION public.adventure_depart_gate_v1(p_user_id bigint, p_region integer, p_gate integer)
 RETURNS boolean
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    j public.adventure_journeys%ROWTYPE;
    allowed double precision;
    target_distance double precision;
    ts timestamptz;
BEGIN
    IF p_region NOT BETWEEN 1 AND 8
       OR p_gate NOT BETWEEN 1 AND 5 THEN
        RETURN false;
    END IF;

    SELECT * INTO j
    FROM public.adventure_journeys
    WHERE user_id = p_user_id
    FOR UPDATE;

    IF NOT FOUND
       OR j.region <> p_region
       OR j.distance < p_gate * 3 THEN
        RETURN false;
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM public.adventure_puzzle_progress
        WHERE user_id = p_user_id
          AND region = p_region
          AND gate = p_gate
          AND status = 'completed'
          AND verified_at IS NOT NULL
    ) THEN
        RETURN false;
    END IF;

    SELECT allowed_distance INTO allowed
    FROM public.adventure_travel_permissions
    WHERE user_id = p_user_id
      AND region = p_region;

    allowed := COALESCE(allowed, 3);
    target_distance := LEAST(18, (p_gate + 1) * 3);

    -- Repeated departure must not reset the clock.
    IF allowed >= target_distance THEN
        RETURN true;
    END IF;

    ts := clock_timestamp();

    INSERT INTO public.adventure_travel_permissions
        (user_id, region, allowed_distance)
    VALUES
        (p_user_id, p_region, target_distance)
    ON CONFLICT (user_id, region)
    DO UPDATE SET allowed_distance =
        GREATEST(
            adventure_travel_permissions.allowed_distance,
            EXCLUDED.allowed_distance
        );

    UPDATE public.adventure_journeys
    SET updated_at = ts,
        travel_cursor_at = ts
    WHERE user_id = p_user_id;

    RETURN true;
END;
$function$
;

CREATE OR REPLACE FUNCTION public.adventure_sync_departure_v1()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
 SET "TimeZone" TO 'UTC'
AS $function$
DECLARE
    latest_energy smallint;
    latest_id bigint;
    departure_time timestamptz;
    is_departure boolean := false;
BEGIN
    IF TG_OP = 'INSERT' THEN
        is_departure := true;
        departure_time := NEW.started_at;
    ELSE
        IF NEW.region IS DISTINCT FROM OLD.region THEN
            is_departure := true;
            departure_time := NEW.started_at;
        ELSIF NEW.travel_cursor_at IS DISTINCT FROM OLD.travel_cursor_at
            AND NEW.distance = OLD.distance
            AND NEW.travel_cursor_at = NEW.updated_at
            AND NEW.travel_cursor_at IS NOT NULL
            AND OLD.travel_cursor_at IS NOT NULL
        THEN
            is_departure := true;
            departure_time := NEW.travel_cursor_at;
        END IF;
    END IF;

    IF NOT is_departure THEN
        RETURN NEW;
    END IF;

    NEW.travel_cursor_at := departure_time;

    SELECT m.id, m.energy
    INTO latest_id, latest_energy
    FROM public.moods m
    WHERE m.user_id = NEW.user_id
      AND m.recorded_at <= (departure_time AT TIME ZONE 'UTC')
    ORDER BY m.recorded_at DESC, m.id DESC
    LIMIT 1;

    IF FOUND THEN
        NEW.energy := latest_energy;
        NEW.last_mood_id := latest_id;
    END IF;

    RETURN NEW;
END;
$function$
;

CREATE OR REPLACE FUNCTION public.depart_companion_v1(p_user_id bigint, p_journey jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
 SET "TimeZone" TO 'UTC'
AS $function$
DECLARE status jsonb; row public.adventure_journeys%ROWTYPE;
BEGIN
 PERFORM 1 FROM public.users WHERE id=p_user_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'User not found'; END IF;
 -- Preserve previously started journeys, including developer testing records.
 IF EXISTS(SELECT 1 FROM public.adventure_journeys WHERE user_id=p_user_id) THEN
  RETURN jsonb_build_object('ok',true,'already_started',true);
 END IF;
 status:=public.get_companion_energy_status(p_user_id);
 IF status->>'stage'='egg' OR NOT COALESCE((status->>'ready_to_depart')::boolean,false)
    OR (status->>'energy')::numeric<70 THEN
  RETURN jsonb_build_object('ok',false,'reason','companion_not_ready','progress',status);
 END IF;
 row:=jsonb_populate_record(NULL::public.adventure_journeys,p_journey);
 IF row.user_id IS DISTINCT FROM p_user_id OR row.region<>1 OR row.distance<>0 THEN RAISE EXCEPTION 'Invalid journey'; END IF;
 INSERT INTO public.adventure_journeys(user_id,region,distance,direction,energy,last_mood_id,started_at,updated_at)
 VALUES(p_user_id,1,0,row.direction,row.energy,row.last_mood_id,row.started_at,row.updated_at);
 UPDATE public.companion_energy_state SET departed_at=clock_timestamp() WHERE lifecycle_id=(status->>'lifecycle_id')::uuid;
 RETURN jsonb_build_object('ok',true,'already_started',false);
END;
$function$
;

DROP TRIGGER IF EXISTS adventure_sync_departure
     ON public.adventure_journeys;

CREATE TRIGGER adventure_sync_departure BEFORE INSERT OR UPDATE ON public.adventure_journeys FOR EACH ROW EXECUTE FUNCTION adventure_sync_departure_v1();

COMMIT;
