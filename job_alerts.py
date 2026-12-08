"""Reads job-alert emails (LinkedIn format verified) from your mailbox over the same read-only IMAP connection, turns each
listed job into a lead, then checks every lead against the company's own Greenhouse/Ashby/Lever careers feed (real link, real
post date) exactly like board_sources. Writes sourcer-search/results/alert_leads.csv. Stdlib only."""
import csv, email, email.utils, re, sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.header import decode_header
from pathlib import Path
import board_sources as B

OUT = B.SWEEP / "results" / "alert_leads.csv"
DEFAULT_SENDERS = ["jobalerts-noreply@linkedin.com"]
SALARY = re.compile(r"\$[\d,.]+[kK]?(?:/yr|/hr| per year| per hour)?\s*[-–]\s*\$[\d,.]+[kK]?(?:/yr|/hr)?|\$[\d,.]+[kK]?\+?/(?:yr|hr)", re.I)

def parse_linkedin(text):
    """Blocks of: Title / Company / Location / [extras] / 'View job: URL', separated by dashed lines."""
    leads = []
    for block in re.split(r"-{10,}", text):
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        lines = [l for l in lines if not l.lower().startswith("your job alert")]
        idx = next((i for i, l in enumerate(lines) if l.lower().startswith("view job:")), None)
        if idx is None or idx < 2: continue
        m = re.search(r"linkedin\.com/(?:comm/)?jobs/view/(\d+)", lines[idx])
        if not m: continue
        head = lines[:idx]
        sal = next((SALARY.search(l).group(0) for l in head if SALARY.search(l)), "")
        leads.append(dict(job_id=m.group(1), title=head[0], company=head[1], location=head[2] if len(head) > 2 else "",
                          url=f"https://www.linkedin.com/jobs/view/{m.group(1)}/", comp=sal))
    return leads

def _dh(v):
    out = ""
    try:
        for p, enc in decode_header(str(v or "")):
            out += p.decode(enc or "utf-8", "replace") if isinstance(p, bytes) else p
    except Exception: out = str(v or "")
    return out

def plain_text(msg):
    for part in msg.walk():
        if part.get_content_type() == "text/plain":
            pl = part.get_payload(decode=True)
            if pl: return pl.decode(part.get_content_charset() or "utf-8", "replace")
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            pl = part.get_payload(decode=True)
            if pl: return re.sub(r"<[^>]+>", "\n", pl.decode(part.get_content_charset() or "utf-8", "replace"))
    return ""

def collect(M, conf, seen_jobs, fetchers=None):
    """M: logged-in IMAP4_SSL with a mailbox selected read-only. Returns (rows, processed_job_ids, stats)."""
    a = (conf.get("alerts") or {})
    if a.get("enabled") is False: return [], set(), {"emails": 0, "leads": 0}
    senders = a.get("senders") or DEFAULT_SENDERS; days = int(a.get("days", 14))
    q = f"from:({' OR '.join(senders)}) newer_than:{days}d"
    try: typ, ids = M.search(None, "X-GM-RAW", '"' + q.replace('"', '\\"') + '"')
    except Exception: return [], set(), {"emails": 0, "leads": 0}
    leads, emails = {}, 0
    for i in ids[0].split()[-200:]:
        _, d = M.fetch(i, "(BODY.PEEK[])")
        raw = next((p[1] for p in d if isinstance(p, tuple)), b"")
        msg = email.message_from_bytes(raw); emails += 1
        try: when = email.utils.parsedate_to_datetime(msg["Date"]).replace(tzinfo=None).date().isoformat()
        except Exception: when = datetime.now().date().isoformat()
        for l in parse_linkedin(plain_text(msg)):
            if l["job_id"] in seen_jobs or l["job_id"] in leads: continue
            if not B.keep(l["title"]): continue
            l["posted"] = when; l["board"] = "LinkedIn alert"; leads[l["job_id"]] = l
    if fetchers is None:
        sys.path.insert(0, str(B.SWEEP)); import sourcer_search as S
        fetchers = {"gh": S.fetch_gh, "ab": S.fetch_ab, "lv": S.fetch_lv}
    cache = {}
    def work(l):
        try: return l, B.verify(l, fetchers, cache)
        except Exception: return l, (None, None, None)
    rows = []
    with ThreadPoolExecutor(8) as ex:
        for l, (j, slug, ats) in ex.map(work, list(leads.values())):
            if j:
                rows.append([j["posted"] or l["posted"], l["company"], j["title"], j.get("emp_type", ""), j["location"] or l["location"], j["url"], l["board"],
                             f"via LinkedIn alert - verified on the company's own careers page (ats {ats})", l["comp"], slug])
            elif slug:
                rows.append([l["posted"], l["company"], l["title"], "", l["location"], l["url"], l["board"],
                             f"via LinkedIn alert only - company has a careers page ({ats}) but this role is NOT listed there: likely stale or closed, verify first", l["comp"], ""])
            else:
                rows.append([l["posted"], l["company"], l["title"], "", l["location"], l["url"], l["board"],
                             "via LinkedIn alert only - could not find the company's own careers feed; verify the role is real and open", l["comp"], ""])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["posted_pt", "company", "title", "type", "location", "url", "board", "note", "comp", "slug"]); w.writerows(rows)
    newslugs = sorted({r[9] for r in rows if r[9]})
    cf = B.SWEEP / "companies.txt"
    if newslugs and cf.exists():
        known = set(cf.read_text(encoding="utf-8").split()); add = [s for s in newslugs if s not in known]
        if add:
            with open(cf, "a", encoding="utf-8") as f: f.write("\n# added from job alerts " + datetime.now().strftime("%Y-%m-%d") + "\n" + " ".join(add) + "\n")
    return rows, set(leads), {"emails": emails, "leads": len(leads), "verified": sum(1 for r in rows if "verified on" in r[7])}
