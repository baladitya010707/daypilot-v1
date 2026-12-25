# DayPilot Backend Handoff

## 1. Architecture & Components

The backend is implemented strictly inside the backend ownership boundary (`backend/`, `supabase/`, `contracts/openapi.json`, `docs/backend-handoff.md`). No files inside `frontend/` or `DayPilot-PRD.md` were modified.

```text
backend/
  app/
    api/
      deps.py            # FastAPI dependency wiring (repo, services, rate limiter)
      health.py          # GET /api/v1/health (public)
      profile.py         # GET/PATCH /api/v1/profile
      ai.py              # POST /api/v1/ai/extract-tasks (pure, no DB writes)
      tasks.py           # Task CRUD + POST /api/v1/tasks/bulk
      dashboard.py       # GET /api/v1/dashboard
      reminders.py       # Reminder CRUD, cancel, snooze
      notifications.py   # Inbox list + mark read
    core/
      config.py          # Typed pydantic-settings config + warnings
      errors.py          # ApiError + global handlers matching PRD error envelope
      auth.py            # Supabase JWT verification (JWKS, HS256, remote /auth/v1/user)
      time_utils.py      # RFC 3339 UTC parsing/formatting & IANA timezone helpers
      rate_limit.py      # Sliding-window in-memory per-user limiter for extraction
    schemas/
      models.py          # Strict Pydantic v2 wire schemas matching PRD Section 8
    repositories/
      base.py            # AppRepository & WorkerRepository protocols
      supabase_rest.py   # User-scoped PostgREST repository (forwards caller JWT only)
      supabase_worker.py # Worker-only service_role RPC repository
    services/
      profile_service.py
      task_service.py
      dashboard_service.py
      reminder_service.py
      notification_service.py
      extraction_service.py
    providers/
      base.py            # TaskExtractionProvider ABC
      gemini.py          # Gemini REST structured-output provider (header key, strict validation)
      rule_based.py      # Deterministic limited fallback parser
    workers/
      reminder_worker.py # Separate restart-safe polling worker process
    main.py              # FastAPI app factory, CORS, exception handlers, /api/v1 router
  tests/                 # pytest suite (30 tests) + isolated fakes
  export_openapi.py      # Generates contracts/openapi.json from live FastAPI app
  requirements.txt
  pytest.ini
  .env.example
supabase/
  migrations/
    0001_initial_schema.sql
    0002_rpcs.sql
  seed.sql
contracts/
  openapi.json
```

### Data flow
1. Frontend authenticates with Supabase Auth and sends `Authorization: Bearer <access_token>` to FastAPI.
2. `get_current_user` verifies the token signature, expiry, issuer, audience, and UUID `sub`. Client-supplied `user_id` fields are rejected (`extra="forbid"`).
3. Normal API endpoints use `SupabaseRestRepository` with `apikey: SUPABASE_PUBLISHABLE_KEY` and `Authorization: Bearer <user_access_token>` so **PostgreSQL RLS and `auth.uid()` enforce isolation on every query and `SECURITY INVOKER` RPC**. The service-role key is never used in normal API handlers.
4. `POST /api/v1/ai/extract-tasks` runs purely against the extraction provider interface (`GeminiProvider` or `RuleBasedProvider`) with the user's trusted profile timezone and server clock. It never writes to the database.
5. `python -m app.workers.reminder_worker` runs as a separate process, uses `SUPABASE_SERVICE_ROLE_KEY` solely to call worker-only `SECURITY DEFINER` RPCs (`REVOKE`d from `PUBLIC`, `anon`, and `authenticated`), claims due reminders atomically, rechecks task status, and persists deduplicated in-app notifications.

---

## 2. Database Migrations & RLS Policies

Apply migrations in order from `supabase/migrations/`:

