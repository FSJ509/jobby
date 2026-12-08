"""Extra career-site adapters: Workday tenants + Amazon. Writes ../sourcer-search/results/extra_sources.csv
Workday sites are listed in data/workday_sites.txt as:  tenant|wdN|site|Company Name   (copy from the careers URL:
https://TENANT.wdN.myworkdayjobs.com/SITE/...)"""
import csv, json, re, sys, urllib.request, urllib.parse
from pathlib import Path
HERE = Path(__file__).parent
OUT = HERE.parent / "sourcer-search" / "results" / "extra_sources.csv"
INCLUDE = re.compile(r"sourc(er|ing)|talent research", re.I)
EXCLUDE = re.compile(r"strategic sourcing|procurement|supply|commodity|sourcing manager|global sourcing|category|outsourc|resourc|open-source|crowdsourc|data sourc|sourcing engineer|materials|construction|buyer|vendor", re.I)
UA = {"User-Agent": "Mozilla/5.0 JobTracker", "Accept": "application/json"}

def http(url, body=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    h = dict(UA); 
    if data: h["Content-Type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))

def ok(title): return bool(INCLUDE.search(title)) and not EXCLUDE.search(title)

def workday(tenant, wd, site, name, call=http):
    base = f"https://{tenant}.{wd}.myworkdayjobs.com"
    rows, off = [], 0
    while off < 100:
        d = call(f"{base}/wday/cxs/{tenant}/{site}/jobs", {"appliedFacets": {}, "limit": 20, "offset": off, "searchText": "sourcer"})
        posts = d.get("jobPostings", [])
        for p in posts:
            if ok(p.get("title", "")):
                rows.append([p.get("postedOn", ""), name, p["title"], "", p.get("locationsText", ""), f"{base}/{site}{p.get('externalPath','')}"])
        if len(posts) < 20: break
        off += 20
    return rows

def amazon(call=http):
    rows, seen = [], set()
    for q in ("technical sourcer", "sourcer", "talent sourcer"):
        d = call("https://www.amazon.jobs/en/search.json?" + urllib.parse.urlencode({"base_query": q, "result_limit": 50, "sort": "recent", "country[]": "USA"}))
        for j in d.get("jobs", []):
            u = "https://www.amazon.jobs" + j.get("job_path", "")
            if u in seen or not ok(j.get("title", "")): continue
            seen.add(u)
            rows.append([j.get("posted_date", ""), "amazon", j["title"], "", j.get("normalized_location") or j.get("location", ""), u])
    return rows

def main():
    rows = []
    try: rows += amazon()
    except Exception as e: print("amazon failed:", e)
    f = HERE / "data" / "workday_sites.txt"
    if f.exists():
        for line in f.read_text(encoding="utf8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"): continue
            try:
                t, wd, site, name = [x.strip() for x in line.split("|")]
                rows += workday(t, wd, site, name)
            except Exception as e: print("workday failed:", line, e)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow(["posted_pt", "company", "title", "type", "location", "url"]); w.writerows(rows)
    print(f"extra sources: {len(rows)} roles")

if __name__ == "__main__":
    main()
