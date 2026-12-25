-- DayPilot Initial Schema, Constraints, Indexes, Triggers, and RLS Policies
-- Migration: 0001_initial_schema.sql

BEGIN;

-- Ensure pgcrypto / gen_random_uuid is available (standard in Supabase PostgreSQL)
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------------------
-- Helper trigger functions
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.dp_set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION public.dp_validate_profile_timezone()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_catalog, pg_temp
AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_timezone_names WHERE name = NEW.timezone
    ) THEN
        RAISE EXCEPTION 'Unknown IANA timezone: %', NEW.timezone
            USING ERRCODE = '22023';
    END IF;
    RETURN NEW;
END;
$$;

-- ---------------------------------------------------------------------------
-- profiles
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.profiles (
    id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    display_name text CHECK (display_name IS NULL OR char_length(display_name) <= 80),
    timezone text NOT NULL DEFAULT 'UTC' CHECK (char_length(timezone) BETWEEN 1 AND 100),
    voice_language text NOT NULL DEFAULT 'en-IN' CHECK (char_length(voice_language) BETWEEN 2 AND 35),
    default_reminder_minutes integer NOT NULL DEFAULT 15 CHECK (default_reminder_minutes BETWEEN 0 AND 1440),
    in_app_enabled boolean NOT NULL DEFAULT true,
    browser_notifications_enabled boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

DROP TRIGGER IF EXISTS trg_profiles_updated_at ON public.profiles;
CREATE TRIGGER trg_profiles_updated_at
    BEFORE UPDATE ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION public.dp_set_updated_at();

DROP TRIGGER IF EXISTS trg_profiles_validate_tz ON public.profiles;
CREATE TRIGGER trg_profiles_validate_tz
    BEFORE INSERT OR UPDATE OF timezone ON public.profiles
    FOR EACH ROW EXECUTE FUNCTION public.dp_validate_profile_timezone();

-- Auto-create profile row when a new auth user signs up.
CREATE OR REPLACE FUNCTION public.dp_handle_new_auth_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    INSERT INTO public.profiles (id)
    VALUES (NEW.id)
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created_dp_profile ON auth.users;
CREATE TRIGGER on_auth_user_created_dp_profile
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.dp_handle_new_auth_user();

-- ---------------------------------------------------------------------------
-- tasks
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.tasks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    title text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 160),
    description text CHECK (description IS NULL OR char_length(description) <= 2000),
    plan_date date NOT NULL,
    category text CHECK (category IS NULL OR char_length(category) <= 40),
    priority text CHECK (priority IS NULL OR priority IN ('low', 'medium', 'high')),
    scheduled_at timestamptz,
    due_at timestamptz,
    estimated_duration_minutes integer CHECK (
        estimated_duration_minutes IS NULL OR estimated_duration_minutes BETWEEN 1 AND 1440
    ),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed')),
    completed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT tasks_completed_at_consistency CHECK (
        (status = 'pending' AND completed_at IS NULL)
        OR (status = 'completed' AND completed_at IS NOT NULL)
    ),
    CONSTRAINT tasks_user_id_id_unique UNIQUE (user_id, id)
);

DROP TRIGGER IF EXISTS trg_tasks_updated_at ON public.tasks;
CREATE TRIGGER trg_tasks_updated_at
    BEFORE UPDATE ON public.tasks
    FOR EACH ROW EXECUTE FUNCTION public.dp_set_updated_at();

CREATE INDEX IF NOT EXISTS tasks_user_plan_date_idx
    ON public.tasks (user_id, plan_date);

CREATE INDEX IF NOT EXISTS tasks_user_status_due_idx
    ON public.tasks (user_id, status, due_at);

CREATE INDEX IF NOT EXISTS tasks_user_order_idx
    ON public.tasks (user_id, plan_date, scheduled_at ASC NULLS LAST, due_at ASC NULLS LAST, created_at ASC);

-- ---------------------------------------------------------------------------
-- reminders
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.reminders (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    task_id uuid NOT NULL,
    remind_at timestamptz NOT NULL,
    channel text NOT NULL CHECK (channel IN ('in_app', 'telegram')),
    status text NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'processing', 'sent', 'failed', 'cancelled')
    ),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    claim_token uuid,
    claimed_at timestamptz,
    lease_expires_at timestamptz,
    next_attempt_at timestamptz,
    sent_at timestamptz,
    last_error text CHECK (last_error IS NULL OR char_length(last_error) <= 500),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    -- Composite FK physically prevents linking a reminder to another user's task.
    CONSTRAINT reminders_task_owner_fk
        FOREIGN KEY (user_id, task_id)
        REFERENCES public.tasks(user_id, id)
        ON DELETE CASCADE,
    CONSTRAINT reminders_user_id_id_unique UNIQUE (user_id, id)
);

