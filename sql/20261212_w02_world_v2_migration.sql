-- WeaveMo W02 World V2 data migration
-- Reconstructed from the validated W02-A2, A3-2 and A4-1 design.
-- Requires world_v2_schema.sql.
-- Run once on a fresh V2 schema.
-- Do not run again on the already migrated production database.

BEGIN;

SET LOCAL search_path = public, pg_catalog;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';

LOCK TABLE
    public.world_v2_settings,
    public.world_destination_catalog,
    public.user_worlds,
    public.user_companions,
    public.companion_lifecycles,
    public.companion_energy_state,
    public.adventure_journeys,
    public.adventure_arrivals,
    public.adventure_puzzle_progress,
    public.adventure_travel_permissions,
    public.world_sanctuaries,
    public.world_bird_residences,
    public.world_journeys,
    public.world_journey_arrivals,
    public.world_journey_gates,
    public.world_journey_permissions,
    public.world_cycle_state
IN SHARE ROW EXCLUSIVE MODE;

-- ============================================================
-- 1. PRECONDITIONS
-- ============================================================

DO $migration$
BEGIN

    IF (
        SELECT enabled
        FROM public.world_v2_settings
        WHERE key = 'default'
    ) IS DISTINCT FROM false THEN
        RAISE EXCEPTION 'World V2 must be disabled';
    END IF;

    IF EXISTS (SELECT 1 FROM public.world_sanctuaries)
       OR EXISTS (SELECT 1 FROM public.world_bird_residences)
       OR EXISTS (SELECT 1 FROM public.world_journeys)
       OR EXISTS (SELECT 1 FROM public.world_journey_arrivals)
       OR EXISTS (SELECT 1 FROM public.world_journey_gates)
       OR EXISTS (SELECT 1 FROM public.world_journey_permissions)
       OR EXISTS (SELECT 1 FROM public.world_cycle_state)
    THEN
        RAISE EXCEPTION 'Migration target tables must be empty';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.user_companions c
        LEFT JOIN public.companion_lifecycles l
            ON l.id = c.lifecycle_id
            AND l.user_id = c.user_id
        WHERE l.id IS NULL
    ) THEN
        RAISE EXCEPTION 'Missing current companion lifecycle';
    END IF;

    IF EXISTS (
        SELECT user_id
        FROM public.adventure_arrivals
        WHERE decision = 'settled'
        GROUP BY user_id
        HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION 'Multiple legacy settlements';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.adventure_journeys j
        LEFT JOIN public.user_companions c
            ON c.user_id = j.user_id
        LEFT JOIN public.companion_lifecycles l
            ON l.id = c.lifecycle_id
            AND l.user_id = c.user_id
        LEFT JOIN public.companion_energy_state e
            ON e.lifecycle_id = l.id
            AND e.user_id = l.user_id
        WHERE c.stage IS DISTINCT FROM 'grown'
           OR l.stage IS DISTINCT FROM 'adult'
           OR l.growth_phase IS DISTINCT FROM 6
           OR l.species_key IS NULL
           OR c.species_key IS DISTINCT FROM l.species_key
           OR e.departed_at IS NULL
           OR e.failed_at IS NOT NULL
    ) THEN
        RAISE EXCEPTION 'Invalid legacy journey lifecycle';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.adventure_arrivals a
        LEFT JOIN public.adventure_journeys j
            ON j.user_id = a.user_id
        LEFT JOIN public.world_destination_catalog d
            ON d.destination_key = a.destination_key
        WHERE j.user_id IS NULL
           OR a.region > j.region
           OR d.destination_key IS NULL
    ) THEN
        RAISE EXCEPTION 'Invalid legacy arrival';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.adventure_puzzle_progress g
        LEFT JOIN public.adventure_journeys j
            ON j.user_id = g.user_id
        WHERE j.user_id IS NULL
           OR g.region > j.region
    ) THEN
        RAISE EXCEPTION 'Invalid legacy gate';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.adventure_travel_permissions p
        LEFT JOIN public.adventure_journeys j
            ON j.user_id = p.user_id
        WHERE j.user_id IS NULL
           OR p.region > j.region
    ) THEN
        RAISE EXCEPTION 'Invalid legacy travel permission';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.adventure_arrivals a
        JOIN public.adventure_journeys j
            ON j.user_id = a.user_id
        WHERE a.decision = 'settled'
        AND (
            a.region IS DISTINCT FROM j.region
            OR j.distance IS DISTINCT FROM 18
            OR a.discovered_at IS NULL
            OR a.decided_at IS NULL
            OR a.decided_at < a.discovered_at
            OR (
                SELECT count(*)
                FROM public.adventure_puzzle_progress g
                WHERE g.user_id = a.user_id
                  AND g.region = a.region
                  AND g.status = 'completed'
                  AND g.verified_at IS NOT NULL
            ) <> 5
        )
    ) THEN
        RAISE EXCEPTION 'Invalid legacy settlement';
    END IF;

