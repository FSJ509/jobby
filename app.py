"""Jobby - local. Python 3.9+ stdlib only.  Run: python app.py  (http://localhost:8765)
Features: SQLite tracker, daily auto-sweep, Amazon/Workday adapters, local-AI (Ollama) scoring + tailoring,
stats, company notes, calendar (.ics) export, optional IMAP email watching."""
import csv, email, email.utils, hashlib, hmac, imaplib, json, os, quopri, re, secrets, sqlite3, subprocess, sys, threading, time, urllib.request, webbrowser
from datetime import date, datetime, timedelta
from email.header import decode_header
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import workshop, job_alerts, smart_add, locfilter, jobfacts, searchprefs, dates
import resumeimport, steps, keychain, aiproviders
from watchlist import SLUG_OK, parse_company_input, drop_slugs, workday_lines, workday_lookup

HERE = Path(__file__).parent
import profiles, companynames, aisetup
def _first_dir(*c): return next((p for p in c if p.exists()), c[-1])
def _own(name):
    """Folders for sweeps, resumes and drafts. Only the author's own layout looks next to the app folder; an installed copy stays inside its own folder."""
    return _first_dir(HERE.parent / name, HERE / name) if searchprefs.dev_layout() else HERE / name
SWEEP_DIR = searchprefs.sweep_dir()
_RES = _own("resume")
_kbs = sorted(_RES.glob("*KnowledgeBase*.md")) if _RES.exists() else []
_LEGACY = {"data": HERE / "data", "tailored": _own("tailored"), "name": "Main profile",
           "kb": _kbs[0] if _kbs else _RES / "knowledge_base.md"}
REG = profiles.Registry(HERE, _LEGACY)
DATA = DB = TAILORED = KB = None; SWEEPS = False; ACTIVE = None
switch_lock = threading.RLock()

def bind(pid):
    """Point every module-level path at one profile's own folders. Nothing else about the profile is ever read."""
    global DATA, DB, TAILORED, KB, SWEEPS, ACTIVE
    P = REG.paths(pid); DATA, TAILORED, KB, SWEEPS, ACTIVE = P["data"], P["tailored"], P["kb"], P["sweeps"], pid
    DATA.mkdir(parents=True, exist_ok=True); TAILORED.mkdir(parents=True, exist_ok=True); KB.parent.mkdir(parents=True, exist_ok=True)
    DB = Path(os.environ["JOBS_DB"]) if (os.environ.get("JOBS_DB") and P["sweeps"]) else DATA / "jobs.db"
    init()
PORT = 8765
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OUT_OF_SCOPE = re.compile(r"\b(manager|director|principal|head of|vp|vice president|chief|president)\b", re.I)
STATUSES = ["not_applied", "applied", "resume_review", "recruiter_screen", "phone_screen", "onsite", "offer", "rejected", "withdrawn"]
EDITABLE = {"tier", "app_status", "applied_at", "archived", "archived_reason", "notes", "followup", "posting_status",
            "flag", "comp", "remote_status", "tailored_at", "tailor_requested", "event_at"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$"); DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?$")
def clean_edits(b):
    """Only known fields, each with a sensible value. Returns (fields to save, problem or None)."""
    sets = {}
    for k, v in b.items():
        if k not in EDITABLE: continue
        if k == "tier" and v not in ("A", "B", "C", "U"): return {}, "Tier must be A, B, C or U."
        if k == "app_status" and v not in steps.keys(cfg()): return {}, "That step no longer exists. Reload Jobby."
        if k == "posting_status" and v not in ("open", "closed", "possibly_closed", "unable_to_verify"): return {}, "Unknown posting status."
        if k in ("archived", "tailor_requested"):
            if v not in (0, 1, True, False): return {}, f"{k} must be on or off."
            v = int(v)
        if k in ("followup", "applied_at", "tailored_at") and v not in (None, "") and not DATE_RE.match(str(v)): return {}, "Dates must look like 2026-12-31."
        if k == "event_at" and v not in (None, "") and not DATETIME_RE.match(str(v)): return {}, "That date and time could not be read."
        if v is not None and not isinstance(v, (str, int, float, bool)): return {}, f"{k} has the wrong kind of value."
        if isinstance(v, str): v = v[:20000]
        sets[k] = v
    return sets, None

sweep_state = {"running": False, "msg": "", "log": ""}
ai_state = {"running": False, "msg": "", "done": 0, "total": 0}
mail_state = {"running": False, "msg": "", "unmatched": []}
lock = threading.Lock()

def cfg():
    d = {"auto_sweep": False, "sweep_time": "07:30", "ollama_url": "http://localhost:11434", "model": "qwen2.5:7b", "imap": None}
    try: d.update(json.loads((DATA / "config.json").read_text(encoding="utf-8-sig")))
    except Exception: pass
    return d

def db():
    c = sqlite3.connect(DB, timeout=30); c.row_factory = sqlite3.Row; return c

def init():
    workshop.setup(db=db, cfg=cfg, data=DATA, tailored=TAILORED, fetch_jd=fetch_jd, profile=ACTIVE)
    c = db()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS roles(
      id TEXT PRIMARY KEY, company TEXT, title TEXT, tier TEXT DEFAULT 'U', url TEXT, apply_url TEXT,
      comp TEXT, remote_status TEXT, flag TEXT, work_type TEXT DEFAULT '', posted TEXT,
      first_seen TEXT, last_verified TEXT, posting_status TEXT DEFAULT 'open',
      app_status TEXT DEFAULT 'not_applied', applied_at TEXT, archived INTEGER DEFAULT 0, archived_reason TEXT,
      notes TEXT DEFAULT '', followup TEXT, source TEXT, tailored_at TEXT, tailor_requested INTEGER DEFAULT 0, baseline INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS policies(company TEXT PRIMARY KEY, max_apps INTEGER, window_months INTEGER, note TEXT);
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, role_id TEXT, at TEXT, what TEXT);
    CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
    CREATE TABLE IF NOT EXISTS company_notes(company TEXT PRIMARY KEY, notes TEXT DEFAULT '', contacts TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS mail_hits(id INTEGER PRIMARY KEY AUTOINCREMENT, role_id TEXT, at TEXT, sender TEXT, subject TEXT,
      suggestion TEXT, handled INTEGER DEFAULT 0, UNIQUE(sender, subject, at));
    CREATE TABLE IF NOT EXISTS alert_seen(job_id TEXT PRIMARY KEY);
    CREATE UNIQUE INDEX IF NOT EXISTS roles_url ON roles(url);
    """)
    have = {r[1] for r in c.execute("PRAGMA table_info(roles)")}
    for col, typ in [("score", "INTEGER"), ("score_reason", "TEXT"), ("event_at", "TEXT"), ("tailor_dir", "TEXT"), ("baseline", "INTEGER DEFAULT 0"),
                     ("posted_on", "TEXT"), ("updated_on", "TEXT")]:
        if col not in have: c.execute(f"ALTER TABLE roles ADD COLUMN {col} {typ}")
    for r in c.execute("SELECT id, posted, first_seen FROM roles WHERE posted_on IS NULL AND posted IS NOT NULL AND posted != ''").fetchall():
        c.execute("UPDATE roles SET posted_on=? WHERE id=?", (dates.to_iso(r[1], r[2]) or "", r[0]))   # "" = checked, not readable
    workshop.init_schema(c)
    mh = {r[1] for r in c.execute("PRAGMA table_info(mail_hits)")}
    if "at_iso" not in mh: c.execute("ALTER TABLE mail_hits ADD COLUMN at_iso TEXT")
    if c.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == 0:
        f = DATA / "jobwatch_roles.jsonl"
        if f.exists():
            for line in f.read_text(encoding="utf8").splitlines():
                r = json.loads(line)
                c.execute("""INSERT OR IGNORE INTO roles(id,company,title,tier,url,apply_url,comp,remote_status,flag,first_seen,
                  last_verified,posting_status,app_status,applied_at,archived,archived_reason,source,tailored_at)
                  VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (r["id"], r["company"], r["title"], r.get("tier", "U"), r["url"], r.get("applyUrl"), r.get("comp"),
                   r.get("remoteStatus"), r.get("flag"), r.get("firstSeen"), r.get("lastVerified"), r.get("postingStatus", "open"),
                   r.get("applicationStatus", "not_applied"), (r.get("appliedAt") or "")[:10] or None,
                   1 if r.get("archived") else 0, r.get("archivedReason"), "old-board:" + r.get("addedBy", ""), r.get("tailoredAt")))
    pf = DATA / "jobwatch_policies.json"
    if pf.exists():
        for p in json.loads(pf.read_text(encoding="utf8")):
            c.execute("INSERT OR IGNORE INTO policies VALUES(?,?,?,?)", (p["company"], p["maxApplications"], p["windowMonths"], p.get("note", "")))
    c.commit(); c.close()

def meta_get(k):
    c = db(); r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone(); c.close(); return r[0] if r else None
def meta_set(k, v):
    c = db(); c.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, v)); c.commit(); c.close()
def norm(s): return re.sub(r"[^a-z0-9]", "", (s or "").lower())

# ---------- sweep + import ----------
def unread_names(names):
    """The ways a company that could not be read this time may be written in the job list."""
    return {norm(x) for n in names for x in (n, companynames.canon(n, DATA)) if norm(x)}

