"""Plain text from a PDF, using only the standard library (no packages to install).

Reads what a text-based PDF stores (the kind Word, Google Docs, Chrome, Mac Preview and LibreOffice save). It cannot read
scanned pictures of text, password-protected files, or unusual embedded fonts; in those cases it says so and the person
pastes the text instead. Nothing is executed or saved: the file is parsed in memory, with limits on every loop and on how
much any compressed block may expand.
"""
import base64, re, unicodedata, zlib

MAX_DECODED = 60_000_000     # total bytes any compressed blocks may expand to
MAX_ONE = 25_000_000         # largest single block
MAX_OBJECTS = 40_000
MAX_OPS = 3_000_000
MAX_PAGES = 60


class PdfProblem(Exception):
    """A message that is safe to show to the person."""


class Name(str): pass
class Ref(tuple): pass
class Kw(str): pass

_WS = frozenset(b" \t\r\n\x0c\x00")
_DELIM = frozenset(b"()<>[]{}/%")
_NUM = re.compile(rb"[+-]?(?:\d+\.?\d*|\.\d+)\Z")
_REF = re.compile(rb"(\d+)[ \t\r\n]+(\d+)[ \t\r\n]+R(?![A-Za-z0-9])")


def _skip(b, i):
    n = len(b)
    while i < n:
        c = b[i]
        if c in _WS: i += 1
        elif c == 0x25:
            while i < n and b[i] not in (10, 13): i += 1
        else: break
    return i


def _value(b, i, refs=True, depth=0):
    """One PDF object starting at b[i]: (value, next index). Never raises past its own bounds."""
    n = len(b); i = _skip(b, i)
    if i >= n or depth > 40: return None, n
    c = b[i]
    if c == 0x2f:                                              # /Name
        j = i + 1
        while j < n and b[j] not in _WS and b[j] not in _DELIM: j += 1
        raw = b[i + 1:j]
        if b"#" in raw: raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), raw)
        return Name(raw.decode("latin-1")), j
    if c == 0x28:                                              # (string)
        j, lvl, out = i + 1, 1, bytearray()
        while j < n:
            ch = b[j]
            if ch == 0x5c and j + 1 < n:
                e = b[j + 1]; j += 2
                if e in b"nrtbf": out.append({110: 10, 114: 13, 116: 9, 98: 8, 102: 12}[e])
                elif 48 <= e <= 55:
                    o = e - 48; k = 0
                    while k < 2 and j < n and 48 <= b[j] <= 55: o = o * 8 + b[j] - 48; j += 1; k += 1
                    out.append(o & 255)
                elif e in (10, 13):
                    if e == 13 and j < n and b[j] == 10: j += 1
                else: out.append(e)
                continue
            if ch == 0x28: lvl += 1
            elif ch == 0x29:
                lvl -= 1
                if lvl == 0: return bytes(out), j + 1
            out.append(ch); j += 1
        return bytes(out), n
    if c == 0x3c:
        if i + 1 < n and b[i + 1] == 0x3c:                     # << dict >>
            d, j = {}, i + 2
            while True:
                j = _skip(b, j)
                if j >= n: return d, n
                if b[j:j + 2] == b">>": return d, j + 2
                k, j2 = _value(b, j, refs, depth + 1)
                if not isinstance(k, Name): j = j2 if j2 > j else j + 1; continue
                v, j = _value(b, j2, refs, depth + 1)
                d[str(k)] = v
        e = b.find(b">", i + 1)
        if e < 0: return b"", n
        h = re.sub(rb"[^0-9A-Fa-f]", b"", b[i + 1:e])
        if len(h) % 2: h += b"0"
        return bytes.fromhex(h.decode()), e + 1
    if c == 0x5b:                                              # [ array ]
        a, j = [], i + 1
        while True:
            j = _skip(b, j)
            if j >= n: return a, n
            if b[j] == 0x5d: return a, j + 1
            v, j2 = _value(b, j, refs, depth + 1)
            if j2 <= j: j2 = j + 1
            a.append(v); j = j2
    if c in b")>]}":
        return Kw(chr(c)), i + 1
    j = i
    while j < n and b[j] not in _WS and b[j] not in _DELIM: j += 1
    tok = b[i:j]
    if refs and tok.isdigit():
        m = _REF.match(b, i)
        if m: return Ref((int(m.group(1)), int(m.group(2)))), m.end()
    if _NUM.match(tok):
        try: return (int(tok) if tok.lstrip(b"+-").isdigit() else float(tok)), j
        except ValueError: return 0, j
    s = tok.decode("latin-1")
    if s == "true": return True, j
    if s == "false": return False, j
    if s == "null": return None, j
    return Kw(s), (j if j > i else i + 1)


