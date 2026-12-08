"""Location filter for incoming roles: keep REMOTE roles you can take from Washington, and HYBRID roles in Washington.

classify(location, tags, title, conf) -> (verdict, note)
  verdict "keep"  : clearly fits
          "check" : might fit, can't tell from the listing (the note says why; it is shown as a flag on the role)
          "drop"  : on-site/hybrid somewhere else, or remote limited to another country/state
Pure text rules, stdlib only. Off by default. Set "location_filter": {"enabled": true} in data/config.json to turn it on (the place lists below are for Washington state; edit WA_PLACES to change the home area).
"""
import re

WA_PLACES = (r"seattle|bellevue|redmond|kirkland|tacoma|everett|spokane|olympia|bothell|issaquah|sammamish|bainbridge|bellingham|"
             r"wenatchee|leavenworth|chelan|yakima|kennewick|woodinville|lynnwood|renton|puget sound|pacific northwest|pnw")
STATES = ("alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|"
          "louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|"
          "new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|"
          "virginia|west virginia|wisconsin|wyoming|district of columbia")
ABBR = "AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WV|WI|WY|DC"
METROS = ("san francisco|bay area|new york|nyc|brooklyn|austin|boston|chicago|los angeles|denver|atlanta|dallas|houston|san diego|san jose|sunnyvale|"
          "mountain view|palo alto|menlo park|foster city|costa mesa|hawthorne|bastrop|starbase|cape canaveral|miami|raleigh|philadelphia|portland|phoenix|"
          "salt lake|las vegas|nashville|minneapolis|detroit|pittsburgh|baltimore|north bethesda|irvine|santa monica|culver city|el segundo|redwood city|cambridge")
NON_US = (r"canada|vancouver, british|british columbia|toronto|ontario|\buk\b|united kingdom|england|london|\bemea\b|europe|\bapac\b|asia|\bindia\b|\bind\b|"
          r"bengaluru|bangalore|mumbai|hyderabad|delhi|pune|chennai|gurugram|gurgaon|noida|latam|latin america|mexico|brazil|germany|berlin|france|paris|ireland|dublin|australia|sydney|"
          r"singapore|japan|tokyo|philippines|poland|portugal|spain|netherlands|amsterdam|israel|tel aviv|argentina|colombia|nigeria|kenya|south africa|"
          r"china|korea|taiwan|dubai|\buae\b|turkey|sweden|norway|denmark|finland|switzerland|italy|romania|ukraine|new zealand")
US_WIDE = r"\b(us|usa|u\.s\.a?\.?|united states|north america|nationwide)\b"
REMOTE = r"remote|work from home|\bwfh\b|anywhere|distributed|telecommut|virtual"
HYBRID = r"hybrid|in[- ]office|\d+\s*%\s*(?:in[- ]office|onsite|on-site)|days? (?:per|a|each) week (?:in|on)|office (?:days?|presence|attendance)|flex(?:ible)? (?:work|office)"
ONSITE = r"on-?site|in[- ]person|on location|in the office"


def _prep(text):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    t = re.sub(r"(?i)\bno\s+explicit\s+[\w/,\- ]*?(?:statement|mention|stated)", " ", t)       # "no explicit remote/hybrid/onsite statement"
    t = re.sub(r"(?i)washington,?\s*d\.?\s*c\.?|washington,?\s+district", ", DC ", t)         # Washington DC is not Washington State
    t = re.sub(r"(?i)\b(?:does\s*n[o']t|doesn't|do\s*not|not|no|without)\s+(?:\w+\s+){0,2}?remote\w*", " ", t)  # "does not state remote eligibility"
    t = re.sub(r"(?i)\bno\s+(?:seattle|washington|wa)\b[^;,.]*", " ", t)                      # "(no Seattle option)"
    t = re.sub(r"(?i)\bnot\s+(?:in\s+)?(?:seattle|washington)\b", " ", t)
    return t


def facts(text):
    t = _prep(text); low = t.lower()
    wa = bool(re.search(r"\b(?:%s)\b" % WA_PLACES, low) or re.search(r"\bWA\b", t) or re.search(r"\bwashington\b", low) and "australia" not in low)
    if "australia" in low or re.search(r"\bperth\b", low): wa = bool(re.search(r"\b(?:%s)\b" % WA_PLACES, low))
    if re.search(r"vancouver", low) and not re.search(r"vancouver,?\s*(wa\b|washington)", low): pass
    other = bool(re.search(r"\b(?:%s)\b" % (STATES + "|" + METROS), low) or re.search(r"(?:,|-|/|\(|\bin\b)\s*(?:%s)\b(?!\s*(?:or|and)\b)" % ABBR.replace("|WA", ""), t))
    if wa and not re.search(r"\b(?:%s)\b" % (STATES + "|" + METROS), low) and not re.search(r"(?:,|-|/|\()\s*(?:%s)\b" % ABBR, t): other = False
    return dict(
        remote=bool(re.search(REMOTE, low)), hybrid=bool(re.search(HYBRID, low)), onsite=bool(re.search(ONSITE, low)),
        wa=wa, us_wide=bool(re.search(US_WIDE, low)), nonus=bool(re.search(NON_US, low)), other_us=other,
        empty=not re.sub(r"(?i)unspecified|not listed|n/a|none", "", t).strip(), us_only=bool(re.fullmatch(r"(?i)\s*(us|usa|u\.s\.|united states(?: of america)?|north america)\s*", t)))


def classify(location, tags="", title="", conf=None):
    conf = conf if isinstance(conf, dict) else {}
    if conf.get("enabled") is not True: return "keep", ""          # opt-in: it is written for remote work from Washington state
    extra = [p.strip().lower() for p in conf.get("extra_places", []) if p.strip()]
    loc = f"{location or ''} {tags or ''}"
    f = facts(f"{loc} {title or ''}")
    lf = facts(str(location or "")); f["empty"] = lf["empty"]; f["us_only"] = lf["us_only"]     # these two judge the listing itself, not the job title
    if extra and any(p in loc.lower() for p in extra): f["wa"] = True
    # --- remote ---
    if f["remote"] and not (f["onsite"] and not f["hybrid"] and not re.search(r"remote", str(location or ""), re.I)):
        if f["wa"]: return "keep", "Remote / Washington"
        if f["nonus"] and not f["us_wide"]: return "drop", "remote but limited to another country"
        if f["other_us"]:
            if f["us_wide"]: return "check", "Remote - eligible states may be limited; confirm Washington is allowed"
            return "drop", "remote but limited to another state"
        return "keep", ""
    # --- hybrid ---
    if f["hybrid"]:
        return ("keep", "Hybrid - Washington") if f["wa"] else ("drop", "hybrid outside Washington")
    # --- on-site, or nothing stated ---
    if f["onsite"]: return "drop", "on-site"
    if f["wa"]: return "check", "Washington - remote/hybrid not stated (may be on-site)"
    if f["nonus"] or f["other_us"]: return "drop", "on-site outside Washington"
    if f["empty"]: return "check", "Location not listed - check remote/hybrid"
    if f["us_only"]: return "check", "Location says only 'United States' - confirm it's remote"
    return "check", "Location unclear - check remote/hybrid"