def import_csv(f, source, track_closed=True, unread=()):
    """unread: companies this sweep could not read. Their jobs are missing from the file for that reason only, so they stay open."""
    if not f.exists(): return "no CSV"
    today = date.today().isoformat(); c = db(); new = skipped = off_area = 0; urls = set(); lconf = cfg().get("location_filter")
    base = 0 if c.execute("SELECT 1 FROM roles WHERE source=? LIMIT 1", (source,)).fetchone() else 1
    existing = [(norm(x["company"]), norm(x["title"])) for x in c.execute("SELECT company,title FROM roles")] if source in ("sweep-board", "sweep-alert") else []
    for row in csv.DictReader(f.open(encoding="utf-8")):
        url = row["url"].strip(); urls.add(url)
        posted_on = row.get("posted_on") or dates.to_iso(row.get("posted_pt"), today); updated_on = row.get("updated_on") or None
        if c.execute("SELECT 1 FROM roles WHERE url=?", (url,)).fetchone():
            c.execute("UPDATE roles SET last_verified=?, posting_status=CASE WHEN posting_status IN ('possibly_closed','unable_to_verify') THEN 'open' ELSE posting_status END, "
                      "posted_on=CASE WHEN posted_on IS NULL OR posted_on='' THEN ? ELSE posted_on END, updated_on=COALESCE(?, updated_on) WHERE url=?",
                      (today, posted_on, updated_on, url)); continue
        key = (norm(row["company"]), norm(row["title"]))
        if source in ("sweep-board", "sweep-alert") and key in existing: skipped += 1; continue
        verdict, lnote = locfilter.classify(row.get("location", ""), row.get("type", ""), row["title"], lconf)
        if verdict == "drop": off_area += 1; continue          # not remote and not hybrid-in-Washington
        existing.append(key)
        c.execute("""INSERT INTO roles(id,company,title,tier,url,apply_url,remote_status,work_type,posted,first_seen,last_verified,source,flag,baseline,comp,posted_on,updated_on)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  ("sw-" + hashlib.md5(url.encode()).hexdigest()[:12], row["company"], row["title"], "U", url, url,
                   row.get("location", ""), row.get("type", ""), row["posted_pt"], today, today, source,
                   "; ".join(x for x in (row.get("note"), "Lead title - check scope" if re.search(r"\blead\b", row["title"], re.I) else None,
                                         lnote if verdict == "check" else None) if x) or None, base, row.get("comp") or None, posted_on, updated_on))
        new += 1
    if urls and track_closed:
        skip = unread_names(unread); slugs = {str(n).lower() for n in unread}
        for r in c.execute("SELECT id,url,company FROM roles WHERE source=? AND posting_status='open'", (source,)).fetchall():
            if norm(r["company"]) in skip or slugs & set(re.split(r"[/?=&]", r["url"].lower())): continue
            if r["url"] not in urls: c.execute("UPDATE roles SET posting_status='possibly_closed' WHERE id=?", (r["id"],))
    c.commit(); c.close()
    return f"{new} new ({skipped} out of scope or duplicate skipped" + (f", {off_area} outside remote/Washington skipped" if off_area else "") + ")"

def _result(name):
    try: d = json.loads((SWEEP_DIR / "results" / name).read_text(encoding="utf-8")); return d if isinstance(d, dict) else {}
    except Exception: return {}

def import_all():
    last, ex = _result("last_run.json"), _result("extra_status.json")
    missed = [w["name"] for w in ex.get("workday", []) if not w.get("ok")] + ([] if (ex.get("amazon") or {}).get("ok", True) else ["Amazon"])
    a = import_csv(SWEEP_DIR / "results" / "all_open_sourcer_roles.csv", "sweep", unread=last.get("unread") or {})
    b = import_csv(SWEEP_DIR / "results" / "extra_sources.csv", "sweep-extra", unread=missed)
    d = import_csv(SWEEP_DIR / "results" / "board_leads.csv", "sweep-board", track_closed=False)
    e = import_csv(SWEEP_DIR / "results" / "alert_leads.csv", "sweep-alert", track_closed=False)
    return f"Career pages: {a}. Amazon/Workday: {b}. Job boards: {d}. Job alerts: {e}."

def sweep_summary():
    """One honest line about what the career-page step actually did."""
    try: d = json.loads((SWEEP_DIR / "results" / "last_run.json").read_text(encoding="utf-8"))
    except Exception: return ""
    n, ok_, un = d.get("companies", 0), d.get("reached", 0), d.get("unread") or {}
    if n and not ok_ and un:
        why = max(set(un.values()), key=list(un.values()).count)
        return f"Jobby could not read any of your {n} companies: {why}. Check your internet connection (and any VPN or security software), then click Find new jobs again. "
    if not n: return "No companies are on your list yet, so no career pages were checked (add some on the Companies page). "
    return (f"Checked {n} companies: {ok_} had a readable careers page" + (f", {n - ok_} could not be read (the Companies page says why)" if n > ok_ else "")
            + f". {d.get('matching', 0)} open roles match your search ({d.get('fresh', 0)} posted in the last {d.get('hours', 24)} hours). ")

def step_io():
    """Sweep scripts print job titles. Windows' older text encoding cannot write every character and would stop the script, so both sides use UTF-8."""
    return dict(capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NOWIN, env={**os.environ, "PYTHONUTF8": "1"})

def _run_step(script, timeout):
    """Run one sweep script. Returns None when it finished, or a short reason it did not."""
    try:
        p = subprocess.run([sys.executable, script], cwd=HERE, timeout=timeout, **step_io())
        sweep_state["log"] = (sweep_state.get("log", "") + "\n" + (p.stdout + p.stderr))[-6000:]
        if p.returncode != 0: return ((p.stderr or p.stdout).strip().splitlines() or ["unknown error"])[-1][:160]
    except subprocess.TimeoutExpired: return f"it took longer than {timeout // 60} minutes and was stopped"
    return None

def sources_summary(step_ok=None):
    """One plain line per source that found nothing or failed, so an empty sweep says why."""
    step_ok = step_ok or {}; res = SWEEP_DIR / "results"; notes = []
    def load(f):
        try: return json.loads((res / f).read_text(encoding="utf-8"))
        except Exception: return None
    ex = load("extra_status.json")
    if step_ok.get("extra"): notes.append(f"Amazon/Workday step did not finish: {step_ok['extra']}.")
    elif ex:
        a = ex.get("amazon") or {}
        if a and not a.get("ok"): notes.append("Amazon could not be checked (no connection, or the site refused).")
        bad = [w for w in ex.get("workday", []) if not w.get("ok")]
        good = [w for w in ex.get("workday", []) if w.get("ok")]
        if good: notes.append("Workday: " + ", ".join(f"{w['name']} {w['found']}" for w in good[:8]) + (" more" if len(good) > 8 else "") + " matching.")
        by_err = {}
        for w in bad: by_err.setdefault(w["error"], []).append(w["name"])
        for err, names in by_err.items(): notes.append(f"Workday {', '.join(names[:6])}{' and more' if len(names) > 6 else ''}: {err}.")
    bs = load("board_status.json")
    if step_ok.get("boards"): notes.append(f"Job-board step did not finish: {step_ok['boards']}.")
    elif bs:
        names = {"remoteok": "Remote OK", "jobicy": "Jobicy", "adzuna": "Adzuna"}
        down = [names.get(k, k) for k, v in bs.items() if not v.get("ok")]
        if down: notes.append("Could not reach " + ", ".join(down) + " this time.")
    return (" " + " ".join(notes)) if notes else ""

def run_sweep():
    with lock:
        if sweep_state["running"]: return False
        if not searchprefs.load():
            sweep_state["msg"] = "Choose the jobs you want first: click Search settings."; return False
        sweep_state.update(running=True, msg="Sweeping company career pages...", log="")
    def work():
        try:
            try: (SWEEP_DIR / "results" / "last_run.json").unlink()
            except OSError: pass
            p = subprocess.run([sys.executable, "sourcer_search.py", "--hours", "24"], cwd=SWEEP_DIR, timeout=1800, **step_io())
            sweep_state["log"] = (p.stdout + p.stderr)[-3000:]
            career = sweep_summary() if p.returncode == 0 else "The career-page step did not finish (" + ((p.stderr or p.stdout).strip().splitlines() or ["unknown error"])[-1][:160] + "). "
            res = SWEEP_DIR / "results"
            for f in ("extra_status.json", "board_status.json"):
                try: (res / f).unlink()
                except OSError: pass
            sweep_state["msg"] = "Checking Amazon / Workday..."
            step_ok = {"extra": _run_step("extra_sources.py", 600), "boards": None}
            sweep_state["msg"] = "Checking job boards and verifying leads on company sites..."
            step_ok["boards"] = _run_step("board_sources.py", 1500)
            sweep_state["msg"] = "Sweep done. " + career + import_all() + sources_summary(step_ok)
            try: enrich_roles(40)
            except Exception: pass
            meta_set("last_sweep", date.today().isoformat())
        except Exception as e:
            sweep_state["msg"] = f"Sweep failed: {e}"
        sweep_state["running"] = False
    threading.Thread(target=work, daemon=True).start(); return True

enrich_state = {"running": False, "msg": "", "done": 0, "total": 0}
def enrich_roles(limit=60):
    try: return _enrich_roles(limit)
    finally: enrich_state['running'] = False

def _enrich_roles(limit):
    """Fill in pay and the posting text for open, not-yet-applied roles, using the public job-board APIs / page data (same safe fetcher as Add a job)."""
    c = db(); rows = [dict(r) for r in c.execute("SELECT id,url,apply_url,comp,posting_status FROM roles WHERE archived=0 AND app_status='not_applied' AND posting_status NOT IN ('closed','possibly_closed')")]
    have = {r[0] for r in c.execute("SELECT DISTINCT role_id FROM documents WHERE kind='jd'")}; c.close()
    todo = []
    for r in rows:
        if meta_get("enriched:" + r["id"]): continue
        url = r.get("apply_url") or r.get("url") or ""
        if not re.match(r"https?://", url): continue
        if (r.get("comp") or "").strip().lower() not in ("", "not stated") and r["id"] in have: meta_set("enriched:" + r["id"], date.today().isoformat()); continue
        todo.append((r, url))
    todo = todo[:limit]; enrich_state.update(running=True, done=0, total=len(todo), msg=f"Reading {len(todo)} postings...")
    got = 0
    for r, url in todo:
        try:
            items = smart_add.build_previews(url, llm=None, use_ai=False)
            it = items[0] if items else {}
            desc = (it.get("description") or "").strip()
            if len(desc) > 200 and r["id"] not in have: workshop.save_doc(r["id"], "jd", desc[:12000]); got += 1
            comp = (it.get("comp") or "").strip() or jobfacts.comp_from_text(desc)
            if comp and (r.get("comp") or "").strip().lower() in ("", "not stated"):
                c = db(); c.execute("UPDATE roles SET comp=? WHERE id=?", (comp[:60], r["id"])); c.commit(); c.close()
        except Exception: pass
        meta_set("enriched:" + r["id"], date.today().isoformat()); enrich_state["done"] += 1
        enrich_state["msg"] = f"Read {enrich_state['done']} of {len(todo)} postings..."; time.sleep(0.4)
    enrich_state.update(running=False, msg=f"Done. Added details to {got} of {len(todo)} postings." if todo else "Nothing to fill in.")
    return len(todo)

def busy():
    return any(s.get("running") for s in (sweep_state, ai_state, mail_state, enrich_state))

def scheduler():
    while True:
        if REG.is_locked(ACTIVE): time.sleep(60); continue
        try:
            c = cfg()
            if SWEEPS and c.get("auto_sweep") and not sweep_state["running"] and datetime.now().strftime("%H:%M") >= c.get("sweep_time", "07:30") \
               and meta_get("last_sweep") != date.today().isoformat():
                run_sweep()
        except Exception: pass
        try:
            if cfg().get("imap") and time.time() - scheduler.last_mail > 3600: scheduler.last_mail = time.time(); check_mail()
        except Exception: pass
        try:
            a = workshop.ai_conf()            # once a day, so models the service has dropped leave the menu
            if a.get("cloud") and time.time() - scheduler.last_models > 3600 and aiproviders.stale(a) and aiproviders.get_key(a):
                scheduler.last_models = time.time(); aiproviders.refresh(a)
        except Exception: pass
        time.sleep(60)
scheduler.last_models = 0
scheduler.last_mail = 0

# ---------- local AI (Ollama) ----------
def ollama(prompt, as_json=False, timeout=600):
    try: return workshop.llm(prompt, as_json=as_json)
    except workshop.Manual: raise RuntimeError("Scoring needs an AI that Jobby can talk to directly. Click the AI button to set one up.")

def profile_text():
    f = DATA / "profile.txt"; return f.read_text(encoding="utf8") if f.exists() else ""

def score_prompt(r, prof):
    return (f"{prof}\n\nJOB:\nCompany: {r['company']}\nTitle: {r['title']}\nLocation/remote: {r['remote_status']} {r['work_type']}\nComp: {r['comp']}\nNotes: {r['flag']}\n\n"
            "Rate how good a fit this job is for the candidate from 0 to 100 (remote-friendly, IC level, gaming/AI/tech, matches recruiting background, comp). "
            'Reply only JSON: {"score": <int>, "reason": "<one sentence>"}')

AI_FIELDS = ("provider", "mode", "model", "url", "api_key_env")
def ai_fields(d):
    """The AI settings in a request from the page, cleaned up. None when they make no sense."""
    d = {k: str(v).strip()[:500] for k, v in (d if isinstance(d, dict) else {}).items() if k in AI_FIELDS and v is not None}
    if d.get("mode") not in ("ollama", "openai", "anthropic", "manual"): return None
    try: a = aiproviders.settle(d)
    except ValueError: return None             # an address that is not an address
    return {k: a.get(k) or "" for k in AI_FIELDS}

def ai_models(b):
    """The model menu for one service. do: list (use the saved copy, ask the service when it is a day old) | refresh |
    connect (check a pasted key by loading the list with it, then save it) | forget (delete the key) | hide (ids the person does not want to see)."""
    conf = ai_fields(b.get("ai"))
    if not conf or conf["mode"] == "manual": return {"ok": False, "msg": "Choose a service first."}
    a = aiproviders.settle(conf); do = b.get("do") or "list"; msg = ""; ok = True
    try:
        if do == "connect":
            key = "".join(str(b.get("key") or "").split())
            if not aiproviders.KEY_OK.match(key): return {"ok": False, "msg": "That does not look like a key. Copy the whole key from the service's website and paste it here."}
            meant = aiproviders.guess_provider(key)
            if meant and a["provider"] in aiproviders.BY_ID and meant != a["provider"]:
                return {"ok": False, "meant": meant, "msg": f"That looks like a key for {aiproviders.BY_ID[meant]['name']}, not {a['name']}. Nothing was sent. Choose that service, then connect."}
            aiproviders.refresh(a, key); how = aiproviders.save_key(a, key)
            msg = "Connected. Your key is saved in this computer's password store." if how == "saved" else "Connected. This computer has no password store Jobby can use, so the key is only remembered until you quit Jobby."
        elif do == "forget": aiproviders.forget_key(a); msg = "Key deleted from this computer."
        elif do == "hide": aiproviders.set_hidden(a, b.get("ids") if isinstance(b.get("ids"), list) else [])
        elif do == "refresh" or not a["cloud"] or (aiproviders.stale(a) and aiproviders.get_key(a)): aiproviders.refresh(a)
    except aiproviders.AIError as e: ok, msg = False, str(e)
    return {"ok": ok, "msg": msg, **aiproviders.menu(a)}

cmp_state = {"running": False, "msg": "", "results": []}

def compare_models(rid, models, note):
    """Run the same two real tasks (rate this job, word one bullet) on each model and keep the answers side by side. Nothing is saved to your jobs."""
    r = workshop.role_row(rid); base = workshop.ai_conf(); cmp_state.update(running=True, results=[], msg="Starting...")
    req = f"Experience relevant to the {r['title']} role at {r['company']}"
    note = (note or "").strip() or "Placed engineers at fast-growing companies and ran weekly pipeline reviews with hiring managers."
    try:
        for i, m in enumerate(models):
            conf = dict(base, model=m); res = {"model": m}; cmp_state["msg"] = f"Running {m} ({i + 1} of {len(models)})..."
            t0 = time.time()
            try:
                d = workshop.parse_json(workshop.llm(score_prompt(r, profile_text()), as_json=True, conf=conf)) or {}
                res["score"] = d.get("score"); res["reason"] = str(d.get("reason", ""))[:300]
            except Exception as e: res["error"] = str(e)[:300]
            res["score_secs"] = round(time.time() - t0, 1); t1 = time.time()
            if not res.get("error"):
                try:
                    d = workshop.parse_json(workshop.llm(workshop.phrase_prompt(r, req, note, []), as_json=True, conf=conf)) or {}
                    known = set(re.findall(r"\d+", note)); opts = []
                    for o in (d.get("options") or [])[:3]:
                        tx = str(o.get("text", "")); bad = [n for n in re.findall(r"\d+", tx) if n not in known]
                        opts.append({"text": tx, "invented": bad})
                    res["bullets"] = opts
                except Exception as e: res["error"] = str(e)[:300]
            res["phrase_secs"] = round(time.time() - t1, 1); cmp_state["results"].append(res)
        cmp_state["msg"] = "Done."
    except Exception as e: cmp_state["msg"] = str(e)
    cmp_state["running"] = False

def score_roles(ids=None):
    c = db()
    q = "SELECT * FROM roles WHERE archived=0 AND app_status='not_applied' AND posting_status NOT IN ('closed','possibly_closed')"
    rows = [dict(r) for r in c.execute(q) if (ids is None and r["score"] is None) or (ids and r["id"] in ids)]; c.close()
    ai_state.update(running=True, done=0, total=len(rows), msg=f"Scoring {len(rows)} roles...")
    prof = profile_text(); scored = 0
    try:
        for r in rows:
            p = score_prompt(r, prof)
            try:
                d = workshop.parse_json(ollama(p, as_json=True)); s = max(0, min(100, int(d["score"]))); why = str(d.get("reason", ""))[:300]
            except RuntimeError: raise
            except Exception: s, why = None, "unparseable"
            if s is not None:
                c = db(); c.execute("UPDATE roles SET score=?, score_reason=? WHERE id=?", (s, why, r["id"])); c.commit(); c.close(); scored += 1
            ai_state["done"] += 1
        missed = len(rows) - scored
        ai_state["msg"] = f"Scored {scored} roles." + (f" The AI's answer could not be read for {missed}; try those again or pick another model." if missed else "")
    except Exception as e: ai_state["msg"] = str(e)
    ai_state["running"] = False

def safe_url(url):
    import ipaddress, socket
    from urllib.parse import urlparse
    u = urlparse(url or "")
    if u.scheme not in ("http", "https") or not u.hostname: return False
    try:
        for a in socket.getaddrinfo(u.hostname, None):
            ip = ipaddress.ip_address(a[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved: return False
    except Exception: return False
    return True

def fetch_jd(url):
    if not safe_url(url): return ""
    try:
        h, _ = smart_add.safe_get(url, timeout=20)      # also refuses redirects to addresses inside your own network
        h = re.sub(r"(?is)<(script|style).*?</\1>", " ", h); t = re.sub(r"<[^>]+>", " ", h)
        return re.sub(r"\s+", " ", t).strip()[:7000]
    except Exception: return ""

def slug(s): return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")[:40]

def tailor_role(rid):
    c = db(); r = dict(c.execute("SELECT * FROM roles WHERE id=?", (rid,)).fetchone()); c.close()
    ai_state.update(running=True, done=0, total=1, msg=f"Drafting tailoring notes for {r['company']}...")
    try:
        jd = fetch_jd(r["apply_url"] or r["url"]) or "(posting text could not be fetched - rely on the title only and say so)"
        kb = KB.read_text(encoding="utf8")[:14000] if KB.exists() else ""
        p = (f"You help a recruiter tailor a resume. Use ONLY facts in the CANDIDATE FACTS. Never invent experience, employers, numbers or tools.\n\n"
             f"CANDIDATE FACTS:\n{profile_text()}\n\n{kb}\n\nJOB: {r['title']} at {r['company']}\nPOSTING TEXT:\n{jd}\n\n"
             "Write markdown with these sections:\n## Requirements the posting asks for\n## Matches in the candidate facts (quote the fact)\n"
             "## Gaps - questions to ask the candidate (do NOT answer them yourself)\n## Draft summary paragraph (3 sentences, only supported facts)\n## Bullets to emphasize or reorder (reference existing facts only)")
        out = ollama(p)
        folder = TAILORED / f"{slug(r['company'])}-{slug(r['title'])}-LocalDraft"
        if folder.exists(): folder = Path(str(folder) + datetime.now().strftime("-%H%M%S"))
        folder.mkdir(parents=True); (folder / "tailor_draft.md").write_text(f"# {r['title']} - {r['company']}\n{r['url']}\n\n{out}", encoding="utf8")
        c = db(); c.execute("UPDATE roles SET tailor_dir=?, tailor_requested=1 WHERE id=?", (folder.name, rid)); c.commit(); c.close()
        ai_state["msg"] = "Tailoring draft ready."; ai_state["done"] = 1
    except Exception as e: ai_state["msg"] = str(e)
    ai_state["running"] = False

def start_job(fn, *a):
    with lock:
        if ai_state["running"]: return False
        ai_state.update(running=True, msg="Working with AI...", done=0, total=1)
    def work():
        try: fn(*a); ai_state["msg"] = "Done."; ai_state["done"] = 1
        except Exception as e: ai_state["msg"] = str(e)
        ai_state["running"] = False
    threading.Thread(target=work, daemon=True).start(); return True

def start_ai(fn, *a):
    with lock:
        if ai_state["running"]: return False
        ai_state["running"] = True
    threading.Thread(target=fn, args=a, daemon=True).start(); return True

# ---------- email watching (optional, IMAP) ----------
def dh(v):
    out = ""
    try:
        for p, enc in decode_header(str(v or "")):
            if isinstance(p, bytes):
                try: out += p.decode(enc or "utf-8", "replace")
                except LookupError: out += p.decode("utf-8", "replace")
            else: out += p
    except Exception: out = str(v or "")
    return out
REJ = re.compile(r"unfortunately|not (be )?moving forward|other candidates|decided to pursue|will not be proceeding|position has been filled|no longer (under )?consider", re.I)
OFFER = re.compile(r"pleased to offer|offer letter|extend (you )?an offer", re.I)
ONSITE = re.compile(r"on-?site|final round|panel interview|virtual onsite", re.I)
PHONE = re.compile(r"phone screen|hiring manager (call|interview)|technical (screen|interview)", re.I)
INT = re.compile(r"schedule|availability|would like to (chat|speak|connect|meet)|next steps|set up a (call|time)", re.I)
RECV = re.compile(r"thank(s| you) for (applying|your (application|interest))|application (has been )?received|received your application|we('ve| have) received", re.I)
ORDER = {s: i for i, s in enumerate(STATUSES)}

def wm(name, text):
    return bool(name) and re.search(r"(?<![a-z0-9])" + re.escape(name.lower()) + r"(?![a-z0-9])", text.lower()) is not None

def classify(text, cur):
    t = text
    sug = "rejected" if REJ.search(t) else "offer" if OFFER.search(t) else "onsite" if ONSITE.search(t) \
        else "phone_screen" if PHONE.search(t) else "recruiter_screen" if INT.search(t) else "applied" if RECV.search(t) else "reply"
    if sug in ORDER and sug not in ("rejected",) and ORDER[sug] <= ORDER.get(cur, 0): sug = "reply"
    return sug

NAME_IN_SUBJ = re.compile(r"(?:applying (?:to|with|at)|application (?:to|at|with|for)|interest in|joining|(?<=\s)at)\s+(?:the\s+)?(.+?)(?:\s+(?:for|as)\s|[!.\-–|,]|$)", re.I)

def role_matches(r, head, full, frm):
    nc = norm(r["company"])
    if not nc: return False
    nh = norm(head)
    if wm(r["company"], head) or (len(nc) >= 8 and nc in nh): return True
    for m in NAME_IN_SUBJ.finditer(head):
        en = norm(m.group(1))
        if len(en) >= 4 and (nc.startswith(en) or en.startswith(nc)): return True
    ats = re.search(r"greenhouse|ashby|lever|workday|icims|smartrecruiters|jobvite|brassring|paylocity|gem\.com", frm, re.I)
    return bool(ats) and wm(r["company"], full)

def body_text(raw):
    try: raw = quopri.decodestring(raw)
    except Exception: pass
    t = raw.decode("utf-8", "replace")
    t = re.sub(r"(?is)<(script|style).*?</\1>", " ", t); t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", t)

MAIL_PRESETS = [
    {"id": "gmail", "name": "Gmail", "host": "imap.gmail.com", "ok": True, "how": "Turn on 2-Step Verification, then create an App Password at myaccount.google.com/apppasswords. Use that 16-character password, not your normal one."},
    {"id": "yahoo", "name": "Yahoo Mail", "host": "imap.mail.yahoo.com", "ok": True, "how": "Account Security, then Generate app password."},
    {"id": "icloud", "name": "iCloud Mail", "host": "imap.mail.me.com", "ok": True, "how": "appleid.apple.com, Sign-In and Security, App-Specific Passwords. Use your full iCloud address."},
    {"id": "fastmail", "name": "Fastmail", "host": "imap.fastmail.com", "ok": True, "how": "Settings, Privacy and Security, App passwords (choose IMAP access)."},
    {"id": "aol", "name": "AOL", "host": "imap.aol.com", "ok": True, "how": "Account Security, Generate app password."},
    {"id": "gmx", "name": "GMX", "host": "imap.gmx.com", "ok": True, "how": "Enable IMAP in settings; use an app password if your account offers one."},
    {"id": "outlook", "name": "Outlook.com / Hotmail / Microsoft 365", "host": "outlook.office365.com", "ok": False, "how": "Microsoft ended password sign-in for IMAP, and Jobby cannot do the newer sign-in. Use a Gmail address that your Outlook mail forwards to, or manual tracking."},
    {"id": "other", "name": "Another provider", "host": "", "ok": True, "how": "Look up your provider's IMAP server name (often imap.yourprovider.com) and whether it offers app passwords."},
]
HOST_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$", re.I)
EMAIL_RE = re.compile(r"^[^@\s]{1,100}@[^@\s]{1,150}$")
ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,60}$")

def mail_creds():
    """(host, user, password) or None. The password comes from the computer's password store (keychain.py),
    else from the named environment variable; an older app_password in config.json still works."""
    im = cfg().get("imap")
    if not isinstance(im, dict) or not im.get("user"): return None
    pw = keychain.get(im["user"]) or os.environ.get(str(im.get("password_env") or "")) or im.get("app_password") or ""
    return im.get("host") or "imap.gmail.com", im["user"], str(pw).replace(" ", "")

def mail_setup_view():
    im = cfg().get("imap") if isinstance(cfg().get("imap"), dict) else {}
    env = im.get("password_env") or ""
    return {"configured": bool(im.get("user")), "host": im.get("host") or "imap.gmail.com", "user": im.get("user") or "", "password_env": env or "JT_MAIL_PASSWORD",
            "env_set": bool(env and os.environ.get(env)), "legacy_password_in_file": bool(im.get("app_password")), "presets": MAIL_PRESETS, "platform": sys.platform,
            "keychain": keychain.available(), "saved": bool(im.get("user") and keychain.get(im["user"]))}

def mail_setup_save(b):
    f = DATA / "config.json"; cur = json.loads(f.read_text(encoding="utf-8-sig")) if f.exists() else {}
    if b.get("remove"):
        old = cur.get("imap") if isinstance(cur.get("imap"), dict) else {}
        if old.get("user"): keychain.delete(old["user"])
        cur["imap"] = None
    else:
        host, user = str(b.get("host", "")).strip().lower(), str(b.get("user", "")).strip()
        env = str(b.get("password_env") or "JT_MAIL_PASSWORD").strip()
        pw = str(b.get("password") or "").replace(" ", "").strip()
        if not HOST_RE.match(host): return {"ok": False, "msg": "That server name does not look right. It should look like imap.gmail.com."}
        if not EMAIL_RE.match(user): return {"ok": False, "msg": "Enter the full email address you sign in with."}
        if not ENV_RE.match(env): return {"ok": False, "msg": "The variable name can only use letters, numbers and underscores."}
        if len(pw) > 200: return {"ok": False, "msg": "That password is too long to be an app password."}
        old = cur.get("imap") if isinstance(cur.get("imap"), dict) else {}
        if pw:
            if not keychain.set(user, pw):
                return {"ok": False, "msg": "This computer's password store could not save the password. Use the environment variable option instead."}
            if old.get("user") and old["user"] != user: keychain.delete(old["user"])
        new = {"host": host, "user": user, "password_env": env}
        if old.get("app_password") and not os.environ.get(env) and not keychain.get(user): new["app_password"] = old["app_password"]
        cur["imap"] = new
    f.write_text(json.dumps(cur, indent=2), encoding="utf8"); return {"ok": True}

def mail_test():
    cr = mail_creds()
    if not cr: return {"ok": False, "msg": "Email is not set up yet."}
    host, user, pw = cr
    if not pw:
        return {"ok": False, "msg": "No app password is saved yet. Open Email setup, paste your app password and save."}
    try:
        M = imaplib.IMAP4_SSL(host, timeout=15); M.login(user, pw)
        n = "INBOX"; typ, d = M.select("INBOX", readonly=True)
        cnt = int(d[0]) if typ == "OK" and d and d[0] else 0
        M.logout(); return {"ok": True, "msg": f"Connected to {host} as {user}. Found {cnt} messages in the inbox. Jobby only reads; it never sends, deletes or moves mail."}
    except imaplib.IMAP4.error as e:
        hint = " Microsoft accounts no longer allow this sign-in method." if "outlook" in host or "office365" in host or "hotmail" in host else " Check the address and that this is an app password, not your normal password."
        return {"ok": False, "msg": "The server refused the sign-in." + hint}
    except Exception as e:
        return {"ok": False, "msg": f"Could not reach {host}. Check the server name and your internet connection. ({type(e).__name__})"}

def mail_job():
    cr = mail_creds()
    if not cr: mail_state["msg"] = "Email not set up. Use the Email tab, Set up email."; mail_state["running"] = False; return
    if not cr[2]: mail_state["msg"] = "Email check failed: " + mail_test()["msg"]; mail_state["running"] = False; return
    auto = bool(cfg().get("mail_auto_apply")); me = (cr[1] or "").lower()
    c = db(); roles = [dict(r) for r in c.execute("SELECT id,company,title,app_status FROM roles WHERE archived=0 AND app_status NOT IN ('offer','rejected','withdrawn')")]
    scanned = matched = changed = created = 0; unmatched = []
    try:
        M = imaplib.IMAP4_SSL(cr[0], timeout=60); M.login(cr[1], cr[2])
        box = "INBOX"
        for name in ('"[Gmail]/All Mail"', '"[Google Mail]/All Mail"'):
            if M.select(name, readonly=True)[0] == "OK": box = name; break
        else: M.select("INBOX", readonly=True)
        days = int(cfg().get("mail_days", 150))
        q = f'newer_than:{days}d (application OR applying OR applied OR interview OR candidacy OR recruiter OR "next steps" OR unfortunately OR "your resume")'
        try: typ, ids = M.search(None, "X-GM-RAW", '"' + q.replace('"', '\\"') + '"')
        except Exception: typ, ids = "NO", [b""]
        if typ != "OK":
            since = (date.today() - timedelta(days=days)).strftime("%d-%b-%Y"); typ, ids = M.search(None, f'(SINCE "{since}")')
        idl = ids[0].split()[-800:]
        for k, i in enumerate(idl):
            mail_state["msg"] = f"Scanning email {k + 1} of {len(idl)} ({box.strip(chr(34))})..."
            _, d = M.fetch(i, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)] BODY.PEEK[TEXT]<0.6000>)")
            hb = bb = b""
            for part in d:
                if isinstance(part, tuple):
                    if b"HEADER" in part[0].upper(): hb = part[1]
                    else: bb = part[1]
            hdr = email.message_from_bytes(hb); body = body_text(bb)
            frm, sub, at = dh(hdr["From"]), dh(hdr["Subject"]), hdr["Date"] or ""
            try: at_iso = email.utils.parsedate_to_datetime(at).replace(tzinfo=None).isoformat(timespec="seconds")
            except Exception: at_iso = None
            if me and me in frm.lower(): continue
            scanned += 1
            full = sub + " " + body; head = frm + " " + sub
            cands = [r for r in roles if role_matches(r, head, full, frm)]
            cands = [r for r in cands if r["app_status"] != "not_applied" or RECV.search(full) or REJ.search(full)]
            if c.execute("SELECT 1 FROM mail_hits WHERE sender=? AND subject=? AND at=?", (frm, sub, at)).fetchone(): continue
            if not cands and RECV.search(sub):
                nm = next((m.group(1).strip() for m in NAME_IN_SUBJ.finditer(sub) if len(m.group(1).strip()) >= 2), None)
                if nm and not any(norm(nm) == norm(r["company"]) for r in roles):
                    tm = re.search(r"(?:applying (?:to|for) |application (?:for|to) )(?:the )?(.+?) (?:at|with) " + re.escape(nm), sub, re.I)
                    rid = "em-" + hashlib.md5((nm + (at_iso or "")).encode()).hexdigest()[:12]
                    d0 = (at_iso or date.today().isoformat())[:10]
                    c.execute("""INSERT OR IGNORE INTO roles(id,company,title,tier,url,apply_url,first_seen,last_verified,app_status,applied_at,source,posting_status)
                                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", (rid, nm, tm.group(1) if tm else "(see application email)", "U", "email:" + rid, "", d0, d0, "applied", d0, "email", "unable_to_verify"))
                    c.execute("INSERT INTO events(role_id,at,what) VALUES(?,?,?)", (rid, at_iso or datetime.now().isoformat(timespec="seconds"), json.dumps({"app_status": "applied", "via": "email"})))
                    c.execute("INSERT INTO mail_hits(role_id,at,at_iso,sender,subject,suggestion,handled) VALUES(?,?,?,?,?,?,1)", (rid, at, at_iso, frm, sub, "applied"))
                    roles.append({"id": rid, "company": nm, "title": "", "app_status": "applied"}); created += 1; continue
            if not cands:
                if len(unmatched) < 12 and (RECV.search(full) or REJ.search(full)): unmatched.append(sub[:90])
                continue
            cands.sort(key=lambda r: (-sum(w in full.lower() for w in re.split(r"\W+", r["title"].lower()) if len(w) > 3), r["app_status"] == "not_applied"))
            r = cands[0]; sug = classify(full, r["app_status"])
            try:
                c.execute("INSERT INTO mail_hits(role_id,at,at_iso,sender,subject,suggestion,handled) VALUES(?,?,?,?,?,?,?)", (r["id"], at, at_iso, frm, sub, sug, 1 if sug == "reply" else 0)); matched += 1
                if auto and sug in ORDER and sug != "reply":
                    c.execute("UPDATE roles SET app_status=?, applied_at=COALESCE(applied_at, ?) WHERE id=?", (sug, (at_iso or date.today().isoformat())[:10], r["id"]))
                    c.execute("INSERT INTO events(role_id,at,what) VALUES(?,?,?)", (r["id"], at_iso or datetime.now().isoformat(timespec="seconds"), json.dumps({"app_status": sug, "via": "email"})))
                    c.execute("UPDATE mail_hits SET handled=1 WHERE rowid=last_insert_rowid()"); changed += 1
            except sqlite3.IntegrityError: pass
        c.commit()
        try:
            seen = {r[0] for r in c.execute("SELECT job_id FROM alert_seen")}
            mail_state["msg"] = "Reading job-alert emails and verifying leads on company sites..."
            _rows, done_ids, st = job_alerts.collect(M, cfg(), seen)
            alert_msg = import_csv(SWEEP_DIR / "results" / "alert_leads.csv", "sweep-alert", track_closed=False) if _rows else "no new alert leads"
            for jid in done_ids: c.execute("INSERT OR IGNORE INTO alert_seen VALUES(?)", (jid,))
            c.commit()
            alert_info = f" Job alerts: {st['emails']} alert emails, {st['leads']} new leads ({st.get('verified', 0)} verified on company sites); {alert_msg}."
        except Exception as e: alert_info = f" (Job-alert step failed: {e})"
        M.logout(); c.commit()
        msg = f"Email scan done: looked at {scanned} job-related emails, matched {matched} to your roles, added {created} new applied roles" + (f", {changed} statuses updated." if auto else ". Review matches below.") + alert_info
    except Exception as e: msg = f"Email check failed: {e}"
    c.close(); mail_state.update(running=False, msg=msg, unmatched=unmatched)
    if not msg.startswith("Email check failed"):
        meta_set("last_mail_scan", datetime.now().isoformat(timespec="minutes")); meta_set("last_mail_msg", msg)

def check_mail():
    with lock:
        if mail_state["running"]: return "Email scan already running."
        mail_state.update(running=True, msg="Connecting to your email...", unmatched=[])
    threading.Thread(target=mail_job, daemon=True).start(); return "Email scan started..."

# ---------- helpers for API ----------
def tailored_folder(company, title, explicit):
    if explicit and (TAILORED / explicit).is_dir(): return explicit
    if not TAILORED.exists(): return None
    cn = norm(company); best = None
    for d in TAILORED.iterdir():
        if d.is_dir() and cn and norm(d.name).startswith(cn):
            words = [w for w in re.split(r"\W+", title.lower()) if len(w) > 3]
            score = sum(w in d.name.lower() for w in words)
            if best is None or score > best[0]: best = (score, d.name)
    return best[1] if best else None

def location_candidates(c):
    """Sweep-found roles you never touched that fall outside remote / hybrid-in-Washington. Applied, noted, tiered, tailored or old-board roles are never included."""
    conf = cfg().get("location_filter"); ids = []
    for r in c.execute("SELECT * FROM roles WHERE archived=0 AND app_status='not_applied' AND source IN ('sweep','sweep-extra','sweep-board','sweep-alert')"):
        if (r["notes"] or "").strip() or r["followup"] or r["tailor_dir"] or r["tailored_at"] or r["tailor_requested"] or (r["tier"] or "U") != "U": continue
        if locfilter.classify(r["remote_status"], r["work_type"], r["title"], conf)[0] == "drop": ids.append(r["id"])
    return ids

names_state = {"running": False, "msg": "", "fixed": [], "review": [], "unchecked": []}

def fix_company_names():
    """Roles come in with the job-board token as the company ("loftorbital"). Store the company's own spelling instead.
    Company notes follow the rename; nothing else is touched."""
    c = db()
    try:
        for (co,) in c.execute("SELECT DISTINCT company FROM roles").fetchall():
            if not companynames.needs_fix(co): continue
            new = companynames.canon(co, DATA)
            if new == co: continue
            c.execute("UPDATE roles SET company=? WHERE company=?", (new, co))
            if c.execute("SELECT 1 FROM company_notes WHERE company=?", (new,)).fetchone(): continue
            c.execute("UPDATE company_notes SET company=? WHERE company=?", (new, co))
        c.commit()
    finally: c.close()

def verify_names():
    c = db(); rows = []
    for co, in c.execute("SELECT DISTINCT company FROM roles").fetchall():
        u = c.execute("SELECT url FROM roles WHERE company=? AND url LIKE 'http%' ORDER BY first_seen DESC LIMIT 1", (co,)).fetchone()
        if u: rows.append((co, u[0]))
    c.close()
    names_state.update(running=True, msg=f"Checking {len(rows)} companies against their own job boards...", fixed=[], review=[], unchecked=[])
    try:
        res = companynames.verify(rows, DATA, progress=lambda i, n: names_state.update(msg=f"Checked {i} of {n} companies..."))
        # re-apply: previously fixed lowercase tokens first, then names the boards just taught us
        fix_company_names()
        names_state.update(fixed=res["fixed"], review=res["review"], unchecked=res["unchecked"],
                           msg=f"Done. {res['ok']} already matched their job board, {len(res['fixed'])} fixed, {len(res['review'])} to look at, {len(res['unchecked'])} not checkable (no standard job board).")
    except Exception as e: names_state["msg"] = f"Name check stopped: {e}"
    finally: names_state["running"] = False

def roles_json():
    fix_company_names()
    c = db(); out = []
    for r in c.execute("SELECT * FROM roles ORDER BY first_seen DESC, company"):
        d = dict(r); d["folder"] = tailored_folder(d["company"], d["title"], d.get("tailor_dir")); out.append(d)
    pol = [dict(p) for p in c.execute("SELECT * FROM policies")]
    for p in pol:
        p["used"] = c.execute("SELECT COUNT(*) FROM roles WHERE app_status!='not_applied' AND lower(company) LIKE ?", ("%" + p["company"].lower() + "%",)).fetchone()[0]
    ev = [dict(e) for e in c.execute("SELECT role_id,at,what FROM events ORDER BY at")]
    touch = {}
    for e in ev:
        if "app_status" in e["what"]: touch[e["role_id"]] = max(touch.get(e["role_id"], ""), e["at"][:10])
    lastmail = {m["role_id"]: m["d"] for m in c.execute("SELECT role_id, MAX(substr(at_iso,1,10)) d FROM mail_hits WHERE at_iso IS NOT NULL GROUP BY role_id")}
    jds = {r[0]: r[1] for r in c.execute("SELECT role_id, body FROM documents WHERE kind='jd' AND id IN (SELECT MAX(id) FROM documents WHERE kind='jd' GROUP BY role_id)")}
    tried = {r[0][9:] for r in c.execute("SELECT k FROM meta WHERE k LIKE 'enriched:%'")}
    pending = 0; pend_kinds = {}
    for d in out:
        d["facts"] = jobfacts.facts(d, jds.get(d["id"], ""))
        f = d["facts"]; miss = []
        if not d["archived"] and d["app_status"] == "not_applied" and d["posting_status"] not in ("closed", "possibly_closed"):
            if not f["comp"]: miss.append("Pay")
            if f["mode"] == "Not stated": miss.append("Work style")
            if not f["place"] and f["mode"] != "Remote": miss.append("Location")
            if d["id"] not in jds: miss.append("Full posting")
        d["missing"] = miss
        if miss and d["id"] not in tried and (not f["comp"] or d["id"] not in jds) and re.match(r"https?://", d.get("apply_url") or d.get("url") or ""):
            pending += 1
            for k in miss: pend_kinds[k] = pend_kinds.get(k, 0) + 1
    for d in out:
        cand = [x for x in (d.get("applied_at"), touch.get(d["id"]), lastmail.get(d["id"])) if x]
        d["last_touch"] = max(cand) if cand else None; d["last_email"] = lastmail.get(d["id"])
    cn = {r["company"]: dict(r) for r in c.execute("SELECT * FROM company_notes")}
    outside = len(location_candidates(c))
    mail = [dict(m) for m in c.execute("SELECT m.*, r.title, r.company FROM mail_hits m LEFT JOIN roles r ON r.id=m.role_id WHERE handled=0 ORDER BY m.id DESC")]
    c.close()
    try: dismissed = int(meta_get("enrich_dismissed") or 0)
    except Exception: dismissed = 0
    return {"outside_count": outside, "enrich_pending": pending, "enrich_kinds": pend_kinds, "enrich_dismissed": dismissed, "roles": out, "policies": pol, "events": ev, "company_notes": cn, "mail": mail, "today": date.today().isoformat(),
            "statuses": steps.keys(cfg()), "step_labels": dict(steps.load(cfg())), "last_sweep": meta_get("last_sweep"), "last_mail_scan": meta_get("last_mail_scan"), "last_mail_msg": meta_get("last_mail_msg"), "cfg": {k: v for k, v in cfg().items() if k != "imap"}, "imap": bool(cfg().get("imap"))}

def ics(rid):
    c = db(); r = c.execute("SELECT * FROM roles WHERE id=?", (rid,)).fetchone(); c.close()
    if not r: return None
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    if r["event_at"]:
        s = datetime.fromisoformat(r["event_at"]); e = s + timedelta(hours=1)
        when = f"DTSTART:{s:%Y%m%dT%H%M%S}\r\nDTEND:{e:%Y%m%dT%H%M%S}"; what = "Interview"
    elif r["followup"]:
        s = datetime.fromisoformat(r["followup"]); when = f"DTSTART;VALUE=DATE:{s:%Y%m%d}\r\nDTEND;VALUE=DATE:{s + timedelta(days=1):%Y%m%d}"; what = "Follow up"
    else: return None
    esc = lambda t: (t or "").replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//JobTracker//EN\r\nBEGIN:VEVENT\r\n"
            f"UID:{rid}-{stamp}@jobtracker\r\nDTSTAMP:{stamp}\r\n{when}\r\nSUMMARY:{esc(what + ': ' + r['title'] + ' - ' + r['company'])}\r\n"
            f"DESCRIPTION:{esc((r['apply_url'] or r['url']) + chr(10) + (r['notes'] or ''))}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n").encode()

# ---------- only the person who started Jobby may use it ----------
# Every signed-in person on a computer can reach 127.0.0.1, so the address alone proves nothing. Each start makes a new secret key, kept
# in a file only this person's account can read. Opening Jobby from its shortcut hands the browser a ticket that works once; the browser
# swaps it for a cookie holding the key, and every page of data needs that cookie.
KEY = secrets.token_urlsafe(32); KEY_FILE = HERE / ".jobby_key"
TICKET_LIFE = 600; tickets = {}; ticket_lock = threading.Lock()

def write_key_file():
    try:
        KEY_FILE.unlink(missing_ok=True)
        with os.fdopen(os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f: json.dump({"port": PORT, "key": KEY}, f)
    except OSError as e: print(f"Jobby could not save its key file, so opening it a second time will not work: {e}")

def new_ticket():
    t = secrets.token_urlsafe(24)
    with ticket_lock: tickets[t] = time.monotonic() + TICKET_LIFE
    return t

def use_ticket(t):
    with ticket_lock:
        now = time.monotonic()
        for old in [k for k, end in tickets.items() if end < now]: del tickets[old]
        return tickets.pop(t, None) is not None

def same(a, b): return hmac.compare_digest(str(a or "").encode("utf-8", "replace"), b.encode())

LOCKED_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Open Jobby</title></head>
<body style="margin:20vh auto;padding:0 20px;text-align:center;font:16px/1.5 system-ui;max-width:520px"><h2>Open Jobby from its shortcut</h2>
<p>To keep your information private, Jobby only opens in a window it started itself. Open it the way you normally do (its shortcut, app icon or start file), even if it is already running. You can close this page.</p></body></html>""".encode()

def running_copy():
    """(port, ticket) of this person's Jobby that is already running, or None."""
    try:
        d = json.loads(KEY_FILE.read_text(encoding="utf-8")); port = int(d["port"])
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/ticket", data=b"{}", headers={"X-Jobby-Key": d["key"]})
        direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))       # the key must never go through a proxy
        with direct.open(req, timeout=3) as r: return port, str(json.loads(r.read())["ticket"])
    except Exception: return None

