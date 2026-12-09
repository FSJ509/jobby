"""What jobs to look for. One small settings file (data/search.json) read by the sweep scripts and edited from the app's
"Search settings" screen. Stdlib only.

  include        job-title words or phrases; a role is kept when its title has a word that STARTS with one of them
  exclude        words that must NOT appear anywhere in the title (matched as plain text, so "sourc" also hides "outsourcing")
  work_type      any | full_time | part_time | contract
  include_unspecified  for part_time / contract: also keep roles whose listing does not say either way
  remote_only    keep only roles that say remote
Nothing here leaves the computer."""
import json, re
from pathlib import Path

FILE = Path(__file__).resolve().parent / "data" / "search.json"
HERE = Path(__file__).resolve().parent


def dev_layout():
    """True only in the author's own folder layout (job-watch/job-tracker next to job-watch/sourcer-search). An installed copy keeps
    everything inside its own folder and never reads or writes next to it."""
    return HERE.name == "job-tracker" and (HERE.parent / "sourcer-search").exists()


def sweep_dir():
    return HERE.parent / "sourcer-search" if dev_layout() else HERE / "sourcer-search"


WORK_TYPES = ("any", "full_time", "part_time", "contract")
MAX_TERMS, MAX_LEN = 40, 60

PRESETS = [
    {"id": "recruiting", "name": "Recruiting and sourcing",
     "include": ["sourcer", "recruiter", "recruiting", "talent acquisition", "talent partner"],
     "exclude": ["strategic sourcing", "procurement", "supply", "category", "buyer", "vendor", "outsourc", "coordinator", "sales"]},
    {"id": "software", "name": "Software engineering",
     "include": ["software engineer", "developer", "backend", "frontend", "full stack", "full-stack"],
     "exclude": ["intern", "manager", "director", "sales"]},
    {"id": "support", "name": "Customer support and success",
     "include": ["customer support", "customer success", "support specialist", "support agent", "support engineer", "customer service"],
     "exclude": ["manager", "director", "sales"]},
    {"id": "marketing", "name": "Marketing and content",
     "include": ["marketing", "content", "copywriter", "social media", "community"],
     "exclude": ["manager", "director", "vp"]},
    {"id": "data", "name": "Data and analytics",
     "include": ["data analyst", "data scientist", "analytics", "business intelligence", "data engineer"],
     "exclude": ["manager", "director", "intern"]},
    {"id": "design", "name": "Design",
     "include": ["designer", "ux", "ui designer", "product design"],
     "exclude": ["manager", "director", "intern"]},
]

PART = re.compile(r"part[- ]?time|hourly|per diem|seasonal|weekends?\b|evenings?\b|flexible hours|\bgig\b", re.I)
CONTRACT = re.compile(r"contract|temporary|\btemp\b|freelance|fixed[- ]term|seasonal|\bgig\b|1099|per diem", re.I)
REMOTE = re.compile(r"remote|work from home|\bwfh\b|anywhere|distributed|telecommut", re.I)


def _terms(v):
    if isinstance(v, str): v = re.split(r"[\n,;]+", v)
    out = []
    for x in (v or []):
        x = re.sub(r"[\x00-\x1f]", " ", str(x)); x = re.sub(r"\s+", " ", x).strip()[:MAX_LEN]
        if x and x.lower() not in [o.lower() for o in out]: out.append(x)
    return out[:MAX_TERMS]


def clean(d):
    d = d if isinstance(d, dict) else {}
    wt = d.get("work_type") if d.get("work_type") in WORK_TYPES else "any"
    return {"include": _terms(d.get("include")), "exclude": _terms(d.get("exclude")), "work_type": wt,
            "include_unspecified": bool(d.get("include_unspecified")), "remote_only": bool(d.get("remote_only"))}


def load(path=None):
    """The saved settings, or None when the person has not set up a search yet."""
    try: d = clean(json.loads(Path(path or FILE).read_text(encoding="utf-8-sig")))
    except Exception: return None
    return d if d["include"] else None


def save(d, path=None):
    d = clean(d)
    if not d["include"]: raise ValueError("Add at least one job-title word to look for.")
    p = Path(path or FILE); p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp"); tmp.write_text(json.dumps(d, indent=2), encoding="utf-8"); tmp.replace(p)
    return d


class Matcher:
    def __init__(self, prefs):
        self.p = clean(prefs)
        self.inc = [re.compile(r"(?<![a-z0-9])" + re.escape(w.lower())) for w in self.p["include"]]
        self.exc = [w.lower() for w in self.p["exclude"]]

    def terms(self): return list(self.p["include"])

    def title_ok(self, title):
        t = (title or "").lower()
        return bool(self.inc) and any(r.search(t) for r in self.inc) and not any(x in t for x in self.exc)

    def type_ok(self, *texts):
        """Work-type and remote rules, judged on whatever the listing says (title, type, location)."""
        txt = " ".join(str(x or "") for x in texts)
        if self.p["remote_only"] and not REMOTE.search(txt): return False
        wt = self.p["work_type"]
        part, con = bool(PART.search(txt)), bool(CONTRACT.search(txt))
        if wt == "any": return True
        if wt == "full_time": return not (part or con)
        hit = part if wt == "part_time" else con
        return hit or (self.p["include_unspecified"] and not (part or con))

    def ok(self, title, *texts): return self.title_ok(title) and self.type_ok(title, *texts)


def matcher(prefs=None):
    p = prefs if prefs is not None else load()
    return Matcher(p) if p else None
