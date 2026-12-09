"""Read a resume (or a past cover letter) from a file or pasted text and turn it into a preview a person can review.

Stdlib only. Nothing here writes anything: the app shows the preview, and only saves what the person ticks.
Files are read in memory and never stored. Contact details (email, phone, LinkedIn, web links) are removed.
"""
import base64, binascii, io, re, zipfile
import xml.etree.ElementTree as ET

MAX_BYTES = 3_000_000            # largest file accepted
MAX_TEXT = 200_000               # characters read from it
MAX_ITEMS = 400                  # lines offered in one preview
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

PHONE = r"(?:\+\d[\d ().-]{7,}\d)|(?:(?:\+?1[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]?\d{4})"   # real phone shapes, not date ranges like 2018 - 2021
CONTACT = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|" + PHONE + r"|linkedin\.com/\S+|github\.com/\S+|https?://\S+|www\.\S+", re.I)
BULLET = re.compile(r"^\s*(?:[-*•·▪◦–—]|\d{1,2}[.)])\s+")
DATES = re.compile(r"((?:[A-Za-z]{3,9}\.? )?(?:19|20)\d{2})\s*(?:-|–|—|to)\s*((?:[A-Za-z]{3,9}\.? )?(?:19|20)\d{2}|present|current|now)", re.I)

# (kind saved in the database, heading words). "note" = summary-type text, offered but not ticked by default.
SECTIONS = [
    ("note", r"(professional |career |executive )?(summary|profile|objective)|about( me)?"),
    ("experience", r"(professional |work |relevant |employment |career )?(experience|history)|employment( history)?"),
    ("education", r"education( and training)?|training|certifications?|licen[sc]es?( and certifications?)?|courses"),
    ("skill", r"(technical |core |key |professional )?skills|competencies|tools( (&|and) (systems|technologies))?|technologies"),
    ("achievement", r"(key )?(achievements?|accomplishments|awards?|honors)( and awards)?"),
    ("story", r"projects?|volunteer(ing)?( experience)?|publications?"),
]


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


def parse(text, what="resume"):
    """Clean text and (for a resume) split it into lines grouped by section. Returns the preview."""
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")[:MAX_TEXT]
    lines, removed = [], 0
    for l in raw.split("\n"):
        t = l.strip()
        if not t: continue
        c = CONTACT.sub(" ", t)
        if c != t:
            removed += 1
            if len(re.sub(r"[\s|•·,;:/()\-–—]+", " ", c).strip()) < 3: continue
            t = re.sub(r"\s+", " ", c).strip(" |•·,;-–—")
        lines.append(t)
    if len("".join(lines)) < 20:
        raise Problem("I could not find any text to import. Check the file, or paste the text instead.")
    if what == "cover":
        return {"ok": True, "what": "cover", "text": "\n".join(lines)[:6000], "removed": removed, "items": []}

    saw_head = any(_heading(l) for l in lines)
    items, sample, sec, kind, emp, per = [], [], None, None, "", ""
    for i, t in enumerate(lines):
        h = _heading(t)
        if h:
            sec, kind = h; emp = per = ""; sample.append(t); continue
        if saw_head and sec is None:
            if i < 6 and len(t) <= 60: continue            # the name / title line above the first heading
            sec, kind = "Resume", "experience"
        elif sec is None: sec, kind = "Resume", "experience"
        sample.append(t)
        md = t.startswith("#")
        body = re.sub(r"^[#\s]+", "", t) if md else t
        bullet = bool(BULLET.match(body)); body = BULLET.sub("", body).strip()
        m = DATES.search(body)
        if kind in ("experience", "story", "achievement") and not bullet and (md or (m and len(body) <= 140 and not body.endswith("."))):
            per = m.group(0) if m else ""
            emp = re.sub(r"\s+", " ", body.replace(per, " ") if m else body).strip(" |,;:–—-@·")[:160]
            continue
        if len(body) < (3 if kind == "skill" else 12): continue
        items.append({"section": sec, "kind": kind, "employer": emp if kind in ("experience", "story", "achievement") else "",
                      "period": per if kind in ("experience", "story", "achievement") else "", "text": body[:600], "checked": kind != "note"})
    if not items: raise Problem("I could not find any lines to import. Check the file, or paste the text instead.")
    return {"ok": True, "what": "resume", "items": items[:MAX_ITEMS], "truncated": len(items) > MAX_ITEMS,
            "text": "\n".join(sample)[:6000], "removed": removed}


def read(name=None, b64=None, text=None, what="resume"):
    """Entry point for the app: a file (base64) or pasted text in, a preview out. Raises Problem with a plain message."""
    what = "cover" if what == "cover" else "resume"
    if text is None:
        if not b64: raise Problem("No file was received.")
        name = str(name or ""); ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
        b64 = str(b64)
        if len(b64) > MAX_BYTES * 4 // 3 + 16: raise Problem("That file is too big (limit 3 MB).")
        try: data = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError): raise Problem("The file could not be read.")
        if ext == "docx": text = docx_text(data)
        elif ext in ("txt", "md", "markdown"): text = _decode(data)
        elif ext == "pdf":
            raise Problem("PDF files cannot be read directly. Open the PDF, press Ctrl+A then Ctrl+C to copy the text, and paste it into the box. Or save a copy as a Word .docx file.")
        elif ext == "doc":
            raise Problem("Old .doc files are not supported. In Word choose Save As and pick .docx, or paste the text.")
        else: raise Problem("Choose a Word (.docx), text (.txt) or Markdown (.md) file, or paste the text.")
    out = parse(text, what)
    return out
