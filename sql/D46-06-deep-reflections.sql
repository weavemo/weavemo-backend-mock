-- sql/D46-06-deep-reflections.sql
-- Additive, transactional migration; existing mood and reflection data are untouched.
BEGIN;

DO $guard$
BEGIN
    IF to_regprocedure('public.save_mood_entry_with_reflection(bigint,smallint,smallint,text,text,jsonb,text[],text,text,text)') IS NULL THEN
        RAISE EXCEPTION 'D46 baseline mood save function missing';
    END IF;
    IF to_regclass('public.mood_reflection_answers') IS NULL THEN
        RAISE EXCEPTION 'D46 baseline reflection table missing';
    END IF;
END;
$guard$;

CREATE TABLE public.d46_mood_deep_reflections (
    mood_id bigint NOT NULL REFERENCES public.moods(id) ON DELETE CASCADE,
    slot smallint NOT NULL CHECK (slot BETWEEN 1 AND 2),
    question_key text NOT NULL,
    question_version smallint NOT NULL DEFAULT 2 CHECK (question_version = 2),
    answer text NOT NULL CHECK (char_length(btrim(answer, E' \t\n\r')) BETWEEN 1 AND 200),
    PRIMARY KEY (mood_id, slot),
    CONSTRAINT d46_reflection_question_slot_check CHECK (
            (slot = 1 AND question_key IN (
                'deep_v2_1_people_1', 'deep_v2_1_people_2', 'deep_v2_1_work_1',
                'deep_v2_1_work_2', 'deep_v2_1_health_1', 'deep_v2_1_health_2',
                'deep_v2_1_money_1', 'deep_v2_1_money_2', 'deep_v2_1_weather_1',
                'deep_v2_1_weather_2', 'deep_v2_1_study_1', 'deep_v2_1_study_2',
                'deep_v2_1_sleep_1', 'deep_v2_1_sleep_2', 'deep_v2_1_family_1',
                'deep_v2_1_family_2', 'deep_v2_1_exercise_1', 'deep_v2_1_exercise_2',
                'deep_v2_1_rest_1', 'deep_v2_1_rest_2', 'deep_v2_1_life_change_1',
                'deep_v2_1_life_change_2', 'deep_v2_1_other_1', 'deep_v2_1_other_2',
                'deep_v2_1_anxious_1', 'deep_v2_1_anxious_2', 'deep_v2_1_irritated_1',
                'deep_v2_1_irritated_2', 'deep_v2_1_lethargic_1', 'deep_v2_1_lethargic_2',
                'deep_v2_1_sad_1', 'deep_v2_1_sad_2', 'deep_v2_1_calm_1',
                'deep_v2_1_calm_2', 'deep_v2_1_joy_1', 'deep_v2_1_joy_2',
                'deep_v2_1_excited_1', 'deep_v2_1_excited_2', 'deep_v2_1_grateful_1',
                'deep_v2_1_grateful_2', 'deep_v2_1_stress_1', 'deep_v2_1_stress_2',
                'deep_v2_1_gratitude_1', 'deep_v2_1_gratitude_2', 'deep_v2_1_habits_1',
                'deep_v2_1_habits_2', 'deep_v2_1_negative_1', 'deep_v2_1_negative_2',
                'deep_v2_1_positive_1', 'deep_v2_1_positive_2', 'deep_v2_1_neutral_1',
                'deep_v2_1_neutral_2'
            )) OR
            (slot = 2 AND question_key IN (
                'deep_v2_2_rest_1', 'deep_v2_2_rest_2', 'deep_v2_2_relationship_1',
                'deep_v2_2_relationship_2', 'deep_v2_2_worry_1', 'deep_v2_2_worry_2',
                'deep_v2_2_positive_1', 'deep_v2_2_positive_2', 'deep_v2_2_next_1',
                'deep_v2_2_next_2', 'deep_v2_2_kindness_1', 'deep_v2_2_kindness_2',
                'deep_v2_2_meaning_1', 'deep_v2_2_meaning_2', 'deep_v2_2_energy_1',
                'deep_v2_2_energy_2'
            ))
    )
);
ALTER TABLE public.d46_mood_deep_reflections ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.d46_mood_deep_reflections FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT, INSERT ON TABLE public.d46_mood_deep_reflections TO service_role;

CREATE FUNCTION public.d46_save_mood_with_reflections_v1(
    p_user_id bigint,
    p_main_valence smallint,
    p_energy smallint,
    p_note text,
    p_trigger_type text,
    p_emotions jsonb,
    p_trigger_types text[],
    p_other_text text,
    p_reflections jsonb
)
RETURNS bigint
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_mood_id bigint;
    v_item jsonb;
    v_slot smallint;
    v_question text;
    v_answer text;
    v_seen smallint[] := ARRAY[]::smallint[];
