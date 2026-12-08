-- sql/20261208_d38_unified_shop.sql

-- Reconstructed from live schema; care catalog seeded from authoritative source.

BEGIN;

CREATE TABLE IF NOT EXISTS public.shop_products (
    key text NOT NULL,
    category text NOT NULL,
    subcategory text NOT NULL,
    name_ko text NOT NULL,
    name_en text NOT NULL,
    description_ko text DEFAULT ''::text NOT NULL,
    description_en text DEFAULT ''::text NOT NULL,
    image_key text,
    token_price integer NOT NULL,
    care_item_key text,
    reward_item_id uuid,
    destination text,
    ownership_type text DEFAULT 'quantity'::text NOT NULL,
    max_quantity integer DEFAULT 99 NOT NULL,
    is_giftable boolean DEFAULT false NOT NULL,
    is_special boolean DEFAULT false NOT NULL,
    is_enabled boolean DEFAULT false NOT NULL,
    available_from timestamp with time zone,
    available_until timestamp with time zone,
    sort_order integer DEFAULT 0 NOT NULL,
    config_version integer DEFAULT 1 NOT NULL,
    metadata jsonb DEFAULT '{}'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT shop_products_care_item_key_fkey FOREIGN KEY (care_item_key) REFERENCES companion_shop_items(key),
    CONSTRAINT shop_products_care_item_key_key UNIQUE (care_item_key),
    CONSTRAINT shop_products_category_check CHECK ((category = ANY (ARRAY['care'::text, 'theme'::text, 'decor'::text]))),
    CONSTRAINT shop_products_check CHECK ((((category = 'care'::text) AND (care_item_key IS NOT NULL) AND (reward_item_id IS NULL)) OR ((category = 'theme'::text) AND (reward_item_id IS NOT NULL) AND (care_item_key IS NULL) AND (ownership_type = 'unique'::text)) OR ((category = 'decor'::text) AND (care_item_key IS NULL) AND (reward_item_id IS NULL)))),
    CONSTRAINT shop_products_check1 CHECK (((destination IS NULL) OR (category = 'decor'::text))),
    CONSTRAINT shop_products_check2 CHECK (((ownership_type <> 'unique'::text) OR (max_quantity = 1))),
    CONSTRAINT shop_products_check3 CHECK (((available_from IS NULL) OR (available_until IS NULL) OR (available_until > available_from))),
    CONSTRAINT shop_products_config_version_check CHECK ((config_version > 0)),
    CONSTRAINT shop_products_destination_check CHECK ((destination = ANY (ARRAY['airplane'::text, 'station'::text, 'cruise'::text, 'barn'::text, 'lighthouse'::text, 'hanok'::text, 'observatory'::text, 'windmill'::text]))),
    CONSTRAINT shop_products_max_quantity_check CHECK (((max_quantity >= 1) AND (max_quantity <= 9999))),
    CONSTRAINT shop_products_ownership_type_check CHECK ((ownership_type = ANY (ARRAY['unique'::text, 'quantity'::text]))),
    CONSTRAINT shop_products_pkey PRIMARY KEY (key),
    CONSTRAINT shop_products_reward_item_id_fkey FOREIGN KEY (reward_item_id) REFERENCES reward_items(id),
    CONSTRAINT shop_products_reward_item_id_key UNIQUE (reward_item_id),
    CONSTRAINT shop_products_token_price_check CHECK ((token_price > 0))
);

ALTER TABLE public.shop_products ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.shop_products FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE public.shop_products TO service_role;

