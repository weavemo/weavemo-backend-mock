-- W02: schema reconstructed from live catalog. Apply only to a fresh target.

BEGIN;

SET LOCAL search_path TO public, pg_catalog;

CREATE TABLE public.world_v2_settings (
    "key" text NOT NULL,
    "enabled" boolean DEFAULT false NOT NULL,
    "updated_at" timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT world_v2_settings_key_check CHECK ((key = 'default'::text)),
    CONSTRAINT world_v2_settings_pkey PRIMARY KEY (key)
);

ALTER TABLE public.world_v2_settings ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.world_v2_settings FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE public.world_v2_settings TO service_role;

CREATE TABLE public.world_destination_catalog (
    "destination_key" text NOT NULL,
    "decor_key" text NOT NULL,
    "name_ko" text NOT NULL,
    "name_en" text NOT NULL,
    "sort_order" integer NOT NULL,
    CONSTRAINT world_destination_catalog_decor_key_key UNIQUE (decor_key),
    CONSTRAINT world_destination_catalog_pkey PRIMARY KEY (destination_key),
    CONSTRAINT world_destination_catalog_sort_order_check CHECK (((sort_order >= 1) AND (sort_order <= 8))),
    CONSTRAINT world_destination_catalog_sort_order_key UNIQUE (sort_order)
);

ALTER TABLE public.world_destination_catalog ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.world_destination_catalog FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE public.world_destination_catalog TO service_role;

CREATE TABLE public.world_sanctuaries (
    "id" uuid DEFAULT gen_random_uuid() NOT NULL,
    "user_id" bigint NOT NULL,
    "destination_key" text NOT NULL,
    "discovered_at" timestamp with time zone NOT NULL,
    "settled_at" timestamp with time zone NOT NULL,
    "created_at" timestamp with time zone DEFAULT now() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT world_sanctuaries_check CHECK ((settled_at >= discovered_at)),
    CONSTRAINT world_sanctuaries_destination_key_fkey FOREIGN KEY (destination_key) REFERENCES world_destination_catalog(destination_key),
    CONSTRAINT world_sanctuaries_pkey PRIMARY KEY (id),
    CONSTRAINT world_sanctuaries_user_id_destination_key_key UNIQUE (user_id, destination_key),
    CONSTRAINT world_sanctuaries_user_id_fkey FOREIGN KEY (user_id) REFERENCES user_worlds(user_id) ON DELETE CASCADE,
    CONSTRAINT world_sanctuaries_user_id_id_key UNIQUE (user_id, id)
);

ALTER TABLE public.world_sanctuaries ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.world_sanctuaries FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE public.world_sanctuaries TO service_role;

CREATE TABLE public.world_bird_residences (
    "lifecycle_id" uuid NOT NULL,
    "user_id" bigint NOT NULL,
    "sanctuary_id" uuid NOT NULL,
    "settled_at" timestamp with time zone NOT NULL,
    "created_at" timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT world_bird_residences_pkey PRIMARY KEY (lifecycle_id),
    CONSTRAINT world_bird_residences_user_id_lifecycle_id_fkey FOREIGN KEY (user_id, lifecycle_id) REFERENCES companion_lifecycles(user_id, id) ON DELETE CASCADE,
    CONSTRAINT world_bird_residences_user_id_sanctuary_id_fkey FOREIGN KEY (user_id, sanctuary_id) REFERENCES world_sanctuaries(user_id, id) ON DELETE CASCADE
);

CREATE INDEX world_bird_residences_sanctuary_idx ON public.world_bird_residences USING btree (user_id, sanctuary_id);

ALTER TABLE public.world_bird_residences ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.world_bird_residences FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE public.world_bird_residences TO service_role;

