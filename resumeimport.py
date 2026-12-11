"""Read a resume (or a past cover letter) from a file or pasted text and turn it into a preview a person can review.

Stdlib only. Nothing here writes anything: the app shows the preview, and only saves what the person ticks.
Files are read in memory and never stored. Contact details (email, phone, LinkedIn, web links) are removed.
"""
import base64, binascii, io, re, zipfile
import xml.etree.ElementTree as ET
import pdftext

MAX_BYTES = 5_000_000            # largest file accepted
MAX_TEXT = 200_000               # characters read from it
MAX_ITEMS = 400                  # lines offered in one preview
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

PHONE = r"(?:\+\d[\d ().-]{7,}\d)|(?:(?:\+?1[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]?\d{4})"   # real phone shapes, not date ranges like 2018 - 2021
CONTACT = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|" + PHONE + r"|linkedin\.com/\S+|github\.com/\S+|https?://\S+|www\.\S+", re.I)
STRONG = "\u2022\u00b7\u25aa\u25e6\u25cf\u25cb\u25a0\u25a1\u27a2\u27a4\u25ba\u2713\u2714"        # real bullet symbols: may touch the text
BULLETCH = "-*\u2013\u2014" + STRONG + "\ue000-\uf8ff"
PUA = re.compile("[\ue000-\uf8ff]")                                              # symbol-font bullets: no space after them
BULLET = re.compile(r"^\s*(?:[" + STRONG + r"\ue000-\uf8ff]\s*|[-*\u2013\u2014]\s+|\d{1,2}[.)]\s+)")
LONE_BULLET = re.compile(r"^\s*[" + BULLETCH + r"]\s*$")
MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?|Spring|Summer|Fall|Winter)"
DATES = re.compile(r"((?:" + MONTH + r"\.? )?(?:19|20)\d{2})\s*(?:-|\u2013|\u2014|to)\s*((?:" + MONTH + r"\.? )?(?:19|20)\d{2}|present|current|now)", re.I)

# (kind saved in the database, heading words). "note" = summary-type text, offered but not ticked by default.
SECTIONS = [
    ("note", r"(professional |career |executive )?(summary|profile|objective)|about( me)?|contact( information| details| info)?|personal( information| details| info)?"),
    ("experience", r"(professional |work |relevant |employment |career )?(experience|history)|employment( history)?"),
    ("education", r"education( and training)?|training|certifications?|licen[sc]es?( and certifications?)?|courses"),
    ("skill", r"(technical |core |key |professional )?skills|competencies|tools( (&|and) (systems|technologies))?|technologies"),
    ("achievement", r"(key )?(achievements?|accomplishments|awards?|honors)( and awards)?"),
    ("story", r"projects?|volunteer(ing)?( experience)?|publications?"),
]


BREAK = "\x0c"                  # a new column or block began (PDF text only)


class Problem(Exception):
    """A message that is safe to show to the person."""


def _decode(b):
    for enc in ("utf-8-sig", "cp1252"):
        try: return b.decode(enc)
        except UnicodeDecodeError: pass
    return b.decode("utf-8", "replace")


