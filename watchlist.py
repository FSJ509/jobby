"""Pure helpers for the list of companies Jobby watches (companies.txt). Stdlib only, no network."""
import re
from urllib.parse import unquote

SLUG_OK = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,60}$")
WD_RE = re.compile(r"(?:https?://)?([a-z0-9-]{1,60})\.(wd\d{1,3})\.myworkdayjobs\.com(/[^\s?#]*)?", re.I)
WD_SITE_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")


def parse_workday(raw):
    """A Workday careers link -> (tenant, wdN, site) or None. Only the fixed myworkdayjobs.com host pattern is accepted."""
    m = WD_RE.match((raw or "").strip())
    if not m: return None
    parts = [x for x in (m.group(3) or "").split("/") if x]
    if parts and re.fullmatch(r"[a-z]{2}-[A-Za-z]{2}", parts[0]): parts = parts[1:]
    if not parts or not WD_SITE_OK.match(parts[0]): return None
    return m.group(1).lower(), m.group(2).lower(), parts[0]

BOARD_URLS = [(re.compile(r"greenhouse\.io/(?:v1/boards/|embed/job_board\?for=)?([A-Za-z0-9_-]+)", re.I), "gh"),
              (re.compile(r"jobs(?:\.eu)?\.lever\.co/([A-Za-z0-9_-]+)", re.I), "lv"),
              (re.compile(r"ashbyhq\.com/(?:posting-api/job-board/)?([A-Za-z0-9_.%-]+)", re.I), "ab")]

def parse_company_input(text):
    """Pasted names or career-page links -> [(label, [slug guesses], ats hint or None, problem or None)]."""
    out = []
    for raw in re.split(r"[\n,;]+", str(text or "")):
        raw = raw.strip()
        if not raw: continue
        if len(raw) > 200: out.append((raw[:40], [], None, "That entry is too long.")); continue
        if re.match(r"https?://", raw, re.I) or re.search(r"\.(com|io|co|net|org|ai)(/|$)", raw, re.I):
            wd = parse_workday(raw)
            if wd:
                out.append((f"{wd[0]} (Workday)", [f"{wd[0]}|{wd[1]}|{wd[2]}"], "wd", None)); continue
            if "myworkdayjobs" in raw.lower():
                out.append((raw[:60], [], None, "Could not read that Workday link. Open the company's job list on its careers page and paste the address from your browser (it looks like https://company.wd5.myworkdayjobs.com/SiteName).")); continue
            for rx, ats in BOARD_URLS:
                m = rx.search(raw)
                if m and m.group(1).lower() not in ("embed", "v1", "boards", "jobs"):
                    sl = unquote(m.group(1)).lower(); out.append((sl, [sl] if SLUG_OK.match(sl) else [], ats, None if SLUG_OK.match(sl) else "That link has a name Jobby cannot use.")); break
            else:
                why = ("That is not a Greenhouse, Lever, Ashby or Workday careers link. Open the company's careers page, click a job, and look at the address: if it starts with jobs.lever.co/, boards.greenhouse.io/, jobs.ashbyhq.com/ or contains myworkdayjobs.com, paste that.")
                out.append((raw[:60], [], None, why))
            continue
        n = re.sub(r"\b(inc|llc|ltd|corp|corporation|company|co)\b\.?", "", raw.lower()); words = re.findall(r"[a-z0-9]+", n)
        if not words: out.append((raw[:40], [], None, "Could not read that as a company name.")); continue
        g = ["".join(words), "-".join(words), words[0]]
        out.append((raw[:60], [x for i, x in enumerate(g) if SLUG_OK.match(x) and x not in g[:i]], None, None))
    return out[:25]



def _key(name): return re.sub(r"[^a-z0-9]", "", re.sub(r"\b(inc|llc|ltd|corp|corporation|company|co)\b\.?", "", (name or "").lower()))


def workday_lookup(name, directory):
    """A typed company name -> (display name, tenant, wdN, site) from the built-in Workday directory, or None.
    directory is the "companies" part of workday_directory.json."""
    k = _key(name)
    if not k: return None
    for disp, e in (directory or {}).items():
        if k in {_key(disp)} | {_key(a) for a in e.get("aliases", [])}:
            p = str(e.get("site", "")).split("|")
            if len(p) == 3 and re.fullmatch(r"[a-z0-9-]{1,60}", p[0]) and re.fullmatch(r"wd\d{1,3}", p[1]) and WD_SITE_OK.match(p[2]):
                return disp, p[0], p[1], p[2]
    return None


def drop_slugs(text, drop):
    """Remove board names from companies.txt text, keeping comments and other names. Returns (new text, how many removed)."""
    out, n = [], 0
    for line in text.splitlines():
        if line.strip().startswith("#") or not line.strip(): out.append(line); continue
        toks = line.split(); keep = [t for t in toks if t not in drop]; n += len(toks) - len(keep)
        if keep: out.append(" ".join(keep))
    return "\n".join(out) + "\n", n


def workday_lines(text):
    """Parse data/workday_sites.txt -> [(tenant, wd, site, name)] (comments and bad lines skipped)."""
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"): continue
        p = [x.strip() for x in line.split("|")]
        if len(p) == 4 and p[0] and re.fullmatch(r"wd\d{1,3}", p[1]) and p[2]: out.append(tuple(p))
    return out
