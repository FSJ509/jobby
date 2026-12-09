"""Profiles: every profile lives in its own folder (database, settings, profile text, rules, tailored files).
Nothing is shared between profiles except the app code. Stdlib only.

  job-tracker/profiles.json           registry: names, which one is active, optional PIN hashes (never the PINs)
  job-tracker/profiles/<id>/data      jobs.db, config.json, profile.txt, framing_rules.txt
  job-tracker/profiles/<id>/tailored  resume / cover-letter files for that profile
  job-tracker/profiles/<id>/resume    knowledge-base files for that profile

The original (legacy) profile keeps using the folders it always used, so nothing of yours is moved. It cannot be deleted from the app."""
import hashlib, hmac, json, os, re, secrets, shutil, stat, threading, time
from datetime import datetime
from pathlib import Path

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
_LOCK = threading.RLock()
_FAILS = {}          # profile id -> [timestamps of recent wrong PINs]

GENERIC_RULES = """HARD CONSTRAINTS (from the candidate; these override everything else and must never be broken):
- Use only facts in the experience database. Never invent employers, titles, dates, numbers, tools, outcomes or scope.
- Use the employment dates and titles exactly as they appear in the database.
- Do not claim experience, credentials or tools the database does not contain.
- Style: short, clean bullets in industry-standard terms, no inflated language.
"""
PROFILE_TEMPLATE = """CANDIDATE PROFILE (edit this file; the local AI uses it to score and tailor. Keep to facts that are true.)
Name: {name}.
Goal:
Preferences: (location / remote, contract or full-time, industries)
Scope: (kinds of roles to include or avoid)
Compensation target:
"""

def _hash(pin, salt, iters=200_000):
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iters).hex()

def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:24] or "profile"
    return s