def docx_text(data):
    """Plain text of a .docx. Refuses oversized or odd files and any XML that declares entities."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        if len(z.namelist()) > 3000: raise Problem("That Word file looks unusual, so I did not open it.")
        info = z.getinfo("word/document.xml")
        if info.file_size > 5_000_000: raise Problem("That Word file is too large to read.")
        xml = z.open(info).read(5_000_001)
    except Problem: raise
    except (KeyError, zipfile.BadZipFile):
        raise Problem("That does not look like a Word .docx file. Try saving it again as .docx, or paste the text.")
    if b"<!DOCTYPE" in xml[:2000].upper() or b"<!ENTITY" in xml.upper():
        raise Problem("That Word file contains something Jobby will not open. Paste the text instead.")
    try: root = ET.fromstring(xml)
    except ET.ParseError: raise Problem("I could not read that Word file. Try saving it again as .docx, or paste the text.")
    out = []
    for p in root.iter(_W + "p"):
        t = "".join((x.text or "") if x.tag == _W + "t" else ("\t" if x.tag == _W + "tab" else (" " if x.tag == _W + "br" else "")) for x in p.iter())
        if t.strip(): out.append(t.strip())
    return "\n".join(out)


def _heading(t):
    """(title, kind) if this line is a section heading, else None."""
    md = t.startswith("#")
    s = t.lstrip("#").strip().rstrip(":").strip()
    if not s or len(s) > 40 or s.endswith("."): return None
    for kind, rx in SECTIONS:
        if re.fullmatch(rx, s, re.I): return s, kind
    return None


def _clean_lines(raw):
    lines, removed = [], 0
    for l in raw.split("\n"):
        if l.strip("\x0c \t\r") == "" and "\x0c" in l: lines.append(BREAK); continue
        t = l.strip()
        if t and PUA.match(t[0]): t = "\u2022 " + PUA.sub("", t).strip()               # keep it as a bullet marker
        else: t = PUA.sub("", t).strip()                                               # stray symbol characters anywhere else
        if not t: continue
        c = CONTACT.sub(" ", t)
        if c != t:
            removed += 1
            if len(re.sub(r"[\s|\u2022\u00b7,;:/()\-\u2013\u2014]+", " ", c).strip()) < 3: continue
            t = re.sub(r"\s+", " ", c).strip(" |\u2022\u00b7,;-\u2013\u2014")
        if re.fullmatch(r"(?:page\s*)?\d{1,3}(?:\s*(?:of|/)\s*\d{1,3})?", t, re.I): continue     # page numbers
        m = re.match(r"([A-Za-z &]{3,40}):\s+(\S.*)$", t)          # "Skills: Python, SQL" = a heading and its content on one line
        if m and _heading(m.group(1)): lines += [m.group(1), m.group(2)]; continue
        lines.append(t)
    return lines, removed


CONNECT = ("and", "or", "of", "to", "with", "for", "in", "the", "a", "an", "by", "on", "at", "as", "from", "that", "which", "while")


def _reflow(lines):
    """Join lines that a PDF or a narrow window broke in the middle of a sentence. Returns [text, is_bullet, is_heading]."""
    items, pend = [], False
    for t in lines:
        if t == BREAK: items.append([BREAK, False, False]); pend = False; continue
        if LONE_BULLET.match(t): pend = True; continue
        m = BULLET.match(t); bullet = bool(m) or pend; pend = False
        body = BULLET.sub("", t).strip() if m else t
        if body: items.append([body, bullet, _heading(body) is not None and not bullet])
    out = []
    for body, bullet, head in items:
        if out and body != BREAK and out[-1][0] != BREAK and not bullet and not head and not out[-1][2] and not DATES.search(body) and not body.startswith("#") and not out[-1][0].startswith("#"):
            prev = out[-1][0]; last = prev.rsplit(" ", 1)[-1].lower().strip(",;")
            # Only join when the break is clearly mid-sentence. Wrongly merging two separate facts is worse than leaving a wrapped line split.
            if body[0].islower() or prev.endswith((",", "-", "\u2013", "/", "&")) or last in CONNECT:
                out[-1][0] = prev + ("" if prev.endswith("-") and body[0].islower() else " ") + body; continue
        out.append([body, bullet, head])
    return out


def _block(section, kind):
    return {"section": section, "kind": kind, "title": "", "period": "", "lines": [], "head": [], "checked": kind != "note"}


def _finish(b, hdr_ok):
    b.pop("date_only", None)
    hd = b.pop("head")
    per = b["period"]
    if hdr_ok:
        parts = []
        for h in hd:
            if per and per in h: h = h.replace(per, " ")
            h = re.sub(r"\s+", " ", h).strip(" |,;:\u2013\u2014-@\u00b7")
            if h: parts.append(h)
        b["title"] = " \u2014 ".join(parts)[:200]
    else: b["lines"] = hd + b["lines"]
    return b


def parse(text, what="resume"):
    """Clean text and (for a resume) group it into sections and jobs a person can review quickly. Returns the preview."""
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")[:MAX_TEXT]
    lines, removed = _clean_lines(raw)
    if len("".join(lines)) < 20:
        raise Problem("I could not find any text to import. Check the file, or paste the text instead.")
    if what == "cover":
        return {"ok": True, "what": "cover", "text": "\n".join(l[0] for l in _reflow(lines))[:6000], "removed": removed, "items": []}

    items = _reflow(lines)
    saw_head = any(x[2] for x in items)
    items = [x for k, x in enumerate(items) if not (x[0] == BREAK and (k == 0 or k == len(items) - 1))]
    blocks, sec, kind, cur, fmt = [], None, None, None, None      # fmt: do title lines come "before" or "after" a standalone date line
    sample = []

    def start(section, k):
        nonlocal cur
        cur = _block(section, k); cur["_hdr"] = k in ("experience", "story", "achievement"); blocks.append(cur)

    for idx, (body, bullet, head) in enumerate(items):
        if body == BREAK:
            if sec is not None: sec, kind, cur, fmt = None, None, None, None
            continue
        if (not head and not bullet and kind != "skill" and body.isupper() and len(body) <= 30 and len(body.split()) <= 3
                and not any(ch.isdigit() for ch in body) and len(body) >= 4):
            sec, kind, cur, fmt = body.title(), "story", None, None; sample.append(body); continue      # an ALL-CAPS heading Jobby does not know
        if head:
            h = _heading(body); sec, kind = h; cur = None; fmt = None; sample.append(body); continue
        if sec is None:
            if saw_head:                                       # name / headline lines above the first heading
                if idx == 0 and len(body) <= 40 and not DATES.search(body) and len(body.split()) <= 4 and not any(ch.isdigit() for ch in body): continue
                job_line = DATES.search(body) and not bullet and len(body) <= 140 and not body.endswith(".")   # "Acme - Recruiter, 2020-2024" before any heading
                sec, kind = ("Resume", "experience") if body.startswith("#") or job_line else ("Top of resume", "note")
            else: sec, kind = "Resume", "experience"
        sample.append(body)
        if body.startswith("#"):
            txt = body.lstrip("#").strip()
            if idx == 0 and re.match(r"#\s", body): continue          # a document title, not a job
            if kind in ("experience", "story", "achievement") and txt:
                start(sec, kind); mm = DATES.search(txt); cur["head"] = [txt]; cur["period"] = mm.group(0) if mm else ""; continue
            body = txt
        if cur is None: start(sec, kind)
        if not cur["_hdr"]:
            cur["lines"].append(body); continue
        m = DATES.search(body)
        date_line = bool(m) and not bullet and len(body) <= 140 and not body.endswith(".")
        short = (not bullet) and len(body) <= 90 and not body.endswith(".")
        if date_line:
            only_date = len(re.sub(r"[\s|,;:\u2013\u2014\-@\u00b7()]+", "", body.replace(m.group(0), ""))) < 4
            if only_date and fmt is None: fmt = "before" if (cur["head"] and not cur["period"] and not cur["lines"]) else "after"
            if cur["head"] and not cur["lines"] and not cur["period"]:
                cur["head"].append(body); cur["period"] = m.group(0)
            else:
                pulled = []
                if only_date and fmt == "before":              # title / company lines printed above a standalone date line
                    while cur["lines"] and len(pulled) < 2 and len(cur["lines"][-1]) <= 80 and not cur["lines"][-1].endswith(".") and not cur["bullet_flags"][-1]:
                        pulled.insert(0, cur["lines"].pop()); cur["bullet_flags"].pop()
                start(sec, kind); cur["head"] = pulled + [body]; cur["period"] = m.group(0); cur["date_only"] = only_date and fmt == "after"
            cur.setdefault("bullet_flags", [])
        elif short and not cur["lines"] and (not cur["period"] or cur.get("date_only")):
            cur["head"].append(body); cur["date_only"] = False        # title / company lines belong to the heading until its date has appeared
        else:
            cur["lines"].append(body); cur.setdefault("bullet_flags", []).append(bullet)
    out = []
    for b in blocks:
        hdr_ok = b.pop("_hdr", False); b.pop("bullet_flags", None)
        b = _finish(b, hdr_ok)
        if b["title"] or b["lines"]: out.append(b)
    if not out: raise Problem("I could not find any lines to import. Check the file, or paste the text instead.")
    for b in out: b["lines"] = [l[:700] for l in b["lines"]][:80]
    return {"ok": True, "what": "resume", "items": out[:MAX_ITEMS], "truncated": len(out) > MAX_ITEMS,
            "text": "\n".join(x for x in sample if x != BREAK)[:6000], "removed": removed}


def read(name=None, b64=None, text=None, what="resume"):
    """Entry point for the app: a file (base64) or pasted text in, a preview out. Raises Problem with a plain message."""
    what = "cover" if what == "cover" else "resume"
    if text is None:
        if not b64: raise Problem("No file was received.")
        name = str(name or ""); ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
        b64 = str(b64)
        if len(b64) > MAX_BYTES * 4 // 3 + 16: raise Problem("That file is too big (limit 5 MB).")
        try: data = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError): raise Problem("The file could not be read.")
        if ext == "docx": text = docx_text(data)
        elif ext in ("txt", "md", "markdown"): text = _decode(data)
        elif ext == "pdf":
            try: text = pdftext.extract(data)
            except pdftext.PdfProblem as e: raise Problem(str(e))
        elif ext == "doc":
            raise Problem("Old .doc files are not supported. In Word choose Save As and pick .docx, or paste the text.")
        else: raise Problem("Choose a PDF, Word (.docx), text (.txt) or Markdown (.md) file, or paste the text.")
    out = parse(text, what)
    return out
