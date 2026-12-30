#!/usr/bin/env python3
"""
sourcer_search.py - daily sweep of company career feeds for the jobs you chose in Search settings.

Reads public job feeds straight from each company's own applicant tracking
system (Greenhouse, Ashby, Lever). No job boards, no logins, no API keys,
standard library only (Python 3.9+).

Usage:
  python sourcer_search.py                # last 24 hours
  python sourcer_search.py --hours 72     # wider window
  python sourcer_search.py --selftest     # offline check of the parsing/filtering

Outputs (in ./results):
  digest-YYYY-MM-DD.md       what's new, with links and Pacific-time dates
  all_open_sourcer_roles.csv every matching open role seen this run
State (./state.json) remembers which boards work and when each role was first
seen, so reposted/refreshed old roles are flagged instead of looking new.
"""
import argparse, csv, json, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
STATE = HERE / "state.json"
RESULTS = HERE / "results"
COMPANIES = HERE / "companies.txt"

# What to look for comes from data/search.json (the app's "Search settings" screen) via searchprefs.py.
# Run on its own without the app, this script falls back to the built-in sourcer example below.
for _p in (HERE.parent, HERE.parent / "job-tracker", HERE / "job-tracker"):
    if (_p / "searchprefs.py").exists():
        sys.path.insert(0, str(_p)); break
try:
    import searchprefs
except ImportError:
    searchprefs = None
EXAMPLE_PREFS = {"include": ["sourcer", "sourcing", "talent research"],
                 "exclude": ["strategic sourc", "procurement", "supply", "commodity", "global sourcing", "category", "outsourc", "resourc",
                             "open source", "open-source", "crowdsourc", "data sourc", "sourcing engineer", "materials", "construction", "buyer", "vendor"],
                 "work_type": "any"}


def get_matcher(wide=False):
    """Returns (matcher, None), or (None, message) when no search has been set up yet."""
    if searchprefs is None:
        p = dict(EXAMPLE_PREFS)
        if wide: p["include"] = p["include"] + ["recruit"]
        return _Fallback(p), None
    p = searchprefs.load()
    if not p: return None, "No search is set up yet. Open Jobby, click Search settings, and choose the job titles you want."
    if wide: p["include"] = p["include"] + ["recruit"]
    return searchprefs.Matcher(p), None


class _Fallback:
    """Same behaviour as searchprefs.Matcher for the example list when searchprefs.py is not next to this script."""
    def __init__(self, p):
        self.inc = [re.compile(r"(?<![a-z0-9])" + re.escape(w.lower())) for w in p["include"]]; self.exc = [w.lower() for w in p["exclude"]]
    def ok(self, title, *texts):
        t = title.lower(); return any(r.search(t) for r in self.inc) and not any(x in t for x in self.exc)

try:
    from zoneinfo import ZoneInfo
    PACIFIC = ZoneInfo("America/Los_Angeles")
except Exception:  # Windows without tzdata: fixed UTC-8 (off by 1h in summer)
    PACIFIC = timezone(timedelta(hours=-8))


def http_json(url, timeout=15):
    req = Request(url, headers={"User-Agent": "sourcer-search/1.0"})
    with urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def parse_dt(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000, tz=timezone.utc)
    s = str(v).replace("Z", "+00:00")
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        s = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], s)
        d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


# ---- one fetcher per applicant tracking system -> list of normalized dicts ----
def fetch_gh(slug, get=http_json):
    data = get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    for j in data.get("jobs", []):
        loc = (j.get("location") or {}).get("name") or ""
        yield dict(company=slug, ats="greenhouse", id=str(j["id"]), title=j["title"],
                   location=loc, work_type="Remote" if "remote" in loc.lower() else "",
                   emp_type="", posted=j.get("first_published") or j.get("updated_at"),
                   updated=j.get("updated_at") or "", url=j.get("absolute_url", ""))


def fetch_ab(slug, get=http_json):
    data = get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
        wt = j.get("workplaceType") or ("Remote" if j.get("isRemote") else "")
        yield dict(company=slug, ats="ashby", id=str(j["id"]), title=j["title"],
                   location="; ".join(l for l in locs if l), work_type=wt,
                   emp_type=j.get("employmentType") or "", posted=j.get("publishedAt"),
                   url=j.get("jobUrl", ""))


