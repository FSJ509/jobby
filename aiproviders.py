"""Which AI services Jobby can use, their keys, and an always-current list of each one's models. Stdlib only.

The model list is never typed into Jobby's code. Every service publishes the models it offers right now, so Jobby asks for
that list, keeps a copy in data/ai_models.json, and asks again once a day. A model the service stops offering therefore
leaves the menu by itself. The person can also hide models they never use.

Keys are kept in the computer's password store (keychain.py), one per service and profile, and are only ever sent to the
service they belong to."""
import ipaddress, json, os, re, threading, urllib.error, urllib.request
from datetime import date, datetime, timedelta
from urllib.parse import quote, urlsplit
import keychain

# kind: which of the two common request formats the service speaks. prefix: how its keys start, when that is distinctive.
# prefer: which model to preselect the first time (the newest one that matches); the person can pick any other.
PROVIDERS = [
    {"id": "anthropic", "name": "Claude (Anthropic)", "kind": "anthropic", "url": "https://api.anthropic.com", "keys": "https://platform.claude.com/settings/keys", "prefix": "sk-ant-", "prefer": r"opus"},
    {"id": "openai", "name": "ChatGPT (OpenAI)", "kind": "openai", "url": "https://api.openai.com/v1", "keys": "https://platform.openai.com/api-keys", "prefix": "sk-proj-", "prefer": r"^gpt-[\d.]+$"},
    {"id": "google", "name": "Gemini (Google)", "kind": "openai", "url": "https://generativelanguage.googleapis.com/v1beta/openai", "keys": "https://aistudio.google.com/apikey", "prefix": "AIza", "prefer": r"^gemini-[\d.]+-flash$"},
    {"id": "openrouter", "name": "OpenRouter (many companies' models, one key)", "kind": "openai", "url": "https://openrouter.ai/api/v1", "keys": "https://openrouter.ai/settings/keys", "prefix": "sk-or-", "prefer": r"^openrouter/auto$"},
    {"id": "mistral", "name": "Mistral", "kind": "openai", "url": "https://api.mistral.ai/v1", "keys": "https://console.mistral.ai/api-keys", "prefix": "", "prefer": r"^mistral-(medium|large)-latest$"},
    {"id": "groq", "name": "Groq", "kind": "openai", "url": "https://api.groq.com/openai/v1", "keys": "https://console.groq.com/keys", "prefix": "gsk_", "prefer": r""},
    {"id": "deepseek", "name": "DeepSeek", "kind": "openai", "url": "https://api.deepseek.com", "keys": "https://platform.deepseek.com/api_keys", "prefix": "", "prefer": r""},
    {"id": "xai", "name": "Grok (xAI)", "kind": "openai", "url": "https://api.x.ai/v1", "keys": "https://console.x.ai", "prefix": "xai-", "prefer": r""},
]
BY_ID = {p["id"]: p for p in PROVIDERS}
OTHER = ("ollama", "custom")          # custom = any other address that speaks the OpenAI format, on this computer or online
VERSION = "2023-06-01"                # Anthropic's request format; works for every Claude model as long as no sampling settings are sent
KEY_OK = re.compile(r"^[\x21-\x7e]{8,1000}$")
ENV_OK = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,80}$")

CTX = {"data": None, "profile": "main"}
def setup(data, profile): CTX.update(data=data, profile=profile)

class AIError(RuntimeError):
    """A problem worth showing the person as it is. gone=True: the service no longer has the chosen model."""
    def __init__(self, msg, gone=False): super().__init__(msg); self.gone = gone

# ---------------- which service is meant ----------------
def host_of(url): return (urlsplit(url or "").hostname or "").lower()

def is_local(url):
    """True for this computer or the home/office network, where a plain http address is normal and nothing leaves the building."""
    h = host_of(url)
    if h == "localhost" or h.endswith((".local", ".localhost")) or (h and "." not in h and ":" not in h): return True
    try: ip = ipaddress.ip_address(h); return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError: return False

