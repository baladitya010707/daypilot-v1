"""Independent, restart-safe background reminder worker.

Run as a separate process:
    python -m app.workers.reminder_worker
Or execute one polling cycle (useful for verification/smoke tests):
    python -m app.workers.reminder_worker --once

Guarantees:
- Atomic due-reminder claiming with lease expiry and FOR UPDATE SKIP LOCKED via DB RPC.
- Expired leases from crashed workers are automatically reclaimed.
- Rechecks task state before delivery; completed/deleted tasks cancel reminders.
- In-app delivery inserts a unique notification per reminder_id and marks sent in one DB transaction.
- Bounded exponential backoff retry with sanitized error recording.
- Optional P1 Telegram delivery acknowledges at-least-once semantics across crash-after-send.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
from datetime import datetime
from typing import Callable

import httpx

from app.core.config import Settings, get_settings
from app.core.errors import sanitize_error_message
from app.core.time_utils import utc_now
from app.repositories.base import ClaimedReminder, WorkerRepository
from app.repositories.supabase_worker import SupabaseWorkerRepository

logger = logging.getLogger("daypilot.worker")


def compute_backoff_seconds(attempt_count: int) -> int:
    """Bounded exponential backoff: 15s, 30s, 60s, 120s, 240s, capped at 300s."""
    exponent = max(0, attempt_count - 1)
    return min(300, 15 * (2**exponent))


class TelegramDeliveryClient:
    """Minimal Telegram Bot API sender (optional P1). Never logs bot token or chat ID."""

    def __init__(self, bot_token: str, timeout_seconds: float = 10.0) -> None:
        self._bot_token = bot_token.strip()
        self._timeout = timeout_seconds

    async def send_message(self, chat_id: str, text: str) -> None:
        if not self._bot_token:
            raise RuntimeError("Telegram bot token is not configured.")
        url = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        payload = {"chat_id": chat_id, "text": text}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.post(url, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"Telegram delivery failed with HTTP {resp.status_code}.")


class ReminderWorker:
    """Polls due reminders and processes each claimed record safely."""

    def __init__(
        self,
        *,
        settings: Settings,
        repo: WorkerRepository,
        telegram_client: TelegramDeliveryClient | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._settings = settings
        self._repo = repo
        self._clock = clock
        if telegram_client is not None:
            self._telegram: TelegramDeliveryClient | None = telegram_client
        elif settings.telegram_configured:
            self._telegram = TelegramDeliveryClient(settings.telegram_bot_token)
        else:
            self._telegram = None

    async def run_once(self) -> int:
        """Execute one claim-and-deliver cycle. Returns count of claimed reminders."""
        now = self._clock()
        claimed = await self._repo.claim_due_reminders(
            batch_size=self._settings.reminder_batch_size,
            lease_seconds=self._settings.reminder_lease_seconds,
            now=now,
        )
        if not claimed:
            return 0

        for item in claimed:
            await self._process_claimed(item)
        return len(claimed)

    async def _process_claimed(self, item: ClaimedReminder) -> None:
        now = self._clock()
        # Early task state check before any external call.
        if item.task_status is None or item.task_status != "pending":
            result = await self._repo.cancel_claimed_reminder(
                reminder_id=item.id,
                claim_token=item.claim_token,
                reason=None,
                now=now,
            )
            logger.info("Reminder %s cancelled (task inactive, outcome=%s)", item.id, result)
            return

        if item.channel == "in_app":
            try:
                outcome = await self._repo.complete_in_app_reminder(
                    reminder_id=item.id,
                    claim_token=item.claim_token,
                    now=now,
                )
                logger.info("In-app reminder %s outcome=%s", item.id, outcome)
            except Exception as exc:
                await self._handle_failure(item, str(exc), now)
            return

        if item.channel == "telegram":
            await self._process_telegram(item, now)
            return

        # Unknown channel -> terminal failure without retrying endlessly.
        await self._repo.mark_reminder_retry_or_failed(
            reminder_id=item.id,
            claim_token=item.claim_token,
            max_attempts=1,
            backoff_seconds=15,
            error="Unsupported reminder channel.",
            now=now,
        )

    async def _process_telegram(self, item: ClaimedReminder, now: datetime) -> None:
        if self._telegram is None:
            await self._repo.mark_reminder_retry_or_failed(
                reminder_id=item.id,
                claim_token=item.claim_token,
                max_attempts=1,
                backoff_seconds=15,
                error="Telegram bot token is not configured on worker.",
                now=now,
            )
            return

        try:
            chat_id = await self._repo.get_telegram_chat_id(user_id=item.user_id)
            if not chat_id:
                await self._repo.mark_reminder_retry_or_failed(
                    reminder_id=item.id,
                    claim_token=item.claim_token,
                    max_attempts=1,
                    backoff_seconds=15,
                    error="Telegram account is not linked or enabled.",
                    now=now,
                )
                return

            title = item.task_title or "DayPilot task"
            await self._telegram.send_message(chat_id, f"DayPilot reminder: {title}")
            # Note: If worker crashes after send_message succeeds but before this RPC commits,
            # an expired lease retry could send a duplicate Telegram message (at-least-once).
            await self._repo.complete_external_reminder(
                reminder_id=item.id,
                claim_token=item.claim_token,
                now=self._clock(),
            )
            logger.info("Telegram reminder %s marked sent", item.id)
        except Exception as exc:
            await self._handle_failure(item, str(exc), self._clock())

    async def _handle_failure(self, item: ClaimedReminder, raw_error: str, now: datetime) -> None:
        safe_error = sanitize_error_message(raw_error)
        backoff = compute_backoff_seconds(item.attempt_count)
        try:
            next_status = await self._repo.mark_reminder_retry_or_failed(
                reminder_id=item.id,
                claim_token=item.claim_token,
                max_attempts=self._settings.reminder_max_attempts,
                backoff_seconds=backoff,
                error=safe_error,
                now=now,
            )
            logger.warning(
                "Reminder %s attempt=%s failed -> %s",
                item.id,
                item.attempt_count,
                next_status,
            )
        except Exception as inner_exc:
            logger.error("Failed to record retry state for reminder %s: %s", item.id, type(inner_exc).__name__)


async def run_forever(worker: ReminderWorker, poll_seconds: float, stop_event: asyncio.Event) -> None:
    logger.info("DayPilot reminder worker started (poll_seconds=%s)", poll_seconds)
    while not stop_event.is_set():
        try:
            processed = await worker.run_once()
            if processed:
                logger.info("Processed %s claimed reminder(s).", processed)
        except Exception as exc:
            logger.error("Worker poll cycle failed: %s", type(exc).__name__)

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=poll_seconds)
        except asyncio.TimeoutError:
            continue
    logger.info("DayPilot reminder worker stopped cleanly.")


def main() -> None:
    parser = argparse.ArgumentParser(description="DayPilot persistent reminder worker")
    parser.add_argument("--once", action="store_true", help="Run a single polling cycle and exit")
    args = parser.parse_args()

    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    repo = SupabaseWorkerRepository(settings)
    worker = ReminderWorker(settings=settings, repo=repo)

    if args.once:
        asyncio.run(worker.run_once())
        return

    stop_event = asyncio.Event()

    async def _runner() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                # Windows event loops do not support add_signal_handler for SIGTERM
                signal.signal(sig, lambda *_args: stop_event.set())
        await run_forever(worker, settings.reminder_poll_seconds, stop_event)

    try:
        asyncio.run(_runner())
    except KeyboardInterrupt:
        logger.info("Worker interrupted by user; exiting.")


if __name__ == "__main__":
    main()