def fetch_lv(slug, get=http_json):
    data = get(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    for j in data:
        c = j.get("categories") or {}
        yield dict(company=slug, ats="lever", id=str(j["id"]), title=j["text"],
                   location=c.get("location") or "", work_type=(j.get("workplaceType") or "").title(),
                   emp_type=c.get("commitment") or "", posted=j.get("createdAt"),
                   url=j.get("hostedUrl", ""))


FETCHERS = {"gh": fetch_gh, "ab": fetch_ab, "lv": fetch_lv}


def load_slugs():
    slugs = []
    if not COMPANIES.exists():
        return slugs
    for line in COMPANIES.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("#"):
            continue
        slugs += line.split()
    return list(dict.fromkeys(slugs))


def why_failed(e):
    """A short, plain reason a job site could not be read. "notfound" means the site answered and has no such company."""
    if isinstance(e, HTTPError):
        return "notfound" if e.code == 404 else f"the job site answered with error {e.code}"
    if "CERTIFICATE_VERIFY_FAILED" in str(e): return "this computer could not confirm the site's security certificate"
    if isinstance(e, (URLError, OSError)): return "no connection to the job site"
    return "the job site sent something Jobby could not read"


def _fetch(ats, slug, get):
    """One board, with one more try when the site is only busy for a moment."""
    try: return list(FETCHERS[ats](slug, get))
    except HTTPError as e:
        if e.code != 429 and e.code < 500: raise
        time.sleep(2)
        return list(FETCHERS[ats](slug, get))


def sweep_company(slug, ats_known, retry_unknown, get=http_json):
    """Returns (slug, [ats that worked], [jobs], problem). problem is None when every board asked could be read,
    "notfound" when every site said it has no such company, otherwise the reason one could not be read."""
    order = ats_known if ats_known else (list(FETCHERS) if retry_unknown else [])
    worked, jobs, errors = [], [], []
    for k in order:
        try:
            jobs += _fetch(k, slug, get)
            worked.append(k)
        except Exception as e:
            errors.append(why_failed(e))
    real = [x for x in errors if x != "notfound"]
    if real and (ats_known or not worked): return slug, worked, jobs, real[0]
    return slug, worked, jobs, "notfound" if errors and not worked else None


def match(job, matcher):
    return matcher.ok(job["title"], job["emp_type"], job["location"], job["work_type"])


def tags(job):
    txt = " ".join([job["location"], job["work_type"], job["emp_type"], job["title"]]).lower()
    out = []
    if "remote" in txt: out.append("remote")
    if "hybrid" in txt: out.append("hybrid")
    if re.search(r"contract|temporary|temp |freelance|fixed term|seasonal", txt): out.append("contract/temp")
    return ", ".join(out) or "unspecified"


def fmt(dt):
    return dt.astimezone(PACIFIC).strftime("%a %b %d, %I:%M %p PT").replace(" 0", " ") if dt else "unknown"


def run(args, get=http_json, slugs=None, now=None, matcher=None):
    now = now or datetime.now(timezone.utc)
    if matcher is None:
        matcher, why = get_matcher(args.include_recruiters)
        if matcher is None: raise SystemExit(why)
    cutoff = now - timedelta(hours=args.hours)
    slugs = slugs if slugs is not None else load_slugs()
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    boards = state.setdefault("boards", {})      # slug -> {"ats": [...], "checked": iso}
    seen = state.setdefault("first_seen", {})    # company:id -> iso
    baseline = not seen
    retry_after = now - timedelta(days=7)

    def todo(slug):
        b = boards.get(slug)
        if b and b.get("ats"):
            return slug, b["ats"], True
        # Only a confirmed "no such company" is left alone for a week. Anything else (no connection, a busy site, or an
        # entry from an older Jobby that did not record the difference) is tried again on every sweep.
        retry = not b or not b.get("notfound") or not b.get("checked") or parse_dt(b["checked"]) < retry_after
        return slug, [], retry

    with ThreadPoolExecutor(max_workers=12) as ex:
        results = list(ex.map(lambda a: sweep_company(a[0], a[1], a[2], get), map(todo, slugs)))

    all_jobs, live = [], 0
    unread = {}                                  # slug -> why it could not be read this time
    for slug, worked, jobs, problem in results:
        b = boards.setdefault(slug, {"ats": []})
        if worked:
            # keep every board that ever worked: one of two failing today does not mean it is gone
            b.update(ats=list(dict.fromkeys((b.get("ats") or []) + worked)), checked=now.isoformat(), open=len(jobs)); live += 1
            b.pop("notfound", None)
        elif problem == "notfound":
            b["checked"] = now.isoformat(); b["notfound"] = True
        if problem and problem != "notfound": b["error"] = unread[slug] = problem
        else: b.pop("error", None)
        b.setdefault("open", 0)
        all_jobs += [j for j in jobs if match(j, matcher)]

    fresh, newly_seen = [], []
    for j in all_jobs:
        key = f"{j['company']}:{j['id']}"
        j["posted_dt"] = parse_dt(j["posted"])
        j["tags"] = tags(j)
        first = key not in seen
        if first:
            seen[key] = now.isoformat()
        if j["posted_dt"] and j["posted_dt"] >= cutoff:
            fresh.append(j)
        elif first and not baseline:
            newly_seen.append(j)

    state["last_run"] = now.isoformat()
    if not args.selftest:
        STATE.write_text(json.dumps(state, indent=1))
        RESULTS.mkdir(exist_ok=True)
    fresh.sort(key=lambda j: j["posted_dt"], reverse=True)
    all_jobs.sort(key=lambda j: j["posted_dt"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)

    def block(j):
        return (f"- **{j['title']}** - {j['company']}\n"
                f"  - Posted: {fmt(j['posted_dt'])} | Type: {j['tags']}\n"
                f"  - Location: {j['location'] or 'not listed'} {('| ' + j['emp_type']) if j['emp_type'] else ''}\n"
                f"  - Link: {j['url']}\n")

    md = [f"# Matching roles - {now.astimezone(PACIFIC).strftime('%A %b %d, %Y %I:%M %p PT')}",
          f"Window: last {args.hours} hours | boards reached: {live}/{len(slugs)} | matching open roles: {len(all_jobs)}", ""]
    md += [f"## Posted in the last {args.hours} hours ({len(fresh)})", ""]
    md += [block(j) for j in fresh] or ["None.\n"]
    if baseline:
        md += ["", "_First run: baseline saved. From the next run on, roles that are new to this tracker but were published earlier (reposts or refreshes) will be listed separately._"]
    else:
        md += ["", f"## New to this tracker but published earlier - likely reposts/refreshes ({len(newly_seen)})", ""]
        md += [block(j) for j in newly_seen] or ["None.\n"]
    md += ["", "## Other matching open roles on watched boards (newest first, top 25)", ""]
    md += [f"- {fmt(j['posted_dt'])} - {j['title']} - {j['company']} ({j['tags']}) {j['url']}" for j in all_jobs[:25]]
    text = "\n".join(md) + "\n"

    if not args.selftest:
        (RESULTS / "last_run.json").write_text(json.dumps({"when": now.isoformat(), "companies": len(slugs), "reached": live,
                                                           "matching": len(all_jobs), "fresh": len(fresh), "hours": args.hours, "unread": unread}), encoding="utf-8")
        (RESULTS / f"digest-{now.astimezone(PACIFIC).strftime('%Y-%m-%d')}.md").write_text(text, encoding="utf-8")
        with open(RESULTS / "all_open_sourcer_roles.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["posted_pt", "company", "title", "type", "location", "url", "posted_on", "updated_on"])
            for j in all_jobs:
                up = parse_dt(j.get("updated")) if j.get("updated") else None
                w.writerow([fmt(j["posted_dt"]), j["company"], j["title"], j["tags"], j["location"], j["url"],
                            j["posted_dt"].astimezone().date().isoformat() if j["posted_dt"] else "",
                            up.astimezone().date().isoformat() if up else ""])
    return text, fresh, all_jobs


def selftest():
    """Offline check using fake feeds: no network, writes nothing."""
    now = datetime(2026, 12, 7, 17, 0, tzinfo=timezone.utc)
    def fake(url, timeout=15):
        if "greenhouse" in url:
            return {"jobs": [
                {"id": 1, "title": "Technical Sourcer", "location": {"name": "Remote (US)"}, "first_published": "2026-12-07T10:00:00-05:00", "absolute_url": "https://x/1"},
                {"id": 2, "title": "Strategic Sourcing Manager", "location": {"name": "NY"}, "first_published": "2026-12-07T10:00:00-05:00", "absolute_url": "https://x/2"},
                {"id": 3, "title": "Talent Sourcer", "location": {"name": "NY"}, "first_published": "2026-10-01T10:00:00-05:00", "absolute_url": "https://x/3"}]}
        if "ashby" in url:
            return {"jobs": [{"id": "a", "title": "Sourcer (Contract)", "location": "SF", "workplaceType": "Hybrid", "employmentType": "Contract", "publishedAt": "2026-12-07T01:00:00.000+00:00", "jobUrl": "https://x/a"}]}
        raise OSError("404")
    class A: hours = 24; include_recruiters = False; selftest = True
    text, fresh, allj = run(A, get=fake, slugs=["acme"], now=now, matcher=_Fallback(EXAMPLE_PREFS))
    assert len(allj) == 3 and len(fresh) == 2, (len(allj), len(fresh))
    assert {j["id"] for j in fresh} == {"1", "a"}
    assert "contract/temp" in [j for j in fresh if j["id"] == "a"][0]["tags"]
    print(text)
    print("SELFTEST OK")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=24)
    ap.add_argument("--include-recruiters", action="store_true", help="also match titles with recruit (adds it to your Search settings for this run)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest(); sys.exit(0)
    a.selftest = False
    t0 = time.time()
    text, fresh, _ = run(a)
    print(text)
    print(f"Done in {time.time() - t0:.0f}s. {len(fresh)} new role(s) in the last {a.hours}h. Digest saved in the results folder.")
