"""Live check: are the real job sites still answering the way Jobby expects?

Job sites change their data formats without warning, and when they do, sweeps quietly stop finding jobs.
This asks each kind of site Jobby reads for one well-known company's jobs and checks the answer has the
expected shape. It runs once a week on GitHub (see .github/workflows/qa.yml) and can be run by hand:

  python tests/live_sources_check.py

Exits with an error if any source is broken. A site that only refused because of bot protection or rate
limits is reported as a warning, not a failure, because that depends on where the check runs from.
"""
import json, sys, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "sourcer-search"))
import sourcer_search as S, extra_sources as X, board_sources as B

ok, warn, bad = [], [], []


def check(name, fn):
    try:
        n, note = fn()
        (ok if n > 0 else bad).append(f"{name}: {n} jobs{(' - ' + note) if note else ''}" if n > 0 else f"{name}: answered, but with no jobs {note}")
    except X.Blocked as e: warn.append(f"{name}: refused ({e})")
    except urllib.error.HTTPError as e:
        (warn if e.code in (403, 429) else bad).append(f"{name}: HTTP {e.code}")
    except Exception as e: bad.append(f"{name}: {type(e).__name__}: {str(e)[:200]}")


def fields(rows, need):
    missing = [k for k in need if not all(r.get(k) for r in rows[:20])]
    if missing: raise ValueError("jobs are missing " + ", ".join(missing) + " (the site may have changed its format)")
    return len(rows), ""


check("Greenhouse (Airbnb)", lambda: fields(list(S.fetch_gh("airbnb")), ["id", "title", "url", "posted"]))
check("Lever (Palantir)", lambda: fields(list(S.fetch_lv("palantir")), ["id", "title", "url", "posted"]))
check("Ashby (OpenAI)", lambda: fields(list(S.fetch_ab("openai")), ["id", "title", "url", "posted"]))


def workday():
    d = X._call("https://salesforce.wd12.myworkdayjobs.com/wday/cxs/salesforce/External_Career_Site/jobs",
                {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "recruiter"}, X.http)
    posts = d.get("jobPostings")
    if not isinstance(posts, list): raise ValueError("no jobPostings list in the answer")
    if posts and not all(p.get("title") and p.get("externalPath") for p in posts): raise ValueError("job postings lack title or externalPath")
    return len(posts), f"total {d.get('total')}"
check("Workday (Salesforce)", workday)


def amazon():
    d = X.http("https://www.amazon.jobs/en/search.json?base_query=recruiter&result_limit=10&sort=recent&country%5B%5D=USA")
    jobs = d.get("jobs")
    if not isinstance(jobs, list): raise ValueError("no jobs list in the answer")
    return fields(jobs, ["title", "job_path", "posted_date"])
check("Amazon", amazon)


def remoteok():
    d = B.get("https://remoteok.com/api")
    jobs = [j for j in d if isinstance(j, dict) and "position" in j]
    return fields(jobs, ["position", "company", "url", "date"])
check("Remote OK", remoteok)


def jobicy():
    d = B.get("https://jobicy.com/api/v2/remote-jobs?count=20&geo=usa")
    return fields(d.get("jobs") or [], ["jobTitle", "companyName", "url", "pubDate"])
check("Jobicy", jobicy)

print("Working:\n  " + "\n  ".join(ok or ["(none)"]))
if warn: print("Refused this time (often rate limits; not counted as broken):\n  " + "\n  ".join(warn))
if bad: print("BROKEN:\n  " + "\n  ".join(bad))
summary = {"working": ok, "refused": warn, "broken": bad}
Path(ROOT / "tests" / "live_sources_result.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
sys.exit(1 if bad else 0)
