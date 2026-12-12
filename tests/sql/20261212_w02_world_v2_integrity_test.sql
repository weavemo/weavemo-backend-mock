-- W02-A5: World V2 integrity regression tests
-- Reconstructed from the validated W02-A5 checks.
-- Run before World V2 activation.
-- Read-only. No production data changes.

BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;

SET LOCAL statement_timeout = '60s';
SET LOCAL search_path = public, pg_catalog;

DO $test$
DECLARE
    v_tables text[] := ARRAY[
        'world_v2_settings',
        'world_destination_catalog',
        'world_sanctuaries',
        'world_bird_residences',
        'world_journeys',
        'world_journey_arrivals',
        'world_journey_gates',
        'world_journey_permissions',
        'world_cycle_state'
    ];

    v_functions text[] := ARRAY[
        'get_world_cycle_v2(bigint)',
        'assert_world_cycle_v2(bigint)',
        'guard_world_cycle_update_v2()',
        'check_world_cycle_deferred_v2()'
    ];

    v_table text;
    v_function text;
    v_role text;
    v_user record;
    v_state jsonb;
    v_oid oid;
    v_pass integer := 0;

BEGIN

    -- 01: Feature flag must remain disabled.

    IF (
        SELECT enabled
        FROM public.world_v2_settings
        WHERE key = 'default'
    ) IS DISTINCT FROM false THEN
        RAISE EXCEPTION '01 FAIL: World V2 must be disabled';
    END IF;

    v_pass := v_pass + 1;
    RAISE NOTICE '01 PASS: world_v2_disabled';


    -- 02: All nine tables must exist.

    FOREACH v_table IN ARRAY v_tables LOOP
        IF to_regclass('public.' || v_table) IS NULL THEN
            RAISE EXCEPTION '02 FAIL: Missing table %', v_table;
        END IF;
    END LOOP;

    v_pass := v_pass + 1;
    RAISE NOTICE '02 PASS: all_tables_exist';


    -- 03: RLS and table access.

    FOREACH v_table IN ARRAY v_tables LOOP

        v_oid := to_regclass('public.' || v_table);

        IF NOT EXISTS (
            SELECT 1
            FROM pg_class
            WHERE oid = v_oid
              AND relrowsecurity
        ) THEN
            RAISE EXCEPTION '03 FAIL: RLS disabled on %', v_table;
        END IF;

        FOREACH v_role IN ARRAY ARRAY['anon', 'authenticated']
        LOOP
            IF has_table_privilege(
                v_role,
                v_oid,
                'SELECT,INSERT,UPDATE,DELETE,TRUNCATE'
            ) THEN
                RAISE EXCEPTION
                    '03 FAIL: Unauthorized table access: % %',
                    v_role, v_table;
            END IF;
        END LOOP;

        IF NOT has_table_privilege(
            'service_role', v_oid, 'SELECT'
        ) THEN
            RAISE EXCEPTION
                '03 FAIL: Missing service access on %', v_table;
        END IF;

    END LOOP;

    v_pass := v_pass + 1;
    RAISE NOTICE '03 PASS: table_security';


    -- 04: Destination catalog.

    IF (
        SELECT array_agg(destination_key ORDER BY sort_order)
        FROM public.world_destination_catalog
    ) IS DISTINCT FROM ARRAY[
        'airplane',
        'train_station',
        'cruise_ship',
        'barn',
        'lighthouse',
        'hanok',
        'observatory',
        'windmill'
    ]::text[] THEN
        RAISE EXCEPTION '04 FAIL: Destination catalog mismatch';
    END IF;

    v_pass := v_pass + 1;
    RAISE NOTICE '04 PASS: destination_catalog';


    -- 05: Journey payload preservation.

    IF EXISTS (
        WITH legacy AS (
            SELECT to_jsonb(j) AS payload
            FROM public.adventure_journeys j
        ),
        migrated AS (
            SELECT to_jsonb(j) - ARRAY[
                'id', 'lifecycle_id', 'status', 'completed_at'
            ] AS payload
            FROM public.world_journeys j
        )
        (
            SELECT payload FROM legacy
            EXCEPT ALL
            SELECT payload FROM migrated
        )
        UNION ALL
        (
            SELECT payload FROM migrated
            EXCEPT ALL
            SELECT payload FROM legacy
        )
    ) THEN
        RAISE EXCEPTION '05 FAIL: Journey data mismatch';
    END IF;

    v_pass := v_pass + 1;
    RAISE NOTICE '05 PASS: journey_data_preserved';


    -- 06: Arrival payload preservation.

    IF EXISTS (
        WITH legacy AS (
            SELECT user_id, to_jsonb(a) - 'user_id' AS payload
            FROM public.adventure_arrivals a
        ),
        migrated AS (
            SELECT j.user_id,
                   to_jsonb(a) - 'journey_id' AS payload
            FROM public.world_journey_arrivals a
            JOIN public.world_journeys j ON j.id = a.journey_id
        )
        (
            SELECT * FROM legacy
            EXCEPT ALL
            SELECT * FROM migrated
        )
        UNION ALL
        (
            SELECT * FROM migrated
            EXCEPT ALL
            SELECT * FROM legacy
        )
    ) THEN
        RAISE EXCEPTION '06 FAIL: Arrival data mismatch';
    END IF;

    v_pass := v_pass + 1;
    RAISE NOTICE '06 PASS: arrival_data_preserved';


    -- 07: Gate payload preservation.

    IF EXISTS (
        WITH legacy AS (
            SELECT user_id, to_jsonb(g) - 'user_id' AS payload
            FROM public.adventure_puzzle_progress g
        ),
        migrated AS (
            SELECT j.user_id,
                   to_jsonb(g) - 'journey_id' AS payload
            FROM public.world_journey_gates g
            JOIN public.world_journeys j ON j.id = g.journey_id
        )
        (
            SELECT * FROM legacy
            EXCEPT ALL
            SELECT * FROM migrated
        )
        UNION ALL
        (
            SELECT * FROM migrated
            EXCEPT ALL
            SELECT * FROM legacy
        )
    ) THEN
        RAISE EXCEPTION '07 FAIL: Gate data mismatch';
    END IF;

    v_pass := v_pass + 1;
    RAISE NOTICE '07 PASS: gate_data_preserved';


    -- 08: Travel permission preservation.

    IF EXISTS (
        WITH legacy AS (
            SELECT user_id, to_jsonb(p) - 'user_id' AS payload
            FROM public.adventure_travel_permissions p
        ),
        migrated AS (
            SELECT j.user_id,
                   to_jsonb(p) - 'journey_id' AS payload
            FROM public.world_journey_permissions p
            JOIN public.world_journeys j ON j.id = p.journey_id
        )
        (
            SELECT * FROM legacy
            EXCEPT ALL
            SELECT * FROM migrated
        )
        UNION ALL
        (
            SELECT * FROM migrated
            EXCEPT ALL
            SELECT * FROM legacy
        )
    ) THEN
        RAISE EXCEPTION '08 FAIL: Permission data mismatch';
    END IF;

    v_pass := v_pass + 1;
    RAISE NOTICE '08 PASS: permission_data_preserved';


    -- 09: Every existing world must have a cycle.

    IF EXISTS (
        SELECT user_id FROM public.user_worlds
        EXCEPT
        SELECT user_id FROM public.world_cycle_state
    ) OR EXISTS (
        SELECT user_id FROM public.world_cycle_state
        EXCEPT
        SELECT user_id FROM public.user_worlds
    ) THEN
        RAISE EXCEPTION '09 FAIL: World cycle coverage mismatch';
    END IF;

    v_pass := v_pass + 1;
    RAISE NOTICE '09 PASS: world_cycle_coverage';


    -- 10: Resident birds cannot be active.

    IF EXISTS (
        SELECT 1
        FROM public.world_cycle_state c
        JOIN public.world_bird_residences r
          ON r.lifecycle_id = c.active_lifecycle_id
    ) THEN
        RAISE EXCEPTION '10 FAIL: Resident bird marked active';
    END IF;

    v_pass := v_pass + 1;
    RAISE NOTICE '10 PASS: no_active_resident_birds';


    -- 11: At most one active journey per user.

    IF EXISTS (
        SELECT user_id
        FROM public.world_journeys
        WHERE status = 'active'
        GROUP BY user_id
        HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION '11 FAIL: Duplicate active journey';
    END IF;

    v_pass := v_pass + 1;
    RAISE NOTICE '11 PASS: no_duplicate_active_journeys';


    -- 12: Active lifecycle consistency.

    IF EXISTS (
        SELECT 1
        FROM public.world_cycle_state s
        LEFT JOIN public.user_companions c
          ON c.user_id = s.user_id
        WHERE s.cycle_status IN ('raising', 'traveling')
          AND s.active_lifecycle_id IS DISTINCT FROM c.lifecycle_id
    ) THEN
        RAISE EXCEPTION '12 FAIL: Active lifecycle mismatch';
    END IF;

    FOR v_user IN
        SELECT user_id FROM public.world_cycle_state
    LOOP
        PERFORM public.assert_world_cycle_v2(v_user.user_id);
    END LOOP;

    v_pass := v_pass + 1;
    RAISE NOTICE '12 PASS: active_lifecycle_matches';


    -- 13: Settlement consistency.

    IF EXISTS (
        SELECT 1
        FROM public.world_journeys j
        LEFT JOIN public.world_bird_residences r
          ON r.lifecycle_id = j.lifecycle_id
         AND r.user_id = j.user_id
        LEFT JOIN public.world_sanctuaries s
          ON s.id = r.sanctuary_id
         AND s.user_id = r.user_id
        LEFT JOIN public.world_journey_arrivals a
          ON a.journey_id = j.id
         AND a.region = j.region
        WHERE j.status = 'settled'
          AND (
              r.lifecycle_id IS NULL
              OR s.id IS NULL
              OR a.decision IS DISTINCT FROM 'settled'
              OR a.destination_key IS DISTINCT FROM s.destination_key
              OR j.completed_at IS DISTINCT FROM r.settled_at
              OR j.completed_at IS DISTINCT FROM a.decided_at
          )
    ) THEN
        RAISE EXCEPTION '13 FAIL: Settlement mismatch';
    END IF;

    v_pass := v_pass + 1;
    RAISE NOTICE '13 PASS: settled_journey_consistency';


    -- 14: Resident birds must be healthy adult birds.

    IF EXISTS (
        SELECT 1
        FROM public.world_bird_residences r
        LEFT JOIN public.companion_lifecycles l
          ON l.id = r.lifecycle_id
         AND l.user_id = r.user_id
        LEFT JOIN public.companion_energy_state e
          ON e.lifecycle_id = l.id
         AND e.user_id = l.user_id
        WHERE l.stage IS DISTINCT FROM 'adult'
           OR l.growth_phase IS DISTINCT FROM 6
           OR l.species_key IS NULL
           OR e.failed_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION '14 FAIL: Invalid resident bird';
    END IF;

    v_pass := v_pass + 1;
    RAISE NOTICE '14 PASS: resident_bird_integrity';


    -- 15: Hub routing follows actual settlement.

    FOR v_user IN
        SELECT user_id FROM public.world_cycle_state
    LOOP
        v_state := public.get_world_cycle_v2(v_user.user_id);

        IF (v_state->>'entry' = 'hub')
           IS DISTINCT FROM EXISTS (
               SELECT 1
               FROM public.world_sanctuaries
               WHERE user_id = v_user.user_id
           )
        OR (v_state->>'has_first_settlement')::boolean
           IS DISTINCT FROM EXISTS (
               SELECT 1
               FROM public.world_sanctuaries
               WHERE user_id = v_user.user_id
           )
        THEN
            RAISE EXCEPTION '15 FAIL: Hub routing mismatch';
        END IF;
    END LOOP;

    v_pass := v_pass + 1;
    RAISE NOTICE '15 PASS: hub_routing_consistency';


    -- 16: Egg acquisition must remain disabled.

    FOR v_user IN
        SELECT id AS user_id FROM public.users
    LOOP
        v_state := public.get_world_cycle_v2(v_user.user_id);

        IF (v_state->>'enabled')::boolean IS DISTINCT FROM false
           OR (v_state->>'can_claim_free_egg')::boolean
              IS DISTINCT FROM false
           OR (v_state->>'can_purchase_egg')::boolean
              IS DISTINCT FROM false
        THEN
            RAISE EXCEPTION '16 FAIL: Egg acquisition enabled';
        END IF;
    END LOOP;

    v_pass := v_pass + 1;
    RAISE NOTICE '16 PASS: egg_acquisition_disabled';


    -- 17: RPC security.

    FOREACH v_function IN ARRAY v_functions LOOP

        v_oid := to_regprocedure('public.' || v_function);

        IF v_oid IS NULL THEN
            RAISE EXCEPTION '17 FAIL: Missing RPC %', v_function;
        END IF;

        IF EXISTS (
            SELECT 1
            FROM pg_proc
            WHERE oid = v_oid
              AND prosecdef
        ) OR has_function_privilege('anon', v_oid, 'EXECUTE')
          OR has_function_privilege('authenticated', v_oid, 'EXECUTE')
          OR NOT has_function_privilege(
              'service_role', v_oid, 'EXECUTE'
          )
        THEN
            RAISE EXCEPTION '17 FAIL: RPC security %', v_function;
        END IF;

    END LOOP;

    v_pass := v_pass + 1;
    RAISE NOTICE '17 PASS: rpc_security';


    -- 18: Free egg history must be preserved.

    IF EXISTS (
        SELECT 1
        FROM public.companion_lifecycles l
        LEFT JOIN public.world_cycle_state c
          ON c.user_id = l.user_id
        WHERE c.free_egg_used IS DISTINCT FROM true
    ) THEN
        RAISE EXCEPTION '18 FAIL: Free egg history lost';
    END IF;

    v_pass := v_pass + 1;
    RAISE NOTICE '18 PASS: free_egg_history_preserved';

    IF v_pass <> 18 THEN
        RAISE EXCEPTION 'Unexpected test count: %', v_pass;
    END IF;

    RAISE NOTICE 'TOTAL: %/18 tests passed', v_pass;

END;
$test$;

SELECT jsonb_build_object(
    'worlds', (SELECT count(*) FROM public.user_worlds),
    'companions', (SELECT count(*) FROM public.user_companions),
    'lifecycles', (SELECT count(*) FROM public.companion_lifecycles),
    'sanctuaries', (SELECT count(*) FROM public.world_sanctuaries),
    'resident_birds', (SELECT count(*) FROM public.world_bird_residences),
    'journeys', (SELECT count(*) FROM public.world_journeys),
    'verified_gates', (
        SELECT count(*)
        FROM public.world_journey_gates
        WHERE verified_at IS NOT NULL
    ),
    'raising_users', (
        SELECT count(*)
        FROM public.world_cycle_state
        WHERE cycle_status = 'raising'
    ),
    'idle_users', (
        SELECT count(*)
        FROM public.world_cycle_state
        WHERE cycle_status = 'idle'
    )
) AS database_summary;

ROLLBACK;
