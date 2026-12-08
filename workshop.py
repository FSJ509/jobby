"""Resume + cover letter workshop. Append-only experience database (kb_entries), versioned documents,
provider-agnostic AI (ollama | openai-compatible | anthropic | manual copy/paste). Stdlib only."""
import hashlib, json, os, re, urllib.error, urllib.request
from datetime import datetime
from pathlib import Path

CTX = {}
def setup(**k): CTX.update(k)
def db(): return CTX["db"]()
def cfg(): return CTX["cfg"]()

SCHEMA = """
CREATE TABLE IF NOT EXISTS kb_entries(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, employer TEXT, role TEXT, period TEXT,
  text TEXT NOT NULL, tags TEXT, source TEXT, job_ref TEXT, supersedes INTEGER, hash TEXT UNIQUE, created_at TEXT);
CREATE TABLE IF NOT EXISTS kb_embeddings(entry_id INTEGER PRIMARY KEY, model TEXT, vec TEXT);
CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY AUTOINCREMENT, role_id TEXT, kind TEXT, version INTEGER, body TEXT, meta TEXT, created_at TEXT);
CREATE TRIGGER IF NOT EXISTS kb_no_delete BEFORE DELETE ON kb_entries BEGIN SELECT RAISE(ABORT,'knowledge base is append-only'); END;
CREATE TRIGGER IF NOT EXISTS kb_no_edit BEFORE UPDATE OF kind,employer,role,period,text,source,job_ref,supersedes,hash ON kb_entries BEGIN SELECT RAISE(ABORT,'knowledge base is append-only'); END;
CREATE TRIGGER IF NOT EXISTS doc_no_delete BEFORE DELETE ON documents BEGIN SELECT RAISE(ABORT,'documents are append-only'); END;
CREATE TRIGGER IF NOT EXISTS doc_no_edit BEFORE UPDATE ON documents BEGIN SELECT RAISE(ABORT,'documents are append-only'); END;
"""
def init_schema(c): c.executescript(SCHEMA)

# ---------------- AI providers ----------------
class Manual(Exception):
    def __init__(self, prompt): self.prompt = prompt

def ai_conf():
    c = cfg(); a = dict(c.get("ai") or {})
    a.setdefault("mode", "ollama"); a.setdefault("model", c.get("model", "qwen2.5:7b"))
    a.setdefault("url", c.get("ollama_url", "http://localhost:11434") if a["mode"] == "ollama" else "")
    return a

def is_manual(): return ai_conf()["mode"] == "manual"

def _post(url, body, headers, timeout=600):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r: return json.loads(r.read())

def _err_text(e):
    try:
        d = json.loads(e.read().decode("utf-8", "replace")); return str(d.get("error") or d)
    except Exception: return str(e)

def installed_models(a=None):
    """Names of the models installed in the local Ollama (empty list if it can't be reached)."""
    a = a or ai_conf()
    try:
        d = json.loads(urllib.request.urlopen(a["url"].rstrip("/") + "/api/tags", timeout=5).read())
        return [m["name"] for m in d.get("models", [])]
    except Exception: return []

def norm_conf(d):
    a = dict(d or {}); a["mode"] = a.get("mode") or "ollama"; a.setdefault("model", "")
    if a["mode"] == "ollama" and not a.get("url"): a["url"] = "http://localhost:11434"
    return a

