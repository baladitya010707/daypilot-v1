# DayPilot — Product Requirements & Integration Contract

**Version:** 1.0 · MVP  
**Product:** Voice-first personal task and reminder assistant  
**Audience:** Product owner (Baladitya), Antigravity (backend), Codex (frontend)  
**Status:** Proposed implementation baseline v1.0 — owner review required before development

> Both coding agents must read this whole document before implementation. This is the shared source of truth. Do not independently change the product scope, API schema, database relationships, route names, or authentication contract. A discrepancy is a contract issue to resolve with the product owner, not a reason to invent a second implementation.

---

## 1. Product definition

### Problem

Students and busy individuals frequently remember multiple responsibilities at once but need to open a task manager, type tasks individually, assign dates, and configure reminders. The effort of organizing work can cause important tasks to be forgotten.

### Solution

DayPilot provides one voice-first workspace. A user dictates their complete plan in natural language, reviews the extracted tasks, saves them to a daily agenda, and receives reminders at confirmed times.

Example input:

> Tomorrow I need to submit my Python assignment by 10 AM, attend a club meeting at 3:40 PM, go to the gym at 6 PM and work on my backend project for one hour.

The application extracts four separate editable tasks. A deadline is not treated as a scheduled start time. An unspecified time is not invented; the backend returns an unscheduled item for the user to review. The user confirms the task list and selects a reminder time or explicitly enables a suggested reminder before the tasks are committed.

### Target user

An individual using DayPilot every day on a phone and desktop. Initial persona: a student balancing academics, projects, fitness and club responsibilities.

### Value proposition

Capture everything in one conversation, see a usable daily plan, and receive timely reminders without entering every task manually.

### Product success criteria

- A user can capture, review and save multiple dictated or typed tasks in one workflow.
- Confirmed records survive browser refresh and server restart.
- Daily tasks and calendar dates are accurate in the user's timezone.
- Reminders become persistent notifications without relying on an AI model or an open browser tab.
- Users can recover from voice-permission issues, AI quota errors and API failures.
- A different authenticated user cannot access the first user's data.
- The visual experience is polished on mobile and desktop and clearly original.

Suggested demo target: capture and confirm four tasks in under one minute **when usable voice recognition and the AI provider are available**. This is an acceptance target, not a guaranteed performance claim. Test with the typed fallback too.

---

## 2. MVP scope and prioritization

### P0 — required for a working MVP

| ID | Feature | Required behavior |
|---|---|---|
| F01 | Account access | Email/password signup, login, logout, protected pages, session restoration, account/profile handling |
| F02 | Voice capture | Supported browser speech recognition, real recording status, transcript, stop/cancel, typed fallback |
| F03 | Multi-task extraction | Backend AI provider converts text into validated draft tasks; local limited parser when provider unavailable; manual input always works |
| F04 | Review before save | Editable titles, dates, times, deadlines, categories, priority, duration, reminder times; explicit confirmation; no silent save |
| F05 | Task management | Create, list, filter, edit, complete, reopen, delete, and manually move a task to another date |
| F06 | Today dashboard | Selected date, agenda, unscheduled tasks, daily progress, overdue section, upcoming reminders, quick capture |
| F07 | Calendar | Month view, selected-day agenda, date navigation, task count/indicators |
| F08 | Reminder management | Create, update, cancel, snooze and view history; durable server-side scheduling and in-app notifications |
| F09 | Notification inbox | Unread count, persisted notifications, mark as read, relevant task navigation when it still exists |
| F10 | Preferences | Profile, timezone, default suggested reminder lead time, voice language, notification preferences |
| F11 | Quality | Responsive layouts, genuine interaction feedback, accessible controls, validation, tested integrations |

### P1 — desirable after P0 is verified

- Telegram phone notifications with secure opt-in linking and unlinking.
- Browser notifications while the application is open, with explicit permission; graceful fallback to the in-app inbox.
- Recurring daily/weekly tasks and reminders, only after their occurrence, skip and cancellation semantics are separately specified.
- Search shortcuts and optional productivity history enhancements.

P1 must not delay the core product. Hide or clearly mark unavailable P1 controls; never render an active-looking control for an unimplemented capability. Telegram is recommended if phone delivery when the browser is closed is important. Persistent in-app notifications alone do **not** mean phone push delivery.

### Out of scope

Payments/subscriptions, team collaboration, multi-agent orchestration, email/calendar integrations, automatic timetable optimization, automatic rollover without confirmation, vector memory, voice playback, native mobile apps, or medical/financial recommendations. Do not add marketing pages or unrelated analytics.

---

## 3. Architecture and team ownership

### Runtime architecture

```mermaid
flowchart TD
    U[User on phone or desktop] --> FE[Next.js frontend]
    FE -->|Sign in and refresh session| SA[Supabase Auth]
    FE -->|HTTPS requests and bearer access token| BE[FastAPI REST API]
    BE -->|Verified session and user-scoped access| DB[(Supabase PostgreSQL + RLS)]
    BE -->|Extract text only| AI[AI provider abstraction]
    AI --> G[Gemini provider]
    AI --> R[Limited rule-based fallback]
    W[Separate reminder worker] -->|Claim scheduled reminders| DB
    W -->|Persist notification| DB
    W -->|Optional P1| TG[Telegram Bot API]
    FE -->|Poll inbox / dashboard via API| BE
```