END;
$migration$;

-- ============================================================
-- 2. W02-A2: SANCTUARIES AND RESIDENT BIRDS
-- ============================================================

INSERT INTO public.world_sanctuaries (
    user_id,
    destination_key,
    discovered_at,
    settled_at
)
SELECT
    a.user_id,
    a.destination_key,
    a.discovered_at,
    a.decided_at
FROM public.adventure_arrivals a
WHERE a.decision = 'settled';

INSERT INTO public.world_bird_residences (
    lifecycle_id,
    user_id,
    sanctuary_id,
    settled_at
)
SELECT
    c.lifecycle_id,
    a.user_id,
    s.id,
    a.decided_at
FROM public.adventure_arrivals a
JOIN public.user_companions c
    ON c.user_id = a.user_id
JOIN public.world_sanctuaries s
    ON s.user_id = a.user_id
    AND s.destination_key = a.destination_key
WHERE a.decision = 'settled';

-- ============================================================
-- 3. W02-A3-2: JOURNEYS AND CHILD RECORDS
-- ============================================================

INSERT INTO public.world_journeys (
    user_id,
    lifecycle_id,
    status,
    region,
    distance,
    direction,
    energy,
    last_mood_id,
    started_at,
    updated_at,
    travel_cursor_at,
    completed_at
)
SELECT
    j.user_id,
    c.lifecycle_id,
    CASE
        WHEN a.decision = 'settled' THEN 'settled'
        ELSE 'active'
    END,
    j.region,
    j.distance,
    j.direction,
    j.energy,
    j.last_mood_id,
    j.started_at,
    j.updated_at,
    j.travel_cursor_at,
    CASE
        WHEN a.decision = 'settled' THEN a.decided_at
        ELSE NULL
    END
FROM public.adventure_journeys j
JOIN public.user_companions c
    ON c.user_id = j.user_id
LEFT JOIN public.adventure_arrivals a
    ON a.user_id = j.user_id
    AND a.region = j.region;

INSERT INTO public.world_journey_arrivals (
    journey_id,
    region,
    destination_key,
    due_at,
    discovered_at,
    decision,
    decided_at
)
SELECT
    j.id,
    a.region,
    a.destination_key,
    a.due_at,
    a.discovered_at,
    a.decision,
    a.decided_at
FROM public.adventure_arrivals a
JOIN public.world_journeys j
    ON j.user_id = a.user_id;

INSERT INTO public.world_journey_gates (
    journey_id,
    region,
    gate,
    status,
    started_at,
    deadline_at,
    cooldown_until,
    completed_at,
    verified_at,
    attempt_count,
    moves,
    revision
)
SELECT
    j.id,
    g.region,
    g.gate,
    g.status,
    g.started_at,
    g.deadline_at,
    g.cooldown_until,
    g.completed_at,
    g.verified_at,
    g.attempt_count,
    g.moves,
    g.revision
FROM public.adventure_puzzle_progress g
JOIN public.world_journeys j
    ON j.user_id = g.user_id;

INSERT INTO public.world_journey_permissions (
    journey_id,
    region,
    allowed_distance
)
SELECT
    j.id,
    p.region,
    p.allowed_distance
