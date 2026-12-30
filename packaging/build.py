"""Assembles a Jobby app folder around a standalone Python (python-build-standalone).

  python packaging/build.py --target windows|mac|linux --python <extracted python folder> --build <id> --cacert <cacert.pem> --out dist

windows -> dist/Jobby/            (then packaging/jobby.iss turns it into an installer)
mac     -> dist/Jobby.app         (then the workflow signs it ad hoc and wraps it in a .dmg)
linux   -> dist/Jobby/            (for testing only)
"""
import argparse, json, shutil, stat, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
SKIP_PREFIX = ("tests/", "packaging/", ".github/", "docs/")
SKIP = {".gitignore", "start_jobby.bat", "start_jobby.sh", "sourcer-search/run_daily.bat"}

INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
 <key>CFBundleName</key><string>Jobby</string>
 <key>CFBundleDisplayName</key><string>Jobby</string>
 <key>CFBundleIdentifier</key><string>io.github.fsj509.jobby</string>
 <key>CFBundleVersion</key><string>{version}</string>
 <key>CFBundleShortVersionString</key><string>{version}</string>
 <key>CFBundlePackageType</key><string>APPL</string>
 <key>CFBundleExecutable</key><string>Jobby</string>
 <key>CFBundleIconFile</key><string>jobby</string>
 <key>LSMinimumSystemVersion</key><string>11.0</string>
 <key>NSHighResolutionCapable</key><true/>
</dict></plist>
"""

# The app's main program is this small script. It starts Jobby in the background and exits, so opening the app
# again later just shows the Jobby that is already running (app.py notices it and opens the window).
MAC_MAIN = """#!/bin/sh
RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
DATA="$HOME/Library/Application Support/Jobby"
mkdir -p "$DATA"
nohup "$RES/python/bin/python3" "$RES/launcher.py" >>"$DATA/jobby.log" 2>&1 &
exit 0
"""


def code_files():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    return [f for f in out if f not in SKIP and not f.startswith(SKIP_PREFIX)]


def copy_app(dest, build, cacert):
    shutil.copyfile(cacert, dest / "cacert.pem")
    files = code_files()
    for rel in files:
        d = dest / "app" / rel; d.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(ROOT / rel, d)
    (dest / "app" / "manifest.json").write_text(json.dumps(files, indent=1), encoding="utf-8")
    (dest / "app" / "BUILD").write_text(build, encoding="utf-8")
    shutil.copyfile(HERE / "launcher.py", dest / "launcher.py")


def copy_python(src, dest):
    shutil.copytree(src, dest, symlinks=True, ignore=shutil.ignore_patterns("test", "tests", "idlelib", "tkinter", "turtledemo", "__pycache__", "ensurepip"))


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--target", required=True, choices=["windows", "mac", "linux"])
    a.add_argument("--python", required=True, help="folder of an extracted python-build-standalone install_only build")
    a.add_argument("--build", required=True, help="version or commit id; a new value makes installed copies refresh their code")
    a.add_argument("--cacert", required=True, help="cacert.pem from the certifi package (the public list of trusted site certificates)")
    a.add_argument("--version", default="1.0.0")
    a.add_argument("--out", default="dist")
    o = a.parse_args()
    out = Path(o.out); out.mkdir(parents=True, exist_ok=True)
    if o.target == "mac":
        app = out / "Jobby.app"
        if app.exists(): shutil.rmtree(app)
        res = app / "Contents" / "Resources"; (app / "Contents" / "MacOS").mkdir(parents=True); res.mkdir(parents=True)
        (app / "Contents" / "Info.plist").write_text(INFO_PLIST.format(version=o.version), encoding="utf-8")
        main_sh = app / "Contents" / "MacOS" / "Jobby"; main_sh.write_text(MAC_MAIN, encoding="utf-8")
        main_sh.chmod(main_sh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        shutil.copyfile(HERE / "jobby.icns", res / "jobby.icns")
        copy_python(o.python, res / "python"); copy_app(res, o.build, o.cacert)
        print(app)
    else:
        dest = out / "Jobby"
        if dest.exists(): shutil.rmtree(dest)
        dest.mkdir()
        copy_python(o.python, dest / "python"); copy_app(dest, o.build, o.cacert)
        if o.target == "windows": shutil.copyfile(HERE / "jobby.ico", dest / "jobby.ico")
        print(dest)


if __name__ == "__main__":
    main()