1. [`0001_initial_schema.sql`](file:///c:/Users/Ravi/Desktop/assitant/supabase/migrations/0001_initial_schema.sql)
   - Tables: `profiles`, `tasks`, `reminders`, `notifications`, `idempotency_keys`, P1 `telegram_connections`, P1 `telegram_link_tokens`.
   - Timezone validation trigger (`dp_validate_profile_timezone`) checking `pg_catalog.pg_timezone_names`.
   - Auto-profile creation trigger (`on_auth_user_created_dp_profile`) on `auth.users` insert; API also initializes missing profiles idempotently.
   - `tasks` enforces `(status = 'pending' AND completed_at IS NULL) OR (status = 'completed' AND completed_at IS NOT NULL)`.
   - Composite FK `reminders_task_owner_fk (user_id, task_id) -> tasks(user_id, id) ON DELETE CASCADE` prevents cross-user reminder links at the database level.
   - `notifications` keeps historical text with `ON DELETE SET NULL` FKs and has a partial unique index `notifications_unique_reminder_id_idx` on `reminder_id WHERE reminder_id IS NOT NULL` for in-app deduplication.
   - Required indexes for tasks, reminders (including expired processing leases), and notifications (including unread partial index).
   - `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` on all tables with owner-scoped `authenticated` policies (`id = auth.uid()` / `user_id = auth.uid()`).
   - `notifications`: users have `SELECT` and `UPDATE (read_at)` only (creation is worker-only).
   - `telegram_connections`: users have `SELECT` on non-secret status columns (`user_id, enabled, linked_at, created_at, updated_at`) and `DELETE` only. `telegram_link_tokens`: default-deny for `anon`/`authenticated`.
2. [`0002_rpcs.sql`](file:///c:/Users/Ravi/Desktop/assitant/supabase/migrations/0002_rpcs.sql)
   - User-scoped (`SECURITY INVOKER`, granted only to `authenticated`):
     - `dp_create_task_with_reminders`
     - `dp_create_tasks_bulk` (uses `pg_advisory_xact_lock`, replays identical `(user_id, idempotency_key)` + hash, raises `DP409` on payload mismatch, rolls back entire batch on any failure)
     - `dp_update_task_with_reminders` (cancels pending/processing reminders on complete; does not restore on reopen; cancels future reminders when `plan_date`, `scheduled_at`, or `due_at` changes unless explicit replacement reminders are provided)
     - `dp_snooze_reminder` (cancels original if `pending`; preserves `sent`/`failed` history; rejects completed tasks)
   - Worker-only (`SECURITY DEFINER`, `SET search_path = public, pg_temp`, revoked from `PUBLIC`/`anon`/`authenticated`, granted only to `service_role`):
     - `worker_claim_due_reminders` (`FOR UPDATE SKIP LOCKED` + lease expiry)
     - `worker_complete_in_app_reminder` (verifies `claim_token`, rechecks task is `pending`, inserts notification with `ON CONFLICT DO NOTHING`, marks `sent` atomically)
     - `worker_complete_external_reminder`
     - `worker_cancel_claimed_reminder`
     - `worker_mark_reminder_retry_or_failed`
     - `worker_get_telegram_chat_id`

---

## 3. Authentication Verification Method

Implemented in [`backend/app/core/auth.py`](file:///c:/Users/Ravi/Desktop/assitant/backend/app/core/auth.py):
- `AUTH_VERIFY_MODE=auto` (default):
  - For asymmetric tokens (`ES256`, `RS256`, `EdDSA`, etc.), fetches and caches JWKS from `SUPABASE_JWKS_URL` or `{SUPABASE_URL}/auth/v1/.well-known/jwks.json` (TTL 300s, single refresh on unknown `kid`).
  - For `HS256` tokens when `SUPABASE_JWT_SECRET` is configured (local CLI / legacy projects), verifies signature with `SUPABASE_JWT_SECRET`.
  - Otherwise falls back to verifying via Supabase Auth `GET /auth/v1/user` with `apikey` + bearer token.
- Validates signature, `exp`, `iss` (`{SUPABASE_URL}/auth/v1` unless overridden), `aud` (`authenticated` unless overridden), and UUID `sub`.
- Explicit modes `jwks`, `hs256`, and `remote` are also supported.
- Never disables auth in production and never trusts client-supplied `user_id`.

---

## 4. API Contract & OpenAPI Export

OpenAPI specification exported directly from the running FastAPI app:
- [`contracts/openapi.json`](file:///c:/Users/Ravi/Desktop/assitant/contracts/openapi.json) (12 paths, regenerated via `python backend/export_openapi.py`).

All PRD Section 8 routes are implemented verbatim:
- `GET /api/v1/health` (public; returns `{"status":"ok","readiness":{"database":...,"ai_extraction":...}}`)
- `GET /api/v1/profile`, `PATCH /api/v1/profile`
- `POST /api/v1/ai/extract-tasks`
- `GET /api/v1/tasks`, `POST /api/v1/tasks`, `POST /api/v1/tasks/bulk`, `GET /api/v1/tasks/{task_id}`, `PATCH /api/v1/tasks/{task_id}`, `DELETE /api/v1/tasks/{task_id}`
- `GET /api/v1/dashboard`
- `GET /api/v1/reminders`, `POST /api/v1/reminders`, `PATCH /api/v1/reminders/{reminder_id}`, `DELETE /api/v1/reminders/{reminder_id}`, `POST /api/v1/reminders/{reminder_id}/snooze`
- `GET /api/v1/notifications`, `PATCH /api/v1/notifications/{notification_id}`

### Contract notes / minor clarifications
- Path parameter names in OpenAPI are `{task_id}`, `{reminder_id}`, `{notification_id}` (UUID-typed; wire URLs match Section 8).
- `POST /api/v1/tasks/bulk` requires the `Idempotency-Key` header (1–128 chars). Missing header returns `422 VALIDATION_ERROR`.
- `PATCH /api/v1/tasks/{task_id}` rejects explicit `null` for `reminders` (pass `[]` to clear future reminders; omit to leave unchanged unless schedule/date/deadline changes).
- `POST /api/v1/reminders` and `POST /api/v1/tasks` return `422 VALIDATION_ERROR` for `channel: "telegram"` until P1 Telegram linking and `TELEGRAM_BOT_TOKEN` are configured.
- P1 Telegram HTTP endpoints (`/telegram/link-token`, `/telegram/status`, `/telegram/connection`) are intentionally deferred so they do not delay P0; the DB tables and worker sender client are prepared.
- No breaking deviations from PRD Section 8.

---

## 5. Environment Variable Names (no values)

See [`backend/.env.example`](file:///c:/Users/Ravi/Desktop/assitant/backend/.env.example):
- `APP_ENV`
- `LOG_LEVEL`
- `SUPABASE_URL`
- `SUPABASE_PUBLISHABLE_KEY`
- `SUPABASE_SERVICE_ROLE_KEY` (server/worker only)
- `SUPABASE_JWKS_URL` (optional override)
- `SUPABASE_JWT_SECRET` (optional legacy HS256 / local CLI)
- `AUTH_VERIFY_MODE` (`auto` | `jwks` | `hs256` | `remote`)
- `SUPABASE_JWT_ISSUER` (optional override)
- `SUPABASE_JWT_AUDIENCE` (default `authenticated`)
- `CORS_ALLOWED_ORIGINS`
- `AI_PROVIDER` (`auto` | `gemini` | `rule_based`)
- `GEMINI_API_KEY` (optional)
- `GEMINI_MODEL` (default `gemini-3.5-flash-lite`)
- `AI_REQUEST_TIMEOUT_SECONDS`
- `AI_RATE_LIMIT_PER_MINUTE`
- `REMINDER_POLL_SECONDS`
- `REMINDER_MAX_ATTEMPTS`
- `REMINDER_LEASE_SECONDS`
- `REMINDER_BATCH_SIZE`
- `TELEGRAM_BOT_TOKEN` (optional P1)
- `TELEGRAM_BOT_USERNAME` (optional P1)

Note: On Windows behind a TLS-inspecting proxy, `pip` needed `--use-feature=truststore` (using the Windows system CA store) to install dependencies cleanly.

---

## 6. Local Commands (PowerShell & POSIX)

### PowerShell (Windows)

```powershell
# 1. Create venv and install dependencies
python -m venv backend\.venv
python -m pip --python backend\.venv\Scripts\python.exe install --use-feature=truststore -r backend\requirements.txt

# 2. Configure local env (fill in real values; never commit .env)
Copy-Item backend\.env.example backend\.env

# 3. Export OpenAPI contract (after schema changes)
backend\.venv\Scripts\python.exe backend\export_openapi.py

# 4. Run API server
Push-Location backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
Pop-Location

# 5. Run separate reminder worker
Push-Location backend
.\.venv\Scripts\python.exe -m app.workers.reminder_worker
# Single cycle smoke test:
# .\.venv\Scripts\python.exe -m app.workers.reminder_worker --once
Pop-Location

# 6. Run backend tests
Push-Location backend
.\.venv\Scripts\python.exe -m pytest -v
Pop-Location

# 7. Apply migrations (requires Supabase CLI + linked project or local Docker)
supabase db push
# Or run 0001_initial_schema.sql then 0002_rpcs.sql in Supabase SQL Editor.
```

### POSIX shell

```bash
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
cd backend && ./.venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
cd backend && ./.venv/bin/python -m app.workers.reminder_worker
cd backend && ./.venv/bin/pytest -v
```

---

## 7. AI Extraction & Fallback Behavior

The default model is `gemini-3.5-flash-lite` on the v1beta `generateContent` endpoint. Set `GEMINI_MODEL` in an existing local environment too, since that setting takes precedence. A successful model lookup does not establish permission to generate. A 404 during generation triggers a model availability warning. A 503 can retry once within the original timeout. Check `data.provider` on the review response to confirm whether Gemini produced the drafts. The health check only reports configuration.

The API emits `Server-Timing` and logs the endpoint name, status, authentication time, database request count and elapsed time, and total endpoint duration in milliseconds. Database time covers the interval from the first request through the final response, so concurrent reads are counted once in elapsed time. Run Uvicorn with `--no-access-log` to keep query strings out of the default request log.

- `AI_PROVIDER=auto`: uses Gemini when `GEMINI_API_KEY` is configured; otherwise uses `RuleBasedProvider` with an explicit warning telling the user the local parser ran.
- `AI_PROVIDER=gemini`: attempts Gemini and falls back to `RuleBasedProvider` with an honest warning if key is missing, quota is exceeded (429), request times out, or output fails Pydantic validation.
- `AI_PROVIDER=rule_based`: always uses the deterministic local parser (no external network calls).
- Absent Gemini credentials never prevent the API from starting or manual task creation from working.
- Per-user sliding-window rate limiter (`AI_RATE_LIMIT_PER_MINUTE`, default 20/min) is in-memory; for multi-instance production deployments, replace with Redis or API gateway rate limiting.
- **Privacy note for owner review:** When Gemini is enabled, the user's dictated/typed transcript is sent to Google's Gemini API (`generativelanguage.googleapis.com`). Review your Google AI / Gemini API data retention terms and avoid pasting sensitive secrets into transcripts. Full transcripts are not logged by the backend.

---

## 8. Reminder Worker Guarantees & Limitations

- The worker is a **separate long-running Python process** (`app.workers.reminder_worker`). Running only the FastAPI server does **not** deliver reminders.
- Claims due rows atomically via PostgreSQL `FOR UPDATE SKIP LOCKED` with per-claim UUID `claim_token` and configurable lease (`REMINDER_LEASE_SECONDS`, default 60s).
- Crashed workers whose lease expires are reclaimed automatically on the next poll.
- Retries use bounded exponential backoff (`min(300, 15 * 2^(attempt-1))` seconds) up to `REMINDER_MAX_ATTEMPTS` (default 5), then transition to terminal `failed` with a sanitized error string.
- **In-app channel (P0):** inserts into `notifications` with a unique partial index on `reminder_id` inside the same transaction as marking the reminder `sent` (deduplicated). P0 inbox notifications appear when the user opens/refreshes DayPilot — **this is not closed-browser push delivery**.
- **Telegram channel (P1 optional):** external HTTP delivery cannot guarantee strict exactly-once semantics if the worker crashes after `sendMessage` succeeds and before `worker_complete_external_reminder` commits; treat external delivery as at-least-once.

---

## 9. Actual Test Results

Executed locally with isolated in-memory test fixtures (no live Supabase, Docker, Gemini, or Telegram credentials available in this environment):

- Command: `Push-Location backend; .\.venv\Scripts\python.exe -m pytest -v; Pop-Location`
- Result: **30 passed, 1 warning in 3.24s** (warning: `StarletteDeprecationWarning` from `fastapi/testclient.py`).
- Covered in automated tests:
  - HS256 & RS256 JWKS JWT verification, expiry, issuer, audience, wrong signature, missing/malformed header, non-UUID `sub`.
  - Health endpoint public access and no secret leakage.
  - Profile GET/PATCH, IANA timezone validation, forbidden immutable fields.
  - Task CRUD, pagination, search, mutually exclusive date/range, ordering (scheduled → due → untimed), explicit offset enforcement, `user_id` rejection.
  - Bulk save idempotency replay, payload mismatch `409 CONFLICT`, invalid batch item atomic rollback.
  - Complete cancels reminders; reopen does not restore; schedule/date/deadline change cancels future reminders unless replacements are supplied; delete returns `204` and preserves notifications with null links.
  - Cross-user isolation (`USER_A` vs `USER_B`) across tasks, reminders, notifications, and dashboard (in fake repository mirroring RLS).
  - Rule-based extraction of the PRD 4-task example (`due_at` vs `scheduled_at`, duration, UTC conversion, categories, suggested reminders), ambiguous time flagging, date-only tasks.
  - Gemini provider mocked success, 429 fallback with honest warning, malformed response handling, header key usage, rate limiting (`429 RATE_LIMITED`).
  - Reminder validation (past time, unconfigured telegram, completed task), snooze pending vs sent/failed, local-day boundary filtering in `Asia/Kolkata`, notifications `unread_only` & idempotent mark read.
  - Worker concurrent dual-worker claim race, deduplication, expired lease recovery, sanitized error retries, complete-before-delivery cancellation, backoff bounds.
  - `SupabaseRestRepository` forwarding user JWT (never service-role key) and PostgREST error mapping.
  - `contracts/openapi.json` exact match with live `app.openapi()` and all PRD Section 8 routes/methods.
- OpenAPI export command: `backend\.venv\Scripts\python.exe backend\export_openapi.py` → exported 12 paths to `contracts/openapi.json`.
- Default unconfigured health check (`TestClient(app).get('/api/v1/health')` with no `.env`): returned `200 {'status': 'ok', 'readiness': {'database': 'not_configured', 'ai_extraction': 'fallback_rule_based'}}`.
- Live `uvicorn` HTTP loopback probe in the sandbox failed to connect (`Unable to connect to the remote server`, after 2s startup wait); verify live server startup directly in a normal local terminal.

---

## 10. Unverified Checks & Owner Setup Required

The following **have NOT been verified against live services** because no Supabase CLI, Docker, or project credentials were present:

1. **Supabase PostgreSQL migration execution:** Run `0001_initial_schema.sql` and `0002_rpcs.sql` on a real local or cloud Supabase dev project and confirm syntax, triggers, grants, and custom SQLSTATE error handling (`DP404`, `DP409`) through PostgREST.
2. **Real two-user RLS verification:** Sign up two test users via Supabase Auth, call FastAPI with each user's real JWT, and verify zero cross-user access against PostgreSQL directly and through the API.
3. **Real Supabase Auth JWKS / `/auth/v1/user` verification** against your project's active signing keys (`ES256`/`RS256` or `HS256`) and Auth redirect URLs.
4. **Real PostgreSQL concurrent worker execution:** Launch two real `reminder_worker` processes against Supabase PostgreSQL and verify `FOR UPDATE SKIP LOCKED`, lease recovery, and unique notification deduplication.
5. **Real Gemini API extraction** with your `GEMINI_API_KEY` and chosen `GEMINI_MODEL`.
6. **Optional P1 Telegram Bot:** Bot creation, token configuration, secure single-use link-token endpoints, inbound update handler, and end-to-end delivery.
