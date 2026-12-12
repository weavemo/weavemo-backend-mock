-- W02: live function and trigger definitions. Apply after data migration.

BEGIN;

SET LOCAL search_path TO public, pg_catalog;

CREATE OR REPLACE FUNCTION public.get_world_cycle_v2(p_user_id bigint)
 RETURNS jsonb
 LANGUAGE plpgsql
 STABLE
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_enabled boolean;
    v_cycle public.world_cycle_state%ROWTYPE;
    v_companion public.user_companions%ROWTYPE;
    v_lifecycle public.companion_lifecycles%ROWTYPE;
    v_energy public.companion_energy_state%ROWTYPE;
    v_journey public.world_journeys%ROWTYPE;
    v_arrival public.world_journey_arrivals%ROWTYPE;

    v_sanctuary_count bigint := 0;
    v_resident_count bigint := 0;
    v_species_count bigint := 0;

    v_free_egg_used boolean := false;
    v_has_cycle boolean := false;
    v_state text;
    v_entry text;
    v_can_claim_free boolean := false;
    v_can_purchase boolean := false;

BEGIN

    IF p_user_id IS NULL OR NOT EXISTS (
        SELECT 1
        FROM public.users
        WHERE id = p_user_id
    ) THEN
        RAISE EXCEPTION 'User not found';
    END IF;

    SELECT enabled
    INTO STRICT v_enabled
    FROM public.world_v2_settings
    WHERE key = 'default';

    SELECT *
    INTO v_cycle
    FROM public.world_cycle_state
    WHERE user_id = p_user_id;

    v_has_cycle := FOUND;

    SELECT count(*)
    INTO v_sanctuary_count
    FROM public.world_sanctuaries
    WHERE user_id = p_user_id;

    SELECT
        count(*),
        count(DISTINCT l.species_key)
    INTO
        v_resident_count,
        v_species_count
    FROM public.world_bird_residences r
    JOIN public.companion_lifecycles l
        ON l.id = r.lifecycle_id
        AND l.user_id = r.user_id
    WHERE r.user_id = p_user_id;


    -- 1. 아직 월드를 시작하지 않은 사용자

    IF NOT v_has_cycle THEN

        IF EXISTS (
            SELECT 1
            FROM public.user_worlds
            WHERE user_id = p_user_id
        ) THEN
            RAISE EXCEPTION 'Missing world cycle state';
        END IF;

        v_state := 'first_egg';
        v_can_claim_free := true;


    -- 2. 기존 월드 사용자

    ELSE

        v_free_egg_used := v_cycle.free_egg_used;

        IF v_cycle.cycle_status = 'idle' THEN

            IF EXISTS (
                SELECT 1
                FROM public.world_journeys
                WHERE user_id = p_user_id
                  AND status = 'active'
            ) THEN
                RAISE EXCEPTION 'Idle cycle has active journey';
            END IF;

            IF NOT v_free_egg_used THEN

                v_state := 'first_egg';
                v_can_claim_free := true;

            ELSIF v_sanctuary_count > 0 THEN

                v_state := 'settled';
                v_can_purchase := true;

            ELSE

                v_state := 'failed';
                v_can_purchase := true;

            END IF;


        -- 3. 육성 또는 여행 중인 사용자

        ELSE

            SELECT *
            INTO STRICT v_lifecycle
            FROM public.companion_lifecycles
            WHERE user_id = p_user_id
              AND id = v_cycle.active_lifecycle_id;

            SELECT *
            INTO STRICT v_companion
            FROM public.user_companions
            WHERE user_id = p_user_id
              AND lifecycle_id = v_cycle.active_lifecycle_id;

            SELECT *
            INTO v_energy
            FROM public.companion_energy_state
            WHERE user_id = p_user_id
              AND lifecycle_id = v_cycle.active_lifecycle_id;

            IF EXISTS (
                SELECT 1
                FROM public.world_bird_residences
                WHERE lifecycle_id =
                    v_cycle.active_lifecycle_id
            ) THEN
                RAISE EXCEPTION 'Resident bird marked active';
            END IF;


            -- 4. 여행 상태

            IF v_cycle.cycle_status = 'traveling' THEN

                SELECT *
                INTO STRICT v_journey
                FROM public.world_journeys
                WHERE user_id = p_user_id
                  AND lifecycle_id =
                      v_cycle.active_lifecycle_id
                  AND status = 'active';

                IF v_companion.stage <> 'grown'
                   OR v_lifecycle.growth_phase <> 6
                   OR v_energy.departed_at IS NULL
                   OR v_energy.failed_at IS NOT NULL
                THEN
                    RAISE EXCEPTION 'Invalid traveling bird';
                END IF;

                SELECT *
                INTO v_arrival
                FROM public.world_journey_arrivals
                WHERE journey_id = v_journey.id
                  AND region = v_journey.region;

                IF v_arrival.discovered_at IS NOT NULL
                   AND v_arrival.decision IS NULL
                THEN
                    v_state := 'arrival_choice';
                ELSE
                    v_state := 'traveling';
                END IF;


            -- 5. 육성 상태

            ELSIF v_cycle.cycle_status = 'raising' THEN

                IF EXISTS (
                    SELECT 1
                    FROM public.world_journeys
                    WHERE user_id = p_user_id
                      AND status = 'active'
                ) THEN
                    RAISE EXCEPTION
                        'Raising cycle has active journey';
                END IF;

                IF v_lifecycle.stage = 'failed'
                   OR v_energy.failed_at IS NOT NULL
                THEN

                    v_state := 'failed';

                ELSIF v_energy.departed_at IS NOT NULL THEN

                    RAISE EXCEPTION
                        'Raising bird already departed';

                ELSIF v_companion.stage = 'egg' THEN

                    v_state := 'egg';

                ELSIF v_companion.stage = 'grown'
                    AND v_lifecycle.growth_phase = 6
                    AND v_energy.ready_at IS NOT NULL
                    AND v_energy.energy >= 70
                THEN

                    v_state := 'ready';

                ELSE

                    v_state := 'growing';

                END IF;

            ELSE

                RAISE EXCEPTION 'Invalid cycle status';

            END IF;

        END IF;

    END IF;


    -- 6. 월드 진입 화면 결정

    v_entry := CASE
        WHEN v_sanctuary_count > 0 THEN 'hub'
        ELSE v_state
    END;


    -- 7. 통합 응답

    RETURN jsonb_build_object(

        'enabled', v_enabled,

        'state', v_state,

        'entry', v_entry,

        'has_first_settlement',
            v_sanctuary_count > 0,

        'cycle_status',
            COALESCE(v_cycle.cycle_status, 'idle'),

        'revision',
            COALESCE(v_cycle.revision, 0),

        'free_egg_used',
            v_free_egg_used,

        'can_claim_free_egg',
            v_enabled AND v_can_claim_free,

        'can_purchase_egg',
            v_enabled AND v_can_purchase,

        'sanctuary_count',
            v_sanctuary_count,

        'resident_bird_count',
            v_resident_count,

        'collected_species_count',
            v_species_count,

        'active_lifecycle_id',
            v_cycle.active_lifecycle_id,

        'companion',
            CASE
                WHEN v_lifecycle.id IS NULL THEN NULL
                ELSE jsonb_build_object(
                    'lifecycle_id', v_lifecycle.id,
                    'stage', v_companion.stage,
                    'species_key', v_companion.species_key,
                    'growth_phase',
                        v_lifecycle.growth_phase,
                    'energy', v_energy.energy,
                    'ready_at', v_energy.ready_at
                )
            END,

        'journey',
            CASE
                WHEN v_journey.id IS NULL THEN NULL
                ELSE jsonb_build_object(
                    'id', v_journey.id,
                    'region', v_journey.region,
                    'distance', v_journey.distance,
                    'status', v_journey.status,
                    'destination_key',
                        v_arrival.destination_key,
                    'discovered_at',
                        v_arrival.discovered_at,
                    'decision',
                        v_arrival.decision
                )
            END,

        'server_now', statement_timestamp()

    );