class _Budget:
    left = MAX_DECODED


def _inflate(raw, budget):
    d = zlib.decompressobj(); out = b""
    try:
        out = d.decompress(raw, MAX_ONE)
        if d.unconsumed_tail: raise PdfProblem("This PDF is built in an unusual way, so Jobby will not open it. Paste the text instead.")
    except zlib.error:
        pass                                                   # keep what was recovered
    budget.left -= len(out)
    if budget.left < 0: raise PdfProblem("This PDF is built in an unusual way, so Jobby will not open it. Paste the text instead.")
    return out


def _filters(d):
    f = d.get("Filter")
    if isinstance(f, Name): return [str(f)]
    if isinstance(f, list): return [str(x) for x in f if isinstance(x, Name)]
    return []


def _decoded(d, raw, budget):
    """Stream bytes after its filters, or None if a filter is not supported (images and the like)."""
    for f in _filters(d):
        if f in ("FlateDecode", "Fl"): raw = _inflate(raw, budget)
        elif f in ("ASCII85Decode", "A85"):
            r = re.sub(rb"\s+", b"", raw)
            if r.startswith(b"<~"): r = r[2:]
            r = r.split(b"~")[0]
            try: raw = base64.a85decode(r)
            except ValueError: return None
        elif f in ("ASCIIHexDecode", "AHx"):
            raw = bytes.fromhex(re.sub(rb"[^0-9A-Fa-f]", b"", raw.split(b">")[0]).decode() or "")
        else: return None
    return raw


_OBJ = re.compile(rb"(?<![0-9])(\d{1,7})[ \t\r\n]+(\d{1,5})[ \t\r\n]+obj(?![A-Za-z])")
_STREAM = re.compile(rb"[ \t\r\n]*stream(?:\r\n|\n|\r)")