The frontend owns the interface and browser-dependent capabilities. FastAPI owns application business rules and orchestration. PostgreSQL is the durable source of truth. The AI only proposes drafts; it never writes directly to the database. A background worker runs reminder delivery independently from HTTP requests.

### Technology choices

| Layer | Technology |
|---|---|
| Web app | Next.js, TypeScript, Tailwind CSS, Motion for React, Lucide React, selective shadcn/ui primitives |
| Voice | Browser Speech Recognition when supported; typed fallback; optional Web Audio API analyser for real waveform |
| Application API | Python, FastAPI, Pydantic |
| Data | Supabase PostgreSQL, versioned SQL migrations, row-level security (RLS) |
| Identity | Supabase Auth |
| AI | Provider interface, Gemini implementation, deterministic limited fallback |
| Worker | Separate Python process with persistent DB claims, retries and recovery |
| Testing | pytest / API tests, frontend typecheck/lint/build and browser E2E tests |

Use compatible dependencies and consult official documentation for the versions actually installed. No new framework is needed purely for visual effects.

### Repository layout and edit boundaries

```text
DayPilot/
  PRD.md                       # Owner-maintained; read-only for both agents
  docs/
    reference-ui.webp          # Owner supplies the reference image if available
    backend-handoff.md         # Antigravity owns
    frontend-handoff.md        # Codex owns
    integration-checklist.md   # Owner/integration phase
  contracts/
    openapi.json               # Antigravity exports from FastAPI
  frontend/                    # Codex ONLY (including its lockfile and .env.example)
  backend/                     # Antigravity ONLY (including tests and .env.example)
  supabase/                    # Antigravity ONLY (migrations, local test configuration)
  .gitignore                   # Owner initializes; request changes rather than concurrent overwrites
  README.md                    # Owner/integration phase; each agent supplies handoff separately
```

**Antigravity:** implement FastAPI, auth verification, migrations/RLS, database repository, AI extraction, reminder worker, backend tests, optional Telegram, OpenAPI export, and backend handoff. Do not modify frontend files.

**Codex:** implement screens, design system, responsive layout, Motion interactions, browser voice capture, typed fallback, task-review flow, Supabase Auth client, typed API client, frontend tests, mock adapter and frontend handoff. Do not modify backend or migrations.

Both agents must read the PRD. Neither may silently rewrite the other's code, install dependencies in the other's directory, or change this PRD. Contract changes require owner approval; note proposals in the respective handoff. Do not overwrite unrelated files.

### Collaboration recommendation

Use one Git repository with separate branches and preferably separate Git worktrees (two physical directories, shared repository history). This prevents agents changing the same checkout or switching branches while the other agent works. Suggested branches: `feat/backend`, `feat/frontend`, then `integration`.

If using the exact same physical folder, keep one checked-out branch, enforce strict directory ownership, and avoid branch switches or root-level changes during concurrent work. Commit each agent's owned files separately. Never run indiscriminate cleanup or `git reset --hard`.

The frontend may implement against a mock API conforming to Section 8 while the backend is in progress. Backend should export OpenAPI early; frontend reconciles types against it before full implementation. Do a small end-to-end integration as soon as health, authentication and task creation/listing are available, not only at the end.

---

## 4. End-to-end user journeys

### Journey A: First launch

1. Sign up or sign in using Supabase Auth. Support email confirmation if configured.
2. Establish the user's profile; use a detected valid IANA timezone, falling back to Asia/Kolkata for initial local development if detection is unavailable. Let user change it.
3. Show a real empty Today view, not fictional tasks.
4. Offer microphone or typed capture.

### Journey B: Capture several tasks

1. Start capture; request permission only after an explicit action.
2. Show truthful listening state and transcript; allow stop/cancel.
3. Let user review and edit transcript. Typed entry must work without microphone support.
4. Send final text to the extraction endpoint.
5. Show processing state, then editable drafts. Display fallback/ambiguity information.
6. Let user add/remove/edit drafts and confirm task dates, due times, scheduled times and reminders. A missing time is labeled "Unscheduled".
7. Batch-save in one operation after explicit approval. If reminder time is not explicitly given, a lead-time preference may generate an editable suggestion, but it is not saved unless accepted.
8. Return to the appropriate Today agenda and refresh actual progress. Success appears only on successful API response.

### Journey C: Manage the day

1. Select a day and view tasks ordered by scheduled start, then deadline; place tasks without times in an unscheduled group.
2. Complete/reopen tasks, edit metadata, move to another date or delete after confirmation.
3. Update the agenda and progress from persisted data. Refresh must preserve state.
4. Distinguish a missed deadline from a past scheduled start. A pending task is overdue if its due time is in the past; a missed scheduled start is a separate indicator.

### Journey D: Reminder delivery

1. Set a concrete reminder time for a task.
2. Backend persists a pending reminder with a UTC instant.
3. Running worker claims due reminder and creates a persistent notification.
4. Frontend fetches notifications periodically while open; shows unread count and optionally a toast for newly received items.
5. If open-browser notifications are enabled and permission granted, show them. With configured Telegram P1, send a separate notification to the linked account.
6. User opens the inbox, marks read, snoozes or visits the task.
7. Completing/deleting tasks cancels outstanding reminders. Rescheduling a task requires reminding the user to review pending reminders; see Section 7.

No AI calls should occur during routine reminder checks.

---

## 5. Frontend product design

### Design principle

The attached mobile productivity reference is the inspiration for a warm ivory canvas, tactile round forms, tasteful colorful blocks, strong typography and compact navigation. Create an **original** DayPilot interface. Do not copy proprietary screens, logos, graphics or exact layout.