def llm(prompt, as_json=False, reply=None, conf=None):
    a = norm_conf(conf) if conf else ai_conf(); m = a["mode"]
    if m == "manual":
        if reply is None: raise Manual(prompt)
        return reply
    try:
        if m == "ollama":
            b = {"model": a["model"], "prompt": prompt, "stream": False, "think": False,
                 "options": {"temperature": 0.2, "num_ctx": int(a.get("num_ctx") or 10240)}}
            if as_json: b["format"] = "json"
            url = a["url"].rstrip("/") + "/api/generate"
            try: return _post(url, b, {})["response"]
            except urllib.error.HTTPError as e:
                err = _err_text(e)
                if e.code == 400 and "think" in err.lower():          # model has no thinking mode: retry without that option
                    b.pop("think"); return _post(url, b, {})["response"]
                if e.code == 404 and "not found" in err.lower():
                    have = installed_models(a)
                    raise RuntimeError(f"The model '{a['model']}' isn't installed in Ollama. "
                                       + (f"Installed: {', '.join(have)}. Choose one under Knowledge > AI settings. " if have else "")
                                       + f"Or install it by running: ollama pull {a['model']}")
                raise RuntimeError(f"Ollama error {e.code}: {err[:200]}")
        key = os.environ.get(a.get("api_key_env", "JT_API_KEY"), "")
        if not key: raise RuntimeError(f"Set the {a.get('api_key_env', 'JT_API_KEY')} environment variable to your API key.")
        if m == "openai":
            d = _post((a.get("url") or "https://api.openai.com/v1").rstrip("/") + "/chat/completions",
                      {"model": a["model"], "temperature": 0.2, "messages": [{"role": "user", "content": prompt}]}, {"Authorization": "Bearer " + key})
            return d["choices"][0]["message"]["content"]
        if m == "anthropic":
            d = _post((a.get("url") or "https://api.anthropic.com").rstrip("/") + "/v1/messages",
                      {"model": a["model"], "max_tokens": 4096, "temperature": 0.2, "messages": [{"role": "user", "content": prompt}]},
                      {"x-api-key": key, "anthropic-version": "2023-06-01"})
            return d["content"][0]["text"]
        raise RuntimeError(f"Unknown ai mode '{m}'. Use ollama, openai, anthropic or manual.")
    except RuntimeError: raise
    except Exception as e:
        raise RuntimeError(f"AI ({m}) not reachable: {e}")

def parse_json(t):
    t = (t or "").strip()
    try: return json.loads(t)
    except Exception: pass
    m = re.search(r"\{.*\}", t, re.S)
    if m:
        try: return json.loads(m.group(0))
        except Exception: pass
    return None

# ---------------- knowledge base (append-only) ----------------
def _h(kind, text): return hashlib.sha1((kind + "|" + re.sub(r"\s+", " ", text.lower()).strip()).encode()).hexdigest()