END;
$function$;

REVOKE ALL ON FUNCTION public.get_world_cycle_v2 (bigint) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.get_world_cycle_v2 (bigint) TO service_role;

CREATE OR REPLACE FUNCTION public.assert_world_cycle_v2(p_user_id bigint)
 RETURNS void
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_cycle public.world_cycle_state%ROWTYPE;
    v_journey public.world_journeys%ROWTYPE;
    v_has_cycle boolean;
    v_has_journey boolean;

BEGIN

    SELECT *
    INTO v_cycle
    FROM public.world_cycle_state
    WHERE user_id = p_user_id;

    v_has_cycle := FOUND;

    SELECT *
    INTO v_journey
    FROM public.world_journeys
    WHERE user_id = p_user_id
      AND status = 'active';

    v_has_journey := FOUND;


    -- 월드 상태 없는 활성 여행 또는 정착 기록 금지

    IF NOT v_has_cycle THEN

        IF v_has_journey
           OR EXISTS (
               SELECT 1
               FROM public.world_bird_residences
               WHERE user_id = p_user_id
           )
        THEN
            RAISE EXCEPTION 'Missing world cycle state';
        END IF;

        RETURN;

    END IF;


    -- 무료 알 기록 보호

    IF NOT v_cycle.free_egg_used
       AND EXISTS (
           SELECT 1
           FROM public.companion_lifecycles
           WHERE user_id = p_user_id
       )
    THEN
        RAISE EXCEPTION 'Invalid free egg history';
    END IF;


    -- 정착한 새를 활성 새로 지정할 수 없음

    IF EXISTS (
        SELECT 1
        FROM public.world_bird_residences
        WHERE lifecycle_id =
            v_cycle.active_lifecycle_id
    ) THEN
        RAISE EXCEPTION 'Resident bird cannot be active';
    END IF;


    -- 정착한 새는 성체 6단계여야 함

    IF EXISTS (
        SELECT 1
        FROM public.world_bird_residences r
        JOIN public.companion_lifecycles l
            ON l.id = r.lifecycle_id
            AND l.user_id = r.user_id
        LEFT JOIN public.companion_energy_state e
            ON e.lifecycle_id = l.id
            AND e.user_id = l.user_id
        WHERE r.user_id = p_user_id
        AND (
            l.stage IS DISTINCT FROM 'adult'
            OR l.growth_phase IS DISTINCT FROM 6
            OR l.species_key IS NULL
            OR e.failed_at IS NOT NULL
        )
    ) THEN
        RAISE EXCEPTION 'Invalid resident bird';
    END IF;


    -- 활성 생애 ID와 현재 새 일치 여부

    IF v_cycle.cycle_status IN ('raising', 'traveling')
       AND NOT EXISTS (
           SELECT 1
           FROM public.user_companions c
           WHERE c.user_id = p_user_id
             AND c.lifecycle_id =
                 v_cycle.active_lifecycle_id
       )
    THEN
        RAISE EXCEPTION 'Current companion lifecycle mismatch';
    END IF;


    -- 여행 상태 검증

    IF v_cycle.cycle_status = 'traveling' THEN

        IF NOT v_has_journey
           OR v_journey.lifecycle_id
              IS DISTINCT FROM v_cycle.active_lifecycle_id
        THEN
            RAISE EXCEPTION 'Traveling cycle journey mismatch';
        END IF;

        IF NOT EXISTS (
            SELECT 1
            FROM public.companion_lifecycles l
            JOIN public.companion_energy_state e
                ON e.lifecycle_id = l.id
                AND e.user_id = l.user_id
            WHERE l.id = v_cycle.active_lifecycle_id
              AND l.user_id = p_user_id
              AND l.stage = 'adult'
              AND l.growth_phase = 6
              AND e.departed_at IS NOT NULL
              AND e.failed_at IS NULL
        ) THEN
            RAISE EXCEPTION 'Invalid traveling lifecycle';
        END IF;

    ELSIF v_has_journey THEN

        RAISE EXCEPTION 'Non-traveling cycle has active journey';

    END IF;


    -- 정착한 여행에는 새의 거주 기록이 필요함

    IF EXISTS (
        SELECT 1
        FROM public.world_journeys j
        LEFT JOIN public.world_bird_residences r
            ON r.lifecycle_id = j.lifecycle_id
            AND r.user_id = j.user_id
        WHERE j.user_id = p_user_id
          AND j.status = 'settled'
          AND r.lifecycle_id IS NULL
    ) THEN
        RAISE EXCEPTION 'Settled journey has no residence';
    END IF;