def settle(conf):
    """Settings from any Jobby version -> {provider, mode, url, model, name, ...}. A known service always uses its own address,
    so its key cannot be sent anywhere else."""
    a = dict(conf or {}); mode = a.get("mode") or "ollama"; url = (a.get("url") or "").strip().rstrip("/"); pid = a.get("provider")
    if mode == "manual": return {**a, "mode": "manual", "provider": "manual", "name": "Copy and paste", "url": ""}
    if pid not in BY_ID and pid not in OTHER:                       # saved by an older Jobby, which had no "provider"
        a.setdefault("api_key_env", "JT_API_KEY" if mode in ("openai", "anthropic") else "")
        if mode == "ollama": pid = "ollama"
        else: pid = next((p["id"] for p in PROVIDERS if p["kind"] == mode and (host_of(url) == host_of(p["url"]) or (not url and p["id"] == mode))), "custom")
    if pid in BY_ID: a.update(mode=BY_ID[pid]["kind"], url=BY_ID[pid]["url"], name=BY_ID[pid]["name"])
    elif pid == "ollama": a.update(mode="ollama", url=url or "http://localhost:11434", name="Ollama")
    else: a.update(mode="anthropic" if mode == "anthropic" else "openai", url=url, name="LM Studio or other local AI" if is_local(url) else host_of(url) or "Other service")
    a["provider"] = pid; a["model"] = str(a.get("model") or "").strip(); a["cloud"] = pid in BY_ID or (pid == "custom" and not is_local(a["url"]))
    return a

def slot(a):
    """Name under which this service's key, model list and hidden models are kept. Other services are told apart by address."""
    if a["provider"] not in OTHER: return a["provider"]
    u = urlsplit(a["url"]); return f"{a['provider']}:{u.scheme}://{(u.netloc or '').lower()}"

def guess_provider(key):
    """The service a pasted key belongs to, when its first letters say so."""
    hits = [p for p in PROVIDERS if p["prefix"] and (key or "").startswith(p["prefix"])]
    return max(hits, key=lambda p: len(p["prefix"]))["id"] if hits else None

# ---------------- keys ----------------
_session = {}          # used only when the computer has no password store: forgotten when Jobby quits
def _account(s, profile=None): return f"{profile or CTX['profile']}/{s}"

def get_key(a):
    acct = _account(slot(a)); k = _session.get(acct) or keychain.get(acct, service=keychain.AI_SERVICE)
    env = str(a.get("api_key_env") or "")
    return k or (os.environ.get(env, "").strip() if ENV_OK.match(env) else "")

def save_key(a, key):
    """Returns "saved", or "session" when it can only be remembered until Jobby quits."""
    acct = _account(slot(a))
    if keychain.set(acct, key, service=keychain.AI_SERVICE): _session.pop(acct, None); how = "saved"
    else: _session[acct] = key; how = "session"
    _edit(lambda d: d.setdefault("keys", []).append(slot(a)) if slot(a) not in d.setdefault("keys", []) else None)
    return how

def forget_key(a):
    acct = _account(slot(a)); _session.pop(acct, None); keychain.delete(acct, service=keychain.AI_SERVICE)
    _edit(lambda d: d.update(keys=[x for x in d.get("keys", []) if x != slot(a)]))

def forget_all(slots=None, profile=None):
    """For deleting a profile or erasing everything. slots: read them (the "keys" list) before the profile's files go."""
    for s in _load().get("keys", []) if slots is None else slots:
        acct = _account(s, profile); _session.pop(acct, None); keychain.delete(acct, service=keychain.AI_SERVICE)

# ---------------- talking to a service ----------------
class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None      # a key must never follow a redirect to another address
_opener = urllib.request.build_opener(_Stay)

def check_url(a, key=""):
    u = urlsplit(a["url"])
    if u.scheme not in ("http", "https") or not u.hostname: raise AIError("The address must start with http:// or https://")
    if key and u.scheme == "http" and not is_local(a["url"]): raise AIError("That address is not secure (it starts with http://), so Jobby will not send your key to it. Use the https:// address.")

def _headers(a, key):
    if a["mode"] == "anthropic": return {"x-api-key": key, "anthropic-version": VERSION}
    return {"Authorization": "Bearer " + key} if key else {}

def error_text(e):
    """The service's own explanation from an error answer, whichever shape it uses."""
    try: d = json.loads(e.read(200_000).decode("utf-8", "replace"))
    except Exception: return ""
    if isinstance(d, list) and d: d = d[0]
    x = d.get("error", d) if isinstance(d, dict) else d
    if isinstance(x, dict): x = x.get("message") or x.get("detail") or x
    return re.sub(r"\s+", " ", str(x))[:300]

