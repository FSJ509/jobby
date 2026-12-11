"""Helpers for the first-run AI setup screen: what computer is this, what AI is already running, does the chosen one work.
Stdlib only. Only talks to localhost servers (for detection) or to the address the person typed (for the test)."""
import json, os, re, subprocess, sys, time, urllib.request
from pathlib import Path

HERE = Path(__file__).parent

def ram_gb():
    try:
        if sys.platform.startswith("win"):
            import ctypes
            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("ml", ctypes.c_ulong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tpf", ctypes.c_ulonglong), ("apf", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            m = MS(); m.l = ctypes.sizeof(MS); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)); return round(m.tp / 2**30)
        if sys.platform == "darwin":
            return round(int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=3).stdout) / 2**30)
        for line in open("/proc/meminfo"):
            if line.startswith("MemTotal"): return round(int(line.split()[1]) / 2**20)
    except Exception: pass
    return None

def suggestions():
    try: return json.loads((HERE / "ai_models.json").read_text(encoding="utf-8"))
    except Exception: return {"tiers": []}

def guess_tier(gb):
    if not gb: return "small"
    return "small" if gb < 14 else "medium" if gb < 30 else "large"

def _get(url, timeout=0.8):
    with urllib.request.urlopen(urllib.request.Request(url), timeout=timeout) as r: return json.loads(r.read(500_000))

PROBES = [("Ollama", "ollama", "http://localhost:11434"), ("LM Studio", "openai", "http://localhost:1234/v1"),
          ("llama.cpp server", "openai", "http://localhost:8080/v1"), ("Jan", "openai", "http://localhost:1337/v1")]

def detect():
    """Local AI servers that are running right now, with the models they report. All four are asked at once and by
    address (127.0.0.1), because on Windows each "nobody is there" answer can take a second or more, which made the
    first-run screen slow to appear."""
    from concurrent.futures import ThreadPoolExecutor
    def one(p):
        name, mode, url = p; ask = url.replace("//localhost:", "//127.0.0.1:")
        try:
            if mode == "ollama": models = [m["name"] for m in _get(ask + "/api/tags").get("models", [])]
            else: models = [m.get("id") for m in _get(ask + "/models").get("data", []) if m.get("id")]
            return {"name": name, "mode": mode, "url": url, "models": models}
        except Exception: return None
    with ThreadPoolExecutor(len(PROBES)) as ex: return [f for f in ex.map(one, PROBES) if f]

TEST_PROMPT = ('Rewrite "helped with hiring" as one resume bullet. Use only this fact: the candidate filled 12 roles in 2023. '
               'Do not add any other numbers or details. Reply only with JSON like {"bullet": "..."}.')

def test(conf, llm, parse_json):
    """Send one small request with the settings the person is trying (nothing is saved). Returns plain-language results."""
    mode = conf.get("mode")
    if mode == "manual": return {"ok": True, "grade": "manual", "msg": "Manual mode needs no connection. The app will show you each prompt to copy into any chat assistant, then paste the answer back."}
    u = (conf.get("url") or "").strip()
    if u and not re.match(r"^https?://", u): return {"ok": False, "grade": "fail", "msg": "The address must start with http:// or https://"}
    if mode in ("openai", "anthropic") and not os.environ.get(conf.get("api_key_env") or "JT_API_KEY"):
        return {"ok": False, "grade": "fail", "msg": f"The environment variable {conf.get('api_key_env') or 'JT_API_KEY'} isn't set on this computer. Set it to your key, then restart the app. (The key itself is never typed into or stored by this app.)"}
    t0 = time.time()
    try: out = llm(TEST_PROMPT, as_json=True, conf=conf)
    except Exception as e:
        msg = str(e)
        if "isn't installed" in msg or "not found" in msg.lower(): pass
        elif "not reachable" in msg and mode == "ollama": msg += " Is Ollama running? Start it, then try again."
        return {"ok": False, "grade": "fail", "msg": msg}
    secs = round(time.time() - t0, 1); d = parse_json(out)
    bullet = str((d or {}).get("bullet", "")) if isinstance(d, dict) else ""
    if not bullet:
        return {"ok": True, "grade": "weak", "secs": secs, "msg": f"It answered in {secs}s but not in the format the app needs. It may struggle with resume writing; rating fit might still work. A larger model is worth trying."}
    digits = set(re.findall(r"\d+", bullet))
    if "12" in digits and digits <= {"12", "2023"}:
        return {"ok": True, "grade": "good", "secs": secs, "msg": f"Works. It answered in {secs}s, in the right format, without making up numbers.", "sample": bullet}
    return {"ok": True, "grade": "ok", "secs": secs, "msg": f"Connected ({secs}s) and in the right format, but it added or dropped a number in a simple test. Check its drafts closely, or try a larger model.", "sample": bullet}