END;
$function$;

REVOKE ALL ON FUNCTION public.assert_world_cycle_v2 (bigint) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.assert_world_cycle_v2 (bigint) TO service_role;

CREATE OR REPLACE FUNCTION public.guard_world_cycle_update_v2()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
BEGIN

    IF NEW.user_id IS DISTINCT FROM OLD.user_id THEN
        RAISE EXCEPTION 'World cycle owner cannot change';
    END IF;

    IF OLD.free_egg_used AND NOT NEW.free_egg_used THEN
        RAISE EXCEPTION 'Free egg usage cannot be reset';
    END IF;

    IF OLD.cycle_status = 'idle'
       AND NEW.cycle_status = 'traveling'
    THEN
        RAISE EXCEPTION 'Cannot travel directly from idle';
    END IF;

    IF OLD.cycle_status = 'traveling'
       AND NEW.cycle_status = 'raising'
    THEN
        RAISE EXCEPTION 'Cannot return traveling bird to raising';
    END IF;

    IF OLD.active_lifecycle_id IS NOT NULL
       AND NEW.active_lifecycle_id IS NOT NULL
       AND NEW.active_lifecycle_id
           IS DISTINCT FROM OLD.active_lifecycle_id
    THEN
        RAISE EXCEPTION 'Active lifecycle cannot be replaced';
    END IF;

    NEW.revision := OLD.revision + 1;
    NEW.updated_at := clock_timestamp();

    RETURN NEW;