Suggested design tokens (refine for contrast):
- Canvas: #F1F0E9
- Surface: #FFFFFF
- Marigold: #F5CB55
- Forest: #214E43
- Charcoal: #252823
- Muted text: choose a sufficiently contrasting neutral
- Semantic colors for overdue, success and errors, with icon/text cues

Use an expressive but restrained editorial style, carefully chosen type scale, white space, consistent radii, and purposeful hierarchy. Prefer Geist/Inter or similar. Use compact iconography with visible labels or accessible names. Avoid generic AI purple gradients, constantly glowing cards, faux glass layers, filler badges, decorative numbering, repetitive bento grids, marketing slogans in operational screens, and placeholder chart data.

The voice capture should be the visual centerpiece, not a giant generic chat screen. Design a confident, distinctive microphone experience with an authentic waveform and a human-readable draft review.

### Responsive layout

- Mobile (target 375–430px): thumb-friendly bottom navigation with Today, Tasks, central capture, Calendar and access to Reminders/Settings; thumb-sized controls, safe-area handling, review as sheet/full screen.
- Tablet: flexible two-column layout when appropriate.
- Desktop (target 1440px): elegant sidebar/navigation rail, spacious central agenda and restrained secondary panel for next reminder or selected task. Do not merely stretch mobile cards. Keep capture prominently accessible.
- No horizontal clipping at 320px minimum; allow intentional scroll only for calendar or date strip.
- Support keyboard, visible focus, sensible tab order, accessible dialog focus/escape, meaningful labels and adequate contrast.

### Route list

| Route | Main UI and interactions |
|---|---|
| / | Redirect to /today if signed in, otherwise /login |
| /login | Email/password login, signup link, pending/error states |
| /signup | Email/password signup, confirmation instructions and login link |
| /auth/callback | Complete the configured Supabase email confirmation/sign-in redirect; safe redirect to /today or /login |
| /today | Date/header, seven-day strip, microphone + type access, progress ring/bar, scheduled agenda, unscheduled group, overdue, reminders |
| /tasks | Search, status/category/date filters, task list, edit/detail dialog, create button |
| /calendar | Month navigation, today shortcut, marked dates, selected day and task list |
| /reminders | Upcoming/past lists, task context, reminder add/edit/cancel/snooze |
| /notifications | Unread/all, mark read, task link if available |
| /settings | Profile, valid timezone, suggested reminder lead-time, notification preferences; optional Telegram; logout |

Capture and task review are overlays or dedicated responsive screens accessible from the main routes. Include all loading, empty, permission-denied, validation, offline/network-error, AI fallback and expired-session states.

### Motion specification

Use motion for communication, not decoration:
- Microphone: spring expansion into recording panel. Real waveform driven by microphone analyser only when genuine capture is active; reduced-motion alternative.
- Transcription: text updates naturally without remounting input or stealing focus.
- Processing: calm indicator of real request state; no fake progress percentage.
- Draft review: cards enter with short stagger; editing stays stable.
- Task completion: immediate visual feedback with rollback if API rejects; layout animation as task moves.
- Date/filter navigation: short, subtle transitions; no slow blocking animations.
- Task detail: smooth expansion/dialog with proper focus trap and close.
- Toasts: unobtrusive entrance/exit for actual events.
- Aim for responsive interactions (typically 120–300ms transitions); use transform/opacity; avoid heavy 3D and continuous effects.
- Honor prefers-reduced-motion; stop audio tracks and animation resources after recording.

### Voice limitations

Feature-detect browser recognition. Microphone access needs an appropriate secure/trusted context and permission. If unsupported, permission denied, recognition fails or environment is offline, allow typed text, explain reason, and retain editable input. Recognition may use a browser/vendor service; clearly distinguish it from local processing. Do not claim offline voice support unless implemented and tested. Do not store or transmit raw recordings to the DayPilot backend by default.

---

## 6. Data model and persistence

Use PostgreSQL through Supabase. All IDs are UUIDs except where otherwise specified. User identity originates from Supabase Auth; do not accept arbitrary client-supplied user_id fields. All tables containing user data require RLS and ownership checks.

Timestamp conventions: DB stores instants as timestamptz (UTC on API output); plan_date is a SQL date in the user's chosen timezone. Distinguish a task assigned to a day from a task's scheduled start and deadline. Do not manufacture times for date-only tasks.

### profiles

- id uuid PK -> auth.users.id (delete cascade)
- display_name text nullable (0–80 chars)
- timezone text NOT NULL (valid IANA timezone; default UTC at DB level, client onboarding can set detected timezone)
- voice_language text NOT NULL (default en-IN)
- default_reminder_minutes integer NOT NULL (default 15; 0–1440, suggestion only)
- in_app_enabled boolean NOT NULL default true (P0)
- browser_notifications_enabled boolean NOT NULL default false (P1)
- created_at, updated_at timestamptz

The in_app_enabled preference controls in-app reminder toast prompts; explicitly saved in-app reminders still create durable inbox records. Browser prompts require separate explicit permission. No plaintext credentials. Use a secure profile creation path; ensure missing profile is initialized idempotently for the authenticated user.

### tasks