CREATE TABLE public.world_journeys (
    "id" uuid DEFAULT gen_random_uuid() NOT NULL,
    "user_id" bigint NOT NULL,
    "lifecycle_id" uuid NOT NULL,
    "status" text DEFAULT 'active'::text NOT NULL,
    "region" integer DEFAULT 1 NOT NULL,
    "distance" double precision DEFAULT 0 NOT NULL,
    "direction" text NOT NULL,
    "energy" integer NOT NULL,
    "last_mood_id" bigint NOT NULL,
    "started_at" timestamp with time zone DEFAULT now() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT now() NOT NULL,
    "travel_cursor_at" timestamp with time zone,
    "completed_at" timestamp with time zone,
    CONSTRAINT world_journeys_check CHECK ((((status = 'active'::text) AND (completed_at IS NULL)) OR ((status = 'settled'::text) AND (completed_at IS NOT NULL)))),
    CONSTRAINT world_journeys_direction_check CHECK ((direction = ANY (ARRAY['north'::text, 'south'::text, 'east'::text, 'west'::text, 'northeast'::text]))),
    CONSTRAINT world_journeys_distance_check CHECK (((distance >= (0)::double precision) AND (distance <= (18)::double precision))),
    CONSTRAINT world_journeys_energy_check CHECK (((energy >= 1) AND (energy <= 5))),
    CONSTRAINT world_journeys_lifecycle_id_key UNIQUE (lifecycle_id),
    CONSTRAINT world_journeys_pkey PRIMARY KEY (id),
    CONSTRAINT world_journeys_region_check CHECK (((region >= 1) AND (region <= 8))),
    CONSTRAINT world_journeys_status_check CHECK ((status = ANY (ARRAY['active'::text, 'settled'::text]))),
    CONSTRAINT world_journeys_user_id_id_key UNIQUE (user_id, id),
    CONSTRAINT world_journeys_user_id_lifecycle_id_fkey FOREIGN KEY (user_id, lifecycle_id) REFERENCES companion_lifecycles(user_id, id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX world_journeys_one_active_idx ON public.world_journeys USING btree (user_id) WHERE (status = 'active'::text);

CREATE INDEX world_journeys_history_idx ON public.world_journeys USING btree (user_id, started_at DESC);

ALTER TABLE public.world_journeys ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.world_journeys FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE public.world_journeys TO service_role;

CREATE TABLE public.world_journey_arrivals (
    "journey_id" uuid NOT NULL,
    "region" integer NOT NULL,
    "destination_key" text NOT NULL,
    "due_at" timestamp with time zone NOT NULL,
    "discovered_at" timestamp with time zone,
    "decision" text,
    "decided_at" timestamp with time zone,
    CONSTRAINT world_journey_arrivals_check CHECK ((((decision IS NULL) AND (decided_at IS NULL)) OR ((decision IS NOT NULL) AND (discovered_at IS NOT NULL) AND (decided_at IS NOT NULL) AND (decided_at >= discovered_at)))),
    CONSTRAINT world_journey_arrivals_decision_check CHECK ((decision = ANY (ARRAY['settled'::text, 'continued'::text]))),
    CONSTRAINT world_journey_arrivals_destination_key_fkey FOREIGN KEY (destination_key) REFERENCES world_destination_catalog(destination_key),
    CONSTRAINT world_journey_arrivals_journey_id_fkey FOREIGN KEY (journey_id) REFERENCES world_journeys(id) ON DELETE CASCADE,
    CONSTRAINT world_journey_arrivals_pkey PRIMARY KEY (journey_id, region),
    CONSTRAINT world_journey_arrivals_region_check CHECK (((region >= 1) AND (region <= 8)))
);

ALTER TABLE public.world_journey_arrivals ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.world_journey_arrivals FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE public.world_journey_arrivals TO service_role;

CREATE TABLE public.world_journey_gates (
    "journey_id" uuid NOT NULL,
    "region" integer NOT NULL,
    "gate" integer NOT NULL,
    "status" text DEFAULT 'pending'::text NOT NULL,
    "started_at" timestamp with time zone,
    "deadline_at" timestamp with time zone,
    "cooldown_until" timestamp with time zone,
    "completed_at" timestamp with time zone,
    "verified_at" timestamp with time zone,
    "attempt_count" integer DEFAULT 0 NOT NULL,
    "moves" jsonb DEFAULT '[]'::jsonb NOT NULL,
    "revision" integer DEFAULT 0 NOT NULL,
    CONSTRAINT world_journey_gates_attempt_count_check CHECK ((attempt_count >= 0)),
    CONSTRAINT world_journey_gates_gate_check CHECK (((gate >= 1) AND (gate <= 5))),
    CONSTRAINT world_journey_gates_journey_id_fkey FOREIGN KEY (journey_id) REFERENCES world_journeys(id) ON DELETE CASCADE,
    CONSTRAINT world_journey_gates_moves_check CHECK ((jsonb_typeof(moves) = 'array'::text)),
    CONSTRAINT world_journey_gates_pkey PRIMARY KEY (journey_id, region, gate),
    CONSTRAINT world_journey_gates_region_check CHECK (((region >= 1) AND (region <= 8))),
    CONSTRAINT world_journey_gates_revision_check CHECK ((revision >= 0)),
    CONSTRAINT world_journey_gates_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'playing'::text, 'cooldown'::text, 'completed'::text])))
);