def explain(a, e):
    """Turn a failed request into one plain sentence and what to do about it."""
    who, model = a["name"], a.get("model") or "that model"
    if isinstance(e, urllib.error.HTTPError):
        said = error_text(e); low = said.lower(); quote_ = f' It said: "{said}"' if said else ""
        if e.code in (401, 403) or "api key not valid" in low or "invalid api key" in low: return AIError(f"{who} did not accept the key. Check that you copied all of it, and that it has not been deleted or restricted.{quote_}")
        if e.code == 402 or any(w in low for w in ("credit balance", "insufficient_quota", "billing", "exceeded your current quota", "insufficient balance")):
            return AIError(f"{who} says this account has no credit or has reached its spending limit. Add credit on its website, then try again.{quote_}")
        if e.code in (400, 404) and any(w in low for w in ("not a chat model", "v1/responses", "does not support chat")):
            return AIError(f"'{model}' cannot be used for chat, which is what Jobby needs. Pick another model.")
        if a.get("model") and ((e.code in (404, 410) and "model" in low) or (e.code == 400 and re.search(r"model.{0,80}(not (exist|found)|decommissioned|retired|no longer)|invalid model", low))):
            return AIError(f"{who} does not offer '{model}' any more, or your account cannot use it. Click the AI button and pick another model.", gone=True)
        if e.code == 429: return AIError(f"{who} is limiting how fast this key can be used. Wait a minute and try again.{quote_}")
        if e.code >= 500: return AIError(f"{who} is having trouble right now (error {e.code}). Try again in a few minutes.")
        if 300 <= e.code < 400: return AIError(f"The address for {who} points somewhere else. Check the server address.")
        return AIError(f"{who} refused the request (error {e.code}).{quote_}")
    if "CERTIFICATE_VERIFY_FAILED" in str(e): return AIError(f"This computer could not confirm the security certificate for {who}. Security software or an office network may be inspecting the connection, or the computer's date may be wrong.")
    if isinstance(e, TimeoutError) or "timed out" in str(e): return AIError(f"{who} took too long to answer. Try again, or pick a faster model.")
    if isinstance(e, (urllib.error.URLError, OSError)):
        return AIError(f"Could not reach {who}. " + ("Check your internet connection." if a["cloud"] else f"Is it running at {a['url']}?"))
    return AIError(f"{who} sent an answer Jobby could not read.")

def request(a, path, body=None, timeout=600, key=None):
    """One request to the service. Raises AIError with a plain-language message."""
    key = get_key(a) if key is None else key; check_url(a, key)
    if a["provider"] in BY_ID and not key: raise AIError(f"No key is saved for {a['name']}. Click the AI button and paste one.")
    if key and not KEY_OK.match(key): raise AIError("That does not look like a key: it should be one long word with no spaces.")
    req = urllib.request.Request(a["url"] + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "User-Agent": "Jobby", **_headers(a, key)})
    try:
        with _opener.open(req, timeout=timeout) as r: return json.loads(r.read(30_000_000))
    except Exception as e: raise explain(a, e) from None

def chat(a, prompt):
    """Send one prompt and return the answer's text."""
    if not a["model"]: raise AIError("No model is chosen. Click the AI button and pick one.")
    try:
        if a["mode"] == "anthropic":
            cap = next((m.get("max_out") for m in _load()["lists"].get(slot(a), {}).get("models", []) if m["id"] == a["model"]), None)
            # Newer Claude models refuse "temperature", and think before answering: room for both, and skip the thinking blocks when reading.
            d = request(a, "/v1/messages", {"model": a["model"], "max_tokens": min(16000, cap or 16000), "messages": [{"role": "user", "content": prompt}]})
            text = "".join(b.get("text", "") for b in d.get("content") or [] if b.get("type") == "text"); stop = d.get("stop_reason")
        else:
            b = {"model": a["model"], "messages": [{"role": "user", "content": prompt}]}
            if not a["cloud"]: b["temperature"] = 0.2                # many cloud models only accept their own setting
            d = request(a, "/chat/completions", b); c = (d.get("choices") or [{}])[0]; text = (c.get("message") or {}).get("content") or ""; stop = c.get("finish_reason")
            if isinstance(text, list): text = "".join(x.get("text", "") for x in text if isinstance(x, dict))
    except AIError as e:
        if e.gone: mark_gone(a)
        raise
    except (AttributeError, TypeError, IndexError): raise AIError(f"{a['name']} sent an answer Jobby could not read.") from None
    if stop in ("refusal", "content_filter"): raise AIError(f"{a['model']} declined to answer this one. Try again, or pick another model.")
    if not text.strip(): raise AIError(f"{a['model']} sent back an empty answer" + (" because it ran out of room" if stop in ("max_tokens", "length") else "") + ". Try again, or pick another model.")
    return text

