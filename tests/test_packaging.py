"""Checks for the packaged app pieces: the email password store and the launcher. No network, no real data."""
import json, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "packaging"))
import app, keychain, launcher


class MailPasswordTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.old = app.DATA; app.DATA = Path(self.tmp.name)
        self.store = {}
        self.p = [mock.patch.object(keychain, "available", return_value=True),
                  mock.patch.object(keychain, "set", side_effect=lambda a, pw: self.store.__setitem__(a, pw) or True),
                  mock.patch.object(keychain, "get", side_effect=lambda a: self.store.get(a, "")),
                  mock.patch.object(keychain, "delete", side_effect=lambda a: self.store.pop(a, None) is not None)]
        for x in self.p: x.start()
    def tearDown(self):
        for x in self.p: x.stop()
        app.DATA = self.old; self.tmp.cleanup()
    def conf(self): return json.loads((app.DATA / "config.json").read_text())
    def test_password_goes_to_store_not_file(self):
        r = app.mail_setup_save({"host": "imap.gmail.com", "user": "me@example.com", "password": "abcd efgh ijkl mnop"})
        self.assertTrue(r["ok"]); self.assertEqual(self.store["me@example.com"], "abcdefghijklmnop")
        self.assertNotIn("abcd", (app.DATA / "config.json").read_text())
    def test_saving_without_password_keeps_old_one(self):
        app.mail_setup_save({"host": "imap.gmail.com", "user": "me@example.com", "password": "secret1"})
        app.mail_setup_save({"host": "imap.gmail.com", "user": "me@example.com"})
        self.assertEqual(self.store["me@example.com"], "secret1")
    def test_remove_deletes_password(self):
        app.mail_setup_save({"host": "imap.gmail.com", "user": "me@example.com", "password": "secret1"})
        app.mail_setup_save({"remove": True}); self.assertEqual(self.store, {})
    def test_store_failure_is_reported(self):
        with mock.patch.object(keychain, "set", return_value=False):
            r = app.mail_setup_save({"host": "imap.gmail.com", "user": "me@example.com", "password": "x"})
        self.assertFalse(r["ok"])


class LauncherTests(unittest.TestCase):
    def test_copies_code_once_per_build_and_keeps_data(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t); bundle = t / "bundle" / "app"; home = t / "home"
            (bundle / "sub").mkdir(parents=True); home.mkdir()
            (bundle / "app.py").write_text("v1"); (bundle / "sub" / "x.txt").write_text("x")
            (bundle / "manifest.json").write_text(json.dumps(["app.py", "sub/x.txt"])); (bundle / "BUILD").write_text("b1")
            (home / "data").mkdir(); (home / "data" / "jobs.db").write_text("mine")
            with mock.patch.object(launcher, "BUNDLE", bundle):
                self.assertTrue(launcher.install_code(home)); self.assertFalse(launcher.install_code(home))
                (bundle / "app.py").write_text("v2"); (bundle / "BUILD").write_text("b2")
                self.assertTrue(launcher.install_code(home))
            self.assertEqual((home / "app.py").read_text(), "v2"); self.assertEqual((home / "data" / "jobs.db").read_text(), "mine")

    def test_build_leaves_out_tests_and_scripts(self):
        import build
        files = build.code_files()
        self.assertIn("app.py", files); self.assertIn("keychain.py", files)
        self.assertFalse([f for f in files if f.startswith(("tests/", "packaging/", ".github/")) or f.endswith((".bat", ".sh"))])


if __name__ == "__main__":
    unittest.main()