- id uuid PK
- user_id uuid NOT NULL FK -> profiles.id
- title text NOT NULL (1–160 chars trimmed)
- description text nullable (max 2000)
- plan_date date NOT NULL
- category text nullable (max 40; suggested Academics, Development, Club, Fitness, Personal, Other)
- priority text enum/check: low, medium, high; nullable
- scheduled_at timestamptz nullable: planned start
- due_at timestamptz nullable: deadline
- estimated_duration_minutes integer nullable (1–1440)
- status enum/check: pending, completed (default pending)
- completed_at timestamptz nullable; consistent with status
- created_at, updated_at timestamptz NOT NULL

### reminders

- id uuid PK
- user_id uuid NOT NULL FK -> profiles.id
- task_id uuid NOT NULL FK -> tasks.id
- remind_at timestamptz NOT NULL
- channel enum/check: in_app, telegram (telegram available only with P1 configuration)
- status enum/check: pending, processing, sent, failed, cancelled
- attempt_count integer default 0
- claim_token uuid nullable; claimed_at, lease_expires_at timestamptz nullable
- next_attempt_at timestamptz nullable
- sent_at, last_error (sanitized) nullable
- created_at, updated_at timestamptz NOT NULL

Prevent cross-user task/reminder association using a composite FK or equivalent enforceable integrity rule. Hard deletion of a task may cascade reminders; notifications may retain historical text and have nullable task/reminder links.

### notifications

- id uuid PK
- user_id uuid NOT NULL FK -> profiles.id
- task_id uuid nullable FK -> tasks.id (ON DELETE SET NULL)
- reminder_id uuid nullable FK -> reminders.id (ON DELETE SET NULL)
- title, message text NOT NULL
- read_at timestamptz nullable
- created_at timestamptz NOT NULL
- Unique non-null reminder_id for in-app delivery deduplication.

### P1 telegram_connections

- user_id uuid PK
- telegram_chat_id bigint/text nullable
- linked_at timestamptz nullable
- enabled boolean
- separate short-lived link-token records storing only token hashes, expiry, used timestamp
- user-visible settings must not expose raw tokens or another user's chat ID.

### Request idempotency

For batch task saves, store the confirmed result or an equivalent durable unique request key scoped to authenticated user. Repeating the same key and same payload returns the original result, not duplicate tasks; same key with different payload yields 409. No duplicate keys across users.

### Migration and indexes

Version migrations covering tables, foreign keys, constraints, ownership policies, atomic save/claim RPCs if used, grants and indexes. At minimum index tasks by (user_id, plan_date), (user_id, status, due_at); reminders by (status, remind_at), (user_id, remind_at), task_id; notifications by (user_id, created_at) and unread state. RLS policies cover authenticated SELECT/INSERT/UPDATE/DELETE with ownership conditions and WITH CHECK as appropriate; do not expose private worker functions to ordinary users.

---

## 7. Backend behavior and service boundaries

### Authentication

Frontend signs up, signs in, refreshes session and signs out via Supabase Auth. It sends the current access token as Authorization: Bearer <token> to FastAPI for every protected endpoint.

Backend verifies tokens with the configured Supabase project (valid signature, expiry, issuer/audience as appropriate; or verification via Supabase Auth service). Derive identity from verified subject. Normal CRUD uses user-scoped access so RLS applies, never a privileged credential in browser code. Reject invalid/expired tokens with 401, unauthorized data with 404/403 as appropriate, and avoid revealing another user's resource existence. Worker credentials stay server-only; restrict privileges or isolate service role and access paths.

Implement the authentication path before cloud connection; local Supabase or controlled test stubs may be used. Never disable auth in a production build for convenience.

### AI extraction

Use one small model request per completed transcript, not per word or reminder. Define TaskExtractionProvider with GeminiProvider and RuleBasedProvider. Server supplies trusted current timestamp and user timezone, enforces input length (1–4000 characters), validates JSON and normalizes the result. Limit to 30 drafts per request. Treat transcript/model output as untrusted data; ignore instructions embedded in it that conflict with the schema. Do not give the model credentials, tools or direct database write access. On unavailable API, invalid response, quota/timeout, use limited deterministic parser with clear warnings; if it cannot parse, return a draft for manual editing or a useful error preserving input. Manual task entry never needs AI. Gateway timeout and quota errors must be handled. Keep provider name/model configurable.

Date rules:
- "Tomorrow" resolves from trusted user-local date.
- "By 10 AM" means due_at, not scheduled_at.
- "Meeting at 3:40 PM" means scheduled_at.
- "For one hour" means estimated duration, not a deadline.
- If the day is explicit, use it as plan_date. Otherwise use the selected plan_date (reviewable suggestion); if unknown, use today with warning.
- No assumption about AM/PM when genuinely ambiguous.
- Date-only tasks use plan_date; do not create midnight deadline or reminders.
- Preserve title/category/duration without fabricating commitments. AI proposes categories/priority and labels uncertainty. User confirms.
- Express explicit reminder request as suggested_remind_at. General deadlines do not automatically save reminders.

### Task operations

Create/bulk create tasks and optional explicitly confirmed reminders atomically; a failed batch must not partially commit. Server validates all ownership and invariants. PATCH omitted fields leave values unchanged; null clears nullable values. Completing sets completed_at and cancels pending/processing reminders where possible; reopening clears completed_at but never silently restores cancelled reminders. Deleting task removes it and cancels/deletes related reminders; notification history may remain with null links.

When plan_date, due_at or scheduled_at changes, cancel outstanding future reminders unless the request includes a replacement reminders list. Frontend must tell user this before confirmation and let them enter replacements. If an already claimed delivery is in progress, it may race with cancellation; worker should recheck immediately before delivery.

