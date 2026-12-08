"""Where / how / pay facts for a posting, read from text the tracker already has. Stdlib only, no network.
facts(role, jd) -> {"place": "Seattle, WA", "mode": "Remote|Hybrid|On-site|Not stated", "days": "3 days/wk in office" | "~25% in office" | "",
                    "comp": "$112K-$149K" | "$55-$75/hr" | "", "comp_from": "listing|posting|"}"""
import re

STATES = {"alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA", "colorado": "CO", "connecticut": "CT", "delaware": "DE",
          "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY",
          "louisiana": "LA", "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN", "mississippi": "MS", "missouri": "MO",
          "montana": "MT", "nebraska": "NE", "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY", "north carolina": "NC",
          "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC",
          "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA", "west virginia": "WV",
          "wisconsin": "WI", "wyoming": "WY"}
ABBR = set(STATES.values()) | {"DC"}
HUBS = {"sf": "San Francisco, CA", "nyc": "New York, NY", "la": "Los Angeles, CA", "seattle": "Seattle, WA", "bellevue": "Bellevue, WA", "redmond": "Redmond, WA",
        "kirkland": "Kirkland, WA", "spokane": "Spokane, WA", "san francisco": "San Francisco, CA", "new york": "New York, NY", "los angeles": "Los Angeles, CA",
        "austin": "Austin, TX", "dallas": "Dallas, TX", "houston": "Houston, TX", "boston": "Boston, MA", "chicago": "Chicago, IL", "denver": "Denver, CO",
        "atlanta": "Atlanta, GA", "portland": "Portland, OR", "san diego": "San Diego, CA", "san mateo": "San Mateo, CA", "san jose": "San Jose, CA",
        "palo alto": "Palo Alto, CA", "mountain view": "Mountain View, CA", "menlo park": "Menlo Park, CA", "sunnyvale": "Sunnyvale, CA", "irvine": "Irvine, CA",
        "culver city": "Culver City, CA", "santa monica": "Santa Monica, CA", "salt lake city": "Salt Lake City, UT", "phoenix": "Phoenix, AZ", "miami": "Miami, FL",
        "wdcx": "Washington, DC", "brooklyn": "Brooklyn, NY", "raleigh": "Raleigh, NC", "pittsburgh": "Pittsburgh, PA"}

_NEG = re.compile(r"(?:does not|doesn't|did not|not|no|without)\s+(?:explicitly\s+)?(?:state|specify|mention|list|say|offer|include)[^.;]{0,40}", re.I)
REMOTE = re.compile(r"\b(?:remote|work from home|wfh|distributed|work from anywhere)\b", re.I)
HYBRID = re.compile(r"\bhybrid\b|\d\s*days?\s*(?:a|per|each|/)\s*(?:week|wk)\s*(?:in|at|on)|\d{1,3}\s*%\s*(?:of the time\s*)?(?:in[- ]office|in the office|on-?site)|in[- ]office\s*(?:expectation|presence|requirement)", re.I)
ONSITE = re.compile(r"\b(?:on-?site|in[- ]office|in[- ]person|office[- ]based)\b", re.I)
_D = r"(?:a|per|each|/)\s*(?:week|wk)"
DAYS = [re.compile(r"(\d)\s*(?:-|–|to)\s*(\d)\s*days?\s*(?:" + _D + r")?\s*(?:in|at|on)\s*(?:the\s*)?(?:office|site|on-?site)", re.I),
        re.compile(r"(\d)\s*days?\s*" + _D + r"\s*(?:in|at|on)\s*(?:the\s*)?(?:office|site|on-?site)", re.I),
        re.compile(r"(?:in[- ]office|on-?site|at the office|in the office)[^.\n]{0,40}?(\d)\s*days?(?:\s*" + _D + r")?", re.I),
        re.compile(r"(\d)\s*days?\s*(?:in[- ]office|on-?site|in the office|at the office)", re.I)]
PCT = re.compile(r"~?\s*(\d{1,3})\s*%\s*(?:of the time\s*)?(?:in[- ]office|in the office|on-?site|onsite)|(?:in[- ]office|in the office|on-?site)[^.\n]{0,30}?~?\s*(\d{1,3})\s*%", re.I)
CITY_ST = re.compile(r"\b([A-Z][a-z][A-Za-z.'\-]*(?:\s[A-Z][a-z][A-Za-z.'\-]*){0,2}),?\s+(Washington|[A-Z]{2}|" + "|".join(k.title() for k in STATES if k != "washington") + r")\b")
MONEY = re.compile(r"\$\s?(\d{1,3}(?:,\d{3})+|\d{2,3}(?:\.\d+)?\s?[kK]|\d{2,6})\s*(?:-|–|—|to)\s*\$?\s?(\d{1,3}(?:,\d{3})+|\d{2,3}(?:\.\d+)?\s?[kK]|\d{2,6})(?:\s*(?:/|per|an?)\s*(hr|hour|year|yr|annum))?", re.I)

