"""Keeps the email app password and AI keys in the computer's own password store, never in Jobby's files.

Windows: Credential Manager.  Mac: the login Keychain.  Linux: the Secret Service (secret-tool), when installed.
Standard library only. Every function fails quietly: get() returns "" and set()/delete() return False.
"""
import ctypes, os, subprocess, sys

SERVICE = "Jobby email"
AI_SERVICE = "Jobby AI key"


def _target(account, service): return f"{service}:{account}"


# ---------- Windows Credential Manager ----------
if os.name == "nt":
    from ctypes import wintypes

    class _CRED(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                    ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
                    ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                    ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]

    def _api():
        a = ctypes.WinDLL("advapi32", use_last_error=True)
        a.CredWriteW.argtypes = [ctypes.POINTER(_CRED), wintypes.DWORD]; a.CredWriteW.restype = wintypes.BOOL
        a.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_CRED))]; a.CredReadW.restype = wintypes.BOOL
        a.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]; a.CredDeleteW.restype = wintypes.BOOL
        a.CredFree.argtypes = [ctypes.c_void_p]; a.CredFree.restype = None
        return a

    def _set(account, pw, service):
        blob = pw.encode("utf-16-le"); buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        c = _CRED(); c.Type = 1; c.TargetName = _target(account, service); c.UserName = account
        c.CredentialBlobSize = len(blob); c.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)); c.Persist = 2
        return bool(_api().CredWriteW(ctypes.byref(c), 0))

    def _get(account, service):
        a = _api(); p = ctypes.POINTER(_CRED)()
        if not a.CredReadW(_target(account, service), 1, 0, ctypes.byref(p)): return ""
        try: return ctypes.string_at(p.contents.CredentialBlob, p.contents.CredentialBlobSize).decode("utf-16-le")
        finally: a.CredFree(p)

    def _delete(account, service): return bool(_api().CredDeleteW(_target(account, service), 1, 0))

    def available(): return True


# ---------- Mac Keychain (the built-in `security` tool) ----------
elif sys.platform == "darwin":
    def _q(s): return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'

    def _set(account, pw, service):
        # Sent through stdin (interactive mode) so the password never shows up in the process list.
        cmd = f"add-generic-password -U -a {_q(account)} -s {_q(service)} -w {_q(pw)}\n"
        r = subprocess.run(["/usr/bin/security", "-i"], input=cmd, capture_output=True, text=True, timeout=20)
        return r.returncode == 0 and "error" not in (r.stderr or "").lower()

    def _get(account, service):
        r = subprocess.run(["/usr/bin/security", "find-generic-password", "-a", account, "-s", service, "-w"], capture_output=True, text=True, timeout=20)
        return r.stdout.rstrip("\n") if r.returncode == 0 else ""

    def _delete(account, service):
        return subprocess.run(["/usr/bin/security", "delete-generic-password", "-a", account, "-s", service], capture_output=True, timeout=20).returncode == 0

    def available(): return os.path.exists("/usr/bin/security")


# ---------- Linux Secret Service ----------
else:
    import shutil

    def _set(account, pw, service):
        r = subprocess.run(["secret-tool", "store", f"--label={service}", "service", service, "account", account], input=pw, capture_output=True, text=True, timeout=20)
        return r.returncode == 0

    def _get(account, service):
        r = subprocess.run(["secret-tool", "lookup", "service", service, "account", account], capture_output=True, text=True, timeout=20)
        return r.stdout if r.returncode == 0 else ""

    def _delete(account, service):
        return subprocess.run(["secret-tool", "clear", "service", service, "account", account], capture_output=True, timeout=20).returncode == 0

    def available(): return bool(shutil.which("secret-tool"))


def usable():
    """False when there is no password store, or when the automatic tests ask Jobby to leave it alone."""
    return not os.environ.get("JOBBY_NO_KEYCHAIN") and available()


def set(account, pw, service=SERVICE):
    if not account or not pw or not usable(): return False
    try: return _set(account, pw, service)
    except Exception: return False


def get(account, service=SERVICE):
    if not account or not usable(): return ""
    try: return _get(account, service) or ""
    except Exception: return ""


def delete(account, service=SERVICE):
    if not account or not usable(): return False
    try: return _delete(account, service)
    except Exception: return False