# ---------------- the model menu ----------------
_file_lock = threading.RLock()
def _load(data=None):
    try: d = json.loads(((data or CTX["data"]) / "ai_models.json").read_text(encoding="utf-8")); d = d if isinstance(d, dict) else {}
    except Exception: d = {}
    d.setdefault("lists", {}); d.setdefault("hidden", {}); return d

def _edit(fn):
    with _file_lock:
        d = _load(); fn(d); f = CTX["data"] / "ai_models.json"; tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1), encoding="utf-8"); tmp.replace(f)

# Models that make pictures, sound, or number lists instead of text, or that only work through other request types.
NOT_CHAT = re.compile(r"embed|whisper|tts|dall-e|image|moderation|audio|realtime|transcri|sora|rerank|guard|davinci|babbage|veo-|lyria|\baqa\b|\bocr\b|speech|robotics|\blive\b|computer-use|deep-research|gpt-3\.5-turbo-instruct|search-(api|preview)|codex|^(gpt|o\d).*-pro\b", re.I)
DATED = re.compile(r"[-@](\d{4}-\d{2}-\d{2}|\d{8}|\d{4}|\d{2}-\d{2}(-\d{4})?)$")
BRANDS = {"gpt": "GPT", "chatgpt": "ChatGPT", "openai": "OpenAI", "deepseek": "DeepSeek", "xai": "xAI", "x-ai": "xAI", "meta-llama": "Meta Llama", "mistralai": "Mistral", "z-ai": "Z.ai"}

def _day(v):
    try:
        if isinstance(v, (int, float)) and v > 0: return datetime.fromtimestamp(v).date().isoformat()
        return date.fromisoformat(str(v)[:10]).isoformat()
    except Exception: return ""

def _group(mid):
    low = mid.lower()
    m = re.search(r"claude.*?(fable|mythos|opus|sonnet|haiku)", low) if "/" not in low else None
    if m: return "Claude " + m.group(1).title()
    if "/" in low: w = low.split("/")[0].lstrip("~"); return BRANDS.get(w) or w.replace("-", " ").title()
    m = re.match(r"([a-z]+)([-_ ]?\d+)?", low)
    if not m: return "Other"
    return (BRANDS.get(m.group(1)) or m.group(1).title() if len(m.group(1)) > 1 else m.group(1)) + (m.group(2) or "").replace("_", "-").replace("-", " " if m.group(1) not in ("gpt",) else "-")

def tidy(raw, today=None):
    """A service's raw list -> the chat models it still offers: [{id, name, created, ends, max_out}], newest first."""
    today = today or date.today().isoformat(); out = {}
    for m in raw if isinstance(raw, list) else []:
        if not isinstance(m, dict): continue
        mid = str(m.get("id") or m.get("name") or "").strip()
        if mid.startswith("models/"): mid = mid[7:]
        caps = m.get("capabilities") if isinstance(m.get("capabilities"), dict) else {}; arch = m.get("architecture") if isinstance(m.get("architecture"), dict) else {}
        ends = _day(m.get("deprecation") or m.get("expiration_date") or "")
        if not mid or len(mid) > 200 or mid in out or NOT_CHAT.search(mid) or m.get("active") is False or m.get("archived") is True or caps.get("completion_chat") is False: continue
        if arch.get("output_modalities") and "text" not in arch["output_modalities"]: continue
        if ends and ends < today: continue
        cap = m.get("max_tokens"); name = str(m.get("display_name") or (m.get("name") if "/" in mid else "") or mid)[:120]
        out[mid] = {"id": mid, "name": name, "created": _day(m.get("created_at") or m.get("created")), "ends": ends, "max_out": cap if isinstance(cap, int) and cap > 0 else None}
    natural = lambda s: [int(x) if x.isdigit() else -1 for x in re.findall(r"\d+|\D+", s)]
    return sorted(out.values(), key=lambda x: (x["created"], natural(x["id"])), reverse=True)

def fetch(a, key=None):
    """Ask the service which models it offers now."""
    if a["mode"] == "ollama": raw = request(a, "/api/tags", timeout=8, key="").get("models", []); raw = [{"id": m.get("name")} for m in raw]
    elif a["mode"] == "anthropic":
        raw, after = [], ""
        for _ in range(20):
            d = request(a, "/v1/models?limit=1000" + (f"&after_id={quote(after)}" if after else ""), timeout=30, key=key); raw += d.get("data") or []
            after = d.get("last_id") or ""
            if not d.get("has_more") or not after: break
    else:
        d = request(a, "/models", timeout=30 if a["cloud"] else 8, key=key); raw = d if isinstance(d, list) else d.get("data") if isinstance(d, dict) else None
    models = tidy(raw)
    if not models and a["cloud"]: raise AIError(f"{a['name']} answered, but listed no chat models for this key.")
    return models