class _Doc:
    def __init__(self, data):
        self.data = data; self.objs = {}; self.budget = _Budget(); self.cache = {}
        ms = list(_OBJ.finditer(data))[:MAX_OBJECTS]
        for k, m in enumerate(ms):
            end = ms[k + 1].start() if k + 1 < len(ms) else len(data)
            body = data[m.end():end]
            val, j = _value(body, 0)
            stream = None
            sm = _STREAM.match(body, j) if isinstance(val, dict) else None
            if sm:
                e = body.rfind(b"endstream", sm.end())
                stream = body[sm.end():(e if e >= 0 else len(body))]
                if stream.endswith(b"\r\n"): stream = stream[:-2]
                elif stream.endswith((b"\n", b"\r")): stream = stream[:-1]
            self.objs[int(m.group(1))] = (val, stream)
        for num, (val, stream) in list(self.objs.items()):     # objects stored inside object streams
            if isinstance(val, dict) and val.get("Type") == "ObjStm" and stream is not None:
                self._objstm(val, stream)

    def _objstm(self, d, stream):
        raw = _decoded(d, stream, self.budget)
        if raw is None: return
        try: cnt, first = int(self.get(d.get("N")) or 0), int(self.get(d.get("First")) or 0)
        except (TypeError, ValueError): return
        head, pos, pairs = raw[:first], 0, []
        nums = re.findall(rb"\d+", head)
        for k in range(min(cnt, len(nums) // 2, MAX_OBJECTS)): pairs.append((int(nums[2 * k]), int(nums[2 * k + 1])))
        for num, off in pairs:
            v, _ = _value(raw, first + off)
            self.objs.setdefault(num, (v, None))

    def get(self, x, depth=0):
        while isinstance(x, Ref) and depth < 20:
            x = self.objs.get(x[0], (None, None))[0]; depth += 1
        return x

    def stream(self, x):
        """Decoded bytes of the stream object that x refers to (or b'')."""
        if isinstance(x, Ref):
            v, s = self.objs.get(x[0], (None, None))
            if isinstance(v, dict) and s is not None:
                r = _decoded(v, s, self.budget)
                return r or b""
        return b""

    def pages(self):
        root = None
        m = list(re.finditer(rb"/Root[ \t\r\n]+(\d+)[ \t\r\n]+\d+[ \t\r\n]+R", self.data))
        if m: root = self.get(Ref((int(m[-1].group(1)), 0)))
        if not isinstance(root, dict) or "Pages" not in root:
            root = next((v for v, _ in self.objs.values() if isinstance(v, dict) and v.get("Type") == "Catalog"), None)
        out, seen = [], set()

        def walk(node, res, depth):
            if len(out) >= MAX_PAGES or depth > 25: return
            key = id(node)
            node = self.get(node)
            if not isinstance(node, dict) or id(node) in seen: return
            seen.add(id(node))
            res = node.get("Resources", res)
            kids = self.get(node.get("Kids"))
            if node.get("Type") == "Pages" or isinstance(kids, list):
                for k in (kids or []): walk(k, res, depth + 1)
            else: out.append((node, res))
        if isinstance(root, dict): walk(root.get("Pages"), None, 0)
        if not out:
            ps = sorted((n, v) for n, (v, _) in self.objs.items() if isinstance(v, dict) and v.get("Type") == "Page")
            out = [(v, v.get("Resources")) for _, v in ps[:MAX_PAGES]]
        return out


# ---------------- fonts ----------------
_GLYPHS = {"bullet": "•", "endash": "–", "emdash": "—", "quoteright": "’", "quoteleft": "‘", "quotedblleft": "“",
           "quotedblright": "”", "fi": "fi", "fl": "fl", "ff": "ff", "ffi": "ffi", "ffl": "ffl", "space": " ", "hyphen": "-", "ellipsis": "...",
           "periodcentered": "·", "copyright": "©", "registered": "®", "trademark": "™", "degree": "°"}


def _hex_to_str(h):
    try: return bytes.fromhex(h.decode() if len(h) % 2 == 0 else h.decode() + "0").decode("utf-16-be", "replace")
    except ValueError: return ""


def _parse_cmap(t):
    m, two = {}, False
    for blk in re.findall(rb"begincodespacerange(.*?)endcodespacerange", t, re.S):
        h = re.findall(rb"<([0-9A-Fa-f]+)>", blk)
        if h and len(h[0]) >= 4: two = True
    for blk in re.findall(rb"beginbfchar(.*?)endbfchar", t, re.S):
        for a, b in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>", blk)[:70000]:
            m[int(a, 16)] = _hex_to_str(b)
            if len(a) > 2: two = True
    for blk in re.findall(rb"beginbfrange(.*?)endbfrange", t, re.S):
        for lo, hi, dst, arr in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(?:<([0-9A-Fa-f]*)>|\[(.*?)\])", blk, re.S)[:70000]:
            lo_i, hi_i = int(lo, 16), min(int(hi, 16), int(lo, 16) + 65535)
            if len(lo) > 2: two = True
            if arr:
                for k, h in enumerate(re.findall(rb"<([0-9A-Fa-f]*)>", arr)):
                    if lo_i + k <= hi_i: m[lo_i + k] = _hex_to_str(h)
            else:
                base = _hex_to_str(dst)
                if base:
                    for c in range(lo_i, hi_i + 1): m[c] = base[:-1] + chr((ord(base[-1]) + c - lo_i) & 0x10ffff)
    return m, two


class _Font:
    def __init__(self, doc, ref):
        fd = doc.get(ref); self.map, self.two, self.usable = {}, False, True
        if not isinstance(fd, dict): self.usable = False; return
        tu = fd.get("ToUnicode")
        if tu is not None:
            raw = doc.stream(tu)
            if raw: self.map, self.two = _parse_cmap(raw)
        if fd.get("Subtype") == "Type0":
            self.two = True
            if not self.map: self.usable = False           # 2-byte glyph ids with no way to turn them into letters
        elif not self.map:
            enc = doc.get(fd.get("Encoding"))
            diffs = doc.get(enc.get("Differences")) if isinstance(enc, dict) else None
            code = 0
            for it in (diffs or []):
                if isinstance(it, (int, float)): code = int(it)
                elif isinstance(it, Name):
                    g = str(it); self.map[code] = _GLYPHS.get(g, (chr(int(g[3:], 16)) if re.fullmatch(r"uni[0-9A-Fa-f]{4}", g) else (g if len(g) == 1 else "")))
                    code += 1

        self.w, self.dw = {}, 500.0                       # glyph widths in 1/1000 em, used to find gaps between words
        try:
            if fd.get("Subtype") == "Type0":
                df = doc.get((doc.get(fd.get("DescendantFonts")) or [None])[0])
                if isinstance(df, dict):
                    self.dw = float(doc.get(df.get("DW")) or 1000)
                    w = doc.get(df.get("W")) or []; k = 0
                    while k < len(w):
                        first = doc.get(w[k])
                        nxt = doc.get(w[k + 1]) if k + 1 < len(w) else None
                        if isinstance(nxt, list):
                            for j, x in enumerate(nxt[:70000]): self.w[int(first) + j] = float(doc.get(x))
                            k += 2
                        elif k + 2 < len(w):
                            lo, hi, x = int(first), int(nxt), float(doc.get(w[k + 2]))
                            for c in range(lo, min(hi, lo + 65535) + 1): self.w[c] = x
                            k += 3
                        else: break
            else:
                fc = int(doc.get(fd.get("FirstChar")) or 0)
                for j, x in enumerate((doc.get(fd.get("Widths")) or [])[:512]): self.w[fc + j] = float(doc.get(x))
                desc = doc.get(fd.get("FontDescriptor"))
                if isinstance(desc, dict) and desc.get("MissingWidth") is not None: self.dw = float(doc.get(desc["MissingWidth"]))
        except (TypeError, ValueError, IndexError): pass

    def advance(self, s):
        """Width of the raw string s in 1/1000 em."""
        if self.two: return sum(self.w.get((s[k] << 8) | s[k + 1], self.dw) for k in range(0, len(s) - 1, 2))
        return sum(self.w.get(ch, self.dw) for ch in s)

    def decode(self, s):
        out = []
        if self.two:
            for k in range(0, len(s) - 1, 2): out.append(self.map.get((s[k] << 8) | s[k + 1], ""))
        else:
            for ch in s:
                t = self.map.get(ch)
                if t is None: t = bytes([ch]).decode("cp1252", "replace") if ch >= 32 else ""
                out.append(t)
        return "".join(out)


# ---------------- content streams ----------------
def _mul(a, b):                                                # 6-number text matrices
    return [a[0]*b[0]+a[1]*b[2], a[0]*b[1]+a[1]*b[3], a[2]*b[0]+a[3]*b[2], a[2]*b[1]+a[3]*b[3], a[4]*b[0]+a[5]*b[2]+b[4], a[4]*b[1]+a[5]*b[3]+b[5]]


_DATEISH = re.compile(r"(?:19|20)\d{2}|present|current", re.I)


def _assemble(frags):
    """Lines of text from (y, x, size, text) pieces in the order the PDF drew them.
    - A short right-aligned date that some programs draw before everything else is moved back onto the line it belongs to
      (but not when it starts at the same left edge as other lines, which means it is text in a column, not right-aligned).
    - When drawing jumps back up the page (a new column), a form-feed line is inserted so the reader can start a new group."""
    lefts = {}
    for y, x, eff, t in frags:
        if not (len(t) <= 45 and _DATEISH.search(t)): lefts[round(x)] = lefts.get(round(x), 0) + 1
    gone = set()
    for k, (y, x, eff, t) in enumerate(frags):
        if len(t) > 45 or not _DATEISH.search(t) or lefts.get(round(x), 0) >= 2: continue
        best = None
        for j, (y2, x2, eff2, t2) in enumerate(frags):
            if j != k and j not in gone and abs(y2 - y) <= 0.45 * max(eff, eff2) and x2 < x and not (len(t2) <= 45 and _DATEISH.fullmatch(t2.strip())):
                if best is None or x2 > frags[best][1]: best = j
        if best is not None:
            y2, x2, eff2, t2 = frags[best]; frags[best] = (y2, x2, eff2, t2 + "   " + t); gone.add(k)
    kept = [f for k, f in enumerate(frags) if k not in gone]
    ys = [f[0] for f in kept]
    steps = sorted(b - a for a, b in zip(ys, ys[1:]) if abs(b - a) > 1e-6)
    out = []
    if len(steps) >= 4:
        flow = 1 if steps[len(steps) // 2] > 0 else -1                 # which way is "down the page" in these coordinates
        for k, (y, x, eff, t) in enumerate(kept):
            if k and (y - kept[k - 1][0]) * flow < -6 * eff: out.append("\x0c")
            out.append(t)
        return out
    return [f[3] for f in kept]


def _page_text(doc, content, fonts, lines):
    n, i, ops = len(content), 0, 0
    stack, gs = [], []
    ctm = [1, 0, 0, 1, 0, 0]
    tm = tlm = [1, 0, 0, 1, 0, 0]
    font, size, leading = None, 1.0, 0.0
    cur, cur_y, cur_x, cur_eff, pen = [], None, 0.0, 10.0, None
    frags = []

    def flush():
        nonlocal cur
        t = "".join(cur).strip()
        if t: frags.append((cur_y, cur_x, cur_eff, t))
        cur = []

    def show(txt, adv):
        """txt appears at the current text position; adv is how far the pen then moves (text space, along x)."""
        nonlocal cur_y, cur_x, cur_eff, pen, tm
        d = _mul(tm, ctm)
        eff = abs(size * (d[3] or d[0] or 1)) or 10.0
        if txt:
            if cur_y is not None and abs(d[5] - cur_y) > 0.45 * eff:
                flush(); pen = None
            elif cur and pen is not None and not cur[-1].endswith(" ") and not txt.startswith(" ") and (d[4] - pen) > 0.15 * eff:
                cur.append(" ")
            if not cur: cur_x, cur_eff = d[4], eff
            cur_y = d[5]; cur.append(txt)
        tm = _mul([1, 0, 0, 1, adv, 0], tm); pen = _mul(tm, ctm)[4]

    while i < n:
        v, i = _value(content, i, refs=False)
        if not isinstance(v, Kw):
            stack.append(v)
            if len(stack) > 600: del stack[:300]
            continue
        op = str(v); ops += 1
        if ops > MAX_OPS: break
        a = stack
        try:
            if op == "BT": tm = tlm = [1, 0, 0, 1, 0, 0]; pen = None
            elif op == "q":
                if len(gs) < 64: gs.append(ctm)
            elif op == "Q":
                if gs: ctm = gs.pop()
            elif op == "cm" and len(a) >= 6: ctm = _mul([float(x) for x in a[-6:]], ctm)
            elif op == "Tf" and len(a) >= 2:
                font = fonts.get(str(a[-2])) if isinstance(a[-2], Name) else None; size = float(a[-1] or 1)
            elif op == "Tm" and len(a) >= 6: tm = tlm = [float(x) for x in a[-6:]]
            elif op in ("Td", "TD") and len(a) >= 2:
                tx, ty = float(a[-2]), float(a[-1])
                if op == "TD": leading = -ty
                tlm = _mul([1, 0, 0, 1, tx, ty], tlm); tm = tlm
            elif op == "TL" and a: leading = float(a[-1])
            elif op == "T*": tlm = _mul([1, 0, 0, 1, 0, -leading], tlm); tm = tlm
            elif op in ("Tj", "'", '"') and a:
                if op != "Tj": tlm = _mul([1, 0, 0, 1, 0, -leading], tlm); tm = tlm
                s = a[-1]
                if isinstance(s, bytes) and font is not None and font.usable: show(font.decode(s), font.advance(s) / 1000.0 * size)
            elif op == "TJ" and a and isinstance(a[-1], list) and font is not None and font.usable:
                parts, adv = [], 0.0
                for it in a[-1]:
                    if isinstance(it, bytes): parts.append(font.decode(it)); adv += font.advance(it) / 1000.0 * size
                    elif isinstance(it, (int, float)):
                        if it < -200: parts.append(" ")
                        adv -= it / 1000.0 * size
                show("".join(parts), adv)
            elif op == "BI":
                m = re.compile(rb"[ \t\r\n]EI(?=[ \t\r\n]|\Z)").search(content, i)
                i = m.end() if m else n
        except (TypeError, ValueError, IndexError, OverflowError):
            pass
        stack = []
    flush()
    lines.extend(_assemble(frags))


def _tidy(t):
    for a, b in (("ﬀ", "ff"), ("ﬁ", "fi"), ("ﬂ", "fl"), ("ﬃ", "ffi"), ("ﬄ", "ffl")): t = t.replace(a, b)
    t = unicodedata.normalize("NFC", t)
    return "".join(ch for ch in t if ch in "\n\t\x0c" or (ch >= " " and ch != "\x7f" and not 0xd800 <= ord(ch) <= 0xdfff))


def extract(data):
    """Text of a PDF, one visual line per line. Raises PdfProblem with a plain message when it cannot."""
    if not data.lstrip()[:8].startswith(b"%PDF-"):
        raise PdfProblem("That does not look like a PDF file.")
    if re.search(rb"/Encrypt[ \t\r\n]*(?:<<|\d+[ \t\r\n]+\d+[ \t\r\n]+R)", data):
        raise PdfProblem("That PDF is password-protected. Save an unprotected copy, or paste the text instead.")
    doc = _Doc(data); lines = []
    for page, res in doc.pages():
        r = doc.get(res); fonts = {}
        fd = doc.get(r.get("Font")) if isinstance(r, dict) else None
        if isinstance(fd, dict):
            for name, ref in fd.items():
                k = ref[0] if isinstance(ref, Ref) else id(ref)
                if k not in doc.cache: doc.cache[k] = _Font(doc, ref)
                fonts[name] = doc.cache[k]
        c = doc.get(page.get("Contents"))
        parts = c if isinstance(c, list) else [page.get("Contents")]
        content = b"\n".join(doc.stream(p) for p in parts)
        _page_text(doc, content, fonts, lines)
    text = _tidy("\n".join(lines))
    letters = sum(ch.isalpha() for ch in text)
    if letters < 20:
        raise PdfProblem("I could not find any text in that PDF. It may be a scan or a picture of a resume. Copy the text out of it and paste it instead, or use a Word copy.")
    if text.count("�") > 0.1 * max(len(text), 1) or letters < 0.35 * len(re.sub(r"\s", "", text)):
        raise PdfProblem("This PDF uses a font Jobby cannot decode, so the text came out scrambled. Open it, press Ctrl+A then Ctrl+C, and paste it instead, or use a Word copy.")
    return text
