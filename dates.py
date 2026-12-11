"""Turn the many ways job sites write dates into one plain date (YYYY-MM-DD), so jobs can be sorted and filtered by when
they were posted or updated. Stdlib only, no network.

  to_iso("2026-12-08T11:01:19-05:00")    -> "2026-12-08"
  to_iso("Wed Dec 9, 1:46 PM PT", ref)   -> "2026-12-09"   (no year: the latest one not after ref)
  to_iso("Posted 3 Days Ago", ref)        -> three days before ref
  to_iso("December  8, 2026")             -> "2026-12-08"
Anything it cannot read gives "" rather than a guess."""
import re
from datetime import date, datetime, timedelta, timezone

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _ref(ref):
    if isinstance(ref, date): return ref
    try: return date.fromisoformat(str(ref)[:10])
    except (TypeError, ValueError): return date.today()


def to_iso(value, ref=None):
    ref = _ref(ref)
    if value is None or value == "": return ""
    if isinstance(value, (int, float)) and value > 1e9:        # epoch, seconds or milliseconds (Lever, Remote OK)
        v = value / 1000 if value > 1e11 else value
        return datetime.fromtimestamp(v, tz=timezone.utc).astimezone().date().isoformat()
    s = re.sub(r"\s+", " ", str(value)).strip(); low = s.lower()
    if re.fullmatch(r"\d{10,13}", s): return to_iso(int(s), ref)
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?)?", s)
    if m:
        try:
            if m.group(4) and m.group(7):     # a full timestamp with a zone: show the day it was where you are
                z = m.group(7).replace("Z", "+00:00")
                if len(z) == 5: z = z[:3] + ":" + z[3:]
                return datetime.fromisoformat(f"{m.group(1)}-{m.group(2)}-{m.group(3)}T{m.group(4)}:{m.group(5)}:{m.group(6) or '00'}{z}").astimezone().date().isoformat()
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError: return ""
    if "today" in low or "just posted" in low or low in ("now", "new"): return ref.isoformat()
    if "yesterday" in low: return (ref - timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\+?\s*(hour|day|week|month|year)s?\b", low)
    if m and not re.search(r"\b(19|20)\d{2}\b", low):
        n, unit = int(m.group(1)), m.group(2)
        days = {"hour": 0, "day": n, "week": 7 * n, "month": 30 * n, "year": 365 * n}[unit]
        return (ref - timedelta(days=days)).isoformat()
    m = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?\b(?:,? ((?:19|20)\d{2}))?", low)
    if m:
        mo, d = MONTHS[m.group(1)], int(m.group(2))
        try:
            if m.group(3): return date(int(m.group(3)), mo, d).isoformat()
            y = ref.year if (mo, d) <= (ref.month, ref.day + 1) else ref.year - 1
            return date(y, mo, d).isoformat()
        except ValueError: return ""
    return ""
