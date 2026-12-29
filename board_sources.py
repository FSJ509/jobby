"""Job-board lead discovery (stdlib only; searches the job-title words from Search settings). Boards are LEADS, not the source of truth: every lead is checked against the
company's own Greenhouse/Ashby/Lever careers feed (real URL, real post date, still open?) and leads that don't verify are
flagged. Companies that verify are appended to sourcer-search/companies.txt so the daily sweep watches them directly.
Boards used (public feeds that ask for attribution, which the app shows as "via <board>"): Remote OK, Jobicy.
Optional: Adzuna (set ADZUNA_APP_ID and ADZUNA_APP_KEY). LinkedIn/Indeed/Glassdoor are NOT scraped (their terms forbid it)."""
import csv, json, os, re, sys, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
import searchprefs, dates
SWEEP = searchprefs.sweep_dir()
OUT = SWEEP / "results" / "board_leads.csv"
UA = {"User-Agent": "Mozilla/5.0 (JobTracker personal job search)"}
def get(url, timeout=25):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

def _m(): return searchprefs.matcher()      # re-read on every call, so Search settings changes apply at once

def keep(t, *more):
    m = _m(); return bool(m and m.ok(t, *more))

def words():
    m = _m(); return (m.terms() if m else [])[:8]

def remoteok(g=get):
    out = []
    for j in g("https://remoteok.com/api"):
        if not isinstance(j, dict) or "position" not in j: continue
        if not keep(j["position"], j.get("location", "")): continue
        comp = f"${j['salary_min']:,}-${j['salary_max']:,}" if j.get("salary_min") and j.get("salary_max") else ""
        out.append(dict(company=j.get("company", ""), title=j["position"], location=j.get("location") or "Remote", url=j.get("url") or j.get("apply_url", ""),
                        posted=j.get("date", ""), board="Remote OK", comp=comp))
    return out

def jobicy(g=get):
    out, seen, got, err = [], set(), False, None
    for tag in words():
        try: d = g("https://jobicy.com/api/v2/remote-jobs?" + urllib.parse.urlencode({"count": 50, "geo": "usa", "tag": tag}))
        except Exception as e: err = e; continue
        got = True
        for j in d.get("jobs", []):
            if j.get("url") in seen or not keep(j.get("jobTitle", ""), str(j.get("jobType", "")), j.get("jobGeo", "")): continue
            seen.add(j.get("url"))
            out.append(dict(company=j.get("companyName", ""), title=j["jobTitle"], location=j.get("jobGeo", "Remote"), url=j.get("url", ""),
                            posted=j.get("pubDate", ""), board="Jobicy", comp=""))
    if err and not got: raise err          # every request failed: say so instead of reporting "0 found"
    return out

def adzuna(g=get):
    i, k = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not (i and k): return []
    out = []
    for q in words():
        d = g("https://api.adzuna.com/v1/api/jobs/us/search/1?" + urllib.parse.urlencode(
            {"app_id": i, "app_key": k, "what": q, "results_per_page": 50, "max_days_old": 7, "content-type": "application/json"}))
        for j in d.get("results", []):
            if not keep(j.get("title", ""), (j.get("location") or {}).get("display_name", "")): continue
            out.append(dict(company=(j.get("company") or {}).get("display_name", ""), title=re.sub(r"<[^>]+>", "", j["title"]),
                            location=(j.get("location") or {}).get("display_name", ""), url=j.get("redirect_url", ""), posted=j.get("created", ""),
                            board="Adzuna", comp=f"${int(j['salary_min']):,}+" if j.get("salary_min") else ""))
    return out

# ---- verify against the company's own ATS ----
def slug_guesses(name):
    n = re.sub(r"\b(inc|llc|ltd|corp|corporation|co|company|technologies|labs|solutions|group)\b\.?", "", name.lower())
    words = re.findall(r"[a-z0-9]+", n)
    full = "".join(words); g = [full, "-".join(words), words[0] if words else ""]
    full2 = "".join(re.findall(r"[a-z0-9]+", name.lower())); g.append(full2)
    return [s for i, s in enumerate(g) if s and s not in g[:i]]

