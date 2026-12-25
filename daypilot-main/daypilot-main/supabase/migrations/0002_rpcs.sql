-- DayPilot Atomic User RPCs (SECURITY INVOKER / RLS enforced)
-- and Worker-only RPCs (SECURITY DEFINER / service_role only)
-- Migration: 0002_rpcs.sql

BEGIN;

-- ===========================================================================
-- USER-SCOPED ATOMIC RPCs (SECURITY INVOKER: RLS and auth.uid() enforced)
-- ===========================================================================

CREATE OR REPLACE FUNCTION public.dp_create_task_with_reminders(
    p_task jsonb,
    p_reminders jsonb DEFAULT '[]'::jsonb
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_task public.tasks%ROWTYPE;
    v_rem jsonb;
    v_channel text;
    v_remind_at timestamptz;
    v_tg_enabled boolean;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required' USING ERRCODE = '28000';
    END IF;

    -- Ensure profile exists for this authenticated user
    INSERT INTO public.profiles (id) VALUES (v_user_id) ON CONFLICT (id) DO NOTHING;

    INSERT INTO public.tasks (
        user_id,
        title,
        description,
        plan_date,
        category,
        priority,
        scheduled_at,
        due_at,
        estimated_duration_minutes,
        status,
        completed_at
    ) VALUES (
        v_user_id,
        btrim(p_task->>'title'),
        NULLIF(p_task->>'description', ''),
        (p_task->>'plan_date')::date,
        NULLIF(p_task->>'category', ''),
        NULLIF(p_task->>'priority', ''),
        CASE WHEN p_task ? 'scheduled_at' AND p_task->>'scheduled_at' IS NOT NULL
             THEN (p_task->>'scheduled_at')::timestamptz ELSE NULL END,
        CASE WHEN p_task ? 'due_at' AND p_task->>'due_at' IS NOT NULL
             THEN (p_task->>'due_at')::timestamptz ELSE NULL END,
        CASE WHEN p_task ? 'estimated_duration_minutes' AND p_task->>'estimated_duration_minutes' IS NOT NULL
             THEN (p_task->>'estimated_duration_minutes')::integer ELSE NULL END,
        'pending',
        NULL
    )
    RETURNING * INTO v_task;

    IF p_reminders IS NOT NULL AND jsonb_typeof(p_reminders) = 'array' THEN
        FOR v_rem IN SELECT value FROM jsonb_array_elements(p_reminders)
        LOOP
            v_channel := v_rem->>'channel';
            v_remind_at := (v_rem->>'remind_at')::timestamptz;

            IF v_remind_at <= now() THEN
                RAISE EXCEPTION 'Reminder time must be in the future'
                    USING ERRCODE = '22023';
            END IF;

            IF v_channel = 'telegram' THEN
                SELECT tc.enabled INTO v_tg_enabled
                FROM public.telegram_connections tc
                WHERE tc.user_id = v_user_id;
                IF NOT COALESCE(v_tg_enabled, false) THEN
                    RAISE EXCEPTION 'Telegram notifications are not connected or enabled'
                        USING ERRCODE = '22023';
                END IF;
            END IF;

            INSERT INTO public.reminders (user_id, task_id, remind_at, channel, status)
            VALUES (v_user_id, v_task.id, v_remind_at, v_channel, 'pending');
        END LOOP;
    END IF;

    RETURN to_jsonb(v_task);
END;
$$;

-- ---------------------------------------------------------------------------
-- Atomic idempotent bulk task creation
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.dp_create_tasks_bulk(
    p_idempotency_key text,
    p_request_hash text,
    p_tasks jsonb
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_existing public.idempotency_keys%ROWTYPE;
    v_task_payload jsonb;
    v_created jsonb;
    v_results jsonb := '[]'::jsonb;
    v_count integer;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required' USING ERRCODE = '28000';
    END IF;

    IF p_idempotency_key IS NULL OR char_length(btrim(p_idempotency_key)) NOT BETWEEN 1 AND 128 THEN
        RAISE EXCEPTION 'Valid Idempotency-Key header is required' USING ERRCODE = '22023';
    END IF;

    IF p_tasks IS NULL OR jsonb_typeof(p_tasks) <> 'array' THEN
        RAISE EXCEPTION 'tasks must be an array' USING ERRCODE = '22023';
    END IF;

    v_count := jsonb_array_length(p_tasks);
    IF v_count < 1 OR v_count > 30 THEN
        RAISE EXCEPTION 'Bulk save requires between 1 and 30 tasks' USING ERRCODE = '22023';
    END IF;

    -- Serialize concurrent requests sharing (user_id, idempotency_key)
    PERFORM pg_advisory_xact_lock(hashtextextended(v_user_id::text || ':' || p_idempotency_key, 0));

    SELECT * INTO v_existing
    FROM public.idempotency_keys
    WHERE user_id = v_user_id AND idempotency_key = p_idempotency_key;

    IF FOUND THEN
        IF v_existing.request_hash <> p_request_hash THEN
            RAISE EXCEPTION 'Idempotency-Key was already used with a different payload'
                USING ERRCODE = 'DP409';
        END IF;
        RETURN jsonb_build_object('replayed', true, 'tasks', v_existing.response_body);
    END IF;

    -- Ensure profile exists once before inserting tasks
    INSERT INTO public.profiles (id) VALUES (v_user_id) ON CONFLICT (id) DO NOTHING;

    FOR v_task_payload IN SELECT value FROM jsonb_array_elements(p_tasks)
    LOOP
        v_created := public.dp_create_task_with_reminders(
            v_task_payload,
            COALESCE(v_task_payload->'reminders', '[]'::jsonb)
        );
        v_results := v_results || jsonb_build_array(v_created);
    END LOOP;

    INSERT INTO public.idempotency_keys (user_id, idempotency_key, request_hash, response_body)
    VALUES (v_user_id, p_idempotency_key, p_request_hash, v_results);

    RETURN jsonb_build_object('replayed', false, 'tasks', v_results);
END;
$$;

-- ---------------------------------------------------------------------------
-- Atomic task PATCH with reminder cancellation/replacement rules
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.dp_update_task_with_reminders(
    p_task_id uuid,
    p_patch jsonb,
    p_fields_present text[],
    p_replace_reminders boolean,
    p_reminders jsonb DEFAULT '[]'::jsonb
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_task public.tasks%ROWTYPE;
    v_new_title text;
    v_new_desc text;
    v_new_plan_date date;
    v_new_category text;
    v_new_priority text;
    v_new_scheduled_at timestamptz;
    v_new_due_at timestamptz;
    v_new_duration integer;
    v_new_status text;
    v_new_completed_at timestamptz;
    v_schedule_changed boolean := false;
    v_rem jsonb;
    v_channel text;
    v_remind_at timestamptz;
    v_tg_enabled boolean;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required' USING ERRCODE = '28000';
    END IF;

    SELECT * INTO v_task
    FROM public.tasks
    WHERE id = p_task_id AND user_id = v_user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Task not found' USING ERRCODE = 'DP404';
    END IF;

    v_new_title := CASE WHEN 'title' = ANY(p_fields_present)
        THEN btrim(p_patch->>'title') ELSE v_task.title END;
    v_new_desc := CASE WHEN 'description' = ANY(p_fields_present)
        THEN NULLIF(p_patch->>'description', '') ELSE v_task.description END;
    v_new_plan_date := CASE WHEN 'plan_date' = ANY(p_fields_present)
        THEN (p_patch->>'plan_date')::date ELSE v_task.plan_date END;
    v_new_category := CASE WHEN 'category' = ANY(p_fields_present)
        THEN NULLIF(p_patch->>'category', '') ELSE v_task.category END;
    v_new_priority := CASE WHEN 'priority' = ANY(p_fields_present)
        THEN NULLIF(p_patch->>'priority', '') ELSE v_task.priority END;
    v_new_scheduled_at := CASE WHEN 'scheduled_at' = ANY(p_fields_present)
        THEN (p_patch->>'scheduled_at')::timestamptz ELSE v_task.scheduled_at END;
    v_new_due_at := CASE WHEN 'due_at' = ANY(p_fields_present)
        THEN (p_patch->>'due_at')::timestamptz ELSE v_task.due_at END;
    v_new_duration := CASE WHEN 'estimated_duration_minutes' = ANY(p_fields_present)
        THEN (p_patch->>'estimated_duration_minutes')::integer ELSE v_task.estimated_duration_minutes END;
    v_new_status := CASE WHEN 'status' = ANY(p_fields_present)
        THEN p_patch->>'status' ELSE v_task.status END;

    IF v_new_status = 'completed' AND v_task.status <> 'completed' THEN
        v_new_completed_at := now();
    ELSIF v_new_status = 'pending' AND v_task.status <> 'pending' THEN
        v_new_completed_at := NULL;
    ELSE
        v_new_completed_at := v_task.completed_at;
    END IF;

    -- Cannot attach new pending reminders to a completed task.
    IF p_replace_reminders AND v_new_status = 'completed' AND jsonb_array_length(COALESCE(p_reminders, '[]'::jsonb)) > 0 THEN
        RAISE EXCEPTION 'Cannot add reminders to a completed task' USING ERRCODE = '22023';
    END IF;

    v_schedule_changed := (v_new_plan_date IS DISTINCT FROM v_task.plan_date)
        OR (v_new_scheduled_at IS DISTINCT FROM v_task.scheduled_at)
        OR (v_new_due_at IS DISTINCT FROM v_task.due_at);

    UPDATE public.tasks SET
        title = v_new_title,
        description = v_new_desc,
        plan_date = v_new_plan_date,
        category = v_new_category,
        priority = v_new_priority,
        scheduled_at = v_new_scheduled_at,
        due_at = v_new_due_at,
        estimated_duration_minutes = v_new_duration,
        status = v_new_status,
        completed_at = v_new_completed_at
    WHERE id = v_task.id AND user_id = v_user_id
    RETURNING * INTO v_task;

    -- Cancel outstanding reminders when completing, replacing reminders, or changing schedule/date/deadline.
    IF v_new_status = 'completed' THEN
        UPDATE public.reminders
        SET status = 'cancelled', claim_token = NULL, lease_expires_at = NULL
        WHERE task_id = v_task.id AND user_id = v_user_id AND status IN ('pending', 'processing');
    ELSIF p_replace_reminders THEN
        UPDATE public.reminders
        SET status = 'cancelled', claim_token = NULL, lease_expires_at = NULL
        WHERE task_id = v_task.id AND user_id = v_user_id
          AND status IN ('pending', 'processing')
          AND remind_at > now();

        IF p_reminders IS NOT NULL AND jsonb_typeof(p_reminders) = 'array' THEN
            FOR v_rem IN SELECT value FROM jsonb_array_elements(p_reminders)
            LOOP
                v_channel := v_rem->>'channel';
                v_remind_at := (v_rem->>'remind_at')::timestamptz;

                IF v_remind_at <= now() THEN
                    RAISE EXCEPTION 'Reminder time must be in the future'
                        USING ERRCODE = '22023';
                END IF;

                IF v_channel = 'telegram' THEN
                    SELECT tc.enabled INTO v_tg_enabled
                    FROM public.telegram_connections tc
                    WHERE tc.user_id = v_user_id;
                    IF NOT COALESCE(v_tg_enabled, false) THEN
                        RAISE EXCEPTION 'Telegram notifications are not connected or enabled'
                            USING ERRCODE = '22023';
                    END IF;
                END IF;

                INSERT INTO public.reminders (user_id, task_id, remind_at, channel, status)
                VALUES (v_user_id, v_task.id, v_remind_at, v_channel, 'pending');
            END LOOP;
        END IF;
    ELSIF v_schedule_changed THEN
        UPDATE public.reminders
        SET status = 'cancelled', claim_token = NULL, lease_expires_at = NULL
        WHERE task_id = v_task.id AND user_id = v_user_id
          AND status IN ('pending', 'processing')
          AND remind_at > now();
    END IF;

    RETURN to_jsonb(v_task);
END;
$$;

-- ---------------------------------------------------------------------------
-- Atomic reminder snooze
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.dp_snooze_reminder(
    p_reminder_id uuid,
    p_remind_at timestamptz
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_orig public.reminders%ROWTYPE;
    v_task public.tasks%ROWTYPE;
    v_new public.reminders%ROWTYPE;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required' USING ERRCODE = '28000';
    END IF;

    IF p_remind_at <= now() THEN
        RAISE EXCEPTION 'Reminder time must be in the future' USING ERRCODE = '22023';
    END IF;

    SELECT * INTO v_orig
    FROM public.reminders
    WHERE id = p_reminder_id AND user_id = v_user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Reminder not found' USING ERRCODE = 'DP404';
    END IF;

    SELECT * INTO v_task
    FROM public.tasks
    WHERE id = v_orig.task_id AND user_id = v_user_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Associated task not found' USING ERRCODE = 'DP404';
    END IF;

    IF v_task.status <> 'pending' THEN
        RAISE EXCEPTION 'Cannot snooze reminder for a completed task' USING ERRCODE = 'DP409';
    END IF;

    IF v_orig.status = 'pending' THEN
        UPDATE public.reminders
        SET status = 'cancelled', claim_token = NULL, lease_expires_at = NULL
        WHERE id = v_orig.id AND user_id = v_user_id;
    ELSIF v_orig.status NOT IN ('sent', 'failed') THEN
        RAISE EXCEPTION 'Reminder cannot be snoozed from status %', v_orig.status
            USING ERRCODE = 'DP409';
    END IF;

    INSERT INTO public.reminders (user_id, task_id, remind_at, channel, status)
    VALUES (v_user_id, v_orig.task_id, p_remind_at, v_orig.channel, 'pending')
    RETURNING * INTO v_new;

    RETURN jsonb_build_object(
        'id', v_new.id,
        'task_id', v_new.task_id,
        'task_title', v_task.title,
        'remind_at', v_new.remind_at,
        'channel', v_new.channel,
        'status', v_new.status,
        'attempt_count', v_new.attempt_count,
        'sent_at', v_new.sent_at,
        'created_at', v_new.created_at,
        'updated_at', v_new.updated_at
    );
END;
$$;

REVOKE ALL ON FUNCTION public.dp_create_task_with_reminders(jsonb, jsonb) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.dp_create_tasks_bulk(text, text, jsonb) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.dp_update_task_with_reminders(uuid, jsonb, text[], boolean, jsonb) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.dp_snooze_reminder(uuid, timestamptz) FROM PUBLIC, anon;

GRANT EXECUTE ON FUNCTION public.dp_create_task_with_reminders(jsonb, jsonb) TO authenticated;
GRANT EXECUTE ON FUNCTION public.dp_create_tasks_bulk(text, text, jsonb) TO authenticated;
GRANT EXECUTE ON FUNCTION public.dp_update_task_with_reminders(uuid, jsonb, text[], boolean, jsonb) TO authenticated;
GRANT EXECUTE ON FUNCTION public.dp_snooze_reminder(uuid, timestamptz) TO authenticated;

-- ===========================================================================
-- WORKER-ONLY RPCs (SECURITY DEFINER; service_role ONLY)
-- ===========================================================================

CREATE OR REPLACE FUNCTION public.worker_claim_due_reminders(
    p_batch_size integer DEFAULT 20,
    p_lease_seconds integer DEFAULT 60,
    p_now timestamptz DEFAULT now()
)
RETURNS TABLE (
    id uuid,
    user_id uuid,
    task_id uuid,
    task_title text,
    task_status text,
    remind_at timestamptz,
    channel text,
    attempt_count integer,
    claim_token uuid,
    lease_expires_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    RETURN QUERY
    WITH eligible AS (
        SELECT r.id
        FROM public.reminders r
        WHERE (
            r.status = 'pending'
            AND r.remind_at <= p_now
            AND (r.next_attempt_at IS NULL OR r.next_attempt_at <= p_now)
        )
        OR (
            r.status = 'processing'
            AND r.lease_expires_at IS NOT NULL
            AND r.lease_expires_at <= p_now
        )
        ORDER BY r.remind_at ASC, r.created_at ASC
        LIMIT LEAST(GREATEST(p_batch_size, 1), 200)
        FOR UPDATE SKIP LOCKED
    ),
    claimed AS (
        UPDATE public.reminders r
        SET
            status = 'processing',
            attempt_count = r.attempt_count + 1,
            claim_token = gen_random_uuid(),
            claimed_at = p_now,
            lease_expires_at = p_now + make_interval(secs => GREATEST(p_lease_seconds, 15))
        FROM eligible e
        WHERE r.id = e.id
        RETURNING r.*
    )
    SELECT
        c.id,
        c.user_id,
        c.task_id,
        t.title AS task_title,
        t.status AS task_status,
        c.remind_at,
        c.channel,
        c.attempt_count,
        c.claim_token,
        c.lease_expires_at
    FROM claimed c
    LEFT JOIN public.tasks t ON t.id = c.task_id AND t.user_id = c.user_id;
END;
$$;

CREATE OR REPLACE FUNCTION public.worker_complete_in_app_reminder(
    p_reminder_id uuid,
    p_claim_token uuid,
    p_now timestamptz DEFAULT now()
)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_rem public.reminders%ROWTYPE;
    v_task public.tasks%ROWTYPE;
BEGIN
    SELECT * INTO v_rem
    FROM public.reminders
    WHERE id = p_reminder_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN 'missing';
    END IF;

    IF v_rem.status <> 'processing' OR v_rem.claim_token IS DISTINCT FROM p_claim_token THEN
        RETURN 'stale_claim';
    END IF;

    -- Recheck task state immediately before delivery.
    SELECT * INTO v_task
    FROM public.tasks
    WHERE id = v_rem.task_id AND user_id = v_rem.user_id;

    IF NOT FOUND OR v_task.status <> 'pending' THEN
        UPDATE public.reminders
        SET status = 'cancelled',
            claim_token = NULL,
            lease_expires_at = NULL,
            last_error = NULL
        WHERE id = v_rem.id;
        RETURN 'cancelled_task_inactive';
    END IF;

    -- Deduplicated in-app notification creation inside same transaction as marking sent.
    INSERT INTO public.notifications (user_id, task_id, reminder_id, title, message, created_at)
    VALUES (
        v_rem.user_id,
        v_task.id,
        v_rem.id,
        left('Reminder: ' || v_task.title, 200),
        left('Scheduled reminder for "' || v_task.title || '".', 1000),
        p_now
    )
    ON CONFLICT (reminder_id) WHERE reminder_id IS NOT NULL DO NOTHING;

    UPDATE public.reminders
    SET status = 'sent',
        sent_at = p_now,
        claim_token = NULL,
        lease_expires_at = NULL,
        next_attempt_at = NULL,
        last_error = NULL
    WHERE id = v_rem.id;

    RETURN 'sent';
END;
$$;

CREATE OR REPLACE FUNCTION public.worker_complete_external_reminder(
    p_reminder_id uuid,
    p_claim_token uuid,
    p_now timestamptz DEFAULT now()
)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_rem public.reminders%ROWTYPE;
BEGIN
    SELECT * INTO v_rem
    FROM public.reminders
    WHERE id = p_reminder_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN 'missing';
    END IF;

    IF v_rem.status <> 'processing' OR v_rem.claim_token IS DISTINCT FROM p_claim_token THEN
        RETURN 'stale_claim';
    END IF;

    UPDATE public.reminders
    SET status = 'sent',
        sent_at = p_now,
        claim_token = NULL,
        lease_expires_at = NULL,
        next_attempt_at = NULL,
        last_error = NULL
    WHERE id = v_rem.id;

    RETURN 'sent';
END;
$$;

CREATE OR REPLACE FUNCTION public.worker_cancel_claimed_reminder(
    p_reminder_id uuid,
    p_claim_token uuid,
    p_reason text DEFAULT NULL,
    p_now timestamptz DEFAULT now()
)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_rem public.reminders%ROWTYPE;
BEGIN
    SELECT * INTO v_rem
    FROM public.reminders
    WHERE id = p_reminder_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN 'missing';
    END IF;

    IF v_rem.status <> 'processing' OR v_rem.claim_token IS DISTINCT FROM p_claim_token THEN
        RETURN 'stale_claim';
    END IF;

    UPDATE public.reminders
    SET status = 'cancelled',
        claim_token = NULL,
        lease_expires_at = NULL,
        last_error = CASE WHEN p_reason IS NULL THEN NULL ELSE left(p_reason, 500) END
    WHERE id = v_rem.id;

    RETURN 'cancelled';
END;
$$;

CREATE OR REPLACE FUNCTION public.worker_mark_reminder_retry_or_failed(
    p_reminder_id uuid,
    p_claim_token uuid,
    p_max_attempts integer,
    p_backoff_seconds integer,
    p_error text,
    p_now timestamptz DEFAULT now()
)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_rem public.reminders%ROWTYPE;
    v_next_status text;
BEGIN
    SELECT * INTO v_rem
    FROM public.reminders
    WHERE id = p_reminder_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN 'missing';
    END IF;

    IF v_rem.status <> 'processing' OR v_rem.claim_token IS DISTINCT FROM p_claim_token THEN
        RETURN 'stale_claim';
    END IF;

    IF v_rem.attempt_count >= GREATEST(p_max_attempts, 1) THEN
        v_next_status := 'failed';
        UPDATE public.reminders
        SET status = 'failed',
            claim_token = NULL,
            lease_expires_at = NULL,
            next_attempt_at = NULL,
            last_error = left(COALESCE(p_error, 'Delivery failed'), 500)
        WHERE id = v_rem.id;
    ELSE
        v_next_status := 'pending';
        UPDATE public.reminders
        SET status = 'pending',
            claim_token = NULL,
            lease_expires_at = NULL,
            next_attempt_at = p_now + make_interval(secs => LEAST(GREATEST(p_backoff_seconds, 5), 3600)),
            last_error = left(COALESCE(p_error, 'Temporary delivery error'), 500)
        WHERE id = v_rem.id;
    END IF;

    RETURN v_next_status;
END;
$$;

CREATE OR REPLACE FUNCTION public.worker_get_telegram_chat_id(p_user_id uuid)
RETURNS text
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_chat_id text;
BEGIN
    SELECT tc.telegram_chat_id INTO v_chat_id
    FROM public.telegram_connections tc
    WHERE tc.user_id = p_user_id AND tc.enabled = true;
    RETURN v_chat_id;
END;
$$;

-- Restrict worker RPCs exclusively to service_role.
REVOKE ALL ON FUNCTION public.worker_claim_due_reminders(integer, integer, timestamptz) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.worker_complete_in_app_reminder(uuid, uuid, timestamptz) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.worker_complete_external_reminder(uuid, uuid, timestamptz) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.worker_cancel_claimed_reminder(uuid, uuid, text, timestamptz) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.worker_mark_reminder_retry_or_failed(uuid, uuid, integer, integer, text, timestamptz) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.worker_get_telegram_chat_id(uuid) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.worker_claim_due_reminders(integer, integer, timestamptz) TO service_role;
GRANT EXECUTE ON FUNCTION public.worker_complete_in_app_reminder(uuid, uuid, timestamptz) TO service_role;
GRANT EXECUTE ON FUNCTION public.worker_complete_external_reminder(uuid, uuid, timestamptz) TO service_role;
GRANT EXECUTE ON FUNCTION public.worker_cancel_claimed_reminder(uuid, uuid, text, timestamptz) TO service_role;
GRANT EXECUTE ON FUNCTION public.worker_mark_reminder_retry_or_failed(uuid, uuid, integer, integer, text, timestamptz) TO service_role;
GRANT EXECUTE ON FUNCTION public.worker_get_telegram_chat_id(uuid) TO service_role;

COMMIT;