class Registry:
    def __init__(self, base, legacy):
        """base = the job-tracker folder. legacy = {"data":Path,"tailored":Path,"kb":Path,"name":str} for the pre-profiles install."""
        self.base = Path(base); self.file = self.base / "profiles.json"; self.root = self.base / "profiles"; self.legacy = legacy
        self.unlocked = set()
        with _LOCK:
            if self.file.exists():
                try: self.reg = json.loads(self.file.read_text(encoding="utf-8"))
                except Exception: self.reg = {}
            else: self.reg = {}
            if not self.reg.get("profiles"):
                self.reg = {"active": "default", "profiles": [{"id": "default", "name": legacy.get("name") or "Main profile", "legacy": True,
                                                              "created": datetime.now().isoformat(timespec="seconds"), "pin": None}]}
                self._save()
            if self.get(self.reg.get("active")) is None: self.reg["active"] = self.reg["profiles"][0]["id"]; self._save()

    def _save(self):
        tmp = self.file.with_suffix(".tmp"); tmp.write_text(json.dumps(self.reg, indent=1), encoding="utf-8"); os.replace(tmp, self.file)

    def get(self, pid):
        return next((p for p in self.reg["profiles"] if p["id"] == pid), None)

    def paths(self, pid):
        p = self.get(pid)
        if not p: raise KeyError("no such profile")
        if p.get("legacy"):
            return {"data": self.legacy["data"], "tailored": self.legacy["tailored"], "kb": self.legacy["kb"], "sweeps": True}
        if not ID_RE.match(pid): raise ValueError("bad profile id")
        d = self.root / pid
        return {"data": d / "data", "tailored": d / "tailored", "kb": d / "resume" / "knowledge_base.md", "sweeps": False}

    def public(self):
        act = self.reg["active"]
        return {"active": act, "profiles": [{"id": p["id"], "name": p["name"], "pin": bool(p.get("pin")), "legacy": bool(p.get("legacy")),
                                             "active": p["id"] == act, "unlocked": (not p.get("pin")) or p["id"] in self.unlocked, "created": p.get("created")}
                                            for p in self.reg["profiles"]]}

    def is_locked(self, pid):
        p = self.get(pid); return bool(p and p.get("pin") and pid not in self.unlocked)

    # ---- PIN ----
    def check_pin(self, pid, pin):
        p = self.get(pid)
        if not p: return False, "No such profile."
        if not p.get("pin"): return True, ""
        now = time.time(); f = [t for t in _FAILS.get(pid, []) if now - t < 300]; _FAILS[pid] = f
        if len(f) >= 5 and now - f[-1] < 60: return False, "Too many wrong PINs. Wait a minute and try again."
        salt = bytes.fromhex(p["pin"]["salt"])
        if hmac.compare_digest(_hash(str(pin or ""), salt, p["pin"]["iters"]), p["pin"]["hash"]):
            _FAILS.pop(pid, None); return True, ""
        f.append(now); _FAILS[pid] = f; return False, "Wrong PIN."

    def set_pin(self, pid, pin, current=None):
        with _LOCK:
            p = self.get(pid)
            if not p: return False, "No such profile."
            if p.get("pin"):
                ok, msg = self.check_pin(pid, current)
                if not ok: return False, msg
            if pin in (None, ""):
                p["pin"] = None; self.unlocked.discard(pid); self._save(); return True, "PIN removed."
            pin = str(pin)
            if len(pin) < 4 or len(pin) > 64: return False, "Use a PIN or passphrase of at least 4 characters."
            salt = secrets.token_bytes(16)
            p["pin"] = {"salt": salt.hex(), "iters": 200_000, "hash": _hash(pin, salt)}; self.unlocked.add(pid); self._save(); return True, "PIN set."

    # ---- lifecycle ----
    def create(self, name, pin=None):
        name = re.sub(r"\s+", " ", (name or "").strip())[:60]
        if len(name) < 2: return None, "Give the profile a name (at least 2 characters)."
        with _LOCK:
            if any(p["name"].lower() == name.lower() for p in self.reg["profiles"]): return None, "A profile with that name already exists."
            base = slug(name); pid = base
            while self.get(pid) or (self.root / pid).exists(): pid = f"{base}-{secrets.token_hex(2)}"
            d = self.root / pid
            for sub in ("data", "tailored", "resume"): (d / sub).mkdir(parents=True, exist_ok=True)
            (d / "data" / "config.json").write_text(json.dumps({"auto_sweep": False, "ollama_url": "http://localhost:11434"}, indent=1), encoding="utf-8")
            (d / "data" / "profile.txt").write_text(PROFILE_TEMPLATE.format(name=name), encoding="utf-8")
            (d / "data" / "framing_rules.txt").write_text(GENERIC_RULES, encoding="utf-8")
            self.reg["profiles"].append({"id": pid, "name": name, "legacy": False, "created": datetime.now().isoformat(timespec="seconds"), "pin": None})
            self._save()
            if pin:
                ok, msg = self.set_pin(pid, pin)
                if not ok: return pid, "Profile created, but the PIN was not set: " + msg
            return pid, ""

    def rename(self, pid, name):
        name = re.sub(r"\s+", " ", (name or "").strip())[:60]
        with _LOCK:
            p = self.get(pid)
            if not p or len(name) < 2: return False
            if any(q["id"] != pid and q["name"].lower() == name.lower() for q in self.reg["profiles"]): return False
            p["name"] = name; self._save(); return True

    def switch(self, pid, pin=None):
        with _LOCK:
            p = self.get(pid)
            if not p: return False, "No such profile."
            ok, msg = self.check_pin(pid, pin)
            if not ok: return False, msg
            old = self.reg["active"]
            if old != pid and self.get(old) and self.get(old).get("pin"): self.unlocked.discard(old)     # leaving a PIN profile locks it again
            if p.get("pin"): self.unlocked.add(pid)
            self.reg["active"] = pid; self._save(); return True, ""

    def lock(self, pid):
        with _LOCK:
            p = self.get(pid)
            if p and p.get("pin"): self.unlocked.discard(pid); return True
            return False

    def delete(self, pid, confirm_name, pin=None):
        """Permanently removes the profile's folder. Refuses: the original profile, the profile in use, wrong name or PIN."""
        with _LOCK:
            p = self.get(pid)
            if not p: return False, "No such profile."
            if p.get("legacy"): return False, "The original profile uses your existing project folders, so the app will not delete it. Delete those files yourself if you really want them gone."
            if pid == self.reg["active"]: return False, "Switch to another profile first, then delete this one."
            if (confirm_name or "").strip() != p["name"]: return False, "The name you typed does not match."
            d = (self.root / pid)
            if d.exists():   # a PIN protects data; once the folder is already gone there is nothing left to protect
                ok, msg = self.check_pin(pid, pin)
                if not ok: return False, msg
            try: rd = d.resolve(); rr = self.root.resolve()
            except Exception: return False, "Could not resolve the profile folder."
            if rd.parent != rr or not ID_RE.match(pid): return False, "Refusing to delete: the folder is not where the app expects it."
            errs = wipe_tree(rd)
            self.reg["profiles"] = [q for q in self.reg["profiles"] if q["id"] != pid]; self.unlocked.discard(pid); self._save()
            if rd.exists(): return False, "The profile was removed from the app but some files could not be deleted: " + "; ".join(errs[:3])
            return True, ""

def wipe_tree(path):
    """Overwrite every file with zeros, then delete it, then remove the folders. Returns a list of errors (empty = all gone)."""
    errs = []; path = Path(path)
    for dirpath, dirs, files in os.walk(path, topdown=False, followlinks=False):
        for f in files:
            fp = Path(dirpath) / f
            try:
                if fp.is_symlink(): fp.unlink(); continue
                os.chmod(fp, stat.S_IWRITE | stat.S_IREAD)
                size = fp.stat().st_size
                with open(fp, "r+b") as h:
                    left = size
                    while left > 0:
                        n = min(left, 1 << 20); h.write(b"\0" * n); left -= n
                    h.flush(); os.fsync(h.fileno())
                fp.unlink()
            except Exception as e: errs.append(f"{f}: {e}")
        for d in dirs:
            dp = Path(dirpath) / d
            try:
                if dp.is_symlink(): dp.unlink()
                else: dp.rmdir()
            except Exception as e: errs.append(f"{d}: {e}")
    try: path.rmdir()
    except Exception as e:
        if path.exists(): errs.append(f"{path.name}: {e}")
    return errs
