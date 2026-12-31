"""Resolve one explicit appointment date and time in Asia/Kolkata."""

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

KOLKATA = ZoneInfo("Asia/Kolkata")
_MONTHS = "january february march april may june july august september october november december".split()
_MONTH = "|".join(f"{month}|{month[:3]}" for month in _MONTHS)
_DAY = re.compile(
    rf"\b(?:\d{{4}}-\d{{2}}-\d{{2}}|tomorrow|today|kal|aaj)\b"
    rf"|(?<!\w)(?:कल|आज)(?!\w)"
    rf"|\b(?P<day>\d{{1,2}})\s+(?P<month>{_MONTH})(?!\w)(?:\s+(?P<year>\d{{4}})(?!\d|:))?"
)
_TIME = re.compile(
    r"\b(?P<noon>noon|midnight)\b"
    r"|(?<![\w:])(?:(?P<period>सुबह|दोपहर|शाम|subah|dopahar|shaam|sham)\s+)?"
    r"(?P<hour>\d{1,2})(?::(?P<minutes>\d{2}))?"
    r"(?P<suffix>\s*(?:am\b|pm\b|baje\b|बजे))?(?![\w:])"
)
_UNCERTAIN = re.compile(
    r"\b(?:not|or|maybe|between|if|either|cancel|around|approximately|ya|shayad|agar|mat)\b"
    r"|नहीं|या\s|शायद|अगर|रद्द|मत\s"
)
_FAULT_NEGATION = re.compile(
    r"\bnot\s+(?:cooling|heating|draining|working|spinning|starting|turning on)\b"
    r"|\b(?:thanda|garam)\s+nahi\b|(?:ठंडा|गर्म)\s+नहीं"
)
_OTHER_ZONE = re.compile(
    r"[+-]\d{2}:?\d{2}|\b(?:utc|gmt|est|edt|cst|cdt|mst|mdt|pst|pdt|cet|cest|bst|sgt|jst|aest)\b"
)


def _normalize(message: str) -> str:
    return re.sub(r"(?<=\d)t(?=\d)", " ", message.casefold())


def _times(text: str):
    return [
        match for match in _TIME.finditer(text)
        if any(match[name] for name in ("noon", "period", "minutes", "suffix"))
    ]


def mentions_service_time(message: str) -> bool:
    """Tell a missing time apart from a supplied but unusable time."""
    text = _normalize(message)
    return bool(
        _DAY.search(text) or _times(text)
        or re.search(r"\d\s*:\s*\d|\b(?:morning|afternoon|evening|night)\b|सुबह|दोपहर|शाम", text)
    )


def is_time_only(message: str) -> bool:
    """Recognize a date/time correction without carrying fields into a new request."""
    text = _DAY.sub(" ", _normalize(message))
    text = _TIME.sub(" ", text)
    remainder = re.sub(r"\b(?:at|on|please|ist|maybe|or|around|ya)\b", "", text)
    return mentions_service_time(message) and not remainder.strip(" \t.,!?।")


def _local_date(match: re.Match, today: date) -> date:
    if match["month"]:
        month = next(index for index, name in enumerate(_MONTHS, 1) if name.startswith(match["month"]))
        if match["year"]:
            return date(int(match["year"]), month, int(match["day"]))
        result = date(today.year, month, int(match["day"]))
        return result.replace(year=today.year + 1) if result < today else result
    if match[0][0].isdigit():
        return date.fromisoformat(match[0])
    return today + timedelta(days=int(match[0] in {"tomorrow", "कल", "kal"}))


def stated_service_day(message: str, received_at: datetime) -> date | None:
    text = _normalize(message)
    days = list(_DAY.finditer(text))
    if (
        received_at.utcoffset() is None
        or len(days) != 1
        or _UNCERTAIN.search(_FAULT_NEGATION.sub("", text))
    ):
        return None
    today = received_at.astimezone(KOLKATA).date()
    try:
        target = _local_date(days[0], today)
    except ValueError:
        return None
    return target if target >= today else None


def parse_reschedule_time(message: str, received_at: datetime, *, known_day: date | None = None) -> datetime | None:
    """Accept one future appointment start from 08:00 up to 20:00 IST."""
    text = _normalize(message)
    if received_at.utcoffset() is None or _UNCERTAIN.search(_FAULT_NEGATION.sub("", text)):
        return None
    days = list(_DAY.finditer(text))
    if len(days) > 1 or (not days and (known_day is None or not is_time_only(message))):
        return None
    remainder = _DAY.sub(" ", text)
    if _OTHER_ZONE.search(remainder):
        return None
    times = _times(remainder)
    if len(times) != 1:
        return None
    clock = times[0]
    if clock["noon"]:
        hour, minute = (12 if clock["noon"] == "noon" else 0), 0
    else:
        hour, minute = int(clock["hour"]), int(clock["minutes"] or 0)
        period = clock["period"]
        suffix = (clock["suffix"] or "").strip()
        if period or suffix in {"am", "pm"}:
            afternoon = period in {"दोपहर", "शाम", "dopahar", "shaam", "sham"}
            if not 1 <= hour <= 12 or (period and suffix in {"am", "pm"} and afternoon != (suffix == "pm")):
                return None
            hour = hour % 12 + (12 if afternoon or suffix == "pm" else 0)
    now = received_at.astimezone(KOLKATA)
    try:
        target_day = _local_date(days[0], now.date()) if days else known_day
        target = datetime.combine(target_day, datetime.min.time(), tzinfo=KOLKATA)
        target = target.replace(hour=hour, minute=minute)
    except ValueError:
        return None
    return target if target > now and 8 <= target.hour < 20 else None