BEGIN
    IF p_reflections IS NULL OR jsonb_typeof(p_reflections) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'invalid_deep_reflections';
    END IF;
    IF jsonb_array_length(p_reflections) NOT BETWEEN 1 AND 2 THEN
        RAISE EXCEPTION 'invalid_deep_reflections';
    END IF;
    FOR v_item IN SELECT value FROM jsonb_array_elements(p_reflections) LOOP
        IF jsonb_typeof(v_item) IS DISTINCT FROM 'object' THEN
            RAISE EXCEPTION 'invalid_deep_reflections';
        END IF;
        IF NOT (v_item ?& ARRAY['slot','question_key','answer'])
           OR (SELECT count(*) FROM jsonb_object_keys(v_item)) <> 3
           OR jsonb_typeof(v_item->'slot') IS DISTINCT FROM 'number'
           OR (v_item->>'slot') NOT IN ('1','2')
           OR jsonb_typeof(v_item->'question_key') IS DISTINCT FROM 'string'
           OR jsonb_typeof(v_item->'answer') IS DISTINCT FROM 'string' THEN
            RAISE EXCEPTION 'invalid_deep_reflections';
        END IF;
        v_slot := (v_item->>'slot')::smallint;
        v_question := v_item->>'question_key';
        v_answer := btrim(v_item->>'answer', E' \t\n\r');
        IF v_slot = ANY(v_seen) OR char_length(v_answer) NOT BETWEEN 1 AND 200
           OR NOT (
            (v_slot = 1 AND v_question IN (
                'deep_v2_1_people_1', 'deep_v2_1_people_2', 'deep_v2_1_work_1',
                'deep_v2_1_work_2', 'deep_v2_1_health_1', 'deep_v2_1_health_2',
                'deep_v2_1_money_1', 'deep_v2_1_money_2', 'deep_v2_1_weather_1',
                'deep_v2_1_weather_2', 'deep_v2_1_study_1', 'deep_v2_1_study_2',
                'deep_v2_1_sleep_1', 'deep_v2_1_sleep_2', 'deep_v2_1_family_1',
                'deep_v2_1_family_2', 'deep_v2_1_exercise_1', 'deep_v2_1_exercise_2',
                'deep_v2_1_rest_1', 'deep_v2_1_rest_2', 'deep_v2_1_life_change_1',
                'deep_v2_1_life_change_2', 'deep_v2_1_other_1', 'deep_v2_1_other_2',
                'deep_v2_1_anxious_1', 'deep_v2_1_anxious_2', 'deep_v2_1_irritated_1',
                'deep_v2_1_irritated_2', 'deep_v2_1_lethargic_1', 'deep_v2_1_lethargic_2',
                'deep_v2_1_sad_1', 'deep_v2_1_sad_2', 'deep_v2_1_calm_1',
                'deep_v2_1_calm_2', 'deep_v2_1_joy_1', 'deep_v2_1_joy_2',
                'deep_v2_1_excited_1', 'deep_v2_1_excited_2', 'deep_v2_1_grateful_1',
                'deep_v2_1_grateful_2', 'deep_v2_1_stress_1', 'deep_v2_1_stress_2',
                'deep_v2_1_gratitude_1', 'deep_v2_1_gratitude_2', 'deep_v2_1_habits_1',
                'deep_v2_1_habits_2', 'deep_v2_1_negative_1', 'deep_v2_1_negative_2',
                'deep_v2_1_positive_1', 'deep_v2_1_positive_2', 'deep_v2_1_neutral_1',
                'deep_v2_1_neutral_2'
            )) OR
            (v_slot = 2 AND v_question IN (
                'deep_v2_2_rest_1', 'deep_v2_2_rest_2', 'deep_v2_2_relationship_1',
                'deep_v2_2_relationship_2', 'deep_v2_2_worry_1', 'deep_v2_2_worry_2',
                'deep_v2_2_positive_1', 'deep_v2_2_positive_2', 'deep_v2_2_next_1',
                'deep_v2_2_next_2', 'deep_v2_2_kindness_1', 'deep_v2_2_kindness_2',
                'deep_v2_2_meaning_1', 'deep_v2_2_meaning_2', 'deep_v2_2_energy_1',
                'deep_v2_2_energy_2'
            ))
           ) THEN
            RAISE EXCEPTION 'invalid_deep_reflections';
        END IF;
        v_seen := array_append(v_seen, v_slot);
    END LOOP;

    -- The existing save function is called exactly once, in this transaction.
    v_mood_id := public.save_mood_entry_with_reflection(
        p_user_id, p_main_valence, p_energy, p_note, p_trigger_type,
        p_emotions, p_trigger_types, p_other_text, NULL::text, NULL::text
    );
    FOR v_item IN SELECT value FROM jsonb_array_elements(p_reflections) LOOP
        INSERT INTO public.d46_mood_deep_reflections (mood_id, slot, question_key, answer)
        VALUES (v_mood_id, (v_item->>'slot')::smallint, v_item->>'question_key',
                btrim(v_item->>'answer', E' \t\n\r'));
    END LOOP;
    RETURN v_mood_id;
END;
$function$;
REVOKE ALL ON FUNCTION public.d46_save_mood_with_reflections_v1(bigint,smallint,smallint,text,text,jsonb,text[],text,jsonb) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.d46_save_mood_with_reflections_v1(bigint,smallint,smallint,text,text,jsonb,text[],text,jsonb) TO service_role;