DROP TRIGGER IF EXISTS trg_reminders_updated_at ON public.reminders;
CREATE TRIGGER trg_reminders_updated_at
    BEFORE UPDATE ON public.reminders
    FOR EACH ROW EXECUTE FUNCTION public.dp_set_updated_at();

CREATE INDEX IF NOT EXISTS reminders_status_remind_at_idx
    ON public.reminders (status, remind_at);

CREATE INDEX IF NOT EXISTS reminders_processing_lease_idx
    ON public.reminders (status, lease_expires_at)
    WHERE status = 'processing';

CREATE INDEX IF NOT EXISTS reminders_user_remind_at_idx
    ON public.reminders (user_id, remind_at);

CREATE INDEX IF NOT EXISTS reminders_task_id_idx
    ON public.reminders (task_id);

-- ---------------------------------------------------------------------------
-- notifications
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.notifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    task_id uuid REFERENCES public.tasks(id) ON DELETE SET NULL,
    reminder_id uuid REFERENCES public.reminders(id) ON DELETE SET NULL,
    title text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 200),
    message text NOT NULL CHECK (char_length(btrim(message)) BETWEEN 1 AND 1000),
    read_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Deduplication guarantee for in-app reminder deliveries.
CREATE UNIQUE INDEX IF NOT EXISTS notifications_unique_reminder_id_idx
    ON public.notifications (reminder_id)
    WHERE reminder_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS notifications_user_created_idx
    ON public.notifications (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS notifications_user_unread_idx
    ON public.notifications (user_id, created_at DESC)
    WHERE read_at IS NULL;

-- ---------------------------------------------------------------------------
-- idempotency_keys (for POST /api/v1/tasks/bulk)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.idempotency_keys (
    user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    idempotency_key text NOT NULL CHECK (char_length(btrim(idempotency_key)) BETWEEN 1 AND 128),
    request_hash text NOT NULL CHECK (char_length(request_hash) = 64),
    response_body jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idempotency_keys_created_idx
    ON public.idempotency_keys (created_at);

-- ---------------------------------------------------------------------------
-- P1 Telegram tables (prepared for future optional opt-in linking)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS public.telegram_connections (
    user_id uuid PRIMARY KEY REFERENCES public.profiles(id) ON DELETE CASCADE,
    telegram_chat_id text,
    linked_at timestamptz,
    enabled boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

DROP TRIGGER IF EXISTS trg_telegram_connections_updated_at ON public.telegram_connections;
CREATE TRIGGER trg_telegram_connections_updated_at
    BEFORE UPDATE ON public.telegram_connections
    FOR EACH ROW EXECUTE FUNCTION public.dp_set_updated_at();

CREATE TABLE IF NOT EXISTS public.telegram_link_tokens (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    token_hash text NOT NULL UNIQUE CHECK (char_length(token_hash) = 64),
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS telegram_link_tokens_user_idx
    ON public.telegram_link_tokens (user_id, expires_at DESC);

-- ---------------------------------------------------------------------------
-- Row-Level Security (RLS)
-- ---------------------------------------------------------------------------

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.tasks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.reminders ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.idempotency_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.telegram_connections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.telegram_link_tokens ENABLE ROW LEVEL SECURITY;

-- Force RLS even for table owners when using non-superuser roles (best practice)
ALTER TABLE public.profiles FORCE ROW LEVEL SECURITY;
ALTER TABLE public.tasks FORCE ROW LEVEL SECURITY;
ALTER TABLE public.reminders FORCE ROW LEVEL SECURITY;
ALTER TABLE public.notifications FORCE ROW LEVEL SECURITY;
ALTER TABLE public.idempotency_keys FORCE ROW LEVEL SECURITY;
ALTER TABLE public.telegram_connections FORCE ROW LEVEL SECURITY;
ALTER TABLE public.telegram_link_tokens FORCE ROW LEVEL SECURITY;

-- profiles policies
DROP POLICY IF EXISTS profiles_select_own ON public.profiles;
CREATE POLICY profiles_select_own ON public.profiles
    FOR SELECT TO authenticated
    USING (id = auth.uid());

DROP POLICY IF EXISTS profiles_insert_own ON public.profiles;
CREATE POLICY profiles_insert_own ON public.profiles
    FOR INSERT TO authenticated
    WITH CHECK (id = auth.uid());

DROP POLICY IF EXISTS profiles_update_own ON public.profiles;
CREATE POLICY profiles_update_own ON public.profiles
    FOR UPDATE TO authenticated
    USING (id = auth.uid())
    WITH CHECK (id = auth.uid());

-- tasks policies
DROP POLICY IF EXISTS tasks_select_own ON public.tasks;
CREATE POLICY tasks_select_own ON public.tasks
    FOR SELECT TO authenticated
    USING (user_id = auth.uid());

DROP POLICY IF EXISTS tasks_insert_own ON public.tasks;
CREATE POLICY tasks_insert_own ON public.tasks
    FOR INSERT TO authenticated
    WITH CHECK (user_id = auth.uid());

DROP POLICY IF EXISTS tasks_update_own ON public.tasks;
CREATE POLICY tasks_update_own ON public.tasks
    FOR UPDATE TO authenticated
    USING (user_id = auth.uid())
    WITH CHECK (user_id = auth.uid());

DROP POLICY IF EXISTS tasks_delete_own ON public.tasks;
CREATE POLICY tasks_delete_own ON public.tasks
    FOR DELETE TO authenticated
    USING (user_id = auth.uid());

-- reminders policies
DROP POLICY IF EXISTS reminders_select_own ON public.reminders;
CREATE POLICY reminders_select_own ON public.reminders
    FOR SELECT TO authenticated
    USING (user_id = auth.uid());

DROP POLICY IF EXISTS reminders_insert_own ON public.reminders;
CREATE POLICY reminders_insert_own ON public.reminders
    FOR INSERT TO authenticated
    WITH CHECK (user_id = auth.uid());

DROP POLICY IF EXISTS reminders_update_own ON public.reminders;
CREATE POLICY reminders_update_own ON public.reminders
    FOR UPDATE TO authenticated
    USING (user_id = auth.uid())
    WITH CHECK (user_id = auth.uid());

DROP POLICY IF EXISTS reminders_delete_own ON public.reminders;
CREATE POLICY reminders_delete_own ON public.reminders
    FOR DELETE TO authenticated
    USING (user_id = auth.uid());

-- notifications policies
-- Users can read and mark their own notifications read; creation is worker-only (service_role).
DROP POLICY IF EXISTS notifications_select_own ON public.notifications;
CREATE POLICY notifications_select_own ON public.notifications
    FOR SELECT TO authenticated
    USING (user_id = auth.uid());

DROP POLICY IF EXISTS notifications_update_own ON public.notifications;
CREATE POLICY notifications_update_own ON public.notifications
    FOR UPDATE TO authenticated
    USING (user_id = auth.uid())
    WITH CHECK (user_id = auth.uid());

-- idempotency_keys policies (used by SECURITY INVOKER bulk save RPC)
DROP POLICY IF EXISTS idempotency_select_own ON public.idempotency_keys;
CREATE POLICY idempotency_select_own ON public.idempotency_keys
    FOR SELECT TO authenticated
    USING (user_id = auth.uid());

DROP POLICY IF EXISTS idempotency_insert_own ON public.idempotency_keys;
CREATE POLICY idempotency_insert_own ON public.idempotency_keys
    FOR INSERT TO authenticated
    WITH CHECK (user_id = auth.uid());

-- telegram_connections policies
-- Users may inspect their own connection status or unlink/toggle via API; raw chat_id is never exposed by API.
DROP POLICY IF EXISTS telegram_connections_select_own ON public.telegram_connections;
CREATE POLICY telegram_connections_select_own ON public.telegram_connections
    FOR SELECT TO authenticated
    USING (user_id = auth.uid());

DROP POLICY IF EXISTS telegram_connections_delete_own ON public.telegram_connections;
CREATE POLICY telegram_connections_delete_own ON public.telegram_connections
    FOR DELETE TO authenticated
    USING (user_id = auth.uid());

-- No policies for telegram_link_tokens: default-deny for anon/authenticated. Server/service_role only.

-- ---------------------------------------------------------------------------
-- Base grants
-- ---------------------------------------------------------------------------

REVOKE ALL ON public.profiles, public.tasks, public.reminders, public.notifications,
    public.idempotency_keys, public.telegram_connections, public.telegram_link_tokens
    FROM anon, PUBLIC;

GRANT SELECT, INSERT, UPDATE ON public.profiles TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.tasks TO authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.reminders TO authenticated;
GRANT SELECT, UPDATE (read_at) ON public.notifications TO authenticated;
GRANT SELECT, INSERT ON public.idempotency_keys TO authenticated;
GRANT SELECT (user_id, enabled, linked_at, created_at, updated_at), DELETE ON public.telegram_connections TO authenticated;

-- Service role explicitly retains access for worker operations.
GRANT ALL ON public.profiles, public.tasks, public.reminders, public.notifications,
    public.idempotency_keys, public.telegram_connections, public.telegram_link_tokens
    TO service_role;

COMMIT;
