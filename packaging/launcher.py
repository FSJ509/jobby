"""Starts the installed Jobby app.

The app's code ships read-only inside the installed app. Jobby keeps its data next to its code, so on first start
(and after each update) this copies the code into the person's own Jobby folder and runs it from there:
  Windows: %LOCALAPPDATA%\\Jobby      Mac: ~/Library/Application Support/Jobby      Linux: ~/.local/share/Jobby
Only the app's own files are copied. The person's data (jobs, settings, resumes) is never touched.
"""
import json, os, runpy, shutil, ssl, sys
from pathlib import Path

BUNDLE = Path(__file__).resolve().parent / "app"


def user_dir():
    if os.environ.get("JOBBY_HOME"): return Path(os.environ["JOBBY_HOME"])
    if os.name == "nt": return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Jobby"
    if sys.platform == "darwin": return Path.home() / "Library" / "Application Support" / "Jobby"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "Jobby"


def install_code(home):
    """Copy the app's code into home when this build has not been copied there yet. Returns True when it copied."""
    build = (BUNDLE / "BUILD").read_text(encoding="utf-8").strip()
    mark = home / ".jobby_build"
    if mark.exists() and mark.read_text(encoding="utf-8").strip() == build: return False
    for rel in json.loads((BUNDLE / "manifest.json").read_text(encoding="utf-8")):
        src, dst = BUNDLE / rel, home / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
    mark.write_text(build, encoding="utf-8")
    return True


def use_certs():
    """Make sure secure (https) sites can be reached. Windows only hands Python the site certificates it happens to have used
    before, so on a fresh PC every job site and AI service can fail. The app therefore brings the standard public list along:
    on Windows it is added to the computer's own; elsewhere it is used only when the computer has none."""
    pem = BUNDLE.parent / "cacert.pem"
    if os.environ.get("SSL_CERT_FILE") or not pem.exists(): return False
    if os.name != "nt" and ssl.get_default_verify_paths().cafile: return False
    os.environ["SSL_CERT_FILE"] = str(pem)          # the sweep programs Jobby starts inherit this
    return True


def main():
    home = user_dir(); home.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":                                   # Windows already keeps other accounts out of this folder
        try: home.chmod(0o700)
        except OSError: pass
    if sys.stdout is None or sys.stderr is None:          # started without a console (Windows pythonw, Mac app)
        log = open(home / "jobby.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or log; sys.stderr = sys.stderr or log
    install_code(home); use_certs()
    os.chdir(home)
    sys.path.insert(0, str(home))
    sys.argv = [str(home / "app.py")] + sys.argv[1:]
    runpy.run_path(str(home / "app.py"), run_name="__main__")


if __name__ == "__main__":
    main()