END;
$function$;

REVOKE ALL ON FUNCTION public.guard_world_cycle_update_v2() FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.guard_world_cycle_update_v2() TO service_role;

CREATE OR REPLACE FUNCTION public.check_world_cycle_deferred_v2()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
BEGIN

    -- 기존 시스템 운영 중에는 신규 교차 검증을 적용하지 않음

    IF NOT EXISTS (
        SELECT 1
        FROM public.world_v2_settings
        WHERE key = 'default'
          AND enabled = true
    ) THEN
        RETURN NULL;
    END IF;

    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        PERFORM public.assert_world_cycle_v2(OLD.user_id);
    END IF;

    IF TG_OP = 'INSERT' THEN
        PERFORM public.assert_world_cycle_v2(NEW.user_id);

    ELSIF TG_OP = 'UPDATE' THEN

        IF NEW.user_id IS DISTINCT FROM OLD.user_id THEN
            PERFORM public.assert_world_cycle_v2(NEW.user_id);
        END IF;

    END IF;

    RETURN NULL;

END;
$function$;

REVOKE ALL ON FUNCTION public.check_world_cycle_deferred_v2() FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.check_world_cycle_deferred_v2() TO service_role;

CREATE CONSTRAINT TRIGGER check_world_residence_cycle_v2 AFTER INSERT OR DELETE OR UPDATE ON public.world_bird_residences DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.check_world_cycle_deferred_v2();

CREATE CONSTRAINT TRIGGER check_world_cycle_state_v2 AFTER INSERT OR DELETE OR UPDATE ON public.world_cycle_state DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.check_world_cycle_deferred_v2();

CREATE TRIGGER guard_world_cycle_update_v2 BEFORE UPDATE ON public.world_cycle_state FOR EACH ROW EXECUTE FUNCTION public.guard_world_cycle_update_v2();

CREATE CONSTRAINT TRIGGER check_world_journey_cycle_v2 AFTER INSERT OR DELETE OR UPDATE ON public.world_journeys DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.check_world_cycle_deferred_v2();

COMMIT;
