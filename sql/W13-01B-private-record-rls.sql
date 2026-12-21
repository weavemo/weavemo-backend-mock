-- sql/W13-01B-private-record-rls.sql
-- Idempotent repository representation of the completed W13-01B hardening.
-- Do not run as part of the Git checkpoint. No user rows are modified.
BEGIN;

DO $w13$
DECLARE
    v_table text;
    v_role text;
    v_rel oid;
    v_cols text;
    v_priv text;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'moods', 'mood_triggers', 'mood_emotion_tags', 'mood_analysis',
        'journals', 'journal_entries', 'journal_analysis', 'weekly_summaries'
    ] LOOP
        v_rel := to_regclass(format('public.%I', v_table));
        IF v_rel IS NULL THEN
            RAISE EXCEPTION 'W13 private record table missing: %', v_table;
        END IF;
        SELECT string_agg(quote_ident(attname), ', ' ORDER BY attnum)
          INTO v_cols
          FROM pg_attribute
         WHERE attrelid = v_rel AND attnum > 0 AND NOT attisdropped;
        IF v_cols IS NULL THEN
            RAISE EXCEPTION 'W13 private record table has no columns: %', v_table;
        END IF;
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', v_table);
        EXECUTE format('REVOKE ALL PRIVILEGES ON TABLE public.%I FROM PUBLIC, anon, authenticated', v_table);
        EXECUTE format('REVOKE ALL PRIVILEGES (%s) ON TABLE public.%I FROM PUBLIC, anon, authenticated', v_cols, v_table);
        IF NOT EXISTS (
            SELECT 1 FROM pg_class WHERE oid = v_rel AND relrowsecurity
        ) THEN
            RAISE EXCEPTION 'W13 RLS not enabled: %', v_table;
        END IF;
        FOREACH v_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF has_table_privilege(v_role, v_rel, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
               OR has_any_column_privilege(v_role, v_rel, 'SELECT,INSERT,UPDATE,REFERENCES') THEN
                RAISE EXCEPTION 'W13 direct privilege remains: % / %', v_table, v_role;
            END IF;
        END LOOP;
        FOREACH v_priv IN ARRAY ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE'] LOOP
            IF NOT has_table_privilege('service_role', v_rel, v_priv) THEN
                RAISE EXCEPTION 'W13 expected service privilege missing: % / %', v_table, v_priv;
            END IF;
        END LOOP;
    END LOOP;
END;
$w13$;

COMMIT;