FROM public.adventure_travel_permissions p
JOIN public.world_journeys j
    ON j.user_id = p.user_id;

-- ============================================================
-- 4. W02-A4-1: WORLD CYCLE INITIALIZATION
-- ============================================================

DO $migration$
BEGIN

    IF EXISTS (
        SELECT 1
        FROM public.user_companions c
        JOIN public.companion_energy_state e
            ON e.lifecycle_id = c.lifecycle_id
            AND e.user_id = c.user_id
        WHERE e.departed_at IS NOT NULL
          AND e.failed_at IS NULL
          AND NOT EXISTS (
              SELECT 1
              FROM public.world_journeys j
              WHERE j.lifecycle_id = c.lifecycle_id
          )
          AND NOT EXISTS (
              SELECT 1
              FROM public.world_bird_residences r
              WHERE r.lifecycle_id = c.lifecycle_id
          )
    ) THEN
        RAISE EXCEPTION 'Departed bird has no journey or residence';
    END IF;

END;
$migration$;

WITH initial_states AS (
    SELECT
        w.user_id,
        CASE
            WHEN j.id IS NOT NULL
                THEN j.lifecycle_id
            WHEN l.id IS NOT NULL
                AND r.lifecycle_id IS NULL
                AND l.stage <> 'failed'
                AND e.failed_at IS NULL
                THEN l.id
            ELSE NULL
        END AS active_lifecycle_id,
        CASE
            WHEN j.id IS NOT NULL
                THEN 'traveling'
            WHEN l.id IS NOT NULL
                AND r.lifecycle_id IS NULL
                AND l.stage <> 'failed'
                AND e.failed_at IS NULL
                THEN 'raising'
            ELSE 'idle'
        END AS cycle_status,
        EXISTS (
            SELECT 1
            FROM public.companion_lifecycles h
            WHERE h.user_id = w.user_id
        ) AS free_egg_used
    FROM public.user_worlds w
    LEFT JOIN public.user_companions c
        ON c.user_id = w.user_id
    LEFT JOIN public.companion_lifecycles l
        ON l.id = c.lifecycle_id
        AND l.user_id = w.user_id
    LEFT JOIN public.companion_energy_state e
        ON e.lifecycle_id = l.id
        AND e.user_id = w.user_id
    LEFT JOIN public.world_bird_residences r
        ON r.lifecycle_id = l.id
    LEFT JOIN public.world_journeys j
        ON j.user_id = w.user_id
        AND j.status = 'active'
)
INSERT INTO public.world_cycle_state (
    user_id,
    active_lifecycle_id,
    cycle_status,
    free_egg_used
)
SELECT
    user_id,
    active_lifecycle_id,
    cycle_status,
    free_egg_used
FROM initial_states;

-- ============================================================
-- 5. MIGRATION VALIDATION
-- ============================================================