def older_jobby_running():
    """True when the program on our port is a Jobby from before keys (1.1.0 or earlier), left running during an update."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/profiles", timeout=3) as r:
            d = json.loads(r.read().decode("utf-8", "replace")); return isinstance(d, dict) and "active" in d
    except Exception: return False

def open_ui(port, ticket=None):
    url = f"http://localhost:{port}/" + (f"?ticket={ticket}" if ticket else "")
    for base in [os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), os.environ.get("LOCALAPPDATA", "")]:
        for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            p = os.path.join(base, rel)
            if base and os.path.exists(p):
                subprocess.Popen([p, f"--app={url}", "--window-size=1400,900"]); return
    webbrowser.open(url)

# ---------- Add a job from a pasted link or pasted posting text ----------
def _urlkey(u):
    from urllib.parse import urlparse
    q = urlparse(u or ""); return (q.netloc.lower().replace("www.", "") + q.path.rstrip("/")).lower()

def smart_preview(b):
    """Read pasted link(s)/text and return editable previews. Writes nothing."""
    llm = None if workshop.is_manual() else workshop.llm
    items = smart_add.build_previews(b.get("input", ""), llm=llm, use_ai=bool(b.get("use_ai", True)))
    c = db(); rows = c.execute("SELECT id,company,title,url,apply_url,app_status FROM roles").fetchall(); c.close()
    for it in items:
        t = it.get("title") or ""
        it["scope"] = ("Manager/Director-level title - check scope" if OUT_OF_SCOPE.search(t)
                       else "'Lead' title - check scope" if re.search(r"\blead\b", t, re.I) else "")
        it["duplicate"] = None
        for r in rows:
            same_url = it.get("url") and any(r[k] and _urlkey(r[k]) == _urlkey(it["url"]) for k in ("url", "apply_url"))
            same_role = t and norm(r["company"]) == norm(it.get("company")) and norm(r["title"]) == norm(t)
            if same_url or same_role:
                it["duplicate"] = {"id": r["id"], "company": r["company"], "title": r["title"], "app_status": r["app_status"]}; break
    return items

def smart_save(b):
    """Save the previews the user confirmed (after editing). Duplicates are skipped, never overwritten."""
    out = {"added": [], "skipped": [], "errors": []}
    c = db(); rows = c.execute("SELECT id,company,title,url,apply_url FROM roles").fetchall()
    seen_ids = {r["id"] for r in rows}; seen_urls = {_urlkey(r[k]) for r in rows for k in ("url", "apply_url") if r[k]}
    seen_roles = {(norm(r["company"]), norm(r["title"])) for r in rows}
    today = date.today().isoformat()
    for it in (b.get("items") or [])[:10]:
        co = re.sub(r"\s+", " ", str(it.get("company") or "")).strip()[:80]; ti = re.sub(r"\s+", " ", str(it.get("title") or "")).strip()[:140]
        if not co or not ti: out["errors"].append(f"{ti or co or 'One item'}: company and title are both required"); continue
        url = str(it.get("url") or "").strip()[:600]
        if url and not re.match(r"https?://", url, re.I): url = ""
        rid = "m-" + hashlib.md5((url or (co + ti)).encode()).hexdigest()[:12]
        if rid in seen_ids or (url and _urlkey(url) in seen_urls) or (norm(co), norm(ti)) in seen_roles:
            out["skipped"].append(f"{co} - {ti}"); continue
        loc = re.sub(r"\s+", " ", str(it.get("location") or "")).strip()[:100]; rem = str(it.get("remote_status") or "").lower()
        shown = loc if (not rem or rem in loc.lower()) else (f"{loc} ({rem})" if loc else rem.title())
        desc = str(it.get("description") or "")[:12000]
        work = "Contract" if re.search(r"\bcontract", ti, re.I) or re.search(r"(?i)(employment|job|work)\s*type\s*[:\-]\s*contract", desc) else ""
        posted = it.get("posted") if re.match(r"^\d{4}-\d{2}-\d{2}$", str(it.get("posted") or "")) else None
        flag = ("Manager/Director-level title - check scope" if OUT_OF_SCOPE.search(ti) else "Lead title - check scope" if re.search(r"\blead\b", ti, re.I) else None)
        c.execute("""INSERT INTO roles(id,company,title,tier,url,apply_url,comp,remote_status,work_type,posted,first_seen,last_verified,source,flag,posted_on)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (rid, co, ti, "U", url or "manual:" + rid, url, (str(it.get("comp") or "").strip()[:80] or None), shown, work, posted, today, today, "manual", flag, posted or ""))
        c.commit(); seen_ids.add(rid); seen_roles.add((norm(co), norm(ti)))
        if url: seen_urls.add(_urlkey(url))
        if len(desc) > 200 or (not url and len(desc) > 40): workshop.save_doc(rid, "jd", desc)   # the resume/cover-letter workshop reads this instead of re-fetching
        out["added"].append({"id": rid, "company": co, "title": ti})
    c.close(); return out



