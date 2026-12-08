"""Company display names. The sweep stores the job-board address token ("loftorbital"), not the company's own spelling.
This module (1) fixes those names from a list of names checked against each company's job board, (2) lets you add your own
corrections in data/company_names.json, and (3) can re-check every company against its live job board (verify()).
Stdlib only. Network is used only by verify(), and only to read public job-board pages."""
import json, re, urllib.request, urllib.parse
from html import unescape

# token (lowercase, as the sweep stores it) -> the company's own spelling. Checked against the boards' own page titles / API names.
KNOWN = {
    "abridge": "Abridge", "amazon": "Amazon", "andurilindustries": "Anduril Industries", "anduril": "Anduril", "anthropic": "Anthropic",
    "applied": "Applied Intuition", "assured": "Assured", "astranis": "Astranis", "brex": "Brex", "caylent": "Caylent",
    "chaosindustries": "Chaos Industries", "cognition": "Cognition", "coreweave": "CoreWeave", "databricks": "Databricks",
    "datadog": "Datadog", "discord": "Discord", "dualentry": "DualEntry", "exa": "Exa", "fanaticsfbg": "Fanatics Betting & Gaming",
    "fluidstack": "Fluidstack", "gitlab": "GitLab", "kalshi": "Kalshi", "lavendo": "Lavendo", "loftorbital": "Loft Orbital",
    "mongodb": "MongoDB", "nintendo": "Nintendo", "nooks": "Nooks", "notion": "Notion", "openai": "OpenAI", "owner": "Owner.com",
    "perplexity": "Perplexity", "plaid": "Plaid", "ramp": "Ramp", "range": "Range", "reign": "Reign", "robinhood": "Robinhood",
    "saronic": "Saronic", "spacex": "SpaceX", "tailscale": "Tailscale", "talentful": "Talentful", "togetherai": "Together AI",
    "universalagi": "Universal AGI", "voleon": "Voleon", "warp": "Warp", "zoox": "Zoox", "coinbase": "Coinbase",
}

def _user_file(data_dir): return data_dir / "company_names.json"

def load_user(data_dir):
    try: return {k.lower(): v for k, v in json.loads(_user_file(data_dir).read_text(encoding="utf-8")).items() if isinstance(v, str)}
    except Exception: return {}

def save_user(data_dir, m):
    f = _user_file(data_dir); tmp = f.with_suffix(".tmp"); tmp.write_text(json.dumps(m, indent=1, sort_keys=True), encoding="utf-8"); tmp.replace(f)

def needs_fix(name):
    """Names that came straight from a board address: one lowercase word, no capitals, no spaces."""
    n = (name or "").strip()
    return bool(n) and n == n.lower() and " " not in n and re.search(r"[a-z]", n) is not None

def canon(name, data_dir=None):
    """Display spelling for a company name. Names that already have capitals or spaces are left alone."""
    n = (name or "").strip()
    if not needs_fix(n): return n
    k = n.lower()
    if data_dir is not None:
        u = load_user(data_dir)
        if k in u: return u[k]
    return KNOWN.get(k) or n[:1].upper() + n[1:]          # unknown: at least capitalize; verify() can improve it

# ---------- live check against the company's own job board ----------
def _get(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Jobby local tool)", "Accept": "text/html,application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r: return r.read(300_000).decode("utf-8", "replace")

def board_of(url):
    """(ats, token) from a posting address, or (None, None)."""
    u = urllib.parse.urlparse(url or ""); host = u.netloc.lower(); parts = [x for x in u.path.split("/") if x]
    if not parts: return None, None
    if host.endswith("greenhouse.io"): return "greenhouse", parts[0]
    if host.endswith("lever.co"): return "lever", parts[0]
    if host.endswith("ashbyhq.com"): return "ashby", parts[0]
    if host.endswith("workable.com"): return "workable", parts[0]
    if host.endswith("smartrecruiters.com"): return "smartrecruiters", parts[0]
    return None, None

def _clean_title(t):
    t = unescape(re.sub(r"\s+", " ", t or "")).strip()
    t = re.sub(r"\s*[-|–—]\s*(jobs?|careers?|open positions|job board).*$", "", t, flags=re.I)
    t = re.sub(r"\s+(jobs?|careers?)$", "", t, flags=re.I)
    t = re.sub(r"^(jobs?|careers?) at\s+", "", t, flags=re.I)
    return t.strip()

def board_name(url):
    """The company's own name as its job board shows it, or ''. Reads one public page or API call."""
    ats, tok = board_of(url)
    if not ats: return ""
    try:
        if ats == "greenhouse":
            return str(json.loads(_get(f"https://boards-api.greenhouse.io/v1/boards/{urllib.parse.quote(tok)}")).get("name") or "").strip()
        base = {"lever": "https://jobs.lever.co/", "ashby": "https://jobs.ashbyhq.com/", "workable": "https://apply.workable.com/",
                "smartrecruiters": "https://careers.smartrecruiters.com/"}[ats]
        page = _get(base + urllib.parse.quote(tok))
        m = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)', page, re.I) or re.search(r"<title[^>]*>([^<]+)</title>", page, re.I)
        return _clean_title(m.group(1)) if m else ""
    except Exception:
        return ""

def _alnum(s): return re.sub(r"[^a-z0-9]", "", (s or "").lower())

def judge(current, found):
    """How the board's name relates to the stored one: same / style (only case, spaces or symbols differ) / extends / different / none."""
    if not found: return "none"
    if current == found: return "same"
    a, b = _alnum(current), _alnum(found)
    if a == b: return "style"
    if b.startswith(a) or a.startswith(b): return "extends"
    return "different"

def verify(rows, data_dir, progress=None, pause=0.3):
    """rows: [(company, sample_url)]. Fixes names whose only problem is style or a shortened form (writes data/company_names.json),
    and lists names that differ in substance so you can decide. Returns {"fixed": [(old, new)], "ok": n, "review": [(old, found)], "unchecked": [old]}."""
    import time
    user = load_user(data_dir); out = {"fixed": [], "ok": 0, "review": [], "unchecked": []}
    for i, (co, url) in enumerate(rows):
        if progress: progress(i, len(rows))
        found = board_name(url)
        if not found: out["unchecked"].append(co); continue
        v = judge(co, found)
        if v == "same": out["ok"] += 1
        elif v in ("style", "extends") and needs_fix(co):
            user[co.lower()] = found; out["fixed"].append((co, found))
        elif v in ("style", "extends"): out["review"].append((co, found))
        elif v == "different": out["review"].append((co, found))
        time.sleep(pause)
    save_user(data_dir, user)
    return out