def add_entry(kind, text, employer="", role="", period="", source="manual", job_ref=None, supersedes=None, tags=""):
    text = (text or "").strip()
    if not text: return None
    c = db()
    try:
        cur = c.execute("INSERT INTO kb_entries(kind,employer,role,period,text,tags,source,job_ref,supersedes,hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (kind, employer, role, period, text, tags, source, job_ref, supersedes, _h(kind, text), datetime.now().isoformat(timespec="seconds")))
        c.commit(); return cur.lastrowid
    except Exception: return None
    finally: c.close()

def import_markdown_raw(path):
    p = Path(path)
    if not p.exists(): return f"File not found: {p}"
    employer = ""; n = 0
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        t = line.strip()
        if t.startswith("#"): employer = t.lstrip("#").strip(); continue
        if t.startswith(("-", "*")) and len(t) > 12: n += bool(add_entry("imported", t.lstrip("-* ").strip(), employer, source="import"))
        elif len(t) > 50 and not t.startswith(("|", "```", "---")): n += bool(add_entry("note", t, employer, source="import"))
    return f"Imported {n} new entries from {p.name} (duplicates skipped; nothing was changed or removed)."

# Lines that only say what must NOT be used. They go to the always-on rules file, never into the experience database.
EXCLUDE_ONLY = re.compile(r"non-professional context|should not be used|not used as (resume|recruiting)", re.I)
DROP = re.compile(r"still open before using", re.I)   # unresolved to-do notes: neither experience nor rules
PERIOD = re.compile(r"^((?:[A-Z][a-z]+ )?\d{4}\s*[–-]\s*(?:(?:[A-Z][a-z]+ )?\d{4}|Present))", re.I)
KEEP_H2 = ("professional summary", "ai fluency", "education", "tools & systems", "added 20", "career targeting")

RULES_HEAD = """HARD CONSTRAINTS (from the candidate; these override everything else and must never be broken):
- Use only facts in the experience database. Never invent employers, titles, dates, numbers, tools, outcomes or scope.
- Use the employment dates and titles exactly as they appear in the database.
- Do not claim experience, credentials or tools the database does not contain.
- Do not explain or apologize for gaps in employment unless the candidate asks.
- Style: industry-standard shorthand, short clean bullets, no inflated language.
(Add your own rules here, one per line: anything the AI must always or never say about your background. This file is data/framing_rules.txt.)"""

def import_markdown(path):
    p = Path(path)
    if not p.exists(): return f"File not found: {p}"
    text = p.read_text(encoding="utf-8-sig")
    if "Locked Framing Rules" not in text: return import_markdown_raw(path)
    h2 = h3 = ""; role = employer = period = ""; n = skipped = 0; excl = []
    for line in text.splitlines():
        t = line.strip()
        if not t: continue
        if t.startswith("### "):
            h3 = t[4:].strip(); period = ""
            if " — " in h3: role, employer = [x.strip() for x in h3.split(" — ", 1)]
            else: role, employer = "", h3
            continue
        if t.startswith("## "): h2 = t[3:].strip(); h3 = ""; role = ""; employer = h2[:80]; period = ""; continue
        if t.startswith("#"): continue
        h = h2.lower()
        in_exp = h.startswith("professional experience")
        if not (in_exp or h.startswith(KEEP_H2)): continue
        if in_exp and not h3: continue
        if in_exp and not period:
            m = PERIOD.match(t)
            if m: period = m.group(1).strip()
        if t.startswith(("-", "*")): body = t.lstrip("-* ").strip(); bullet = True
        elif len(t) > 50 and not t.startswith(("|", "```", "---")): body = t; bullet = False
        else: continue
        if len(body) < 12: continue
        if h.startswith("career targeting") and "new fact" not in body.lower(): continue
        if DROP.search(body): continue
        if EXCLUDE_ONLY.search(body): excl.append(body); continue
        r = add_entry("imported" if bullet else "note", body, employer, role if in_exp else "", period if in_exp else "", source="import")
        if r: n += 1
        else: skipped += 1
    rf = CTX["data"] / "framing_rules.txt"
    note = ""
    if not rf.exists() or not rf.read_text(encoding="utf8").strip():
        rf.write_text(RULES_HEAD + ("\n" + "\n".join("- " + e for e in excl) if excl else "") + "\n", encoding="utf8")
        note = " Created data/framing_rules.txt (always sent to the AI; you can edit it)."
    return f"Imported {n} new entries from {p.name} ({skipped} already present). Locked rules and not-for-resume notes were kept out of the experience database." + note

import xml.etree.ElementTree as ET, zipfile
_CONTACT = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|\+?\d[\d ().-]{8,}\d|linkedin\.com/\S+", re.I)
def _docx_text(path):
    """Plain text of a .docx (stdlib only). Refuses oversized files."""
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > 5_000_000: return ""
            root = ET.fromstring(z.read("word/document.xml"))
    except Exception: return ""
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    out = []
    for p in root.iter(ns + "p"):
        t = "".join((x.text or "") if x.tag == ns + "t" else ("\t" if x.tag == ns + "tab" else "") for x in p.iter())
        if t.strip(): out.append(t.strip())
    return "\n".join(out)

def import_samples(folder, since="2026-11-30"):
    """Past tailored resumes (newer than `since`, after the fact corrections) and cover letters become WORDING samples only.
    Contact details are stripped, and samples are never used as evidence for a claim."""
    root = Path(folder)
    if not root.exists(): return f"Folder not found: {root}"
    cut = datetime.fromisoformat(since).timestamp(); nr = nc = 0
    for f in sorted(root.glob("*/*.docx")):
        if "_to_delete" in f.parts or f.parent.name.endswith("-Workshop") or f.name.startswith("~$"): continue
        is_cl = "cover" in f.name.lower()
        if not is_cl and f.stat().st_mtime < cut: continue
        text = _docx_text(f)
        if not text: continue
        lines = text.splitlines()
        if not is_cl:                                   # drop the name / title / contact header: start at the summary
            i = next((k for k, l in enumerate(lines) if "summary" in l.lower()), 0); lines = lines[i:]
        body = _CONTACT.sub("", "\n".join(lines)).strip()[:6000]
        if len(body) < 200: continue
        r = add_entry("cover_letter_sample" if is_cl else "resume_sample", body, employer=f.parent.name, role=f.stem, source="tailored_folder")
        if r: nc += is_cl; nr += (not is_cl)
    return f"Added {nr} resume samples and {nc} cover letter samples (wording only; duplicates skipped). Contact details were removed."

def guide_text():
    f = Path(__file__).parent / "phrasing_guide.txt"
    try: return f.read_text(encoding="utf8").strip()[:3500]
    except Exception: return ""

def approved_style(n=6):
    """This candidate's own previously approved bullets (this profile only), so new wording matches their voice."""
    c = db(); rows = [r[0] for r in c.execute("SELECT text FROM kb_entries WHERE kind='approved_bullet' ORDER BY id DESC LIMIT ?", (n,))]; c.close()
    return "\n".join("- " + x for x in rows)

def rules_text():
    f = CTX["data"] / "framing_rules.txt"
    return f.read_text(encoding="utf8").strip()[:5000] if f.exists() else ""

def list_entries():
    c = db()
    rows = [dict(r) for r in c.execute("SELECT * FROM kb_entries ORDER BY id")]
    sup = {r["supersedes"] for r in rows if r["supersedes"]}
    for r in rows: r["superseded"] = r["id"] in sup
    c.close(); return rows

SAMPLE_KINDS = ("cover_letter_sample", "resume_sample")   # wording samples, never evidence
def active_entries(): return [r for r in list_entries() if not r["superseded"] and r["kind"] not in SAMPLE_KINDS]

# ---------------- retrieval: pick the entries most relevant to a posting ----------------
EMBED_Q = "Represent this sentence for searching relevant passages: "
def _embed(texts, a=None, timeout=120):
    """Vectors from the local Ollama embedding model, or None if it isn't available (callers fall back to keyword scoring)."""
    a = a or ai_conf()
    if a.get("mode") != "ollama" or not texts: return None
    model = cfg().get("embed_model") or "mxbai-embed-large"
    try:
        out = []
        for i in range(0, len(texts), 16):
            d = _post(a["url"].rstrip("/") + "/api/embed", {"model": model, "input": texts[i:i + 16]}, {}, timeout=timeout)
            out += d["embeddings"]
        return out if len(out) == len(texts) else None
    except Exception: return None

def _cos(x, y):
    dot = sum(p * q for p, q in zip(x, y)); nx = sum(p * p for p in x) ** .5; ny = sum(q * q for q in y) ** .5
    return dot / (nx * ny) if nx and ny else 0.0

def _entry_vectors(es):
    """Cached vectors per entry; embeds only the ones not stored yet. Returns {id: vec} or None."""
    model = cfg().get("embed_model") or "mxbai-embed-large"
    c = db(); c.execute("CREATE TABLE IF NOT EXISTS kb_embeddings(entry_id INTEGER PRIMARY KEY, model TEXT, vec TEXT)")
    have = {r[0]: json.loads(r[1]) for r in c.execute("SELECT entry_id, vec FROM kb_embeddings WHERE model=?", (model,))}
    todo = [e for e in es if e["id"] not in have]
    if todo:
        vs = _embed([f"{e['employer'] or ''} {e['role'] or ''}: {e['text']}"[:1500] for e in todo])
        if vs is None: c.close(); return None
        for e, v in zip(todo, vs):
            c.execute("INSERT OR REPLACE INTO kb_embeddings VALUES(?,?,?)", (e["id"], model, json.dumps(v))); have[e["id"]] = v
        c.commit()
    c.close(); return have

def kb_context(jd, limit=12000, per_employer=2):
    """Entries for the prompt: ranked by meaning (embeddings) when the embedding model is installed, else by shared words.
    Every employer keeps its best few entries, so the draft is never built from one job only."""
    es = active_entries(); CTX["retrieval"] = "keyword"
    if not es: return "", set()
    sc = None
    if (jd or "").strip():
        vecs = _entry_vectors(es)
        if vecs:
            q = _embed([EMBED_Q + jd[:2000]])
            if q: sc = {e["id"]: _cos(q[0], vecs[e["id"]]) for e in es}; CTX["retrieval"] = "meaning"
    if sc is None:
        words = set(re.findall(r"[a-z]{4,}", (jd or "").lower()))
        sc = {e["id"]: len(words & set(re.findall(r"[a-z]{4,}", (e["text"] + " " + (e["role"] or "")).lower()))) for e in es}
    rank = sorted(es, key=lambda e: (-sc[e["id"]], e["id"]))
    def line(e): return f"[{e['id']}] {e['employer'] or ''} | {e['role'] or ''} | {e['period'] or ''} | {e['kind']}: {e['text']}"
    chosen = []; n = 0; seen = {}
    for e in rank:                       # pass 1: best few per employer
        k = e["employer"] or ""
        if not e["role"] or seen.get(k, 0) >= per_employer: continue   # guarantee only real jobs (entries that have a role)
        ln = len(line(e))
        if n + ln > limit: continue
        seen[k] = seen.get(k, 0) + 1; chosen.append(e); n += ln
    ids = {e["id"] for e in chosen}
    for e in rank:                       # pass 2: fill remaining room by relevance
        if e["id"] in ids: continue
        ln = len(line(e))
        if n + ln > limit: continue
        chosen.append(e); ids.add(e["id"]); n += ln
    chosen.sort(key=lambda e: e["id"])
    return "\n".join(line(e) for e in chosen), {e["id"] for e in es}

# ---------------- workshop ----------------
def profile_text():
    f = CTX["data"] / "profile.txt"; return f.read_text(encoding="utf8") if f.exists() else ""
def candidate_name():
    m = re.search(r"^Name:\s*([^.\n]+)", profile_text(), re.M); return m.group(1).strip() if m else ""

def role_row(rid):
    c = db(); r = c.execute("SELECT * FROM roles WHERE id=?", (rid,)).fetchone(); c.close(); return dict(r) if r else None

def get_jd(r):
    c = db(); row = c.execute("SELECT body FROM documents WHERE role_id=? AND kind='jd' ORDER BY id DESC LIMIT 1", (r["id"],)).fetchone(); c.close()
    if row: return row[0]
    jd = CTX["fetch_jd"](r["apply_url"] or r["url"])
    save_doc(r["id"], "jd", jd or "")
    return jd

def save_doc(rid, kind, body, meta=None):
    c = db()
    v = (c.execute("SELECT MAX(version) FROM documents WHERE role_id=? AND kind=?", (rid, kind)).fetchone()[0] or 0) + 1
    c.execute("INSERT INTO documents(role_id,kind,version,body,meta,created_at) VALUES(?,?,?,?,?,?)", (rid, kind, v, body, json.dumps(meta or {}), datetime.now().isoformat(timespec="seconds")))
    c.commit(); c.close(); return v

def analyze_prompt(r):
    jd = get_jd(r) or "(posting text could not be fetched - use the title only and say so)"
    ctx, _ = kb_context(jd)
    return ("You compare a job posting to a candidate's experience database. Use ONLY the entries given; never invent experience.\n\n"
            f"CANDIDATE PROFILE:\n{profile_text()}\n\n{rules_text()}\n\nEXPERIENCE DATABASE (id | employer | role | period | text):\n{ctx}\n\n"
            f"JOB: {r['title']} at {r['company']}\nPOSTING:\n{jd[:6000]}\n\n"
            'Return JSON only: {"requirements":[{"req":"short requirement from the posting","status":"match|partial|gap","evidence_ids":[entry ids],'
            '"question":"for partial/gap only: one specific question asking the candidate whether they have relevant experience"}]}. Max 12 requirements, most important first.')

def run_analyze(rid, reply=None):
    r = role_row(rid); out = llm(analyze_prompt(r), as_json=True, reply=reply)
    d = parse_json(out) or {"requirements": [], "raw": out}
    ids = kb_context("")[1] if False else {e["id"] for e in active_entries()}
    for q in d.get("requirements", []): q["evidence_ids"] = [i for i in q.get("evidence_ids", []) if isinstance(i, int) and i in ids]
    save_doc(rid, "analysis", json.dumps(d)); return d

def save_answers(rid, answers):
    n = 0
    for a in answers:
        if (a.get("answer") or "").strip():
            n += bool(add_entry("gap_answer", f"{a['answer'].strip()}", period="", role=(a.get("question") or "")[:200], source="gap_answer", job_ref=rid, tags=a.get("req", "")))
    return n

def sample_context(jd, r, n=2, each=1800):
    """Two past approved resumes closest to this posting, as WORDING guidance only."""
    c = db(); rows = [dict(x) for x in c.execute("SELECT employer, role, text FROM kb_entries WHERE kind='resume_sample' ORDER BY id DESC LIMIT 200")]; c.close()
    if not rows: return ""
    words = set(re.findall(r"[a-z]{4,}", ((jd or "")[:3000] + " " + (r.get("title") or "")).lower()))
    rows.sort(key=lambda x: -len(words & set(re.findall(r"[a-z]{4,}", (x["role"] + " " + x["text"][:2500]).lower()))))
    ex = "\n---\n".join(x["text"][:each] for x in rows[:n])
    return ("PHRASING SAMPLES (resumes he approved for other roles). Copy only the wording style and bullet structure. "
            "Every fact in your answer must still come from the EXPERIENCE DATABASE above, never from these samples:\n" + ex + "\n\n")

def generate_prompt(r, kind):
    jd = get_jd(r) or ""; ctx, _ = kb_context(jd)
    c = db(); samples = [x[0][:2500] for x in c.execute("SELECT text FROM kb_entries WHERE kind='cover_letter_sample' ORDER BY id DESC LIMIT 2")]; c.close()
    base = (f"CANDIDATE PROFILE:\n{profile_text()}\n\n{rules_text()}\n\n{guide_text()}\n\nEXPERIENCE DATABASE (id | employer | role | period | text). Entries of kind gap_answer hold answers the candidate gave to fill gaps; the question is in the role column.\n{ctx}\n\n"
            f"JOB: {r['title']} at {r['company']}\nPOSTING:\n{jd[:6000]}\n\n")
    if kind == "resume":
        rs = sample_context(jd, r)
        base += rs
        return ("You tailor a resume using ONLY the experience database. Never invent employers, dates, numbers, tools or outcomes. Reword only; every bullet must cite the entry ids it comes from.\n\n" + base +
                'Return JSON only: {"summary":"max 3 sentences","experience":[{"employer":"","role":"","period":"","bullets":[{"text":"","ids":[entry ids]}]}],"skills":["only skills present in the database"]}. '
                "Order experience by relevance to the posting; use 3-5 bullets per employer.")
    ex = ("\n\nWRITING SAMPLES (match the candidate's voice):\n" + "\n---\n".join(samples)) if samples else ""
    return ("You write a brief, professional cover letter using ONLY the experience database. Never invent experience. Max 280 words, 3 short paragraphs, no filler openers like 'I am writing to apply'. Address it to the hiring team unless a name is given. Sign off with the candidate's name." + ex + "\n\n" + base +
            'Return JSON only: {"letter":"the full letter text","used_ids":[entry ids used]}')

def render_resume(d, valid):
    lines = []; bad = 0
    if d.get("summary"): lines += [d["summary"], ""]
    for e in d.get("experience", []):
        lines.append(f"{e.get('role', '')} - {e.get('employer', '')} ({e.get('period', '')})")
        for b in e.get("bullets", []):
            ok = any(i in valid for i in b.get("ids", []))
            bad += (not ok); lines.append(f"- {b.get('text', '')}" + ("" if ok else "  [UNSUPPORTED - no matching database entry; verify or remove]"))
        lines.append("")
    if d.get("skills"): lines.append("Skills: " + ", ".join(d["skills"]))
    return "\n".join(lines).strip(), bad

def run_generate(rid, kind, reply=None):
    r = role_row(rid); out = llm(generate_prompt(r, kind), as_json=True, reply=reply); d = parse_json(out)
    valid = {e["id"] for e in active_entries()}
    if kind == "resume":
        body, bad = render_resume(d, valid) if d else (out, 0)
        v = save_doc(rid, "resume", body, {"unsupported": bad, "data": d})
    else:
        body = (d or {}).get("letter") or out; bad = 0
        v = save_doc(rid, "cover_letter", body, {"used_ids": (d or {}).get("used_ids", [])})
    folder = CTX["tailored"] / (re.sub(r"[^A-Za-z0-9]+", "-", r["company"]).strip("-")[:30] + "-" + re.sub(r"[^A-Za-z0-9]+", "-", r["title"]).strip("-")[:40] + "-Workshop")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{'resume' if kind == 'resume' else 'cover_letter'}_v{v}.md").write_text(body, encoding="utf8")  # new version file each time; nothing overwritten
    c = db(); c.execute("UPDATE roles SET tailor_dir=?, tailor_requested=1 WHERE id=?", (folder.name, rid)); c.commit(); c.close()
    return v


# ---------------- match view: highlight the posting by how well your experience covers each line ----------------
_STOP = set("""a about above after all also an and any are as at be been being both but by can could do does each etc for from have has had
how if in into is it its may more most must new no not of on one only or other our out over per such than that the their them then there these they
this those through to under up use used using via was we were what when where which while who will with within without would you your yours
ability able across apply based build candidate candidates company culture day days drive every excellent experience experienced following good great
help high including join knowledge looking love make need needs opportunity part people plus position preferred provide required requirements responsibilities
role roles skills strong team teams time understanding want well work working year years role responsibilities qualifications benefits salary equal employer""".split())
_GENERIC = set("recruit hire hiring talent candidate source sourc interview manage partner process data pipeline analytic environment closing build maintain run senior learn develop support create lead drive improve strategy business".split())
def _stem(w):
    w = w.lower()
    if len(w) > 5: w = re.sub(r"(ing|ers|er|ed|es|ions|ion|ment|s)$", "", w)
    return w
def _terms(text):
    """(stem, display word, is_specific). Specific = a named tool/technology: capitalised mid-sentence, ALLCAPS, or containing digits/+/#."""
    out = []; first = True
    for w in re.findall(r"[A-Za-z][A-Za-z0-9+#.]*|[0-9]+[A-Za-z+#]+", text or ""):
        lw = w.lower().strip(".")
        isfirst, first = first, False
        if len(lw) < 3 or lw in _STOP: continue
        spec = bool(re.search(r"[0-9+#]", w)) or (w.isupper() and len(w) >= 2) or (w[0].isupper() and not isfirst and not w.isupper())
        out.append((_stem(lw), w.strip("."), spec))
    return out

def _split_lines(jd):
    lines = []
    for raw in (jd or "").replace("\r", "").split("\n"):
        t = raw.strip()
        if not t: lines.append([]); continue
        t = re.sub(r"^[•·*\-–●]+\s*", "", t)
        parts = [t] if len(t) <= 240 else [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z])", t) if x.strip()]
        lines.append(parts)
    return lines

