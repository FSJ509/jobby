"""Only the browser that Jobby opened may see anything. Starts the real program on a copy of the code with no data. No network."""
import http.client, json, os, shutil, stat, subprocess, sys, tempfile, time, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent


class AccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp()) / "app"
        shutil.copytree(ROOT, cls.home, ignore=shutil.ignore_patterns(".git", "node_modules", "tests", "data", "profiles", "profiles.json", "tailored", "resume"))
        cls.p = cls.start(); cls.wait_key()
    @classmethod
    def start(cls):
        return subprocess.Popen([sys.executable, "-B", "app.py", "--no-browser"], cwd=cls.home, env={**os.environ, "JOBBY_NO_KEYCHAIN": "1"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    @classmethod
    def wait_key(cls):
        for _ in range(150):
            try: d = json.loads((cls.home / ".jobby_key").read_text()); cls.port, cls.key = d["port"], d["key"]; return
            except (OSError, ValueError): time.sleep(0.2)
        raise RuntimeError("Jobby did not start")
    @classmethod
    def tearDownClass(cls):
        cls.p.terminate(); cls.p.wait(10); shutil.rmtree(cls.home.parent, ignore_errors=True)
    def ask(self, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), {k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse(); out = (r.status, r.read(), r.headers); c.close(); return out
    def ticket(self): return json.loads(self.ask("/api/ticket", {}, X_Jobby_Key=self.key)[1])["ticket"]

    def test_nothing_is_shown_without_the_key(self):
        for p in ("/api/roles", "/api/profiles", "/api/mail/setup", "/api/ics/x"): self.assertEqual(self.ask(p)[0], 401, p)
        for p in ("/api/ticket", "/api/profiles/lock", "/api/config", "/api/erase"): self.assertEqual(self.ask(p, {})[0], 401, p)
        code, page, _ = self.ask("/"); self.assertEqual(code, 401); self.assertIn(b"shortcut", page); self.assertNotIn(self.key.encode(), page)
        self.assertEqual(self.ask("/api/roles", Cookie=f"jobby_{self.port}=wrong")[0], 401)
        self.assertEqual(self.ask("/?ticket=wrong")[0], 401)
    def test_a_ticket_works_once_and_gives_a_private_cookie(self):
        t = self.ticket(); code, _, h = self.ask("/?ticket=" + t)
        self.assertEqual((code, h["Location"]), (303, "/"))
        self.assertIn("HttpOnly", h["Set-Cookie"]); self.assertIn("SameSite=Strict", h["Set-Cookie"])
        cookie = h["Set-Cookie"].split(";")[0]
        self.assertEqual(self.ask("/api/roles", Cookie="other=1; " + cookie)[0], 200); self.assertEqual(self.ask("/", Cookie=cookie)[0], 200)
        self.assertEqual(self.ask("/?ticket=" + t)[0], 401)
        self.assertEqual(self.ask("/?ticket=" + t, Cookie=cookie)[0], 303)          # reloading the first page is harmless for the owner
    def test_other_websites_are_refused_even_with_the_key(self):
        self.assertEqual(self.ask("/api/roles", X_Jobby_Key=self.key, Origin="https://evil.example")[0], 403)
    def test_starting_again_shows_the_running_jobby(self):
        q = self.start(); self.assertEqual(q.wait(30), 0)
        self.assertEqual(json.loads((self.home / ".jobby_key").read_text())["key"], self.key); self.assertIsNone(self.p.poll())
    @unittest.skipIf(os.name == "nt", "Windows keeps other accounts out of the user folder itself")
    def test_key_file_is_private(self): self.assertEqual(stat.S_IMODE((self.home / ".jobby_key").stat().st_mode), 0o600)


if __name__ == "__main__": unittest.main()
