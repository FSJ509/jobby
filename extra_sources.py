"""Extra career-site adapters: Workday tenants + Amazon (searches the job-title words from Search settings). Writes ../sourcer-search/results/extra_sources.csv
Workday sites are listed in data/workday_sites.txt as:  tenant|wdN|site|Company Name   (copy from the careers URL:
https://TENANT.wdN.myworkdayjobs.com/SITE/...)"""
import csv, json, re, sys, time, urllib.error, urllib.request, urllib.parse
from datetime import date, datetime, timedelta
from pathlib import Path
HERE = Path(__file__).parent
import searchprefs, dates
M = searchprefs.matcher()      # the jobs chosen in Search settings; None until set up
OUT = searchprefs.sweep_dir() / "results" / "extra_sources.csv"
UA = {"User-Agent": "Mozilla/5.0 JobTracker", "Accept": "application/json"}

def http(url, body=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    h = dict(UA); 
    if data: h["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

STATUS = OUT.parent / "extra_status.json"   # what each source did on the last run; the app shows it after a sweep


class Blocked(Exception):
    """The site answered, but refused to give us the list (bot protection or too many requests)."""


def posted_label(raw, today=None):
    """Workday says "Posted Today" / "Posted 3 Days Ago" / "Posted 30+ Days Ago" and Amazon says "December  8, 2026".
    Saved as-is those go stale ("Today" stays "Today" forever), so turn them into a fixed date like "Tue Dec 8"."""
    s = re.sub(r"\s+", " ", str(raw or "")).strip(); today = today or date.today(); d = None
    low = s.lower()
    if "today" in low or "just posted" in low: d = today
    elif "yesterday" in low: d = today - timedelta(days=1)
    else:
        m = re.search(r"(\d+)\+?\s*days?\s*ago", low)
        if m:
            d = today - timedelta(days=int(m.group(1)))
            if "+" in low: return d.strftime("%a %b ") + str(d.day) + " or earlier"
        else:
            for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d"):
                try: d = datetime.strptime(s, fmt).date(); break
                except ValueError: pass
    return (d.strftime("%a %b ") + str(d.day)) if d else s


WD_PAUSE = 1.0   # seconds between Workday requests; sites that see rapid-fire requests start refusing them


def _call(url, body, call):
    """One request, with a single polite retry when the site says "too many requests"."""
    for attempt in (0, 1):
        try: return call(url, body)
        except urllib.error.HTTPError as e:
            if e.code in (429, 403):
                if attempt == 0 and e.code == 429: time.sleep(5); continue
                raise Blocked("the site refused the request (it limits automated checks). Try again later, or open the careers page in your browser") from None
            if e.code == 404: raise LookupError("that careers page was not found. Check the link on the Companies page") from None
            raise


def ok(title, *more): return bool(M and M.ok(title, *more))

def words(n=3): return (M.terms() if M else [])[:n]      # Workday refuses quick repeat visits, so it gets only the first few

def workday(tenant, wd, site, name, call=http, term=None):
    term = term or (words() or [""])[0]
    base = f"https://{tenant}.{wd}.myworkdayjobs.com"
    rows, off = [], 0
    while off < 100:
        d = _call(f"{base}/wday/cxs/{tenant}/{site}/jobs", {"appliedFacets": {}, "limit": 20, "offset": off, "searchText": term}, call)
        if not isinstance(d, dict): raise LookupError("the site did not answer with a job list")
        posts = d.get("jobPostings") or []
        for p in posts:
            if ok(p.get("title", ""), p.get("locationsText", "")):
                rows.append([posted_label(p.get("postedOn", "")), name, p["title"], "", p.get("locationsText", ""), f"{base}/{site}{p.get('externalPath','')}",
                             dates.to_iso(p.get("postedOn", "")), ""])
        if len(posts) < 20: break
        off += 20; time.sleep(WD_PAUSE)
    return rows

def amazon(call=http):
    rows, seen = [], set()
    for q in words(8):
        d = call("https://www.amazon.jobs/en/search.json?" + urllib.parse.urlencode({"base_query": q, "result_limit": 50, "sort": "recent", "country[]": "USA"}))
        for j in d.get("jobs", []):
            u = "https://www.amazon.jobs" + j.get("job_path", "")
            if u in seen or not ok(j.get("title", ""), j.get("job_schedule_type", ""), j.get("normalized_location", "")): continue
            seen.add(u)
            rows.append([posted_label(j.get("posted_date", "")), "Amazon", j["title"], "", j.get("normalized_location") or j.get("location", ""), u,
                         dates.to_iso(j.get("posted_date", "")), dates.to_iso(j.get("updated_time", ""))])
    return rows

def main():
    if not M:
        print("No search is set up yet - open Jobby, click Search settings, choose the job titles you want."); return
    rows, status = [], {"amazon": None, "workday": []}
    try:
        a = amazon(); rows += a; status["amazon"] = {"ok": True, "found": len(a)}
    except Exception as e:
        status["amazon"] = {"ok": False, "error": str(e)[:200]}; print("amazon failed:", e)
    f = HERE / "data" / "workday_sites.txt"
    state_f = searchprefs.sweep_dir() / "state.json"
    try: state = json.loads(state_f.read_text(encoding="utf-8")) if state_f.exists() else {}
    except Exception: state = {}
    wst = state.setdefault("workday", {}); now = datetime.now().astimezone().isoformat(timespec="seconds")
    if f.exists():
        seen_u = {r[5] for r in rows}
        for line in f.read_text(encoding="utf8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"): continue
            parts = [x.strip() for x in line.split("|")]
            if len(parts) != 4: continue
            t, wd, site, name = parts; got = 0
            try:
                for term in words():
                    time.sleep(WD_PAUSE)
                    new = [r for r in workday(t, wd, site, name, term=term) if r[5] not in seen_u and not seen_u.add(r[5])]
                    rows += new; got += len(new)
                status["workday"].append({"name": name, "ok": True, "found": got})
                e0 = wst.setdefault(f"wd:{t.lower()}|{wd.lower()}|{site}", {}); e0.pop("error", None); e0["checked"] = now
            except Exception as e:
                msg = str(e) if isinstance(e, (Blocked, LookupError)) else "could not be reached (" + str(e)[:120] + ")"
                status["workday"].append({"name": name, "ok": False, "error": msg}); print("workday failed:", line, e)
                wst.setdefault(f"wd:{t.lower()}|{wd.lower()}|{site}", {}).update(error=msg, checked=now)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow(["posted_pt", "company", "title", "type", "location", "url", "posted_on", "updated_on"]); w.writerows(rows)
    STATUS.write_text(json.dumps(status, indent=1), encoding="utf-8")
    try: state_f.write_text(json.dumps(state, indent=1), encoding="utf-8")
    except OSError: pass
    print(f"extra sources: {len(rows)} roles")

if __name__ == "__main__":
    main()