def highlight(rid):
    r = role_row(rid)
    if not r: return {"error": "role not found"}
    jd = get_jd(r) or ""
    if len(jd.strip()) < 80: return {"has_jd": False, "lines": [], "counts": {}}
    es = active_entries()
    estem = []
    for e in es:
        st = {x[0] for x in _terms((e["text"] or "") + ("" if e["kind"] in ("gap_answer", "approved_bullet") else " " + (e["role"] or "")))}
        estem.append(st)
    vec = None
    out_lines = []; counts = {"strong": 0, "good": 0, "partial": 0, "gap": 0}
    for parts in _split_lines(jd):
        segs = []
        for t in parts:
            terms = _terms(t); uniq = {}; spec = set()
            for st_, w, sp in terms:
                uniq.setdefault(st_, w)
                if sp: spec.add(st_)
            weight = {s_: (2.0 if s_ in spec else 0.3 if s_ in _GENERIC else 0.6) for s_ in uniq}
            tot = sum(weight.values()); words = len(t.split())
            seg = {"text": t, "level": "none"}
            if len(uniq) >= 2 and words >= 4 and not (words <= 7 and not re.search(r"[,.;:]", t) and t.istitle()):
                scored = []
                for e, st in zip(es, estem):
                    hit = [s_ for s_ in uniq if s_ in st]
                    if hit: scored.append((sum(weight[s_] for s_ in hit), len(hit), e, hit))
                matched = {s_ for _, _, _, hit in scored for s_ in hit}
                cov = sum(weight[s_] for s_ in matched) / tot if tot else 0
                miss_spec = [uniq[s_] for s_ in spec if s_ not in matched]
                support = sum(1 for sc in scored if sc[1] >= (2 if len(uniq) > 2 else 1))
                scored.sort(key=lambda x: (-x[0], x[2]["id"])); scored = [x for x in scored if x[0] >= 1.2]   # drop entries that only share filler words
                if miss_spec: level = "gap" if cov < 0.4 else "partial"
                else: level = "strong" if cov >= 0.7 and support >= 2 else "good" if cov >= 0.5 and support >= 1 else "partial" if cov >= 0.25 else "gap"
                if len(uniq) < 3 and level == "gap" and not miss_spec: level = "none"
                if level != "none": counts[level] += 1
                seg.update(level=level, coverage=round(cov, 2), terms=[uniq[s_] for s_ in uniq if s_ in matched][:12], missing=[uniq[s_] for s_ in uniq if s_ not in matched][:8], missing_specific=miss_spec[:6],
                           evidence=[{"id": e["id"], "employer": (e["employer"] or "")[:60], "role": e["role"] or "", "text": e["text"].replace("**", "")[:320]} for _, _, e, _ in scored[:3]])
            segs.append(seg)
        out_lines.append(segs)
    total = sum(counts.values())
    return {"has_jd": True, "lines": out_lines, "counts": counts, "total": total, "retrieval": "keywords"}

