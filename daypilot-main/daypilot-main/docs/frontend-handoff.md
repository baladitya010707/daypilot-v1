# DayPilot frontend handoff

## Delivered

The public landing page opens at `/`. Sign in with Google or email and password. In development demo mode, choose Open demo workspace. The workspace has Today, Tasks, Calendar, Reminders, Profile, Notifications and Settings under `/app`. The Today screen combines a capture panel, date selector, scheduled and unscheduled lists, daily progress and upcoming reminders.

Capture supports browser speech recognition when available, typed input, editable drafts, explicit batch confirmation and retry with a stable request key. New tasks start with a title and a prefilled plan date. The expandable section holds scheduled starts, deadlines, duration, priority, category, notes and reminder entry. Review identifies the extraction provider. The capture dialog uses local Web Audio frequency data while recognition is active and respects reduced motion. Task completion, reopening and deletion, calendar navigation, reminder management and inbox actions use the shared API interface.

## Design

The reference informed the warm ivory canvas, charcoal text, rounded controls and marigold accents. DayPilot uses an original sunrise mark, an editorial serif heading style, a forest capture panel and a desktop navigation rail. Small screens use a bottom navigation bar and a menu for preferences. Dialogs use native modal behavior. The voice illustration and task cards follow scroll position in both directions. A marker moves through the phone timeline before a reminder appears. The calendar expands from day to week to month. Sign in and Sign up open with a yellow circle from the selected link. Reduced motion shows completed examples without the transitions.

## Contract and adapters

The canonical PRD Section 8 was used initially. The subsequently available `contracts/openapi.json` identifies DayPilot API 1.0.0. Its paths and Task, TaskCreate, TaskPatch, DraftTask, Profile, Reminder, Dashboard and Notification field names were compared with the frontend types. No field-name differences were found in that comparison. The production UI was also tested with a local test account and the live Gemini service.

The shared adapter lives in `frontend/lib/api.ts`. Development demo mode uses local browser storage, a limited deterministic parser and example tasks. A Demo indicator identifies this mode. Demo reminder delivery is simulated on subsequent adapter requests and cannot deliver while the app is closed. The production build disables demo selection regardless of the flag.

The real HTTP adapter handles response envelopes, errors and idempotency keys. The browser uses the Supabase client in `lib/auth.ts` for Google login, email confirmation, recovery and session management. It exchanges the callback code using PKCE. Open email links in the same browser that requested them. The HTTP adapter sends the current session access token with protected API requests.

## Local development

Use Node.js 24 and pnpm. From the repository root in PowerShell

```powershell
Set-Location frontend
pnpm install
pnpm dev
```

Open http://localhost:3000 with the API running at http://localhost:8000. Use `NEXT_PUBLIC_DEMO_MODE=false` in the ignored `.env.local` for connected mode. In Supabase, allow http://localhost:3000/auth/callback and http://localhost:3000/auth/reset as redirect URLs.

From the repository root in a POSIX shell

```sh
cd frontend
pnpm install
pnpm dev
```

The example environment file lists `NEXT_PUBLIC_API_BASE_URL`, `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` and `NEXT_PUBLIC_DEMO_MODE`. Use only public frontend configuration. Keep private service credentials out of frontend files.

## Checks

Run these commands from `frontend` in PowerShell or a POSIX shell

```sh
pnpm typecheck
pnpm lint
pnpm test
pnpm build
```

Typecheck passed. ESLint passed using its direct Node entry point. Eight Node tests passed, covering date conversion, draft extraction, batch retry, task changes, invalid batches, HTTP errors, concurrent requests, field-specific validation and production demo disablement. The production build compiled and printed its route output successfully.

Edge checks cover the landing page and seven workspace screens at 375, 430, 768, 1024, 1440 and 1920 CSS pixels. The Gemini check used synthetic tasks, a local test identity and a write-blocked API with an in-memory repository. The live Google check stops at the redirect to Google. Live account sign-in, persistence, physical microphone access and delivery still need verification.

The hero uses layered HTML and CSS with system fonts. It has no WebGL or external media dependency. No Higgsfield assets were generated or included.

## Remaining integration

- Verify real API responses and persistence with the backend running.
- Verify email confirmation, session expiry, logout and reminder delivery with configured services.
- Complete a keyboard-only and screen-reader walkthrough.
- Telegram and browser push are outside the implemented frontend scope.

