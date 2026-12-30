"""Run with the packaged app's own Python: can it open secure connections to a job site and to every AI service Jobby lists?

  <app>/python/python.exe tests/packaged_net_check.py <folder that holds launcher.py>

No key is needed: a service that answers "who are you?" has been reached. Prints which certificates were used."""
import os, ssl, sys, urllib.error, urllib.request
from pathlib import Path

folder = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(folder), str(folder / "app")]
import aiproviders, launcher

URLS = [("Greenhouse", "https://boards-api.greenhouse.io/v1/boards/airbnb")] + [(p["name"], p["url"] + ("/v1/models" if p["kind"] == "anthropic" else "/models")) for p in aiproviders.PROVIDERS]


def ask(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Jobby"}), timeout=20) as r: return r.status, True
    except urllib.error.HTTPError as e: return e.code, True
    except Exception as e: return str(e)[:160], False


print("Computer's own certificates:", ssl.get_default_verify_paths().cafile, "| in store:", len(ssl.create_default_context().get_ca_certs()))
print("  Greenhouse:", ask(URLS[0][1])); print("  Anthropic: ", ask(URLS[1][1]))
print("Added the app's list:", launcher.use_certs(), os.environ.get("SSL_CERT_FILE", ""))
bad = 0
for name, url in URLS:
    got, fine = ask(url); bad += not fine; print(f"  {'ok  ' if fine else 'FAIL'} {name}: {got}")
sys.exit(1 if bad else 0)
