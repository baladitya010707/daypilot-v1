"""Request-local timings. Never record paths, user identifiers or payloads."""
from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter


@dataclass
class Timing:
    auth: float = 0
    db_start: float = 0
    db_end: float = 0
    calls: int = 0

    def header(self, start: float) -> str:
        # Wall time from the first read to the last response, including overlapping reads.
        db = self.db_end - self.db_start
        return (f"auth;dur={self.auth*1000:.1f}, db;dur={db*1000:.1f};desc=\"{self.calls} calls\", "
                f"endpoint;dur={(perf_counter()-start)*1000:.1f}")


timing: ContextVar[Timing | None] = ContextVar("timing", default=None)
