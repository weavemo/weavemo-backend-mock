ROLLBACK;
BEGIN;

DO $$
DECLARE
    a bigint;
    b bigint;
    mood bigint;
    life uuid;
    dest text;
    before_state jsonb := '{}'::jsonb;
    result jsonb;
    actual jsonb;
    step record;
    t record;
BEGIN
    -- 1. Temporary users
    INSERT INTO public.users(email, nickname)
    VALUES (
        'd36-' || gen_random_uuid() || '@example.com',
        'D36 Test A'
    )
    RETURNING id INTO a;

    INSERT INTO public.users(email, nickname)
    VALUES (
        'd36-' || gen_random_uuid() || '@example.com',
        'D36 Test B'
    )
    RETURNING id INTO b;

    -- 2. Personal worlds
    INSERT INTO public.user_worlds(user_id)
    VALUES (a), (b)
    ON CONFLICT DO NOTHING;

    -- 3. XP and wallets
    INSERT INTO public.user_stats(user_id, xp)
    VALUES (a, 120)
    ON CONFLICT (user_id)
    DO UPDATE SET xp = 120;

    INSERT INTO public.user_point_wallets(user_id, balance)
    VALUES (a, 100)
    ON CONFLICT (user_id)
    DO UPDATE SET balance = 100;

    INSERT INTO public.user_token_wallets(user_id, balance)
    VALUES (a, 20)
    ON CONFLICT (user_id)
    DO UPDATE SET balance = 20;

    -- 4. Companion lifecycle
    INSERT INTO public.companion_lifecycles(
        user_id,
        origin_key,
        stage,
        species_key,
        growth_phase,
        hatched_at
    )
    VALUES (
        a,
        'd36-test',
        'adult',
        'chick',
        6,
        now()
    )
    RETURNING id INTO life;

    -- 5. Current companion
    -- Current companion uses grown, not adult.
    INSERT INTO public.user_companions(
        user_id,
        stage,
        species_key,
        lifecycle_id,
        hatched_at
    )
    VALUES (
        a,
        'grown',
        'chick',
        life,
        now()
    )
    ON CONFLICT (user_id)
    DO UPDATE SET
        stage = 'grown',
        species_key = 'chick',
        lifecycle_id = life,
        hatched_at = now();

    -- 6. Growth state
    INSERT INTO public.companion_growth_state(
        user_id,
        egg_active_ms,
        egg_effective_ms
    )
    VALUES (a, 12000, 12000)
    ON CONFLICT (user_id)
    DO UPDATE SET
        egg_active_ms = 12000,
        egg_effective_ms = 12000;

    -- 7. Companion energy
    INSERT INTO public.companion_energy_state(
        lifecycle_id,
        user_id,
        phase,
        energy,
        accounted_at,
        phase_started_at
    )
    VALUES (
        life,
        a,
        6,
        80,
        now(),
        now()
    )
    ON CONFLICT (lifecycle_id)
    DO UPDATE SET
        phase = 6,
        energy = 80;

    -- 8. Mood
    INSERT INTO public.moods(
        user_id,
        date,
        main_valence,
        energy
    )
    VALUES (
        a,
        current_date,
        1,
        3
    )
    RETURNING id INTO mood;

    -- 9. Adventure journey
    -- Direction must be north, not N.
    INSERT INTO public.adventure_journeys(
        user_id,
        region,
        distance,
        direction,
        energy,
        last_mood_id,
        travel_cursor_at
    )
    VALUES (
        a,
        1,
        6,
        'north',
        3,
        mood,
        now()
    );

    -- 10. Travel permission
    INSERT INTO public.adventure_travel_permissions(
        user_id,
        region,
        allowed_distance
    )
    VALUES (a, 1, 6)
    ON CONFLICT (user_id, region)
    DO UPDATE SET allowed_distance = 6;

    -- 11. Completed puzzle
    INSERT INTO public.adventure_puzzle_progress(
        user_id,
        region,
        gate,
        status,
        completed_at,
        verified_at,
        attempt_count
    )
    VALUES (
        a,
        1,
        1,
        'completed',
        now(),
        now(),
        1
    );

    -- 12. Puzzle cooldown
    INSERT INTO public.adventure_puzzle_progress(
        user_id,
        region,
        gate,
        status,
        cooldown_until,
        attempt_count
    )
    VALUES (
        a,
        1,
        2,
        'cooldown',
        now() + interval '6 hours',
        1
    );

    -- 13. Destination arrival
    SELECT destination_key
    INTO dest
    FROM public.adventure_available_destinations
    WHERE enabled
    ORDER BY destination_key
    LIMIT 1;

    IF dest IS NULL THEN
        RAISE EXCEPTION 'No enabled destination';
    END IF;

    INSERT INTO public.adventure_arrivals(
        user_id,
        region,
        destination_key,
        due_at,
        discovered_at,
        decision,
        decided_at
    )
    VALUES (
        a,
        2,
        dest,
        now(),
        now(),
        'settled',
        now()
    );

    -- 14. Decoration state
    INSERT INTO public.decor_cabins(
        user_id,
        destination,
        state
    )
    VALUES (
        a,
        'airplane',
        '{"d36_test":true}'::jsonb
    );

    -- 15. Protected personal data
    CREATE TEMP TABLE d36_snapshot_tables (
        name text PRIMARY KEY
    ) ON COMMIT DROP;

    INSERT INTO d36_snapshot_tables VALUES
        ('user_worlds'),
        ('user_stats'),
        ('user_point_wallets'),
        ('user_token_wallets'),
        ('user_companions'),
        ('companion_growth_state'),
        ('companion_lifecycles'),
        ('companion_energy_state'),
        ('adventure_journeys'),
        ('adventure_travel_permissions'),
        ('adventure_puzzle_progress'),
        ('adventure_arrivals'),
        ('decor_cabins');

    -- 16. Capture baseline
    FOR t IN
        SELECT name FROM d36_snapshot_tables
    LOOP
        EXECUTE format(
            'SELECT COALESCE(
                jsonb_agg(to_jsonb(x) ORDER BY to_jsonb(x)),
                ''[]''::jsonb
             )
             FROM public.%I x
             WHERE user_id = $1',
            t.name
        )
        INTO actual USING a;

        IF actual = '[]'::jsonb THEN
            RAISE EXCEPTION
                'Missing baseline data: %', t.name;
        END IF;

        before_state := before_state ||
            jsonb_build_object(t.name, actual);
    END LOOP;

    RAISE NOTICE 'PASS: baseline created for 13 tables';

    -- 17. Relationship changes
    FOR step IN
        SELECT *
        FROM (
            VALUES
                (1, 'request', a, b, 'pending'),
                (2, 'accept', b, a, 'accepted'),
                (3, 'remove', a, b, 'removed'),
                (4, 'request', a, b, 'pending'),
                (5, 'accept', b, a, 'accepted'),
                (6, 'block', a, b, 'true'),
                (7, 'unblock', a, b, 'false')
        ) AS s(seq, action, actor, target, expected)
        ORDER BY seq
    LOOP
        IF step.action IN ('block', 'unblock') THEN

            result := public.weavemo_block_action(
                step.actor,
                step.target,
                step.action
            );

            IF result->>'blocked'
                IS DISTINCT FROM step.expected THEN

                RAISE EXCEPTION
                    'Block action failed: % - %',
                    step.action,
                    result;
            END IF;

        ELSE

            result := public.weavemo_friend_action(
                step.actor,
                step.target,
                step.action
            );

            IF result->>'status'
                IS DISTINCT FROM step.expected THEN

                RAISE EXCEPTION
                    'Friend action failed: % - %',
                    step.action,
                    result;
            END IF;

        END IF;

        -- Verify friendship state
        IF step.action IN ('request', 'accept') THEN

            IF NOT EXISTS (
                SELECT 1
                FROM public.friendships
                WHERE user_low_id = LEAST(a,b)
                AND user_high_id = GREATEST(a,b)
                AND status = step.expected
            ) THEN
                RAISE EXCEPTION
                    'Unexpected friendship state: %',
                    step.action;
            END IF;

        ELSE

            IF EXISTS (
                SELECT 1
                FROM public.friendships
                WHERE user_low_id = LEAST(a,b)
                AND user_high_id = GREATEST(a,b)
            ) THEN
                RAISE EXCEPTION
                    'Friendship should not exist: %',
                    step.action;
            END IF;

        END IF;

        -- Verify block state
        IF step.action = 'block' THEN

            IF NOT EXISTS (
                SELECT 1
                FROM public.user_blocks
                WHERE blocker_id = a
                AND blocked_id = b
            ) THEN
                RAISE EXCEPTION 'Block record missing';
            END IF;

        ELSIF step.action = 'unblock' THEN

            IF EXISTS (
                SELECT 1
                FROM public.user_blocks
                WHERE blocker_id = a
                AND blocked_id = b
            ) THEN
                RAISE EXCEPTION 'Block record remains';
            END IF;

        END IF;

        -- Compare protected personal data
        FOR t IN
            SELECT name FROM d36_snapshot_tables
        LOOP
            EXECUTE format(
                'SELECT COALESCE(
                    jsonb_agg(to_jsonb(x) ORDER BY to_jsonb(x)),
                    ''[]''::jsonb
                 )
                 FROM public.%I x
                 WHERE user_id = $1',
                t.name
            )
            INTO actual USING a;

            IF actual IS DISTINCT FROM
                (before_state -> t.name) THEN

                RAISE EXCEPTION
                    'Data changed: action %, table %',
                    step.action,
                    t.name;
            END IF;
        END LOOP;

        RAISE NOTICE
            'PASS: step % - % - all 13 tables unchanged',
            step.seq,
            step.action;

    END LOOP;

    RAISE NOTICE '====================================';
    RAISE NOTICE 'D36 DATA INDEPENDENCE PASSED';
    RAISE NOTICE '7 relationship actions verified';
    RAISE NOTICE '91 personal data comparisons passed';
    RAISE NOTICE '====================================';

END;
$$;

ROLLBACK;