DO $migration$
BEGIN

    IF (
        SELECT count(*)
        FROM public.world_sanctuaries
    ) <> (
        SELECT count(*)
        FROM public.adventure_arrivals
        WHERE decision = 'settled'
    ) THEN
        RAISE EXCEPTION 'Sanctuary count mismatch';
    END IF;

    IF (
        SELECT count(*)
        FROM public.world_bird_residences
    ) <> (
        SELECT count(*)
        FROM public.world_sanctuaries
    ) THEN
        RAISE EXCEPTION 'Resident bird count mismatch';
    END IF;

    IF (
        SELECT count(*) FROM public.world_journeys
    ) <> (
        SELECT count(*) FROM public.adventure_journeys
    ) THEN
        RAISE EXCEPTION 'Journey count mismatch';
    END IF;

    IF (
        SELECT count(*) FROM public.world_journey_arrivals
    ) <> (
        SELECT count(*) FROM public.adventure_arrivals
    ) THEN
        RAISE EXCEPTION 'Arrival count mismatch';
    END IF;

    IF (
        SELECT count(*) FROM public.world_journey_gates
    ) <> (
        SELECT count(*) FROM public.adventure_puzzle_progress
    ) THEN
        RAISE EXCEPTION 'Gate count mismatch';
    END IF;

    IF (
        SELECT count(*) FROM public.world_journey_permissions
    ) <> (
        SELECT count(*) FROM public.adventure_travel_permissions
    ) THEN
        RAISE EXCEPTION 'Permission count mismatch';
    END IF;

    IF (
        SELECT count(*) FROM public.world_cycle_state
    ) <> (
        SELECT count(*) FROM public.user_worlds
    ) THEN
        RAISE EXCEPTION 'World cycle count mismatch';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.world_cycle_state s
        JOIN public.world_bird_residences r
            ON r.lifecycle_id = s.active_lifecycle_id
    ) THEN
        RAISE EXCEPTION 'Resident bird marked active';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.world_cycle_state s
        LEFT JOIN public.world_journeys j
            ON j.user_id = s.user_id
            AND j.status = 'active'
        WHERE (s.cycle_status = 'traveling')
              IS DISTINCT FROM (j.id IS NOT NULL)
           OR (
               j.id IS NOT NULL
               AND j.lifecycle_id IS DISTINCT FROM
                   s.active_lifecycle_id
           )
    ) THEN
        RAISE EXCEPTION 'Active journey cycle mismatch';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.world_journeys j
        JOIN public.adventure_journeys old
            ON old.user_id = j.user_id
        WHERE (
            to_jsonb(j) - ARRAY[
                'id',
                'lifecycle_id',
                'status',
                'completed_at'
            ]
        ) IS DISTINCT FROM to_jsonb(old)
    ) THEN
        RAISE EXCEPTION 'Journey payload mismatch';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.world_journey_arrivals a
        JOIN public.world_journeys j
            ON j.id = a.journey_id
        LEFT JOIN public.adventure_arrivals old
            ON old.user_id = j.user_id
            AND old.region = a.region
        WHERE old.user_id IS NULL
           OR (
               to_jsonb(a) - 'journey_id'
           ) IS DISTINCT FROM (
               to_jsonb(old) - 'user_id'
           )
    ) THEN
        RAISE EXCEPTION 'Arrival payload mismatch';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.world_journey_gates g
        JOIN public.world_journeys j
            ON j.id = g.journey_id
        LEFT JOIN public.adventure_puzzle_progress old
            ON old.user_id = j.user_id
            AND old.region = g.region
            AND old.gate = g.gate
        WHERE old.user_id IS NULL
           OR (
               to_jsonb(g) - 'journey_id'
           ) IS DISTINCT FROM (
               to_jsonb(old) - 'user_id'
           )
    ) THEN
        RAISE EXCEPTION 'Gate payload mismatch';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.world_journey_permissions p
        JOIN public.world_journeys j
            ON j.id = p.journey_id
        LEFT JOIN public.adventure_travel_permissions old
            ON old.user_id = j.user_id
            AND old.region = p.region
        WHERE old.user_id IS NULL
           OR (
               to_jsonb(p) - 'journey_id'
           ) IS DISTINCT FROM (
               to_jsonb(old) - 'user_id'
           )
    ) THEN
        RAISE EXCEPTION 'Permission payload mismatch';
    END IF;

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
              OR a.decision IS DISTINCT FROM 'settled'
              OR a.destination_key IS DISTINCT FROM
                  s.destination_key
              OR j.completed_at IS DISTINCT FROM r.settled_at
              OR j.completed_at IS DISTINCT FROM a.decided_at
              OR s.discovered_at IS DISTINCT FROM a.discovered_at
              OR s.settled_at IS DISTINCT FROM a.decided_at
          )
    ) THEN
        RAISE EXCEPTION 'Settlement payload mismatch';
    END IF;

    IF (
        SELECT enabled
        FROM public.world_v2_settings
        WHERE key = 'default'
    ) IS DISTINCT FROM false THEN
        RAISE EXCEPTION 'World V2 must remain disabled';
    END IF;

END;
$migration$;

COMMIT;

-- World V2 remains disabled.
-- Legacy records are intentionally retained.
-- Install world_v2_state.sql and run integration tests next.
