from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .config import TIMEZONE_MARKET, TIMEZONE_FIRM, PILOT_START, PILOT_END

ET = ZoneInfo(TIMEZONE_MARKET)
IST = ZoneInfo(TIMEZONE_FIRM)


def now_et() -> datetime:
    return datetime.now(timezone.utc).astimezone(ET)


def today_et() -> str:
    return now_et().date().isoformat()


def hhmm(dt: datetime) -> str:
    return dt.strftime("%H:%M")


def pilot_end(rules=None) -> str:
    """Effective last trading day: emailed instruction wins, then the repo variable.
    Empty string means open-ended."""
    return ((rules or {}).get("pilot_end_date") or PILOT_END or "").strip()


def in_pilot(date_str: str, rules=None) -> bool:
    end = pilot_end(rules)
    return PILOT_START <= date_str and (not end or date_str <= end)


def is_last_day(date_str: str, rules=None) -> bool:
    end = pilot_end(rules)
    return bool(end) and date_str == end


def fmt_ist(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.astimezone(IST).strftime("%d %b %H:%M IST")
    except Exception:
        return iso


def trading_days_between(calendar_days: list, start_date: str, end_date: str) -> int:
    """Number of trading days elapsed from start_date to end_date (0 if same day)."""
    days = sorted(d for d in calendar_days if start_date < d <= end_date)
    return len(days)