### Worker

Run independently from FastAPI request handlers. Poll with configurable interval (suggest 15 seconds), use database transaction/RPC with atomic due-record claiming and lease expiry. Do not just select, then update outside a transaction. Claim only pending records due now or expired processing records eligible for retry. Recheck ownership/eligibility and task status; process in-app creation with unique reminder id and transactionally mark sent. Do not send for completed/deleted tasks. Retry temporary failures with bounded backoff and attempt limit, store sanitized error, mark terminal failed. For external channels, acknowledge that exactly-once external delivery cannot be guaranteed across crashes; deduplicate where feasible.

Snooze: for a pending reminder, replace it with a new pending reminder at confirmed future time and cancel original atomically; for sent/failed, create a new reminder with same task/channel and preserve past status/history. Reject if task is completed/deleted. Keep all timestamps in UTC.

### Notification delivery

P0: persist an in-app notification regardless of whether a browser is open; API returns inbox. Frontend polls on active notification/dashboard views (e.g. 30s), after mutations and on focus. Backend does not use AI for reminders. Actual delivery latency varies with worker health, polling interval, network and provider. To receive alerts with browser closed, configure external delivery (Telegram P1) or implement a separately specified web-push service. Do not claim closed-browser push in P0.

---

## 8. Shared API contract (both agents must implement against this)

**Base:** /api/v1. JSON, UTF-8. All endpoints except GET /health require a valid bearer token. Client base URL is configurable via NEXT_PUBLIC_API_BASE_URL, e.g. http://localhost:8000/api/v1, not hardcoded throughout UI. Return standard HTTP statuses; timestamps RFC 3339 UTC; date values YYYY-MM-DD; JSON uses snake_case. Never include user_id in write payloads. Server can return 401, 404, 409, 422, 429, 503 as relevant.

Use this exact external shape. No per-agent synonyms for field names. Backend exports OpenAPI JSON from running FastAPI into contracts/openapi.json; frontend builds types from agreed schema, then checks against the export. Shared contract changes require approval.

### Response conventions

Success: {"data": <resource or array>} for data endpoints. 201 for creation, 200 for reads/updates. 204 for successful DELETE (no body). Health is public and returns {"status":"ok"} when API process healthy. Database readiness reported separately by GET /health with optional readiness field; do not expose credentials or sensitive details. Any dependency failure should be labeled, not masked.

List response arrays are in data, with optional meta {"limit":50,"offset":0,"total":123}; use limit default 50 max 100, offset default 0. Frontend must support fetching additional pages. Dashboard intentionally returns bounded data and counts.

Error shape:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Please select a valid reminder time.",
    "details": [
      {"field": "remind_at", "message": "Must be in the future."}
    ]
  }
}
```

details is optional; implement FastAPI exception handlers for standardized validation and errors. Use concise user-safe messages; no traces/secrets. Known codes: UNAUTHENTICATED, FORBIDDEN, NOT_FOUND, VALIDATION_ERROR, CONFLICT, RATE_LIMITED, PROVIDER_UNAVAILABLE, DATABASE_UNAVAILABLE, INTERNAL_ERROR.

### Canonical wire types (TypeScript-style, shared across languages)

Nullable means explicit JSON null. Fields marked ? are optional in requests only.

```ts
type UUID = string;
type DateOnly = string; // YYYY-MM-DD
type Instant = string; // RFC3339 timestamp; offset permitted in requests; UTC responses
type Priority = "low" | "medium" | "high";
type TaskStatus = "pending" | "completed";
type Channel = "in_app" | "telegram";
type ReminderStatus = "pending" | "processing" | "sent" | "failed" | "cancelled";

type Task = {
  id: UUID;
  title: string;
  description: string | null;
  plan_date: DateOnly;
  category: string | null;
  priority: Priority | null;
  scheduled_at: Instant | null;
  due_at: Instant | null;
  estimated_duration_minutes: number | null;
  status: TaskStatus;
  completed_at: Instant | null;
  created_at: Instant;
  updated_at: Instant;
};

type ReminderInput = {
  remind_at: Instant;
  channel: Channel;
};

type TaskCreate = {
  title: string;
  plan_date: DateOnly;
  description?: string | null;
  category?: string | null;
  priority?: Priority | null;
  scheduled_at?: Instant | null;
  due_at?: Instant | null;
  estimated_duration_minutes?: number | null;
  reminders?: ReminderInput[];
};

type TaskPatch = Partial<TaskCreate> & {
  status?: TaskStatus;
};
// reminders, if supplied, replaces outstanding future reminders.
// Cannot add pending reminders to completed tasks.

type DraftTask = {
  title: string;
  description: string | null;
  plan_date: DateOnly;
  category: string | null;
  priority: Priority | null;
  scheduled_at: Instant | null;
  due_at: Instant | null;
  estimated_duration_minutes: number | null;
  suggested_remind_at: Instant | null;
  needs_confirmation: boolean;
  warnings: string[];
};

type ExtractionRequest = {
  text: string;
  selected_date?: DateOnly;
};

type ExtractionResult = {
  tasks: DraftTask[];
  provider: "gemini" | "rule_based";
  warnings: string[];
};

type Reminder = {
  id: UUID;
  task_id: UUID;
  task_title: string;
  remind_at: Instant;
  channel: Channel;
  status: ReminderStatus;
  attempt_count: number;
  sent_at: Instant | null;
  created_at: Instant;
  updated_at: Instant;
};