def refresh(a, key=None):
    """Fetch the list and store it. Models that were there before and are not any more are remembered, so Jobby can say so."""
    a = {**a, "model": ""}; models = fetch(a, key); now = {m["id"] for m in models}; today = date.today().isoformat()
    def put(d):
        old = d["lists"].get(slot(a), {}); gone = {x["id"]: x for x in old.get("gone", []) if x["id"] not in now}
        for m in old.get("models", []):
            if m["id"] not in now: gone.setdefault(m["id"], {"id": m["id"], "on": today})
        d["lists"][slot(a)] = {"at": datetime.now().isoformat(timespec="seconds"), "models": models, "gone": sorted(gone.values(), key=lambda x: x["on"], reverse=True)[:40]}
        keep = [x for x in d["hidden"].get(slot(a), []) if x in now]          # nothing left to hide once a model is gone
        if keep: d["hidden"][slot(a)] = keep
        else: d["hidden"].pop(slot(a), None)
    _edit(put); return models

def mark_gone(a):
    """The service just said it has no such model: take it out of the menu now instead of waiting for the next daily check."""
    def put(d):
        l = d["lists"].setdefault(slot(a), {"at": "", "models": [], "gone": []}); l["models"] = [m for m in l["models"] if m["id"] != a["model"]]
        l["gone"] = [{"id": a["model"], "on": date.today().isoformat()}] + [x for x in l.get("gone", []) if x["id"] != a["model"]]
    _edit(put)

def set_hidden(a, ids):
    ids = sorted({str(x)[:200] for x in ids if isinstance(x, str)})[:2000]
    _edit(lambda d: d["hidden"].update({slot(a): ids}))

def stale(a, hours=24):
    try: return datetime.now() - datetime.fromisoformat(_load()["lists"][slot(a)]["at"]) > timedelta(hours=hours)
    except Exception: return True

def model_state(a, d=None):
    """ok | gone | ending | unlisted | unknown, for the model that is chosen now."""
    l = (d or _load())["lists"].get(slot(a)); mid = a["model"]
    if not l or not mid: return "unknown", ""
    m = next((x for x in l["models"] if x["id"] == mid), None)
    if m: return ("ending", m["ends"]) if m["ends"] and m["ends"] <= (date.today() + timedelta(days=60)).isoformat() else ("ok", "")
    if any(x["id"] == mid for x in l.get("gone", [])): return "gone", ""
    if any(DATED.sub("", x["id"]) == mid or x["id"] == mid + ":latest" for x in l["models"]): return "ok", ""      # short name for a dated version
    return "unlisted", ""

def alert(a):
    """One line for the main screen when the chosen model needs replacing, else ""."""
    if a["mode"] == "manual": return ""
    s, when = model_state(a)
    if s == "gone": return f"{a['name']} no longer offers {a['model']}. Pick another model."
    if s == "ending": return f"{a['name']} will stop offering {a['model']} on {when}."
    return ""

def menu(a):
    """Everything the settings screen needs about one service."""
    d = _load(); l = d["lists"].get(slot(a), {}); hid = set(d["hidden"].get(slot(a), [])); models = l.get("models", []); ids = {m["id"] for m in models}
    groups = {}
    for m in models:
        old = DATED.search(m["id"]) and a["provider"] != "anthropic" and DATED.sub("", m["id"]) in ids
        groups.setdefault("Older dated copies" if old else "Installed" if a["provider"] == "ollama" else _group(m["id"]), []).append({**m, "hidden": m["id"] in hid})
    if "Older dated copies" in groups: groups["Older dated copies"] = groups.pop("Older dated copies")          # last
    if a["provider"] == "openrouter": groups = dict(sorted(groups.items(), key=lambda g: g[0].lower()))
    want = BY_ID.get(a["provider"], {}).get("prefer"); shown = [m["id"] for m in models if m["id"] not in hid]
    best = next((x for x in shown if want and re.search(want, x)), shown[0] if shown else "")
    s, when = model_state(a, d)
    return {"slot": slot(a), "provider": a["provider"], "at": l.get("at", ""), "groups": [{"name": k, "models": v} for k, v in groups.items()], "gone": l.get("gone", [])[:8],
            "best": best, "state": s, "ends": when, "has_key": a["mode"] != "ollama" and bool(get_key(a)), "key_store": keychain.usable()}