-- Read-only bridge for old and new answers; only the trusted backend may call it.
CREATE FUNCTION public.d46_read_mood_reflections_v1(
    p_user_id bigint, p_start_utc timestamp without time zone, p_end_utc timestamp without time zone
)
RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path TO pg_catalog, public
AS $function$
DECLARE
    v_result jsonb;
BEGIN
    IF p_user_id IS NULL OR p_user_id <= 0 OR p_start_utc IS NULL OR p_end_utc IS NULL
       OR p_end_utc <= p_start_utc OR p_end_utc - p_start_utc > interval '7 days' THEN
        RAISE EXCEPTION 'invalid_reflection_period';
    END IF;
    WITH owned_moods AS (
        SELECT m.id, m.recorded_at
        FROM public.moods AS m
        WHERE m.user_id = p_user_id AND m.recorded_at >= p_start_utc AND m.recorded_at < p_end_utc
    ), answers AS (
        SELECT m.id AS mood_id, m.recorded_at, 1 AS slot, r.question_key, r.question_version, r.answer
        FROM owned_moods m JOIN public.mood_reflection_answers r ON r.mood_id = m.id
        UNION ALL
        SELECT m.id, m.recorded_at, r.slot, r.question_key, r.question_version, r.answer
        FROM owned_moods m JOIN public.d46_mood_deep_reflections r ON r.mood_id = m.id
    ), recent AS (
        SELECT * FROM answers
        ORDER BY recorded_at DESC, mood_id DESC, question_version DESC, slot ASC
        LIMIT 200
    )
    SELECT jsonb_build_object(
        'totalCount', (SELECT count(*) FROM answers),
        'items', COALESCE((
            SELECT jsonb_agg(jsonb_build_object(
                'moodId', mood_id, 'slot', slot, 'questionKey', question_key,
                'questionVersion', question_version, 'answer', answer, 'recordedAt', recorded_at
            ) ORDER BY recorded_at DESC, mood_id DESC, question_version DESC, slot ASC)
            FROM recent
        ), '[]'::jsonb)
    ) INTO v_result;
    RETURN v_result;
END;
$function$;
REVOKE ALL ON FUNCTION public.d46_read_mood_reflections_v1(bigint,timestamp without time zone,timestamp without time zone) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.d46_read_mood_reflections_v1(bigint,timestamp without time zone,timestamp without time zone) TO service_role;

DO $acl$
BEGIN
    IF has_table_privilege('anon','public.d46_mood_deep_reflections','SELECT,INSERT,UPDATE,DELETE')
       OR has_table_privilege('authenticated','public.d46_mood_deep_reflections','SELECT,INSERT,UPDATE,DELETE')
       OR NOT has_table_privilege('service_role','public.d46_mood_deep_reflections','SELECT')
       OR NOT has_table_privilege('service_role','public.d46_mood_deep_reflections','INSERT')
       OR has_function_privilege('anon','public.d46_save_mood_with_reflections_v1(bigint,smallint,smallint,text,text,jsonb,text[],text,jsonb)','EXECUTE')
       OR has_function_privilege('authenticated','public.d46_save_mood_with_reflections_v1(bigint,smallint,smallint,text,text,jsonb,text[],text,jsonb)','EXECUTE')
       OR has_function_privilege('anon','public.d46_read_mood_reflections_v1(bigint,timestamp without time zone,timestamp without time zone)','EXECUTE')
       OR has_function_privilege('authenticated','public.d46_read_mood_reflections_v1(bigint,timestamp without time zone,timestamp without time zone)','EXECUTE')
       OR NOT has_function_privilege('service_role','public.d46_save_mood_with_reflections_v1(bigint,smallint,smallint,text,text,jsonb,text[],text,jsonb)','EXECUTE')
       OR NOT has_function_privilege('service_role','public.d46_read_mood_reflections_v1(bigint,timestamp without time zone,timestamp without time zone)','EXECUTE')
    THEN RAISE EXCEPTION 'D46 reflection ACL guard failed';
    END IF;
END;
$acl$;
NOTIFY pgrst, 'reload schema';
COMMIT;

SELECT 'D46-06B PASS' AS final_status,
  (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.d46_mood_deep_reflections'::regclass) AS rls_enabled,
  has_table_privilege('anon','public.d46_mood_deep_reflections','SELECT,INSERT,UPDATE,DELETE') AS anon_access,
  has_table_privilege('authenticated','public.d46_mood_deep_reflections','SELECT,INSERT,UPDATE,DELETE') AS authenticated_access,
  has_function_privilege('service_role','public.d46_save_mood_with_reflections_v1(bigint,smallint,smallint,text,text,jsonb,text[],text,jsonb)','EXECUTE') AS service_save,
  has_function_privilege('service_role','public.d46_read_mood_reflections_v1(bigint,timestamp without time zone,timestamp without time zone)','EXECUTE') AS service_read,
  (SELECT count(*) FROM public.d46_mood_deep_reflections) AS initial_rows;