def _num(s):
    s = s.replace(",", "").replace(" ", "")
    k = s[-1:] in "kK"; v = float(s[:-1] if k else s); return v * 1000 if k else v

def comp_from_text(text):
    """First plausible pay range in text as '$112K-$149K' or '$55-$75/hr'; '' if none."""
    for m in MONEY.finditer(text or ""):
        try: a, b = _num(m.group(1)), _num(m.group(2))
        except Exception: continue
        unit = (m.group(3) or "").lower()
        if a > b: continue
        if unit.startswith("h") or (a < 400 and b < 400 and not unit.startswith("y")):
            if 12 <= a and b <= 400: return f"${a:g}–${b:g}/hr"
            continue
        if 25000 <= a and b <= 1500000: return f"${a/1000:.0f}K–${b/1000:.0f}K"
    return ""

def _places(text):
    text = re.sub(r"Washington,?\s+D\.?C\.?", "WDCX", text or ""); out = []
    def add(p):
        if p and p not in out: out.append(p)
    for m in CITY_ST.finditer(text):
        city, st = m.group(1), m.group(2)
        if city.lower() in ("remote", "united", "locations", "location", "offices", "office", "hybrid", "based", "plus", "or"): continue
        abbr = st if len(st) == 2 and st.isupper() else STATES.get(st.lower())
        if not abbr or abbr not in ABBR: continue
        if city.lower() in ("washington",) and abbr == "DC": add("Washington, DC"); continue
        add(f"{city}, {abbr}")
    low = text.lower()
    for k, v in HUBS.items():
        if re.search(r"(?<![a-z])" + re.escape(k) + r"(?![a-z])", low) and not any(v.split(",")[0] == o.split(",")[0] for o in out): add(v)
    return out

def facts(role, jd=""):
    role = role or {}
    primary = " ".join(str(role.get(k) or "") for k in ("remote_status", "work_type"))
    clean = _NEG.sub(" ", primary)
    extra = " ".join(str(role.get(k) or "") for k in ("flag", "title"))
    jdh = (jd or "")[:5000]
    days = ""
    for t in (primary, extra, jdh):
        m = PCT.search(t)
        if m: days = f"~{m.group(1) or m.group(2)}% in office"; break
        for rx in DAYS:
            m = rx.search(t)
            if m:
                g = [x for x in m.groups() if x]
                days = (f"{g[0]}–{g[1]} days/wk in office" if len(g) == 2 else f"{g[0]} day{'s' if g[0] != '1' else ''}/wk in office"); break
        if days: break
    mode = ""
    for t in (clean, _NEG.sub(" ", extra), _NEG.sub(" ", jdh[:1500])):
        if HYBRID.search(t) or days: mode = "Hybrid"; break
        if REMOTE.search(t): mode = "Remote"; break
        if ONSITE.search(t): mode = "On-site"; break
    if not mode: mode = "Not stated"
    pl = _places(primary) or (_places(role.get("title") or "") if False else [])
    if not pl and mode in ("Hybrid", "On-site", "Not stated"): pl = _places(jdh[:600])
    place = ", ".join(pl[:2]) + (f" +{len(pl) - 2} more" if len(pl) > 2 else "")
    if not place:
        m = re.search(r"greater\s+([A-Z][a-z]+)\s+area", primary, re.I)
        if m: place = m.group(1).title() + " area"
    if not place and mode == "Remote":
        place = "Remote · US" if re.search(r"(?<![A-Za-z])(?:us|usa|u\.s\.?|united states)(?![A-Za-z])", primary, re.I) else ""
    comp = ""; src = ""
    raw = str(role.get("comp") or "").strip()
    if raw and raw.lower() not in ("not stated", "n/a", "none", "unknown", "-"):
        comp = comp_from_text(raw) or raw[:40]; src = "listing"
    if not comp:
        comp = comp_from_text(jd or ""); src = "posting" if comp else ""
    return {"place": place, "mode": mode, "days": days, "comp": comp, "comp_from": src}
