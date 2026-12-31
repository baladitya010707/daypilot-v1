"""Deterministic limited rule-based task extraction fallback.

Implements PRD Section 7 parsing semantics without external API calls:
- Splits natural multi-task input into separate editable drafts
- Resolves relative dates (today, tomorrow, day after tomorrow, weekdays) in profile timezone
- Maps 'by 10 AM' / 'before ...' / 'due ...' -> due_at
- Maps 'at 3:40 PM' / 'from X to Y' -> scheduled_at
- Maps 'for one hour' / 'for 45 mins' -> estimated_duration_minutes
- Flags ambiguous times lacking AM/PM instead of inventing precision
- Produces editable suggested_remind_at only when explicit reminder requested or concrete time + lead minutes
- Caps results at 30 drafts and never mutates any database
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from typing import Literal

from app.core.time_utils import get_zoneinfo, resolve_local_datetime_to_utc
from app.providers.base import TaskExtractionProvider
from app.schemas.models import DraftTask, Priority

MAX_DRAFTS = 30

_WORD_NUMBERS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "fifteen": 15,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "forty-five": 45,
    "sixty": 60,
    "half": 0.5,
}

_WEEKDAYS = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "tues": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    (
        "Academics",
        (
            "assignment",
            "homework",
            "exam",
            "quiz",
            "lecture",
            "class",
            "study",
            "lab",
            "thesis",
            "essay",
            "paper",
            "submission",
            "python",
            "course",
            "tutorial",
            "viva",
        ),
    ),
    (
        "Development",
        (
            "backend",
            "frontend",
            "code",
            "coding",
            "api",
            "bug",
            "deploy",
            "database",
            "repo",
            "pr",
            "pull request",
            "feature",
            "sprint",
            "project",
            "refactor",
            "migration",
            "server",
        ),
    ),
    (
        "Club",
        ("club", "society", "committee", "event", "volunteer", "fest", "rehearsal"),
    ),
    (
        "Fitness",
        ("gym", "workout", "run", "jog", "yoga", "swim", "cardio", "walk", "exercise", "lift"),
    ),
    (
        "Personal",
        ("groceries", "grocery", "buy", "laundry", "clean", "doctor", "dentist", "call mom", "call dad", "bill", "rent", "pay"),
    ),
]

_LEAD_FILLER_RE = re.compile(
    r"^(?:(?:please|also|then|next|and|finally|later|today|tomorrow|tonight|day after tomorrow|"
    r"i need to|i have to|i want to|i should|i must|need to|have to|gotta|remember to|don't forget to|"
    r"make sure to|plan to)\s+)+",
    re.IGNORECASE,
)

_DEADLINE_TIME_RE = re.compile(
    r"\b(?:due\s+by|submit\s+by|finish\s+by|complete\s+by|by|before|due\s+at|deadline(?:\s+is|\s+at)?)\s+"
    r"(noon|midnight|\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?)\b",
    re.IGNORECASE,
)

_EXPLICIT_REMIND_RE = re.compile(
    r"\bremind(?:\s+me)?\s+(?:at\s+(noon|midnight|\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?)|"
    r"(\d+|one|two|three|five|ten|fifteen|twenty|thirty|forty-five|sixty)\s*(minutes?|mins?|hours?|hrs?)\s+before)\b",
    re.IGNORECASE,
)

_RANGE_RE = re.compile(
    r"\bfrom\s+(\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?)\s+(?:to|until|-|–)\s+"
    r"(\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?)\b",
    re.IGNORECASE,
)

_SCHEDULED_TIME_RE = re.compile(
    r"\b(?:at|@)\s*(noon|midnight|\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)?)\b",
    re.IGNORECASE,
)

_DURATION_RE = re.compile(
    r"\bfor\s+(half\s+an\s+hour|(?:an?|one|two|three|four|five|six|\d+(?:\.\d+)?)\s*"
    r"(hours?|hrs?|hr|h|minutes?|mins?|min|m))(?:\s+(?:and\s+)?(\d+|thirty|fifteen|forty-five)\s*(minutes?|mins?|min))?\b",
    re.IGNORECASE,
)

_GLOBAL_DATE_PREFIX_RE = re.compile(
    r"^\s*(day after tomorrow|tomorrow|today|tonight|"
    r"(?:next\s+|on\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b[,:\s]*",
    re.IGNORECASE,
)

_INLINE_DATE_RE = re.compile(
    r"\b(day after tomorrow|tomorrow|today|tonight|"
    r"(?:next\s+|on\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"\d{4}-\d{2}-\d{2}|"
    r"(?:on\s+)?(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2})\b",
    re.IGNORECASE,
)


def _parse_time_token(raw: str) -> tuple[time | None, bool, str]:
    """Parse a time token. Returns (parsed_time, is_ambiguous, display_label)."""
    token = raw.strip().lower().replace(".", "")
    if token == "noon":
        return time(12, 0), False, "noon"
    if token == "midnight":
        return time(0, 0), False, "midnight"

    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", token)
    if not m:
        return None, False, raw.strip()

    hour = int(m.group(1))
    minute = int(m.group(2)) if m.group(2) else 0
    meridiem = m.group(3)

    if minute < 0 or minute > 59:
        return None, True, raw.strip()

    if meridiem:
        if hour < 1 or hour > 12:
            return None, True, raw.strip()
        if meridiem == "am":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
        return time(hour, minute), False, raw.strip()

    # 24-hour unambiguous values: 0, 13..23
    if hour == 0 or (13 <= hour <= 23):
        return time(hour, minute), False, raw.strip()

    # 1..12 without AM/PM is genuinely ambiguous — NEVER guess!
    if 1 <= hour <= 12:
        return None, True, raw.strip()

    return None, True, raw.strip()


def _parse_date_phrase(phrase: str, local_today: date) -> date | None:
    lowered = phrase.strip().lower()
    if lowered.startswith("on "):
        lowered = lowered[3:].strip()
    is_next = False
    if lowered.startswith("next "):
        is_next = True
        lowered = lowered[5:].strip()

    if lowered in ("today", "tonight"):
        return local_today
    if lowered == "tomorrow":
        return local_today + timedelta(days=1)
    if lowered == "day after tomorrow":
        return local_today + timedelta(days=2)

    if lowered in _WEEKDAYS:
        target_wd = _WEEKDAYS[lowered]
        delta = (target_wd - local_today.weekday()) % 7
        if is_next or delta == 0:
            delta = delta + 7 if delta == 0 else delta
        return local_today + timedelta(days=delta)

    iso_match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", lowered)
    if iso_match:
        try:
            return date(int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3)))
        except ValueError:
            return None

    mon_match = re.fullmatch(r"([a-z]+)\s+(\d{1,2})", lowered)
    if mon_match and mon_match.group(1) in _MONTHS:
        month = _MONTHS[mon_match.group(1)]
        day_num = int(mon_match.group(2))
        year = local_today.year
        try:
            candidate = date(year, month, day_num)
        except ValueError:
            return None
        if candidate < local_today - timedelta(days=1):
            try:
                candidate = date(year + 1, month, day_num)
            except ValueError:
                return None
        return candidate

    return None


def _parse_number(token: str) -> float | None:
    cleaned = token.strip().lower()
    if cleaned in _WORD_NUMBERS:
        return float(_WORD_NUMBERS[cleaned])
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_duration(segment: str) -> tuple[int | None, str | None]:
    match = _DURATION_RE.search(segment)
    if not match:
        return None, None
    first = match.group(1).strip().lower()
    minutes = 0.0
    if first == "half an hour":
        minutes = 30.0
    else:
        num_unit = re.match(r"(an?|one|two|three|four|five|six|\d+(?:\.\d+)?)\s*([a-z]+)", first)
        if not num_unit:
            return None, None
        num = _parse_number(num_unit.group(1))
        unit = num_unit.group(2)
        if num is None:
            return None, None
        if unit.startswith("h"):
            minutes = num * 60.0
        else:
            minutes = num

    if match.group(3):
        extra = _parse_number(match.group(3))
        if extra is not None:
            minutes += extra

    rounded = int(round(minutes))
    if 1 <= rounded <= 1440:
        return rounded, match.group(0)
    return None, None


def _detect_category(text: str) -> str | None:
    lowered = text.lower()
    for category, keywords in _CATEGORY_KEYWORDS:
        for kw in keywords:
            if re.search(rf"\b{re.escape(kw)}\b", lowered):
                return category
    return None


def _detect_priority(text: str) -> Priority | None:
    lowered = text.lower()
    if re.search(r"\b(urgent|asap|critical|high priority|very important)\b", lowered):
        return "high"
    if re.search(r"\b(low priority|whenever|optional|no rush)\b", lowered):
        return "low"
    if re.search(r"\b(medium priority|important)\b", lowered):
        return "medium"
    return None


# Keep the fallback conservative. Only expand compact times in a clock phrase,
# and only infer a day part for a meal with a conventional time.
_CLOCK_PHRASE = re.compile(
    r"\b(at|by|before)\s+(\d{1,2})(?:[: ]?([0-5]\d))?(?:\s*([ap]\.?m\.?))?"
    r"(?=\s*(?:$|[,;.!?]|\b(?:today|tomorrow|for|with|and|then|remind|at|by)\b))",
    re.IGNORECASE,
)


def _meal_time(segment: str) -> str:
    meal = re.search(r"\b(breakfast|lunch|dinner)\b", segment, re.IGNORECASE)
    if not meal:
        return segment

    def resolve(match: re.Match[str]) -> str:
        prefix, raw_hour, minutes, period = match.groups()
        hour = int(raw_hour)
        if hour > 23 or (len(raw_hour) == 2 and raw_hour.startswith("0") and not period):
            return match.group()
        if not period:
            name = meal.group().lower()
            if name == "lunch" and hour in (12, 1, 2, 3):
                period = "PM"
            elif name == "breakfast" and 5 <= hour <= 11:
                period = "AM"
            elif name == "dinner" and 5 <= hour <= 11:
                period = "PM"
        return f"{prefix} {hour}:{minutes or '00'} {period or ''}".rstrip()

    return _CLOCK_PHRASE.sub(resolve, segment, count=1)


def _split_segments(text: str) -> list[str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    # Remove bullet markers at start of lines
    lines = [re.sub(r"^\s*[-*•\d]+[.)]?\s+", "", line).strip() for line in normalized.split("\n")]
    chunks: list[str] = []
    for line in lines:
        if not line:
            continue
        # Split on semicolons, commas, " and then ", " then ", and " and "
        parts = re.split(
            r"\s*(?:;|,\s*(?:and\s+)?|\band\s+then\b|\bthen\b|\band\b|\balso\b)\s*",
            line,
            flags=re.IGNORECASE,
        )
        for part in parts:
            cleaned = part.strip(" .,;:-")
            if cleaned:
                chunks.append(cleaned)
    return chunks


def _clean_title(raw_segment: str, removable_spans: list[str]) -> str:
    text = raw_segment
    for span in removable_spans:
        if not span:
            continue
        # Keep meaningful verb in "submit by 10 AM" -> strip only the time part if preceded by verb
        if re.match(r"^(submit|finish|complete)\s+by\b", span, re.IGNORECASE):
            verb = span.split()[0]
            text = re.sub(re.escape(span), verb, text, count=1, flags=re.IGNORECASE)
        else:
            text = re.sub(re.escape(span), " ", text, count=1, flags=re.IGNORECASE)

    # Strip leftover prepositions/punctuation at boundaries and filler prefixes
    text = re.sub(r"\s+", " ", text).strip(" ,.;:-")
    text = _LEAD_FILLER_RE.sub("", text).strip(" ,.;:-")
    text = re.sub(r"\b(?:by|at|on|for|before|due|priority|urgent|asap)\s*$", "", text, flags=re.IGNORECASE).strip(" ,.;:-")
    text = re.sub(r"\s+", " ", text).strip()

    if not text:
        text = re.sub(r"\s+", " ", raw_segment).strip(" ,.;:-")
    if len(text) > 160:
        text = text[:157].rstrip() + "..."
    return text[0].upper() + text[1:] if text else "Untitled task"


class RuleBasedProvider(TaskExtractionProvider):
    """Deterministic limited parser fallback when Gemini is unconfigured or unavailable."""

    name: Literal["rule_based"] = "rule_based"

    async def extract(
        self,
        *,
        text: str,
        reference_now: datetime,
        selected_date: date,
        timezone_name: str,
        default_reminder_minutes: int,
    ) -> tuple[list[DraftTask], list[str]]:
        tz = get_zoneinfo(timezone_name)
        local_today = reference_now.astimezone(tz).date()
        top_warnings: list[str] = []

        # Detect a leading shared date like "Tomorrow I need to ..."
        shared_date: date | None = None
        working_text = text.strip()
        prefix_match = _GLOBAL_DATE_PREFIX_RE.match(working_text)
        if prefix_match:
            parsed_shared = _parse_date_phrase(prefix_match.group(1), local_today)
            if parsed_shared is not None:
                shared_date = parsed_shared
                working_text = working_text[prefix_match.end() :].strip()

        raw_segments = _split_segments(working_text)
        # A pause in dictation can separate a time from the task it describes.
        merged_segments: list[str] = []
        leading_time = ""
        for seg in raw_segments:
            if _SCHEDULED_TIME_RE.fullmatch(seg) or _DEADLINE_TIME_RE.fullmatch(seg):
                if merged_segments:
                    merged_segments[-1] += " " + seg
                else:
                    leading_time = seg
            elif merged_segments and re.fullmatch(r"remind\s+me\s+.+", seg, re.IGNORECASE):
                merged_segments[-1] += " " + seg
            else:
                merged_segments.append((leading_time + " " + seg).strip())
                leading_time = ""
        if leading_time:
            return [], ["Include a task with the time, for example 'Call Maya at 10 AM'."]

        drafts: list[DraftTask] = []
        for segment in merged_segments:
            if len(drafts) >= MAX_DRAFTS:
                top_warnings.append(f"Reached maximum of {MAX_DRAFTS} draft tasks; extra items were truncated.")
                break

            warnings: list[str] = []
            needs_confirmation = False
            removable: list[str] = []

            segment = _meal_time(segment)

            # Date resolution
            task_date: date | None = None
            date_match = _INLINE_DATE_RE.search(segment)
            if date_match:
                parsed_date = _parse_date_phrase(date_match.group(1), local_today)
                if parsed_date is not None:
                    task_date = parsed_date
                    removable.append(date_match.group(0))
            if task_date is None:
                task_date = shared_date if shared_date is not None else selected_date

            # Explicit reminder
            explicit_remind_time: time | None = None
            explicit_lead_minutes: int | None = None
            rem_match = _EXPLICIT_REMIND_RE.search(segment)
            request_prefix = re.search(
                r"\b(?:you should\s+)?(?:remind me|notify me|(?:set|add|create) (?:a )?reminder)(?:\s+to)?\b",
                segment, re.IGNORECASE,
            )
            reminder_requested = bool(request_prefix or rem_match)
            if rem_match:
                removable.append(rem_match.group(0))
                if rem_match.group(1):
                    rt, amb, lbl = _parse_time_token(rem_match.group(1))
                    if amb:
                        needs_confirmation = True
                        warnings.append(f"Ambiguous reminder time '{lbl}' — please confirm AM or PM.")
                    else:
                        explicit_remind_time = rt
                elif rem_match.group(2) and rem_match.group(3):
                    num = _parse_number(rem_match.group(2))
                    if num is not None:
                        explicit_lead_minutes = int(num * 60) if rem_match.group(3).lower().startswith("h") else int(num)

            # Duration
            duration_minutes, dur_span = _parse_duration(segment)
            if dur_span:
                removable.append(dur_span)

            # Time range ("from 2 PM to 3 PM")
            scheduled_at: datetime | None = None
            due_at: datetime | None = None
            range_match = _RANGE_RE.search(segment)
            if range_match:
                removable.append(range_match.group(0))
                st, s_amb, s_lbl = _parse_time_token(range_match.group(1))
                et, e_amb, e_lbl = _parse_time_token(range_match.group(2))
                if s_amb or e_amb or st is None or et is None:
                    needs_confirmation = True
                    warnings.append(f"Ambiguous time range '{s_lbl} - {e_lbl}' — please confirm AM/PM.")
                else:
                    scheduled_at, dst_amb = resolve_local_datetime_to_utc(task_date, st, timezone_name)
                    if dst_amb:
                        needs_confirmation = True
                        warnings.append("Local time falls near a daylight-saving change — please confirm.")
                    if duration_minutes is None:
                        diff_min = int((datetime.combine(task_date, et) - datetime.combine(task_date, st)).total_seconds() // 60)
                        if 1 <= diff_min <= 1440:
                            duration_minutes = diff_min

            # Deadline ("by 10 AM", "before 5 PM", "due by ...")
            cleaned_for_time = segment
            if rem_match:
                cleaned_for_time = cleaned_for_time.replace(rem_match.group(0), " ")
            if range_match:
                cleaned_for_time = cleaned_for_time.replace(range_match.group(0), " ")

            deadline_match = _DEADLINE_TIME_RE.search(cleaned_for_time)
            if deadline_match:
                removable.append(deadline_match.group(0))
                dt_time, d_amb, d_lbl = _parse_time_token(deadline_match.group(1))
                if d_amb or dt_time is None:
                    needs_confirmation = True
                    warnings.append(f"Ambiguous deadline time '{d_lbl}' — please confirm AM or PM.")
                else:
                    due_at, dst_amb = resolve_local_datetime_to_utc(task_date, dt_time, timezone_name)
                    if dst_amb:
                        needs_confirmation = True
                        warnings.append("Deadline falls near a daylight-saving change — please confirm.")
                cleaned_for_time = cleaned_for_time.replace(deadline_match.group(0), " ")

            # Scheduled start ("at 3:40 PM", "meeting at 6 pm")
            if scheduled_at is None:
                sched_match = _SCHEDULED_TIME_RE.search(cleaned_for_time)
                if sched_match:
                    removable.append(sched_match.group(0))
                    st_time, s_amb, s_lbl = _parse_time_token(sched_match.group(1))
                    if s_amb or st_time is None:
                        needs_confirmation = True
                        warnings.append(f"Ambiguous time '{s_lbl}' — please confirm AM or PM.")
                    else:
                        scheduled_at, dst_amb = resolve_local_datetime_to_utc(task_date, st_time, timezone_name)
                        if dst_amb:
                            needs_confirmation = True
                            warnings.append("Scheduled time falls near a daylight-saving change — please confirm.")

            # Reminder suggestion (editable only; never auto-saved)
            suggested_remind_at: datetime | None = None
            anchor = scheduled_at or due_at
            if explicit_remind_time is not None:
                candidate, dst_amb = resolve_local_datetime_to_utc(task_date, explicit_remind_time, timezone_name)
                if dst_amb:
                    needs_confirmation = True
                    warnings.append("Suggested reminder time falls near a daylight-saving change — please confirm.")
                if candidate > reference_now:
                    suggested_remind_at = candidate
            elif explicit_lead_minutes is not None and anchor is not None:
                candidate = anchor - timedelta(minutes=explicit_lead_minutes)
                if candidate > reference_now:
                    suggested_remind_at = candidate
            elif reminder_requested:
                suggested_remind_at = anchor if anchor and anchor > reference_now and not rem_match else None
            elif anchor is not None and default_reminder_minutes > 0:
                candidate = anchor - timedelta(minutes=default_reminder_minutes)
                if candidate > reference_now:
                    suggested_remind_at = candidate

            if request_prefix:
                removable.append(request_prefix.group())
            title = _clean_title(segment, removable)
            priority = _detect_priority(segment)
            category = _detect_category(segment)

            drafts.append(
                DraftTask(
                    title=title,
                    description=None,
                    plan_date=task_date,
                    category=category,
                    priority=priority,
                    scheduled_at=scheduled_at,
                    due_at=due_at,
                    estimated_duration_minutes=duration_minutes,
                    reminder_requested=reminder_requested,
                    suggested_remind_at=suggested_remind_at,
                    needs_confirmation=needs_confirmation,
                    warnings=warnings,
                )
            )

        if not drafts:
            fallback_title = text.strip()[:160] or "New task"
            drafts.append(
                DraftTask(
                    title=fallback_title,
                    description=None,
                    plan_date=selected_date,
                    category=None,
                    priority=None,
                    scheduled_at=None,
                    due_at=None,
                    estimated_duration_minutes=None,
                    suggested_remind_at=None,
                    needs_confirmation=True,
                    warnings=["Could not split into structured tasks — please review and edit manually."],
                )
            )

        return drafts, top_warnings