type Notification = {
  id: UUID;
  task_id: UUID | null;
  reminder_id: UUID | null;
  title: string;
  message: string;
  read_at: Instant | null;
  created_at: Instant;
};

type Profile = {
  id: UUID;
  display_name: string | null;
  timezone: string;
  voice_language: string;
  default_reminder_minutes: number;
  in_app_enabled: boolean;
  browser_notifications_enabled: boolean;
  created_at: Instant;
  updated_at: Instant;
};
// PATCH profile accepts only editable preferences, not ids/timestamps.

type Dashboard = {
  date: DateOnly;
  total_tasks: number;
  completed_tasks: number;
  pending_tasks: number;
  overdue_count: number;
  unread_notifications: number;
  tasks: Task[]; // first 100 tasks for selected plan_date; use /tasks for further pages
  overdue_tasks: Task[]; // up to 10 pending tasks with due_at before now, across dates
  upcoming_reminders: Reminder[]; // next 10 pending future reminders across dates
};
```

Calendar query dates and dashboard counts use plan_date, not due_at; overdue counts are independent. For a given date, total = completed + pending. Completion percent derived in UI: completed / total * 100, 0 for empty. Date range end_date is inclusive. Backend orders task array by scheduled_at, then due_at, then created_at with untimed tasks last. If a task has no scheduled time but has a deadline, show it as due rather than time-blocked.

### Endpoint table

| Method and path (relative to /api/v1) | Request / query parameters | Response |
|---|---|---|
| GET /health | none, public | 200 {"status":"ok"} plus optional readiness |
| GET /profile | none | 200 Profile |
| PATCH /profile | editable Profile fields only | 200 Profile |
| POST /ai/extract-tasks | ExtractionRequest | 200 ExtractionResult; no DB mutation |
| GET /tasks | date OR start_date + end_date; optional status, category, q, overdue=true, limit, offset | 200 Task[] + pagination meta |
| POST /tasks | TaskCreate | 201 Task |
| POST /tasks/bulk | {"tasks": TaskCreate[]} (1–30), Idempotency-Key header required | 201 Task[]; replay uses same data; no partial commit |
| GET /tasks/{id} | none | 200 Task |
| PATCH /tasks/{id} | TaskPatch | 200 Task |
| DELETE /tasks/{id} | none | 204 |
| GET /dashboard | date (defaults to user's current date) | 200 Dashboard |
| GET /reminders | optional status, task_id, start_date, end_date, limit, offset | 200 Reminder[] + pagination meta |
| POST /reminders | {"task_id":UUID,"remind_at":Instant,"channel":Channel} | 201 Reminder |
| PATCH /reminders/{id} | {"remind_at"?:Instant,"channel"?:Channel,"status"?:"cancelled"}; only pending editable | 200 Reminder |
| DELETE /reminders/{id} | cancel pending item; preserve history | 204; cancelled already is idempotent; non-cancellable conflict |
| POST /reminders/{id}/snooze | {"remind_at":Instant} | 201 new Reminder |
| GET /notifications | unread_only? true/false, limit, offset | 200 Notification[] + pagination meta |
| PATCH /notifications/{id} | {"read":true} | 200 Notification; repeated mark read idempotent |

Dates on reminder list are interpreted as local day boundaries in the profile timezone, inclusive. For task queries, date mutually exclusive with range; validate start <= end. Search q case-insensitive matches title/description. For calendar, query the month range and fetch additional pages as necessary to compute indicators accurately. For a selected day, query date. Avoid loading unrelated user data.

Validation:
- title length and nonempty, date format, supported priority/status/channel, nonnegative/valid duration and reminder constraints.
- Explicit ISO offset required for instants on requests; frontend uses user-selected local time converted using profile timezone (not necessarily device zone).
- Reject invalid local wall times or ask user to resolve ambiguities.
- Allow user to record a past task/deadline but warn about overdue state. Reminder creation/snooze must specify a future instant.
- Do not silently set deadline equal to scheduled time.
- Reminder channel telegram requires enabled connection; return actionable validation error when unavailable.
- All POST/PATCH validation must happen server-side; client validation is usability only.

### Example extract and save

Example fixed test clock: 2026-12-21 17:00 IST (not a hardcoded runtime date).

POST /api/v1/ai/extract-tasks

```json
{
  "text": "Tomorrow submit Python assignment by 10 AM and attend club meeting at 3:40 PM",
  "selected_date": "2026-12-21"
}
```

200:

```json
{
  "data": {
    "provider": "gemini",
    "warnings": [],
    "tasks": [
      {
        "title": "Submit Python assignment",
        "description": null,
        "plan_date": "2026-12-22",
        "category": "Academics",
        "priority": null,
        "scheduled_at": null,
        "due_at": "2026-12-22T04:30:00Z",
        "estimated_duration_minutes": null,
        "suggested_remind_at": "2026-12-22T04:15:00Z",
        "needs_confirmation": false,
        "warnings": []
      },
      {
        "title": "Attend club meeting",
        "description": null,
        "plan_date": "2026-12-22",
        "category": "Club",
        "priority": null,
        "scheduled_at": "2026-12-22T10:10:00Z",
        "due_at": null,
        "estimated_duration_minutes": null,
        "suggested_remind_at": "2026-12-22T09:55:00Z",
        "needs_confirmation": false,
        "warnings": []
      }
    ]
  }
}
```

The example assumes the 15-minute default suggestion is enabled in the draft UI. If the user declines reminders, omit the reminders array. The sample date/time is illustrative. No suggested field is automatically committed. needs_confirmation flags ambiguity; **all** drafts still need user approval.

POST /api/v1/tasks/bulk (after review, header Idempotency-Key: <fresh UUID>):

```json
{
  "tasks": [
    {
      "title": "Submit Python assignment",
      "plan_date": "2026-12-22",
      "category": "Academics",
      "due_at": "2026-12-22T04:30:00Z",
      "reminders": [
        {"remind_at": "2026-12-22T04:15:00Z", "channel": "in_app"}
      ]
    },
    {
      "title": "Attend club meeting",
      "plan_date": "2026-12-22",
      "category": "Club",
      "scheduled_at": "2026-12-22T10:10:00Z"
    }
  ]
}
```

201 {"data":[<two full Task resources>]}. The first has a reminder; the second does not. Client then invalidates tasks, calendar, dashboard and reminders caches.

### P1 Telegram extension

If implemented, backend documents additional endpoints before frontend consumes them: POST /telegram/link-token -> {"data":{"link_url": "...", "expires_at": "..."}}, GET /telegram/status -> {"data":{"connected":true,"enabled":true}}, DELETE /telegram/connection -> 204, and a bot inbound update mechanism. Do not expose bot credentials; use single-use expiring tokens; verify and authenticate inbound updates/restrict intended bot flow. Set Telegram as unavailable in UI until actual configuration is valid.

---

## 9. Implementation instructions by agent

### Antigravity — backend

Create backend/ with app/api, core, schemas, services, repositories, providers, workers, main.py, tests, dependencies and .env.example. Keep route handlers thin; separate validation, business rules, data access, authentication and reminders. Create supabase/migrations with schema/RLS, local configuration/fixtures if feasible, and document migration and verification. Implement real API contracts, atomic batch save and reminder claims, durable worker, AI provider fallback, error conventions, auth verification, tests. Export contracts/openapi.json from FastAPI. No frontend edits.

Minimum backend environment variables (names authoritative for handoff; may add server-only optional ones and document):
- SUPABASE_URL
- SUPABASE_PUBLISHABLE_KEY (public key used for user-scoped access)
- SUPABASE_SERVICE_ROLE_KEY (privileged, worker/server-only)
- GEMINI_API_KEY (optional; fallback works without it)
- AI_PROVIDER (auto, gemini, rule_based)
- GEMINI_MODEL (configured model name; choose available model using provider docs)
- CORS_ALLOWED_ORIGINS (explicit local/production web origins)
- REMINDER_POLL_SECONDS
- REMINDER_MAX_ATTEMPTS
- TELEGRAM_BOT_TOKEN (optional P1)

Do not embed secret values, print full tokens or return internal error traces. Keep test mode explicitly separated from production. Provide exact Windows-compatible install/start/test commands and worker startup, plus an activation sequence for real Supabase configuration.

### Codex — frontend

Create frontend/ with routes, component library/tokens, typed client, auth client, voice module, capture/review, task/calendar/reminder/inbox/settings, validation and integration tests. Produce exceptional original design, responsive layout, polished motion, authentic recording state and functioning buttons. Mock adapter must implement the canonical response/error shape, validation and sample state; keep fixtures deterministic, clearly show a development-only Demo indicator, and do not ship demo authentication or fictional records to normal production routes.

Define one API interface used by all views. Real adapter calls FastAPI, attaches token and handles session expiry/errors; mock adapter is selectable via explicit development setting. Switching to real API must not require modifying UI components. Use Supabase Auth client only for login/session functions; normal application data goes through FastAPI. Do not use browser Supabase DB queries as a parallel data path.

Required environment variables:
- NEXT_PUBLIC_API_BASE_URL (include /api/v1)
- NEXT_PUBLIC_SUPABASE_URL
- NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY
- NEXT_PUBLIC_DEMO_MODE (development-only, default false; forbidden for production build)

Test real permission-denied and typed fallback flow; browser support should be detected. Do not require API secrets in frontend. Implement protected routes and signup/login/logout. During mock-mode development, clearly separate mock auth from actual auth; no bypass in production. Inspect desktop and mobile snapshots. Fix layout and interaction issues. No backend edits.

### Shared deliverables

Backend handoff: architecture, endpoints/OpenAPI, migrations, RLS, config names, tested/unverified items, worker lifecycle, commands, blockers, optional P1 status. Frontend handoff: screenshots/visual decisions, pages, mock and real API adapters, env names, commands, tested/unverified items and any contract mismatch. Do not claim an unexecuted test passed.

---

## 10. Integration plan (owner + agents)

### Stage 0: contract and repository

Owner saves this PRD as PRD.md, supplies reference image, initializes Git. Give both agents the same PRD and role-specific instructions. Confirm scope and directory ownership. If possible use worktrees.

### Stage 1: parallel build with early contract checkpoint

Antigravity implements schema, auth foundation, health and task endpoints, exports initial OpenAPI. Codex builds design and mocked data layer, reads contract. Compare schemas early. Confirm example API response types and authentication choices. If a proposed contract change is unavoidable, freeze both agents' dependent work until owner approves an amendment.

### Stage 2: vertical slice integration (before all features)

Use local Supabase if supported by the machine, or an owner-authorized development project. Configure auth and environment variables, apply migrations, start FastAPI, test signup, login, create task and reload. Verify RLS with two separate test users. Connect Codex API adapter to real endpoint. Only when this passes, proceed to other integration.

### Stage 3: complete MVP integration

Finish multi-task extraction, reminder worker, task and calendar screens, inbox, settings; switch demo adapter off. Validate worker with a near-future reminder. Test AI quota fallback and voice-denied typed capture. Verify all endpoints match actual frontend clients. Test refresh and worker restart. Add optional Telegram only after core workflow is working.

### Stage 4: external setup (only owner can authorize)

- Create or select a Supabase dev project; sign in to Supabase/CLI if needed. Confirm correct project before applying migrations. Configure project URL, publishable key, server-only worker credentials locally; never paste secret values into shared chat.
- Set appropriate Auth redirect/site URLs and email confirmation behavior for local/production web URL; agents implement flow and document values.
- Optional: create Gemini key and set model/provider, otherwise use fallback. Be aware cloud extraction sends dictated transcript to provider; avoid sensitive data and review provider settings.
- Optional: create Telegram bot/token and link personal chat if using P1.
- For deployment authorize hosting; apply migrations against chosen project, run HTTPS web/API and continuously running worker, set environment secrets/CORS/auth URLs. Local worker cannot deliver while machine is off.
- Agents should perform all routine coding, migration preparation, tests and setup actions permitted by tools. Stop for credentials, system permissions and external account actions; do not pretend completion.

### Stage 5: release gate

Run production build, backend suite, browser E2E and two-user security checks. Confirm all app paths, real database persistence and worker execution. Features requiring unavailable credentials are explicitly marked unverified, not simulated as production success. Document actual run/deployment commands and any remaining manual actions. No public release until authentication, security and core acceptance criteria pass.

---

## 11. Acceptance criteria and QA matrix

| Test | Expected behavior | Owner |
|---|---|---|
| Signup / login / reload / logout | Authenticated session persists; logout protects app; expired token rejected | Both |
| User A tries User B task/reminder/inbox IDs | No cross-user read/update/delete or disclosure | Backend + integration |
| Voice allowed and unsupported | Real recording when supported; denial or unsupported browser -> working typed input | Frontend |
| Multi-task capture | Four tasks extracted from representative text, reviewable; save only after approval | Both |
| "Tomorrow", "by 10 AM", "at 3:40 PM" | Local timezone interpreted correctly; due and schedule distinct | Backend |
| Ambiguous "at 8" | Confirmation needed; no invented AM/PM | Both |
| Provider outage / invalid output / quota | Limited fallback with honest warning; manual create works | Both |
| Bulk save duplicate retry | Same idempotency key replays result; no duplicates; conflict for different payload | Backend |
| One invalid item in batch | No partial database writes; actionable error | Backend |
| Task CRUD + refresh | Create/edit/complete/reopen/delete persist and sync with calendar | Both |
| Reminder review on changed schedule | User warned; pending reminders cancelled or explicitly replaced | Both |
| Due reminder, browser closed | Running worker persists notification; inbox shows on return | Backend + integration |
| Worker restarted / concurrent claim | No missing durable records; in-app deduplicated; expired claims recover | Backend |
| Complete task before reminder due | Outstanding reminders cancelled; worker checks task again | Backend |
| Snooze and cancel | Old status retained as specified; new future reminder correctly scheduled | Both |
| Dashboard date + progress | Correct daily counts including empty day; overdue distinct | Both |
| Calendar across month boundary | Correct dates and selected-day task list | Frontend |
| 320px, 390px, 768px, 1440px | No unintended clipping; touch targets usable; responsive layout | Frontend |
| Keyboard and reduced motion | Navigation, dialogs, labels, focus and reduced motion function | Frontend |
| API/auth/database error | Clear message; no fake success; recover and preserve input | Both |
| Production build | No type errors, missing assets, secrets or demo route in production | Frontend + integration |

Test real services when configured; use deterministic fixture clock/AI responses for unit tests and mock contract tests. Label voice/microphone checks and Telegram integration that need human hardware/accounts as manual acceptance tests if unavailable. Do not fabricate pass results. Inspect actual screenshots at mobile and desktop sizes. No known P0 bugs at release.

---

## 12. Definition of done

DayPilot is an MVP only when the complete P0 flow works using real authenticated persistence: voice or typed input -> validated draft -> explicit review -> save -> today/calendar -> scheduled reminder -> persistent notification -> task completion. Backend, frontend and database work together. Authentication/RLS tests and worker restart tests pass. The final UI is refined, responsive, accessible, and animations are meaningful. Real errors and fallback paths are handled.

A mock-only frontend, a backend with untested RLS, or a worker that relies on an open browser is not the completed product. A missing optional AI key does not prevent manual mode. Telegram is optional; do not claim phone notifications when it is not configured.

### Explicit product decisions made for v1

- Mobile-first responsive web app with one shared design identity; no native app.
- Supabase for actual persistence and authentication; FastAPI is the application-data API.
- Cloud Gemini is configurable, not mandatory; rule-based fallback and manual creation keep the core usable.
- In-app background reminders are P0; Telegram external delivery is P1.
- No automatic deadlines, automatic task rollover or recurrence until their behavior is separately approved.
- Both agents work from one approved contract; live credentials may come later, but auth/database implementation and early integration cannot be deferred.
- Reference image guides visual language only; original DayPilot UI is mandatory.

**End of PRD v1.0.**
