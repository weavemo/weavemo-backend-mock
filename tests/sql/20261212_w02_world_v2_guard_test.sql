-- W02-A4-3B: World V2 guard regression tests.
-- Reconstructed test suite.
-- Run on an isolated test database with migrated fixtures.
-- All test mutations are rolled back.
-- Requires at least one raising user, one settled user,
-- and an alternative lifecycle for the raising user.

BEGIN;

SET LOCAL search_path = public, pg_catalog;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';

LOCK TABLE
    public.world_v2_settings,
    public.world_cycle_state,
    public.world_journeys,
    public.world_bird_residences,
    public.world_sanctuaries,
    public.user_companions,
    public.companion_lifecycles,
    public.companion_energy_state
IN SHARE ROW EXCLUSIVE MODE;

DO $test$
DECLARE
    v_raising public.world_cycle_state%ROWTYPE;
    v_idle public.world_cycle_state%ROWTYPE;
    v_resident public.world_bird_residences%ROWTYPE;
    v_journey public.world_journeys%ROWTYPE;
    v_other_lifecycle uuid;
    v_user record;
    v_revision bigint;
    v_before jsonb;
    v_after jsonb;
    v_pass integer := 0;
BEGIN

    IF (
        SELECT enabled
        FROM public.world_v2_settings
        WHERE key = 'default'
    ) IS DISTINCT FROM false THEN
        RAISE EXCEPTION 'World V2 must be disabled';
    END IF;

    SELECT c.*
    INTO STRICT v_raising
    FROM public.world_cycle_state c
    WHERE c.cycle_status = 'raising'
      AND c.free_egg_used
      AND EXISTS (
          SELECT 1
          FROM public.companion_lifecycles l
          WHERE l.user_id = c.user_id
            AND l.id <> c.active_lifecycle_id
      )
    ORDER BY c.user_id
    LIMIT 1;

    SELECT *
    INTO STRICT v_other_lifecycle
    FROM (
        SELECT l.id
        FROM public.companion_lifecycles l
        WHERE l.user_id = v_raising.user_id
          AND l.id <> v_raising.active_lifecycle_id
        ORDER BY l.id
        LIMIT 1
    ) AS alternative;

    SELECT c.*
    INTO STRICT v_idle
    FROM public.world_cycle_state c
    WHERE c.cycle_status = 'idle'
      AND c.free_egg_used
      AND EXISTS (
          SELECT 1
          FROM public.world_journeys j
          JOIN public.world_bird_residences r
            ON r.lifecycle_id = j.lifecycle_id
           AND r.user_id = j.user_id
          WHERE j.user_id = c.user_id
            AND j.status = 'settled'
      )
    ORDER BY c.user_id
    LIMIT 1;

    SELECT *
    INTO STRICT v_journey
    FROM public.world_journeys
    WHERE user_id = v_idle.user_id
      AND status = 'settled'
    ORDER BY id
    LIMIT 1;

    SELECT *
    INTO STRICT v_resident
    FROM public.world_bird_residences
    WHERE lifecycle_id = v_journey.lifecycle_id
      AND user_id = v_idle.user_id;

    -- Capture every table touched by the tests.

    SELECT jsonb_build_object(
        'settings', (
            SELECT jsonb_agg(to_jsonb(s) ORDER BY key)
            FROM public.world_v2_settings s
        ),
        'cycles', (
            SELECT jsonb_agg(to_jsonb(c) ORDER BY user_id)
            FROM public.world_cycle_state c
        ),
        'journeys', (
            SELECT jsonb_agg(to_jsonb(j) ORDER BY id)
            FROM public.world_journeys j
        ),
        'residences', (
            SELECT jsonb_agg(to_jsonb(r) ORDER BY lifecycle_id)
            FROM public.world_bird_residences r
        )
    )
    INTO v_before;


    -- 01: Existing integrity.

    FOR v_user IN
        SELECT user_id FROM public.world_cycle_state
    LOOP
        PERFORM public.assert_world_cycle_v2(v_user.user_id);
    END LOOP;

    v_pass := v_pass + 1;
    RAISE NOTICE '01 PASS: existing_integrity';


    -- 02: Revision increases automatically.

    BEGIN

        UPDATE public.world_cycle_state
        SET revision = revision
        WHERE user_id = v_raising.user_id
        RETURNING revision INTO v_revision;

        IF v_revision IS DISTINCT FROM v_raising.revision + 1 THEN
            RAISE EXCEPTION 'Revision did not increment';
        END IF;

        RAISE EXCEPTION USING
            ERRCODE = 'WV001',
            MESSAGE = 'Rollback successful revision test';

    EXCEPTION
        WHEN SQLSTATE 'WV001' THEN
            NULL;
    END;

    v_pass := v_pass + 1;
    RAISE NOTICE '02 PASS: revision_increment';


    -- 03: Free egg history cannot be reset.

    BEGIN

        UPDATE public.world_cycle_state
        SET free_egg_used = false
        WHERE user_id = v_idle.user_id;

        RAISE EXCEPTION 'Expected free egg rejection';

    EXCEPTION
        WHEN raise_exception THEN
            IF SQLERRM <> 'Free egg usage cannot be reset' THEN
                RAISE;
            END IF;
    END;

    v_pass := v_pass + 1;
    RAISE NOTICE '03 PASS: free_egg_history_guard';


    -- 04: Idle cannot transition directly to traveling.

    BEGIN

        UPDATE public.world_cycle_state
        SET cycle_status = 'traveling',
            active_lifecycle_id = v_resident.lifecycle_id
        WHERE user_id = v_idle.user_id;

        RAISE EXCEPTION 'Expected idle transition rejection';

    EXCEPTION
        WHEN raise_exception THEN
            IF SQLERRM <> 'Cannot travel directly from idle' THEN
                RAISE;
            END IF;
    END;

    v_pass := v_pass + 1;
    RAISE NOTICE '04 PASS: idle_to_travel_guard';


    -- 05: Resident birds cannot become active again.

    BEGIN

        UPDATE public.world_cycle_state
        SET cycle_status = 'raising',
            active_lifecycle_id = v_resident.lifecycle_id
        WHERE user_id = v_idle.user_id;

        PERFORM public.assert_world_cycle_v2(v_idle.user_id);

        RAISE EXCEPTION 'Expected resident reactivation rejection';

    EXCEPTION
        WHEN raise_exception THEN
            IF SQLERRM <> 'Resident bird cannot be active' THEN
                RAISE;
            END IF;
    END;

    v_pass := v_pass + 1;
    RAISE NOTICE '05 PASS: resident_reactivation_guard';


    -- 06: Active lifecycle cannot be replaced directly.

    BEGIN

        UPDATE public.world_cycle_state
        SET active_lifecycle_id = v_other_lifecycle
        WHERE user_id = v_raising.user_id;

        RAISE EXCEPTION 'Expected lifecycle replacement rejection';

    EXCEPTION
        WHEN raise_exception THEN
            IF SQLERRM <> 'Active lifecycle cannot be replaced' THEN
                RAISE;
            END IF;
    END;

    v_pass := v_pass + 1;
    RAISE NOTICE '06 PASS: active_lifecycle_guard';


    -- 07: Traveling requires a matching active journey.

    BEGIN

        UPDATE public.world_cycle_state
        SET cycle_status = 'traveling'
        WHERE user_id = v_raising.user_id;

        PERFORM public.assert_world_cycle_v2(v_raising.user_id);

        RAISE EXCEPTION 'Expected missing journey rejection';

    EXCEPTION
        WHEN raise_exception THEN
            IF SQLERRM <> 'Traveling cycle journey mismatch' THEN
                RAISE;
            END IF;
    END;

    v_pass := v_pass + 1;
    RAISE NOTICE '07 PASS: missing_journey_guard';


    -- 08: Settled journeys require a residence.

    BEGIN

        DELETE FROM public.world_bird_residences
        WHERE lifecycle_id = v_resident.lifecycle_id;

        PERFORM public.assert_world_cycle_v2(v_idle.user_id);

        RAISE EXCEPTION 'Expected missing residence rejection';

    EXCEPTION
        WHEN raise_exception THEN
            IF SQLERRM <> 'Settled journey has no residence' THEN
                RAISE;
            END IF;
    END;

    v_pass := v_pass + 1;
    RAISE NOTICE '08 PASS: missing_residence_guard';


    -- 09: Traveling cannot transition back to raising.
    -- Temporary traveling state is used only to exercise
    -- the BEFORE UPDATE transition guard.

    BEGIN

        UPDATE public.world_cycle_state
        SET cycle_status = 'traveling'
        WHERE user_id = v_raising.user_id;

        UPDATE public.world_cycle_state
        SET cycle_status = 'raising'
        WHERE user_id = v_raising.user_id;

        RAISE EXCEPTION 'Expected reverse transition rejection';

    EXCEPTION
        WHEN raise_exception THEN
            IF SQLERRM <> 'Cannot return traveling bird to raising' THEN
                RAISE;
            END IF;
    END;

    v_pass := v_pass + 1;
    RAISE NOTICE '09 PASS: travel_to_raising_guard';


    -- 10: Exercise the actual deferred constraint trigger.
    -- The feature flag change exists only inside this
    -- exception subtransaction and is rolled back.

    BEGIN

        UPDATE public.world_v2_settings
        SET enabled = true
        WHERE key = 'default';

        UPDATE public.world_cycle_state
        SET cycle_status = 'traveling'
        WHERE user_id = v_raising.user_id;

        SET CONSTRAINTS
            public.check_world_cycle_state_v2 IMMEDIATE;

        RAISE EXCEPTION 'Expected deferred trigger rejection';

    EXCEPTION
        WHEN raise_exception THEN
            IF SQLERRM <> 'Traveling cycle journey mismatch' THEN
                RAISE;
            END IF;
    END;

    v_pass := v_pass + 1;
    RAISE NOTICE '10 PASS: actual_deferred_trigger';


    -- 11: Verify all temporary mutations were reverted.

    SELECT jsonb_build_object(
        'settings', (
            SELECT jsonb_agg(to_jsonb(s) ORDER BY key)
            FROM public.world_v2_settings s
        ),
        'cycles', (
            SELECT jsonb_agg(to_jsonb(c) ORDER BY user_id)
            FROM public.world_cycle_state c
        ),
        'journeys', (
            SELECT jsonb_agg(to_jsonb(j) ORDER BY id)
            FROM public.world_journeys j
        ),
        'residences', (
            SELECT jsonb_agg(to_jsonb(r) ORDER BY lifecycle_id)
            FROM public.world_bird_residences r
        )
    )
    INTO v_after;

    IF v_before IS DISTINCT FROM v_after THEN
        RAISE EXCEPTION 'Test mutations were not fully reverted';
    END IF;

    IF (
        SELECT enabled
        FROM public.world_v2_settings
        WHERE key = 'default'
    ) IS DISTINCT FROM false THEN
        RAISE EXCEPTION 'Feature flag was not restored';
    END IF;

    FOR v_user IN
        SELECT user_id FROM public.world_cycle_state
    LOOP
        PERFORM public.assert_world_cycle_v2(v_user.user_id);
    END LOOP;

    v_pass := v_pass + 1;
    RAISE NOTICE '11 PASS: original_data_preserved';

    IF v_pass <> 11 THEN
        RAISE EXCEPTION 'Unexpected test count: %', v_pass;
    END IF;

    RAISE NOTICE 'TOTAL: %/11 tests passed', v_pass;

END;
$test$;

ROLLBACK;