def phrase_prompt(r, requirement, notes, evidence_ids, feedback="", previous=None):
    es = {e["id"]: e for e in active_entries()}
    ev = "\n".join(f"[{i}] {es[i]['employer'] or ''} | {es[i]['role'] or ''} | {es[i]['period'] or ''}: {es[i]['text']}" for i in evidence_ids if i in es) or "(none)"
    prev = ""
    if previous: prev = "\nYOUR PREVIOUS OPTIONS:\n" + "\n".join("- " + (p.get("text") or "") for p in previous) + f"\nTHE CANDIDATE'S FEEDBACK ON THEM: {feedback}\nRevise accordingly.\n"
    style = approved_style()
    return ("You help a candidate phrase resume bullets so they read as professional, business-minded and are found quickly by recruiters and applicant tracking systems. "
            "Use ONLY the candidate's own notes and the database entries below. Never invent employers, titles, dates, numbers, tools, outcomes or scope. "
            "If the notes lack detail, keep the bullet general instead of adding any.\n\n" + rules_text() + "\n\n" + guide_text() + "\n\n"
            + (f"WORDING THIS CANDIDATE HAS APPROVED BEFORE (match this voice and level of detail):\n{style}\n\n" if style else "")
            + f"JOB: {r['title']} at {r['company']}\nPOSTING REQUIREMENT: {requirement}\n\nRELATED DATABASE ENTRIES:\n{ev}\n\nCANDIDATE'S NOTES (their own words):\n{notes or '(none given)'}\n{prev}\n"
            'Return JSON only: {"options":[{"text":"one resume bullet, max 28 words, starting with a past-tense verb","uses":"which note or entry id it relies on"}],'
            '"questions":["up to 3 short questions whose answers (scale, frequency, result, tools) would make the bullet stronger"]}. Give 3 options with different emphasis, each following the PHRASING GUIDE.')