# ---------- Search settings + the list of companies Jobby watches ----------
SUGGEST_COMPANIES = ["stripe", "airbnb", "figma", "coinbase", "discord", "cloudflare", "datadog", "databricks", "gitlab", "reddit",
                     "robinhood", "duolingo", "asana", "lyft", "pinterest", "dropbox", "twilio", "instacart", "ramp", "notion"]
comp_state = {"running": False, "msg": "", "results": []}
ATS_NAMES = {"gh": "Greenhouse", "lv": "Lever", "ab": "Ashby", "wd": "Workday"}
WD_FILE = HERE / "data" / "workday_sites.txt"      # the sweep scripts read this same file
WD_KEY = re.compile(r"^wd:([a-z0-9-]{1,60})\|(wd\d{1,3})\|([A-Za-z0-9][A-Za-z0-9_.-]{0,80})$")

def workday_count(tenant, wd, site):
    """Open roles on a Workday careers site, or None when it cannot be read. The host is always tenant.wdN.myworkdayjobs.com."""
    url = f"https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"
    req = urllib.request.Request(url, data=json.dumps({"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""}).encode(),
                                 headers={"User-Agent": "Mozilla/5.0 JobTracker", "Accept": "application/json", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r: d = json.loads(r.read().decode("utf-8", "replace"))
        return int(d.get("total", 0)) if isinstance(d, dict) and "jobPostings" in d else None
    except Exception: return None

def _sweep_mod():
    if str(SWEEP_DIR) not in sys.path: sys.path.insert(0, str(SWEEP_DIR))
    import sourcer_search as S
    return S

def watch_slugs():
    f = SWEEP_DIR / "companies.txt"
    if not f.exists(): return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        if not line.strip().startswith("#"): out += line.split()
    return list(dict.fromkeys(out))

def watch_view():
    try: st = json.loads((SWEEP_DIR / "state.json").read_text(encoding="utf-8")).get("boards", {})
    except Exception: st = {}
    rows = []
    for sl in watch_slugs():
        b = st.get(sl)
        err = (b or {}).get("error"); st_ = "unchecked" if not b else "noanswer" if err else ("working" if b.get("ats") and not b.get("notfound") else "notfound")
        rows.append({"slug": sl, "status": st_, "ats": (b or {}).get("ats", []), "open": (b or {}).get("open"),
                     "why": f"Last time: {err}. Jobby tries again on every sweep." if err else "No Greenhouse, Lever or Ashby job board uses this name. The company may use another hiring system, or the name is spelled differently on its job board." if st_ == "notfound" else ""})
    try: wst = json.loads((SWEEP_DIR / "state.json").read_text(encoding="utf-8")).get("workday", {})
    except Exception: wst = {}
    try: wl = workday_lines(WD_FILE.read_text(encoding="utf-8")) if WD_FILE.exists() else []
    except Exception: wl = []
    for t, w, site, name in wl:
        key = f"wd:{t.lower()}|{w.lower()}|{site}"; e = wst.get(key, {}); o = e.get("open")
        st_ = "notfound" if e.get("error") else ("working" if o is not None or e.get("checked") else "unchecked")
        rows.append({"slug": key, "name": f"{name} (Workday)", "status": st_, "ats": ["wd"], "open": o, "why": (e.get("error") or "")[:1].upper() + (e.get("error") or "")[1:]})
    try: last = json.loads((SWEEP_DIR / "results" / "last_run.json").read_text(encoding="utf-8"))
    except Exception: last = None
    return {"companies": rows, "last_run": last, "suggest": [x for x in SUGGEST_COMPANIES if x not in {r["slug"] for r in rows}], "sweeps": SWEEPS,
            "file": str(SWEEP_DIR / "companies.txt")}

def _try_board(slug, ats_list, S):
    def get(url, timeout=8): return S.http_json(url, timeout=timeout)
    for ats in ats_list:
        try: return ats, len(list(S.FETCHERS[ats](slug, get)))
        except Exception: continue
    return None, 0

WD_DIRECTORY_FILE = HERE / "workday_directory.json"
def workday_directory():
    try: return json.loads(WD_DIRECTORY_FILE.read_text(encoding="utf-8")).get("companies", {})
    except Exception: return {}

STARTER_FILE = SWEEP_DIR / "companies.starter.txt"
STARTER_MARK = SWEEP_DIR / ".starter_added"
def add_starter_companies():
    """A new install starts with a checked list of companies, so the first sweep finds something. Only once: if the person
    later empties the list on purpose, it stays empty. The list is kept out of the download, so updating Jobby never overwrites it."""
    try:
        if STARTER_MARK.exists() or watch_slugs() or not STARTER_FILE.exists(): return False
        (SWEEP_DIR / "companies.txt").write_text(STARTER_FILE.read_text(encoding="utf-8"), encoding="utf-8")
        if not WD_FILE.exists():
            WD_FILE.parent.mkdir(parents=True, exist_ok=True)
            d = workday_directory()
            WD_FILE.write_text("# Workday careers sites Jobby watches: tenant|wdN|site|Company name\n" + "".join(
                f"{e['site']}|{n}\n" for n, e in d.items() if e.get("starter")), encoding="utf-8")
        STARTER_MARK.write_text(date.today().isoformat(), encoding="utf-8")
        return True
    except OSError: return False

def add_companies(text):
    from concurrent.futures import ThreadPoolExecutor
    entries = parse_company_input(text); S = _sweep_mod(); have = set(watch_slugs()); wdir = workday_directory()
    try: have_wd = {f"wd:{t.lower()}|{w.lower()}|{x}" for t, w, x, _ in workday_lines(WD_FILE.read_text(encoding="utf-8"))} if WD_FILE.exists() else set()
    except Exception: have_wd = set()
    def one(e):
        label, guesses, hint, bad = e
        if bad: return {"input": label, "ok": False, "msg": bad}
        known = workday_lookup(label, wdir) if not hint else None
        if known: hint, guesses = "wd", [f"{known[1]}|{known[2]}|{known[3]}"]
        if hint == "wd":
            t, w, site = guesses[0].split("|"); key = f"wd:{t}|{w}|{site}"; disp = known[0] if known else t.replace("-", " ").title()
            if key in have_wd: return {"input": label, "ok": True, "already": True, "slug": key, "msg": "Already on your list."}
            n = workday_count(t, w, site)
            if n is None and known: return {"input": label, "ok": False, "msg": f"{disp} uses Workday, but its site did not answer Jobby just now (some sites limit automated checks). Try again in a few minutes, or open {disp}'s careers page, click into the job list, and paste that address."}
            if n is None: return {"input": label, "ok": False, "msg": "Could not read that Workday site. Check the link opens the company's job list, and that you are connected to the internet."}
            return {"input": label, "ok": True, "slug": key, "ats": "wd", "open": n, "wd": (t, w, site, disp), "msg": f"Found {disp} on Workday: {n} open roles in total."}
        for i, sl in enumerate(guesses):
            if sl in have: return {"input": label, "ok": True, "already": True, "slug": sl, "msg": f"Already on your list ({sl})."}
            ats, n = _try_board(sl, [hint] if hint else list(S.FETCHERS), S)
            if ats and n == 0 and i > 0: continue     # "Acme Widgets" -> an empty board called "acme" is probably someone else
            if ats: return {"input": label, "ok": True, "slug": sl, "ats": ats, "open": n, "msg": f"Found {sl} on {ATS_NAMES[ats]}: {n} open roles in total."}
        return {"input": label, "ok": False, "msg": "No Greenhouse, Lever or Ashby careers page found under that name, and it is not in Jobby's list of Workday employers. If the company uses Workday, paste its careers link. Otherwise try the exact name from the company's job-page address (for example jobs.lever.co/NAME)."}
    with ThreadPoolExecutor(max_workers=6) as ex: res = list(ex.map(one, entries))
    new_all = [r for r in res if r["ok"] and not r.get("already")]
    new_wd = [r for r in new_all if r.get("ats") == "wd"]; new = [r for r in new_all if r.get("ats") != "wd"]
    if new_wd:
        WD_FILE.parent.mkdir(parents=True, exist_ok=True)
        old_t = WD_FILE.read_text(encoding="utf-8") if WD_FILE.exists() else ""
        with open(WD_FILE, "a", encoding="utf-8") as h:
            h.write(("" if old_t.endswith("\n") or not old_t else "\n") + "".join(f"{t}|{w}|{x}|{re.sub(r'[|]', ' ', nm)}\n" for t, w, x, nm in (r["wd"] for r in new_wd)))
        try:
            sf = SWEEP_DIR / "state.json"; st = json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else {}
            for r in new_wd: st.setdefault("workday", {})[r["slug"]] = {"open": r["open"], "checked": datetime.now().astimezone().isoformat()}
            sf.parent.mkdir(parents=True, exist_ok=True); sf.write_text(json.dumps(st, indent=1), encoding="utf-8")
        except Exception: pass
        for r in new_wd: r.pop("wd", None)
    for r in res: r.pop("wd", None)
    if new:
        f = SWEEP_DIR / "companies.txt"; f.parent.mkdir(parents=True, exist_ok=True)
        old = f.read_text(encoding="utf-8") if f.exists() else ""
        with open(f, "a", encoding="utf-8") as h:
            h.write(("" if old.endswith("\n") or not old else "\n") + "# added in Jobby " + date.today().isoformat() + "\n" + " ".join(r["slug"] for r in new) + "\n")
        try:
            sf = SWEEP_DIR / "state.json"; st = json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else {}
            for r in new: st.setdefault("boards", {})[r["slug"]] = {"ats": [r["ats"]], "checked": datetime.now().astimezone().isoformat(), "open": r["open"]}
            sf.write_text(json.dumps(st, indent=1), encoding="utf-8")
        except Exception: pass
    return res

def run_add_companies(text):
    try:
        res = add_companies(text); good = sum(1 for r in res if r["ok"]); comp_state.update(results=res, msg=f"Added {sum(1 for r in res if r['ok'] and not r.get('already'))} of {len(res)}." + (f" {len(res) - good} could not be found." if len(res) > good else ""))
    except Exception as e:
        comp_state.update(results=[], msg=f"Could not check those: {e}")
    comp_state["running"] = False

def remove_companies(slugs):
    wd_drop = {x for x in slugs if isinstance(x, str) and WD_KEY.match(x)}
    removed = 0
    if wd_drop and WD_FILE.exists():
        text = WD_FILE.read_text(encoding="utf-8"); out = []
        for line in text.splitlines():
            p = [x.strip() for x in line.split("|")]
            if len(p) == 4 and not line.strip().startswith("#") and f"wd:{p[0].lower()}|{p[1].lower()}|{p[2]}" in wd_drop: removed += 1; continue
            out.append(line)
        (WD_FILE.parent / "workday_sites.txt.bak").write_text(text, encoding="utf-8")
        tmp = WD_FILE.with_suffix(".tmp"); tmp.write_text("\n".join(out) + "\n", encoding="utf-8"); tmp.replace(WD_FILE)
        try:
            sf = SWEEP_DIR / "state.json"
            if sf.exists():
                st = json.loads(sf.read_text(encoding="utf-8"))
                for x in wd_drop: st.get("workday", {}).pop(x, None)
                sf.write_text(json.dumps(st, indent=1), encoding="utf-8")
        except Exception: pass
    return removed + _remove_boards(slugs)

def _remove_boards(slugs):
    drop = {x for x in slugs if isinstance(x, str) and SLUG_OK.match(x)}
    f = SWEEP_DIR / "companies.txt"
    if not drop or not f.exists(): return 0
    text = f.read_text(encoding="utf-8"); out, n = drop_slugs(text, drop)
    (SWEEP_DIR / "companies.txt.bak").write_text(text, encoding="utf-8")
    tmp = f.with_suffix(".tmp"); tmp.write_text(out, encoding="utf-8"); tmp.replace(f)
    try:
        sf = SWEEP_DIR / "state.json"
        if sf.exists():
            st = json.loads(sf.read_text(encoding="utf-8"))
            for x in drop: st.get("boards", {}).pop(x, None)
            sf.write_text(json.dumps(st, indent=1), encoding="utf-8")
    except Exception: pass
    return n

def search_view():
    return {"prefs": searchprefs.load(), "presets": searchprefs.PRESETS, "sweeps": SWEEPS}

def erase_everything(b):
    """Main-profile 'start over': overwrites and deletes everything Jobby itself stored. Files of yours (resume folder, tailored
    documents, anything Jobby did not create) are never touched."""
    if not (REG.get(ACTIVE) or {}).get("legacy"): return {"ok": False, "msg": "Use Delete on this profile instead."}
    if str(b.get("confirm", "")).strip() != "ERASE": return {"ok": False, "msg": 'Type ERASE (capital letters) to confirm.'}
    rec = REG.get(ACTIVE) or {}
    if rec.get("pin"):
        ok, msg = REG.check_pin(ACTIVE, b.get("pin"))
        if not ok: return {"ok": False, "msg": msg}
    errs = []
    aiproviders.forget_all()               # AI keys live in the computer's password store, not in these folders
    errs += profiles.wipe_tree(DATA)
    if not searchprefs.dev_layout():       # in an installed copy these folders are Jobby's own; in the author's layout they hold the person's real files
        if TAILORED.exists(): errs += profiles.wipe_tree(TAILORED)
        if KB.exists() and KB.name == "knowledge_base.md": errs += _wipe_file(KB)
    for name in ("results", "state.json", "companies.txt", "companies.txt.bak"):
        t = SWEEP_DIR / name
        try:
            if t.is_dir(): errs += profiles.wipe_tree(t)
            elif t.exists(): errs += _wipe_file(t)
        except Exception as e: errs.append(str(e))
    return {"ok": not errs, "msg": "" if not errs else "Some files could not be removed: " + "; ".join(errs[:3])}

def _wipe_file(f):
    try:
        size = f.stat().st_size
        with open(f, "r+b") as h: h.write(b"\0" * size); h.flush(); os.fsync(h.fileno())
        f.unlink(); return []
    except Exception as e: return [f"{f.name}: {e}"]

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, obj, code=200, ctype="application/json", extra=None):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        # No other web site may show Jobby inside a frame (that would let it trick you into clicking), guess file types, or cache your data.
        self.send_header("X-Frame-Options", "DENY"); self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff"); self.send_header("Referrer-Policy", "no-referrer"); self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)
    def body(self):
        try: n = int(self.headers.get("Content-Length", 0))
        except ValueError: n = -1
        if n < 0 or n > 8_000_000: raise ValueError("request too large")
        try: d = json.loads(self.rfile.read(n) or b"{}")
        except Exception: raise ValueError("request was not valid JSON")
        if not isinstance(d, dict): raise ValueError("request must be a JSON object")
        return d
    def local_only(self):
        ok_hosts = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        org = self.headers.get("Origin")
        if self.headers.get("Host", "") in ok_hosts and (org is None or org in {"http://" + h for h in ok_hosts}): return True
        self.send({"error": "forbidden"}, 403); return False
    def has_key(self):
        """True for the browser (or second start) of the person who started this Jobby."""
        if same(self.headers.get("X-Jobby-Key"), KEY): return True
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == f"jobby_{PORT}" and same(v, KEY): return True
        return False
    def allowed(self):
        if self.has_key(): return True
        self.send({"error": "not_opened_here"}, 401); return False
    def gate(self, p):
        """Profile safety checks for every data route. Returns True when the request may go on."""
        if not p.startswith("/api/") or p.startswith("/api/profiles"): return True
        if REG.is_locked(ACTIVE): self.send({"error": "locked", "profile": ACTIVE}, 423); return False
        hp = self.headers.get("X-Profile")
        if hp is not None and hp != ACTIVE: self.send({"error": "profile_changed", "active": ACTIVE}, 409); return False
        return True
    def profiles_api(self, p, b=None):
        if p == "/api/profiles": return self.send(REG.public())
        b = b or {}
        if p == "/api/profiles/create":
            pid, err = REG.create(b.get("name"), b.get("pin") or None)
            return self.send({"ok": bool(pid) and not err.startswith("Profile created, but"), "id": pid, "msg": err})
        if p == "/api/profiles/rename": return self.send({"ok": REG.rename(b.get("id"), b.get("name"))})
        if p == "/api/profiles/pin":
            ok, msg = REG.set_pin(b.get("id"), b.get("pin") or None, b.get("current")); return self.send({"ok": ok, "msg": msg})
        if p == "/api/profiles/lock": return self.send({"ok": REG.lock(b.get("id") or ACTIVE)})
        if p == "/api/profiles/switch":
            with switch_lock:
                if busy(): return self.send({"ok": False, "msg": "Something is still running (sweep, AI or mail). Wait for it to finish, then switch."})
                ok, msg = REG.switch(b.get("id"), b.get("pin"))
                if ok: bind(b.get("id"))
                return self.send({"ok": ok, "msg": msg, "active": ACTIVE})
        if p == "/api/profiles/unlock":
            ok, msg = REG.check_pin(b.get("id"), b.get("pin"))
            if ok and REG.get(b.get("id")).get("pin"): REG.unlocked.add(b.get("id"))
            return self.send({"ok": ok, "msg": msg})
        if p == "/api/profiles/delete":
            with switch_lock:
                if busy(): return self.send({"ok": False, "msg": "Something is still running. Wait for it to finish."})
                try: gone = REG.paths(b.get("id"))["data"]; ai_keys = aiproviders._load(gone).get("keys", [])
                except Exception: ai_keys = []
                ok, msg = REG.delete(b.get("id"), b.get("confirm"), b.get("pin"))
                if ok: aiproviders.forget_all(ai_keys, b.get("id"))
                return self.send({"ok": ok, "msg": msg})
        return self.send({"error": "not found"}, 404)
    def do_GET(self):
        if not self.local_only(): return
        p = self.path
        if p.startswith("/?ticket="):
            if not use_ticket(p[9:]) and not self.has_key(): return self.send(LOCKED_PAGE, 401, "text/html; charset=utf-8")
            return self.send(b"", 303, "text/plain", {"Location": "/", "Set-Cookie": f"jobby_{PORT}={KEY}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Strict"})
        if p == "/" and not self.has_key(): return self.send(LOCKED_PAGE, 401, "text/html; charset=utf-8")
        if p.startswith("/api/") and not self.allowed(): return
        if p.startswith("/api/profiles"): return self.profiles_api(p)
        if p == "/fonts/InterVariable.woff2": return self.send((HERE / "fonts" / "InterVariable.woff2").read_bytes(), ctype="font/woff2")
        if not self.gate(p): return
        if p == "/": return self.send((HERE / "index.html").read_bytes(), ctype="text/html; charset=utf-8")
        if p in ("/icon.svg", "/favicon.ico"): return self.send((HERE / "icon.svg").read_bytes(), ctype="image/svg+xml")
        if p == "/api/roles": return self.send(roles_json())
        if p == "/api/sweep/status": return self.send(sweep_state)
        if p == "/api/ai/status": return self.send(ai_state)
        if p == "/api/enrich/status": return self.send(enrich_state)
        if p == "/api/companies/verify/status": return self.send(names_state)
        if p == "/api/ai/compare/status": return self.send(cmp_state)
        if p == "/api/ai/setup":
            hw = aisetup.ram_gb(); sg = aisetup.suggestions(); raw = {}
            try: raw = json.loads((DATA / "config.json").read_text(encoding="utf-8-sig"))
            except Exception: pass
            a = workshop.ai_conf()
            return self.send({"conf": {k: a.get(k, "") for k in AI_FIELDS + ("name", "cloud")}, "alert": aiproviders.alert(a),
                              "providers": [{k: x[k] for k in ("id", "name", "keys", "prefix")} for x in aiproviders.PROVIDERS], "ram_gb": hw, "tier": aisetup.guess_tier(hw),
                              "suggest": sg, "detected": aisetup.detect(), "needs_setup": not raw.get("setup_done") and "ai" not in raw and "model" not in raw})
        if p == "/api/mail/status": return self.send(mail_state)
        if p == "/api/mail/setup": return self.send(mail_setup_view())
        if p == "/api/search/setup": return self.send(search_view())
        if p == "/api/companies/watch": return self.send(watch_view())
        if p == "/api/companies/add/status": return self.send(comp_state)
        m = re.match(r"/api/ics/(.+)", p)
        if m:
            b = ics(m.group(1))
            return self.send(b, ctype="text/calendar", extra={"Content-Disposition": 'attachment; filename="job-event.ics"'}) if b else self.send({"error": "set a follow-up date or interview time first"}, 400)
        if p == "/api/kb": return self.send({"entries": workshop.list_entries(), "ai": workshop.ai_conf()})
        m = re.match(r"/api/highlight/(.+)", p)
        if m:
            res = workshop.highlight(urllib.request.unquote(m.group(1)))
            if isinstance(res, dict):
                try:
                    cc = db(); res["kb_empty"] = cc.execute("SELECT COUNT(*) FROM kb_entries").fetchone()[0] == 0; cc.close()
                except Exception: pass
            return self.send(res)
        m = re.match(r"/api/phrasing/(.+)", p)
        if m: return self.send(workshop.latest_phrasing(urllib.request.unquote(m.group(1))) or {})
        m = re.match(r"/api/workshop/(.+)", p)
        if m: return self.send(workshop.workshop_state(urllib.request.unquote(m.group(1))))
        m = re.match(r"/api/tailor/(.+)", p)
        if m:
            c = db(); r = c.execute("SELECT tailor_dir FROM roles WHERE id=?", (m.group(1),)).fetchone(); c.close()
            f = TAILORED / (r["tailor_dir"] or "x") / "tailor_draft.md" if r else None
            return self.send({"text": f.read_text(encoding="utf8") if f and f.exists() else ""})
        self.send({"error": "not found"}, 404)
    def do_POST(self):
        if not self.local_only(): return
        try: b = self.body()
        except ValueError as e: return self.send({"error": str(e)}, 413 if "large" in str(e) else 400)
        p = self.path
        if p == "/api/quit":
            if busy(): return self.send({"ok": False, "msg": "Jobby is still working on something. Wait for it to finish, then quit."})
            self.send({"ok": True}); threading.Thread(target=lambda: (time.sleep(0.4), os._exit(0)), daemon=True).start(); return
        if not self.allowed(): return          # quitting (above) needs no key, so the uninstaller can always stop Jobby
        if p == "/api/ticket": return self.send({"ticket": new_ticket()})
        if p.startswith("/api/profiles"): return self.profiles_api(p, b)
        if not self.gate(p): return
        if p == "/api/erase":
            with switch_lock:
                if busy(): return self.send({"ok": False, "msg": "Jobby is still working on something. Wait for it to finish."})
                r = erase_everything(b); self.send(r)
                if r["ok"]: threading.Thread(target=lambda: (time.sleep(0.5), os._exit(0)), daemon=True).start()
                return
        if p == "/api/search/setup":
            try: return self.send({"ok": True, "prefs": searchprefs.save(b)})
            except ValueError as e: return self.send({"ok": False, "msg": str(e)})
        if p == "/api/companies/add":
            with lock:
                if comp_state["running"]: return self.send({"ok": False, "msg": "Still checking the last batch."})
                if sweep_state["running"]: return self.send({"ok": False, "msg": "A sweep is running. Try again when it finishes."})
                comp_state.update(running=True, msg="Looking each one up on Greenhouse, Lever and Ashby...", results=[])
            threading.Thread(target=run_add_companies, args=(b.get("text"),), daemon=True).start(); return self.send({"ok": True})
        if p == "/api/companies/remove":
            if sweep_state["running"]: return self.send({"ok": False, "msg": "A sweep is running. Try again when it finishes."})
            return self.send({"ok": True, "removed": remove_companies(b.get("slugs") or [])})
        c = db()
        if p == "/api/companies/verify":
            with lock:
                if names_state["running"]: return self.send({"ok": False})
                names_state["running"] = True
            threading.Thread(target=verify_names, daemon=True).start(); return self.send({"ok": True})
        if p == "/api/enrich/dismiss":
            meta_set("enrich_dismissed", str(int(b.get("count", 0)))); return self.send({"ok": True})
        if p == "/api/enrich":
            with lock:
                if enrich_state["running"]: return self.send({"ok": False})
                enrich_state["running"] = True
            threading.Thread(target=enrich_roles, args=(80,), daemon=True).start(); return self.send({"ok": True})
        if p == "/api/sweep":
            ok = run_sweep(); return self.send({"ok": ok, "need": "search" if (not ok and not searchprefs.load()) else None})
        if p == "/api/import": return self.send({"msg": import_all()})
        if p == "/api/score":
            if workshop.is_manual(): return self.send({"ok": False, "msg": "Rating fit needs an AI that Jobby can talk to directly (Ollama, LM Studio or a cloud key). Click the AI button to set one up. In copy-and-paste mode, use Analyze fit on a job instead."})
            return self.send({"ok": start_ai(score_roles, b.get("ids"))})
        if p == "/api/ai/compare":
            ms = [str(x).strip() for x in (b.get("models") or []) if str(x).strip()][:3]
            if len(ms) < 2 or not b.get("id") or workshop.is_manual(): return self.send({"ok": False, "msg": "Pick a job and two different models (not available in manual mode)."})
            with lock:
                if cmp_state["running"] or ai_state["running"]: return self.send({"ok": False, "msg": "The AI is busy with another job."})
                cmp_state["running"] = True
            threading.Thread(target=compare_models, args=(b["id"], ms, b.get("note")), daemon=True).start(); return self.send({"ok": True})
        if p == "/api/ai/test":
            conf = ai_fields(b)
            if not conf: return self.send({"ok": False, "grade": "fail", "msg": "Choose how to connect first."})
            return self.send(aisetup.test(conf, workshop.llm, workshop.parse_json))
        if p == "/api/ai/models": return self.send(ai_models(b))
        if p == "/api/steps":
            f = DATA / "config.json"; cur = json.loads(f.read_text(encoding="utf-8-sig")) if f.exists() else {}
            new, moves, bad = steps.update(steps.load(cur), b.get("steps"))
            if bad: return self.send({"ok": False, "msg": bad})
            c = db()
            for gone, to in moves.items(): c.execute("UPDATE roles SET app_status=? WHERE app_status=?", (to, gone))
            c.commit(); c.close()
            cur["steps"] = [{"key": k, "label": l} for k, l in new]
            f.write_text(json.dumps(cur, indent=2), encoding="utf8")
            return self.send({"ok": True, "moved": moves})
        if p == "/api/config":
            f = DATA / "config.json"; cur = json.loads(f.read_text(encoding="utf-8-sig")) if f.exists() else {}
            ai = ai_fields(b.get("ai"))
            if not ai: return self.send({"error": "bad mode"}, 400)
            cur["ai"] = ai
            if b.get("setup_done"): cur["setup_done"] = True
            f.write_text(json.dumps(cur, indent=2), encoding="utf8"); return self.send({"ok": True})
        if p == "/api/kb/add":
            i = workshop.add_entry(b.get("kind", "experience"), b.get("text", ""), b.get("employer", ""), b.get("role", ""), b.get("period", ""), "manual", None, b.get("supersedes"))
            return self.send({"ok": bool(i), "id": i, "msg": "Added." if i else "Not added (empty or already in the database)."})
        if p == "/api/kb/read":                 # preview only: reads a file or pasted text in memory, saves nothing
            try: return self.send(resumeimport.read(b.get("name"), b.get("b64"), b.get("text"), b.get("what")))
            except resumeimport.Problem as e: return self.send({"ok": False, "msg": str(e)})
        if p == "/api/kb/commit":               # saves only the lines the person ticked
            ok_kinds = {"experience", "achievement", "skill", "education", "story", "note"}
            added = dup = 0
            for it in (b.get("items") or [])[:900]:
                if not isinstance(it, dict): continue
                t = str(it.get("text", "")).strip()[:2000]
                if not t: continue
                k = it.get("kind") if it.get("kind") in ok_kinds else "experience"
                if workshop.add_entry(k, t, str(it.get("employer", ""))[:200], "", str(it.get("period", ""))[:60], source="import"): added += 1
                else: dup += 1
            smp = b.get("sample") if isinstance(b.get("sample"), dict) else {}
            sk = smp.get("kind") if smp.get("kind") in ("resume_sample", "cover_letter_sample") else None
            sample = bool(sk and str(smp.get("text", "")).strip() and workshop.add_entry(sk, str(smp["text"]).strip()[:6000], str(smp.get("label", ""))[:80], source="import"))
            msg = (f"Added {added} {'entry' if added == 1 else 'entries'} to your experience database" + (f" ({dup} were already there)" if dup else "") if (added or dup) else "") 
            if sample: msg += ("; " if msg else "") + "saved as a writing sample (wording only, never used as a fact)"
            return self.send({"ok": True, "msg": (msg or "Nothing new was added") + "."})
        if p in ("/api/workshop/analyze", "/api/workshop/generate"):
            kind = b.get("kind", "resume")
            if workshop.is_manual() and not b.get("reply"):
                r = workshop.role_row(b["id"])
                return self.send({"manual": True, "prompt": workshop.analyze_prompt(r) if p.endswith("analyze") else workshop.generate_prompt(r, kind)})
            fn = (workshop.run_analyze, b["id"], b.get("reply")) if p.endswith("analyze") else (workshop.run_generate, b["id"], kind, b.get("reply"))
            return self.send({"ok": start_job(*fn)})
        if p == "/api/jd/save":
            txt = str(b.get("text", ""))[:60000]
            if len(txt.strip()) >= 80 and workshop.role_row(b.get("id")): workshop.save_doc(b["id"], "jd", txt)
            return self.send({"ok": True})
        if p == "/api/phrase":
            ids = [int(i) for i in b.get("evidence_ids", []) if str(i).isdigit()][:6]
            req = str(b.get("requirement", ""))[:600]; notes = str(b.get("notes", ""))[:4000]; fb = str(b.get("feedback", ""))[:1000]
            if workshop.is_manual() and not b.get("reply"):
                return self.send({"manual": True, "prompt": workshop.phrase_prompt(workshop.role_row(b["id"]), req, notes, ids, fb, b.get("previous"))})
            return self.send({"ok": start_job(workshop.run_phrase, b["id"], req, notes, ids, fb, b.get("previous"), b.get("reply"))})
        if p == "/api/phrase/save": return self.send({"saved": workshop.save_phrasing(b["id"], str(b.get("requirement", ""))[:600], str(b.get("note", ""))[:4000], str(b.get("bullet", ""))[:1000])})
        if p == "/api/workshop/answers": return self.send({"saved": workshop.save_answers(b["id"], b.get("answers", []))})
        if p == "/api/mail/check": return self.send({"msg": check_mail()})
        if p == "/api/mail/setup": return self.send(mail_setup_save(b))
        if p == "/api/mail/test": return self.send(mail_test())
        if p == "/api/mail/handle":
            ids = b.get("ids") if isinstance(b.get("ids"), list) else [b.get("id")]
            ids = [int(i) for i in ids[:500] if str(i).lstrip("-").isdigit()]
            done = 0
            for hid in ids:
                h = c.execute("SELECT * FROM mail_hits WHERE id=?", (hid,)).fetchone()
                if not h: continue
                if b.get("accept") and h["suggestion"] in steps.keys(cfg()):
                    when = h["at_iso"] or datetime.now().isoformat(timespec="seconds")
                    c.execute("UPDATE roles SET app_status=?, applied_at=COALESCE(applied_at, ?) WHERE id=?", (h["suggestion"], when[:10], h["role_id"]))
                    c.execute("INSERT INTO events(role_id,at,what) VALUES(?,?,?)", (h["role_id"], when, json.dumps({"app_status": h["suggestion"], "via": "email"})))
                c.execute("UPDATE mail_hits SET handled=1 WHERE id=?", (hid,)); done += 1
            c.commit(); return self.send({"ok": True, "done": done})
        if p == "/api/company":
            c.execute("INSERT INTO company_notes(company,notes,contacts) VALUES(?,?,?) ON CONFLICT(company) DO UPDATE SET notes=excluded.notes, contacts=excluded.contacts",
                      (b["company"], b.get("notes", ""), b.get("contacts", ""))); c.commit(); return self.send({"ok": True})
        if p == "/api/policy":
            c.execute("INSERT INTO policies VALUES(?,?,?,?) ON CONFLICT(company) DO UPDATE SET max_apps=excluded.max_apps, window_months=excluded.window_months, note=excluded.note",
                      (b["company"], int(b["max_apps"]), int(b["window_months"]), b.get("note", ""))); c.commit(); return self.send({"ok": True})
        if p == "/api/location/hide":
            ids = location_candidates(c)
            for i in range(0, len(ids), 200):
                chunk = ids[i:i + 200]; c.execute("UPDATE roles SET archived=1, archived_reason='outside location' WHERE id IN (%s)" % ",".join("?" * len(chunk)), chunk)
            c.commit(); return self.send({"ok": True, "hidden": len(ids)})
        if p == "/api/smartadd/preview": return self.send({"items": smart_preview(b)})
        if p == "/api/smartadd/save": return self.send(smart_save(b))
        if p == "/api/add":
            rid = "m-" + hashlib.md5((b["url"] + b["title"]).encode()).hexdigest()[:12]
            c.execute("INSERT OR IGNORE INTO roles(id,company,title,tier,url,apply_url,comp,remote_status,first_seen,last_verified,source) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (rid, b["company"], b["title"], b.get("tier", "U"), b["url"], b["url"], b.get("comp"), b.get("remote_status"), date.today().isoformat(), date.today().isoformat(), "manual"))
            c.commit(); return self.send({"ok": True})
        if p == "/api/open":
            d = TAILORED / Path(b["folder"]).name
            if d.is_dir() and hasattr(os, "startfile"): os.startfile(str(d))
            return self.send({"ok": d.is_dir()})
        m = re.match(r"/api/role/(.+)", p)
        if m:
            rid = urllib.request.unquote(m.group(1)); sets, bad = clean_edits(b)
            if bad: return self.send({"ok": False, "msg": bad}, 400)
            cur = c.execute("SELECT app_status, applied_at FROM roles WHERE id=?", (rid,)).fetchone()
            if sets.get("app_status") not in (None, "not_applied") and cur and not cur["applied_at"] and not sets.get("applied_at"):
                sets["applied_at"] = date.today().isoformat()     # first move past "Not applied", whatever the step is called
            if sets:
                c.execute("UPDATE roles SET " + ",".join(f"{k}=?" for k in sets) + " WHERE id=?", (*sets.values(), rid))
                c.execute("INSERT INTO events(role_id,at,what) VALUES(?,?,?)", (rid, datetime.now().isoformat(timespec="seconds"), json.dumps(sets))); c.commit()
            return self.send({"ok": True})
        self.send({"error": "not found"}, 404)

class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"      # on Windows "reuse" would let two programs share the port at once

if __name__ == "__main__":
    mine = running_copy()
    if mine: open_ui(*mine); sys.exit()                         # second double-click: just show the running Jobby
    bind(REG.reg["active"])
    add_starter_companies()
    if REG.is_locked(ACTIVE): pass   # data stays unreadable until the PIN is entered in the app
    try: srv = Server(("127.0.0.1", PORT), H)
    except OSError:
        for _ in range(3):                                      # two quick double-clicks: the first Jobby may still be starting
            mine = running_copy()
            if mine: open_ui(*mine); sys.exit()
            time.sleep(0.5)
        if older_jobby_running(): open_ui(PORT); sys.exit()
        srv = None
        for PORT in range(8766, 8786):                          # another program has 8765: use the next free port
            try: srv = Server(("127.0.0.1", PORT), H); break
            except OSError: continue
        if srv is None: print("Jobby could not start: ports 8765 to 8785 are all in use by other programs."); sys.exit(1)
    write_key_file()
    threading.Thread(target=scheduler, daemon=True).start()
    print(f"Jobby running at http://localhost:{PORT}  (Ctrl+C to stop)")
    if sys.stdout and sys.stdout.isatty(): print(f"If no window opens, use this link (it works once, for 10 minutes): http://localhost:{PORT}/?ticket={new_ticket()}")
    if "--no-browser" not in sys.argv: open_ui(PORT, new_ticket())
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