CREATE TABLE IF NOT EXISTS public.user_decor_inventory (
    user_id bigint NOT NULL,
    product_key text NOT NULL,
    quantity integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT user_decor_inventory_pkey PRIMARY KEY (user_id, product_key),
    CONSTRAINT user_decor_inventory_product_key_fkey FOREIGN KEY (product_key) REFERENCES shop_products(key),
    CONSTRAINT user_decor_inventory_quantity_check CHECK ((quantity >= 0)),
    CONSTRAINT user_decor_inventory_user_id_fkey FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

ALTER TABLE public.user_decor_inventory ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.user_decor_inventory FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE public.user_decor_inventory TO service_role;

CREATE TABLE IF NOT EXISTS public.shop_orders (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    buyer_id bigint NOT NULL,
    recipient_id bigint,
    request_id uuid NOT NULL,
    product_key text NOT NULL,
    order_type text NOT NULL,
    quantity integer NOT NULL,
    unit_price integer NOT NULL,
    total_price bigint NOT NULL,
    token_transaction_id bigint NOT NULL,
    config_version integer NOT NULL,
    product_snapshot jsonb NOT NULL,
    result jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT shop_orders_buyer_id_fkey FOREIGN KEY (buyer_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT shop_orders_buyer_id_request_id_key UNIQUE (buyer_id, request_id),
    CONSTRAINT shop_orders_check CHECK ((total_price = ((unit_price)::bigint * quantity))),
    CONSTRAINT shop_orders_check1 CHECK (((recipient_id IS NULL) OR ((order_type = 'purchase'::text) AND (buyer_id = recipient_id)) OR ((order_type = 'gift'::text) AND (buyer_id <> recipient_id)))),
    CONSTRAINT shop_orders_order_type_check CHECK ((order_type = ANY (ARRAY['purchase'::text, 'gift'::text]))),
    CONSTRAINT shop_orders_pkey PRIMARY KEY (id),
    CONSTRAINT shop_orders_product_key_fkey FOREIGN KEY (product_key) REFERENCES shop_products(key),
    CONSTRAINT shop_orders_quantity_check CHECK (((quantity >= 1) AND (quantity <= 99))),
    CONSTRAINT shop_orders_recipient_id_fkey FOREIGN KEY (recipient_id) REFERENCES users(id) ON DELETE SET NULL,
    CONSTRAINT shop_orders_token_transaction_id_fkey FOREIGN KEY (token_transaction_id) REFERENCES token_transactions(id) ON DELETE CASCADE,
    CONSTRAINT shop_orders_token_transaction_id_key UNIQUE (token_transaction_id),
    CONSTRAINT shop_orders_total_price_check CHECK ((total_price > 0)),
    CONSTRAINT shop_orders_unit_price_check CHECK ((unit_price > 0))
);

ALTER TABLE public.shop_orders ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.shop_orders FROM PUBLIC, anon, authenticated;

GRANT ALL ON TABLE public.shop_orders TO service_role;

CREATE INDEX IF NOT EXISTS shop_orders_buyer_idx ON public.shop_orders USING btree (buyer_id, created_at DESC);

CREATE INDEX IF NOT EXISTS shop_orders_recipient_idx ON public.shop_orders USING btree (recipient_id, created_at DESC);

CREATE INDEX IF NOT EXISTS shop_products_catalog_idx ON public.shop_products USING btree (category, is_enabled, sort_order);

CREATE OR REPLACE FUNCTION public.buy_shop_product_v1(p_user_id bigint, p_product_key text, p_quantity integer, p_request_id uuid)
 RETURNS jsonb
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
DECLARE
    v_auth_uid uuid;
    v_product public.shop_products%ROWTYPE;
    v_order public.shop_orders%ROWTYPE;
    v_balance bigint;
    v_total bigint;
    v_owned integer;
    v_transaction_id bigint;
    v_result jsonb;
    v_reward_type text;
BEGIN
    -- Validate request
    IF p_user_id IS NULL
       OR p_request_id IS NULL
       OR p_product_key IS NULL
       OR btrim(p_product_key) = ''
       OR p_quantity IS NULL
       OR p_quantity NOT BETWEEN 1 AND 99
    THEN
        RETURN jsonb_build_object(
            'ok', false,
            'error', 'invalid_request'
        );
    END IF;

    -- Serialize purchases for this user
    SELECT auth_uid
    INTO v_auth_uid
    FROM public.users
    WHERE id = p_user_id
    FOR UPDATE;

    IF NOT FOUND OR v_auth_uid IS NULL THEN
        RETURN jsonb_build_object(
            'ok', false,
            'error', 'user_not_found'
        );
    END IF;

    -- Idempotent replay
    SELECT *
    INTO v_order
    FROM public.shop_orders
    WHERE buyer_id = p_user_id
      AND request_id = p_request_id;

    IF FOUND THEN
        IF v_order.product_key <> p_product_key
           OR v_order.quantity <> p_quantity
           OR v_order.order_type <> 'purchase'
        THEN
            RETURN jsonb_build_object(
                'ok', false,
                'error', 'request_conflict'
            );
        END IF;

        RETURN v_order.result
            || jsonb_build_object('replayed', true);
    END IF;

    -- Prevent reuse of existing care purchase IDs
    IF EXISTS (
        SELECT 1
        FROM public.companion_shop_purchases
        WHERE user_id = p_user_id
          AND request_id = p_request_id
    ) OR EXISTS (
        SELECT 1
        FROM public.companion_shop_bulk_requests
        WHERE user_id = p_user_id
          AND request_id = p_request_id
    ) THEN
        RETURN jsonb_build_object(
            'ok', false,
            'error', 'request_conflict'
        );
    END IF;

    -- Read authoritative product configuration
    SELECT *
    INTO v_product
    FROM public.shop_products
    WHERE key = p_product_key
    FOR SHARE;

    IF NOT FOUND THEN
        RETURN jsonb_build_object(
            'ok', false,
            'error', 'item_not_found'
        );
    END IF;

    IF NOT v_product.is_enabled
       OR (
           v_product.available_from IS NOT NULL
           AND now() < v_product.available_from
       )
       OR (
           v_product.available_until IS NOT NULL
           AND now() >= v_product.available_until
       )
    THEN
        RETURN jsonb_build_object(
            'ok', false,
            'error', 'item_unavailable'
        );
    END IF;

    -- Existing companion purchases remain unchanged
    IF v_product.category = 'care' THEN
        RETURN jsonb_build_object(
            'ok', false,
            'error', 'use_companion_purchase'
        );
    END IF;

    IF p_quantity > v_product.max_quantity THEN
        RETURN jsonb_build_object(
            'ok', false,
            'error', 'quantity_limit'
        );
    END IF;

    -- Validate ownership
    IF v_product.category = 'theme' THEN

        SELECT rt.key
        INTO v_reward_type
        FROM public.reward_items ri
        JOIN public.reward_types rt
          ON rt.id = ri.reward_type_id
        WHERE ri.id = v_product.reward_item_id;

        IF v_reward_type IS NULL
           OR v_reward_type NOT IN (
               'skin',
               'wallpaper',
               'frame',
               'card_background'
           )
        THEN
            RETURN jsonb_build_object(
                'ok', false,
                'error', 'item_unavailable'
            );
        END IF;

        IF p_quantity <> 1 THEN
            RETURN jsonb_build_object(
                'ok', false,
                'error', 'quantity_limit'
            );
        END IF;

        IF EXISTS (
            SELECT 1
            FROM public.user_reward_inventory
            WHERE user_id = v_auth_uid
              AND reward_item_id =
                  v_product.reward_item_id
        ) THEN
            RETURN jsonb_build_object(
                'ok', false,
                'error', 'already_owned'
            );
        END IF;

    ELSIF v_product.category = 'decor' THEN

        SELECT quantity
        INTO v_owned
        FROM public.user_decor_inventory
        WHERE user_id = p_user_id
          AND product_key = p_product_key
        FOR UPDATE;

        v_owned := coalesce(v_owned, 0);

        IF v_owned + p_quantity >
           v_product.max_quantity
        THEN
            RETURN jsonb_build_object(
                'ok', false,
                'error', 'quantity_limit'
            );
        END IF;

    ELSE
        RETURN jsonb_build_object(
            'ok', false,
            'error', 'item_unavailable'
        );
    END IF;

    -- Calculate price on the server
    v_total :=
        v_product.token_price::bigint * p_quantity;

    INSERT INTO public.user_token_wallets (
        user_id, balance
    )
    VALUES (p_user_id, 0)
    ON CONFLICT (user_id) DO NOTHING;

    SELECT balance
    INTO v_balance
    FROM public.user_token_wallets
    WHERE user_id = p_user_id
    FOR UPDATE;

    IF v_balance < v_total THEN
        RETURN jsonb_build_object(
            'ok', false,
            'error', 'insufficient_tokens',
            'token_balance', v_balance,
            'required_tokens', v_total
        );
    END IF;

    -- Grant ownership
    IF v_product.category = 'theme' THEN

        INSERT INTO public.user_reward_inventory (
            user_id,
            reward_item_id
        )
        VALUES (
            v_auth_uid,
            v_product.reward_item_id
        )
        ON CONFLICT (
            user_id, reward_item_id
        ) DO NOTHING;

        IF NOT FOUND THEN
            RETURN jsonb_build_object(
                'ok', false,
                'error', 'already_owned'
            );
        END IF;

        v_owned := 1;

    ELSE

        INSERT INTO public.user_decor_inventory (
            user_id,
            product_key,
            quantity
        )
        VALUES (
            p_user_id,
            p_product_key,
            p_quantity
        )
        ON CONFLICT (user_id, product_key)
        DO UPDATE SET
            quantity =
                user_decor_inventory.quantity
                + EXCLUDED.quantity,
            updated_at = now()
        RETURNING quantity INTO v_owned;

    END IF;

    -- Debit token wallet
    UPDATE public.user_token_wallets
    SET balance = v_balance - v_total
    WHERE user_id = p_user_id;

    -- Record transaction
    INSERT INTO public.token_transactions (
        user_id,
        source,
        source_id,
        amount,
        balance_before,
        balance_after
    )
    VALUES (
        p_user_id,
        'unified_shop',
        p_request_id::text,
        -v_total,
        v_balance,
        v_balance - v_total
    )
    RETURNING id INTO v_transaction_id;

    v_result := jsonb_build_object(
        'ok', true,
        'product_key', p_product_key,
        'category', v_product.category,
        'quantity', p_quantity,
        'owned_quantity', v_owned,
        'tokens_spent', v_total,
        'token_balance', v_balance - v_total,
        'transaction_id', v_transaction_id::text,
        'replayed', false
    );

    -- Save immutable order snapshot
    INSERT INTO public.shop_orders (
        buyer_id,
        recipient_id,
        request_id,
        product_key,
        order_type,
        quantity,
        unit_price,
        total_price,
        token_transaction_id,
        config_version,
        product_snapshot,
        result
    )
    VALUES (
        p_user_id,
        p_user_id,
        p_request_id,
        p_product_key,
        'purchase',
        p_quantity,
        v_product.token_price,
        v_total,
        v_transaction_id,
        v_product.config_version,
        to_jsonb(v_product),
        v_result
    );

    RETURN v_result;
END;
$function$;

REVOKE ALL ON FUNCTION public.buy_shop_product_v1(bigint, text, integer, uuid) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.buy_shop_product_v1(bigint, text, integer, uuid) TO service_role;

CREATE OR REPLACE FUNCTION public.sync_care_shop_product_v1()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'public'
AS $function$
BEGIN
    INSERT INTO public.shop_products (
        key,
        category,
        subcategory,
        name_ko,
        name_en,
        image_key,
        token_price,
        care_item_key,
        ownership_type,
        max_quantity,
        is_enabled,
        sort_order,
        config_version,
        metadata
    )
    VALUES (
        NEW.key,
        'care',
        CASE
            WHEN NEW.key IN (
                'companion_food',
                'fresh_water',
                'companion_treat'
            ) THEN 'food'
            WHEN NEW.key IN (
                'cozy_blanket',
                'warming_lamp'
            ) THEN 'comfort'
            WHEN NEW.key = 'companion_toy'
                THEN 'play'
            ELSE 'other'
        END,
        NEW.name_ko,
        NEW.name_en,
        NEW.key,
        NEW.token_price,
        NEW.key,
        CASE
            WHEN NEW.key = 'warming_lamp'
                THEN 'unique'
            ELSE 'quantity'
        END,
        CASE
            WHEN NEW.key = 'warming_lamp'
                THEN 1
            ELSE 99
        END,
        NEW.is_enabled,
        NEW.sort_order,
        NEW.config_version,
        jsonb_build_object(
            'care_action', NEW.care_action,
            'item_type', NEW.item_type,
            'purchase_handler', 'companion'
        )
    )
    ON CONFLICT (care_item_key)
    DO UPDATE SET
        name_ko = EXCLUDED.name_ko,
        name_en = EXCLUDED.name_en,
        token_price = EXCLUDED.token_price,
        is_enabled = EXCLUDED.is_enabled,
        sort_order = EXCLUDED.sort_order,
        config_version = EXCLUDED.config_version,
        metadata = shop_products.metadata
                   || EXCLUDED.metadata,
        updated_at = now();

    RETURN NEW;
END;
$function$;

REVOKE ALL ON FUNCTION public.sync_care_shop_product_v1() FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.sync_care_shop_product_v1() TO service_role;

DROP TRIGGER IF EXISTS sync_care_shop_product_trigger ON public.companion_shop_items;

CREATE TRIGGER sync_care_shop_product_trigger AFTER INSERT OR UPDATE ON public.companion_shop_items FOR EACH ROW EXECUTE FUNCTION public.sync_care_shop_product_v1();

INSERT INTO public.shop_products (key, category, subcategory, name_ko, name_en, image_key, token_price, care_item_key, ownership_type, max_quantity, is_enabled, sort_order, config_version, metadata)
SELECT key, 'care', CASE WHEN key IN ('companion_food','fresh_water','companion_treat') THEN 'food' WHEN key IN ('cozy_blanket','warming_lamp') THEN 'comfort' WHEN key='companion_toy' THEN 'play' ELSE 'other' END,
name_ko,name_en,key,token_price,key,CASE WHEN key='warming_lamp' THEN 'unique' ELSE 'quantity' END,CASE WHEN key='warming_lamp' THEN 1 ELSE 99 END,is_enabled,sort_order,config_version,jsonb_build_object('care_action',care_action,'item_type',item_type,'purchase_handler','companion')
FROM public.companion_shop_items ON CONFLICT (key) DO NOTHING;

COMMIT;