def norm(s): return re.sub(r"[^a-z0-9]", "", (s or "").lower())

def verify(lead, fetchers, cache):
    """Returns (job or None, slug or None, ats or None). A company board that exists but lacks the role => (None, slug, ats)."""
    found = None
    for slug in slug_guesses(lead["company"]):
        for ats, fn in fetchers.items():
            key = (ats, slug)
            if key not in cache:
                try: cache[key] = list(fn(slug))
                except Exception: cache[key] = None
            jobs = cache[key]
            if jobs is None: continue
            found = found or (slug, ats)
            for j in jobs:
                a, b = norm(j["title"]), norm(lead["title"])
                if a == b or (len(b) > 12 and (b in a or a in b)): return j, slug, ats
        if found: break
    return (None, found[0], found[1]) if found else (None, None, None)

def run(g=get, fetchers=None, companies_file=None):
    cfg = {}
    try: cfg = json.loads((HERE / "data" / "config.json").read_text(encoding="utf-8-sig")).get("boards", {})
    except Exception: pass
    if cfg.get("enabled") is False: return []
    if not _m():
        print("No search is set up yet - open Jobby, click Search settings, choose the job titles you want."); return []
    if fetchers is None:
        sys.path.insert(0, str(SWEEP)); import sourcer_search as S; fetchers = {"gh": S.fetch_gh, "ab": S.fetch_ab, "lv": S.fetch_lv}
    leads, status = [], {}
    for name, fn in (("remoteok", remoteok), ("jobicy", jobicy), ("adzuna", adzuna)):
        if cfg.get(name, True) is False: continue
        try:
            got = fn(g); leads += got; status[name] = {"ok": True, "found": len(got)}
        except Exception as e:
            status[name] = {"ok": False, "error": str(e)[:200]}; print(f"{name} failed: {e}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    (OUT.parent / "board_status.json").write_text(json.dumps(status, indent=1), encoding="utf-8")
    cf = companies_file or SWEEP / "companies.txt"
    known = set(cf.read_text(encoding="utf-8").split()) if cf.exists() else set()
    rows, cache, newslugs = [], {}, []
    for l in leads:
        if not l["company"] or not l["url"]: continue
        j, slug, ats = verify(l, fetchers, cache)
        if j:
            note = f"via {l['board']} - verified on the company's own careers page (ats {ats})"
            rows.append([j["posted"] or l["posted"], l["company"], j["title"], j.get("emp_type", ""), j["location"] or l["location"], j["url"], l["board"], note, l["comp"],
                         dates.to_iso(j["posted"] or l["posted"]), dates.to_iso(j.get("updated"))])
            if slug not in known: newslugs.append(slug); known.add(slug)
        elif slug:
            rows.append([l["posted"], l["company"], l["title"], "", l["location"], l["url"], l["board"],
                         f"via {l['board']} only - company has a careers page ({ats}) but this role is NOT listed there: likely stale or closed, verify first", l["comp"], dates.to_iso(l["posted"]), ""])
        else:
            rows.append([l["posted"], l["company"], l["title"], "", l["location"], l["url"], l["board"],
                         f"via {l['board']} only - could not find the company's own careers feed; verify the role is real and open", l["comp"], dates.to_iso(l["posted"]), ""])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["posted_pt", "company", "title", "type", "location", "url", "board", "note", "comp", "posted_on", "updated_on"]); w.writerows(rows)
    if newslugs and cf.exists():
        with open(cf, "a", encoding="utf-8") as f: f.write("\n# added from job boards " + datetime.now(timezone.utc).strftime("%Y-%m-%d") + "\n" + " ".join(newslugs) + "\n")
    print(f"boards: {len(leads)} leads, {len(rows)} kept, {len(newslugs)} new companies added to the daily sweep")
    return rows

if __name__ == "__main__":
    run()