ALTER TABLE public.world_journey_gates ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.world_journey_gates FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE public.world_journey_gates TO service_role;

CREATE TABLE public.world_journey_permissions (
    "journey_id" uuid NOT NULL,
    "region" integer NOT NULL,
    "allowed_distance" double precision DEFAULT 3 NOT NULL,
    CONSTRAINT world_journey_permissions_allowed_distance_check CHECK (((allowed_distance >= (3)::double precision) AND (allowed_distance <= (18)::double precision))),
    CONSTRAINT world_journey_permissions_journey_id_fkey FOREIGN KEY (journey_id) REFERENCES world_journeys(id) ON DELETE CASCADE,
    CONSTRAINT world_journey_permissions_pkey PRIMARY KEY (journey_id, region),
    CONSTRAINT world_journey_permissions_region_check CHECK (((region >= 1) AND (region <= 8)))
);

ALTER TABLE public.world_journey_permissions ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.world_journey_permissions FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE public.world_journey_permissions TO service_role;

CREATE TABLE public.world_cycle_state (
    "user_id" bigint NOT NULL,
    "active_lifecycle_id" uuid,
    "cycle_status" text NOT NULL,
    "free_egg_used" boolean DEFAULT false NOT NULL,
    "revision" bigint DEFAULT 0 NOT NULL,
    "created_at" timestamp with time zone DEFAULT now() NOT NULL,
    "updated_at" timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT world_cycle_state_check CHECK ((((cycle_status = 'idle'::text) AND (active_lifecycle_id IS NULL)) OR ((cycle_status = ANY (ARRAY['raising'::text, 'traveling'::text])) AND (active_lifecycle_id IS NOT NULL) AND (free_egg_used = true)))),
    CONSTRAINT world_cycle_state_cycle_status_check CHECK ((cycle_status = ANY (ARRAY['idle'::text, 'raising'::text, 'traveling'::text]))),
    CONSTRAINT world_cycle_state_pkey PRIMARY KEY (user_id),
    CONSTRAINT world_cycle_state_revision_check CHECK ((revision >= 0)),
    CONSTRAINT world_cycle_state_user_id_active_lifecycle_id_fkey FOREIGN KEY (user_id, active_lifecycle_id) REFERENCES companion_lifecycles(user_id, id),
    CONSTRAINT world_cycle_state_user_id_fkey FOREIGN KEY (user_id) REFERENCES user_worlds(user_id) ON DELETE CASCADE
);

ALTER TABLE public.world_cycle_state ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.world_cycle_state FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE public.world_cycle_state TO service_role;

INSERT INTO public.world_v2_settings (key, enabled) VALUES ('default', false);

INSERT INTO public.world_destination_catalog (destination_key, decor_key, name_ko, name_en, sort_order) VALUES
('airplane', 'airplane', '비행기', 'Airplane', 1),
('train_station', 'station', '기차역', 'Train Station', 2),
('cruise_ship', 'cruise', '크루즈', 'Cruise Ship', 3),
('barn', 'barn', '헛간', 'Barn', 4),
('lighthouse', 'lighthouse', '등대', 'Lighthouse', 5),
('hanok', 'hanok', '한옥', 'Hanok', 6),
('observatory', 'observatory', '천문대', 'Observatory', 7),
('windmill', 'windmill', '풍차', 'Windmill', 8);

COMMIT;
