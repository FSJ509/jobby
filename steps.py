"""The steps a job moves through (Not applied, Applied, Recruiter screen, ...). Each person can rename, add and delete steps;
they are saved in that profile's data/config.json as "steps". Stdlib only, no network.

A step has a fixed key (what is stored on each job) and a label (what people see), so renaming a step never touches jobs.
"Not applied" always stays first and cannot be deleted. Deleting a step moves its jobs to the step before it."""
import re

DEFAULT = [("not_applied", "Not applied"), ("applied", "Applied"), ("resume_review", "Resume review"), ("recruiter_screen", "Recruiter screen"),
           ("phone_screen", "Phone screen"), ("onsite", "Onsite"), ("offer", "Offer"), ("rejected", "Rejected"), ("withdrawn", "Withdrawn")]
MAX_STEPS, MAX_LABEL = 20, 40
KEY_RE = re.compile(r"^[a-z0-9_]{1,48}$")


def load(conf):
    """[(key, label)] for this profile, falling back to the defaults when nothing valid is saved."""
    raw = (conf or {}).get("steps")
    out = []
    if isinstance(raw, list):
        for s in raw:
            if isinstance(s, dict) and KEY_RE.match(str(s.get("key", ""))) and str(s.get("label", "")).strip():
                if s["key"] not in [k for k, _ in out]: out.append((s["key"], str(s["label"]).strip()[:MAX_LABEL]))
    if not out or out[0][0] != "not_applied": return list(DEFAULT)
    return out


def keys(conf): return [k for k, _ in load(conf)]


def _new_key(label, taken):
    base = "s_" + (re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:30] or "step")
    k, n = base, 2
    while k in taken: k, n = f"{base}_{n}", n + 1
    return k


def update(old, wanted):
    """old: [(key, label)]. wanted: [{"key": existing key or missing for a new step, "label": text}] in the new order.
    Returns (new [(key, label)], {deleted key: key its jobs move to}, problem or None)."""
    if not isinstance(wanted, list) or not wanted: return old, {}, "Keep at least one step."
    if len(wanted) > MAX_STEPS: return old, {}, f"Up to {MAX_STEPS} steps."
    old_keys = [k for k, _ in old]; new, seen = [], set()
    for w in wanted:
        if not isinstance(w, dict): return old, {}, "Each step needs a name."
        label = re.sub(r"\s+", " ", str(w.get("label") or "")).strip()
        if not label: return old, {}, "Each step needs a name."
        if len(label) > MAX_LABEL: return old, {}, f"Step names can be up to {MAX_LABEL} characters."
        if label.lower() in seen: return old, {}, f"There are two steps called “{label}”."
        seen.add(label.lower())
        k = w.get("key")
        if k is not None and k not in old_keys and k not in dict(DEFAULT): return old, {}, "That step no longer exists. Reopen the step editor and try again."
        if k in [x for x, _ in new]: return old, {}, "A step is listed twice."
        new.append((k or _new_key(label, set(old_keys) | {x for x, _ in new if x}), label))
    if new[0][0] != "not_applied": return old, {}, "“Not applied” has to stay first."
    kept = [k for k, _ in new]; moves = {}
    for i, k in enumerate(old_keys):
        if k in kept: continue
        target = next((old_keys[j] for j in range(i - 1, -1, -1) if old_keys[j] in kept), "not_applied")
        moves[k] = target
    return new, moves, None
