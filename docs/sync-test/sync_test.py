"""Computer side of the Jobby sync test. Run:  python sync_test.py      (Python 3.9+, nothing to install)

Shows an address and a code to type into the test page on the phone. It only knows made-up jobs: it never opens
Jobby or any file, saves nothing, needs the code on every request, and stops by itself after 30 minutes.
"""
import base64, hmac, html, json, secrets, socket, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

PORT = 8787
PHONE_PAGES = ["https://fsj509.github.io/jobby/sync-test/"]      # the only pages this will answer or send jobs back to
CODE = f"{secrets.randbelow(10**6):06d}"
MAX = 8_000_000
wrong = 0; lock = threading.Lock()
MINE = [{"id": f"computer-{i}", "title": f"Computer job {i}", "company": "Desktop Co", "status": "not_applied", "updated": "2026-12-29T09:00:00Z"} for i in range(3)]


def origins(): return {"/".join(p.split("/")[:3]) for p in PHONE_PAGES}


def code_ok(code):
    """After 10 wrong codes nothing is accepted any more, so the code can't be guessed."""
    global wrong
    with lock:
        if wrong >= 10: return False
        if hmac.compare_digest(str(code).encode(), CODE.encode()): return True
        wrong += 1; return False


def merge(jobs):
    """Both sides' jobs; when both have the same one, the newer edit wins."""
    if not isinstance(jobs, list) or not all(isinstance(j, dict) and isinstance(j.get("id"), str) for j in jobs): raise ValueError("those were not jobs")
    out = {j["id"]: j for j in MINE}
    for j in jobs:
        if j["id"] not in out or str(j.get("updated", "")) > str(out[j["id"]].get("updated", "")): out[j["id"]] = j
    print(f"  Swapped {len(jobs)} jobs with the phone.")
    return {"received": len(jobs), "jobs": list(out.values())}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, body, code=200, ctype="application/json", cors=False):
        b = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(code); self.send_header("Content-Type", ctype + "; charset=utf-8"); self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store"); self.send_header("Referrer-Policy", "no-referrer")
        if cors: self.cors()
        self.end_headers(); self.wfile.write(b)
    def cors(self):
        o = self.headers.get("Origin")
        if o in origins():
            self.send_header("Access-Control-Allow-Origin", o); self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "content-type"); self.send_header("Access-Control-Allow-Private-Network", "true")
    def page(self, words, script=""):
        self.out(f"<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><title>Jobby sync test</title><body style='font:18px system-ui;padding:40px 20px;text-align:center'><p>{html.escape(words)}</p>{script}", ctype="text/html")
    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= MAX: raise ValueError("too much at once")
        return self.rfile.read(n).decode("utf-8")
    def do_OPTIONS(self):
        self.send_response(204); self.cors(); self.send_header("Content-Length", "0"); self.end_headers()
    def do_GET(self):
        if self.path == "/window":
            ok = json.dumps(sorted(origins()))
            return self.page("Swapping jobs…", f"""<script>const ok={ok};if(!window.opener)document.querySelector('p').textContent='The two windows could not talk to each other. Close this one.';else{{
addEventListener('message',async e=>{{if(!ok.includes(e.origin)||e.source!==opener)return;const r=await fetch('/quiet',{{method:'POST',body:JSON.stringify(e.data)}});opener.postMessage(await r.json(),e.origin)}});ok.forEach(o=>{{try{{opener.postMessage({{ready:true}},o)}}catch(x){{}}}})}}</script>""")
        self.page("The Jobby sync test is running on this computer.")
    def do_POST(self):
        own = f"http://{self.headers.get('Host', '')}"
        # Browsers send "null" when a secure page posts a form to a plain http address, so /hop relies on the code and the fixed way back.
        if self.headers.get("Origin") not in origins() | {own} | ({"null"} if self.path == "/hop" else set()): return self.out({"error": "this page is not allowed"}, 403)
        try:
            if self.path == "/quiet":
                d = json.loads(self.body())
                if not isinstance(d, dict) or not code_ok(d.get("code", "")): return self.out({"error": "wrong code"}, 403, cors=True)
                return self.out(merge(d.get("jobs")), cors=True)
            if self.path == "/hop":
                f = {k: v[0] for k, v in parse_qs(self.body(), keep_blank_values=True).items()}; back = f.get("back", "")
                if back not in PHONE_PAGES: return self.page("That page is not allowed to sync.")
                if not code_ok(f.get("code", "")): to = back + "#error=wrong%20code"
                else: to = back + "#jobs=" + base64.urlsafe_b64encode(json.dumps(merge(json.loads(f["jobs"]))).encode()).decode()
                return self.page("Done. Going back to Jobby…", f"<script>location.replace({json.dumps(to)})</script>")
        except (ValueError, KeyError) as e: return self.out({"error": f"could not read that: {type(e).__name__}"}, 400, cors=True)
        self.out({"error": "not found"}, 404)


def my_address():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try: s.connect(("192.0.2.1", 9)); return s.getsockname()[0]     # sends nothing; only asks which network is in use
    except OSError: return "127.0.0.1"
    finally: s.close()


if __name__ == "__main__":
    if "--page" in sys.argv: PHONE_PAGES = [sys.argv[sys.argv.index("--page") + 1]]      # for automatic testing
    ip = "127.0.0.1" if "--local" in sys.argv else my_address(); srv = ThreadingHTTPServer((ip, PORT), H)
    threading.Thread(target=lambda: (time.sleep(1800), srv.shutdown()), daemon=True).start()
    print(f"\n  Jobby sync test\n\n  Address:  {ip}:{PORT}\n  Code:     {CODE}\n\n  Type both into the test page on your phone. Press Ctrl+C to stop (it stops by itself after 30 minutes).\n", flush=True)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
    print("  Stopped.")