def run_phrase(rid, requirement, notes, evidence_ids, feedback="", previous=None, reply=None):
    r = role_row(rid); out = llm(phrase_prompt(r, requirement, notes, evidence_ids, feedback, previous), as_json=True, reply=reply)
    d = parse_json(out) or {"options": [], "raw": out}
    es = {e["id"]: e for e in active_entries()}
    src = (notes or "") + " " + " ".join(es[i]["text"] for i in evidence_ids if i in es)
    known = set(re.findall(r"\d[\d,.]*", src))
    for o in d.get("options", []):
        bad = [n for n in re.findall(r"\d[\d,.]*", o.get("text", "")) if n.rstrip(".,") not in {k.rstrip(".,") for k in known}]
        if bad: o["warn"] = "Contains a number that is not in your notes or database: " + ", ".join(bad) + ". Verify or remove it."
    save_doc(rid, "phrasing", json.dumps(d), {"requirement": requirement})
    return d

def latest_phrasing(rid):
    c = db(); row = c.execute("SELECT body, meta, created_at FROM documents WHERE role_id=? AND kind='phrasing' ORDER BY id DESC LIMIT 1", (rid,)).fetchone(); c.close()
    return {"result": json.loads(row[0]), "meta": json.loads(row[1] or "{}"), "at": row[2]} if row else None

def save_phrasing(rid, requirement, note, bullet):
    n = 0
    if (note or "").strip(): n += bool(add_entry("gap_answer", note.strip(), role=(requirement or "")[:200], source="match_view", job_ref=rid, tags=requirement or ""))
    if (bullet or "").strip(): n += bool(add_entry("approved_bullet", bullet.strip(), role=(requirement or "")[:200], source="match_view", job_ref=rid, tags=requirement or ""))
    return n


def workshop_state(rid):
    c = db()
    an = c.execute("SELECT body,created_at FROM documents WHERE role_id=? AND kind='analysis' ORDER BY id DESC LIMIT 1", (rid,)).fetchone()
    docs = [dict(x) for x in c.execute("SELECT id,kind,version,body,meta,created_at FROM documents WHERE role_id=? AND kind IN ('resume','cover_letter') ORDER BY id DESC", (rid,))]
    ans = [dict(x) for x in c.execute("SELECT id,role AS question,text AS answer FROM kb_entries WHERE job_ref=? AND kind='gap_answer'", (rid,))]
    c.close()
    return {"analysis": json.loads(an[0]) if an else None, "analysis_at": an[1] if an else None, "docs": docs, "answers": ans, "mode": ai_conf()["mode"]}
