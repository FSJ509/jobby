"""Run: python -m unittest discover -s tests   (stdlib only; uses temporary folders, never your real data)"""
import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import profiles, companynames, jobfacts

def make_reg(tmp):
    base = Path(tmp)
    return profiles.Registry(base, {"data": base / "data", "tailored": base / "tailored", "kb": base / "resume" / "kb.md", "name": "Main profile"})

class ProfileTests(unittest.TestCase):
    def test_create_isolated_folders_and_delete(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_reg(t); pid, err = r.create("Sam"); self.assertFalse(err)
            d = Path(t) / "profiles" / pid; self.assertTrue((d / "data" / "profile.txt").exists())
            (d / "data" / "secret.txt").write_text("x" * 5000)
            ok, msg = r.delete(pid, "Sam"); self.assertTrue(ok, msg); self.assertFalse(d.exists())
            self.assertIsNone(r.get(pid))

    def test_cannot_delete_default_active_or_wrong_name(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_reg(t); self.assertFalse(r.delete("default", "Main profile")[0])
            pid, _ = r.create("Lee"); r.switch(pid)
            self.assertFalse(r.delete(pid, "Lee")[0])               # in use
            r.switch("default"); self.assertFalse(r.delete(pid, "nope")[0])
            self.assertTrue(r.delete(pid, "Lee")[0])

    def test_pin_hashed_throttled_and_relocks(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_reg(t); pid, _ = r.create("Kim", pin="s3cret!")
            self.assertNotIn("s3cret!", (Path(t) / "profiles.json").read_text())
            r.switch(pid, "s3cret!"); self.assertFalse(r.is_locked(pid))
            r.switch("default"); self.assertTrue(r.is_locked(pid))
            self.assertFalse(r.switch(pid, "wrong")[0])
            for _ in range(6): r.check_pin(pid, "bad")
            self.assertIn("Too many", r.check_pin(pid, "s3cret!")[1])

    def test_traversal_ids_refused(self):
        with tempfile.TemporaryDirectory() as t:
            r = make_reg(t); self.assertFalse(r.delete("../data", "x")[0])

class NamesAndFacts(unittest.TestCase):
    def test_company_names(self):
        self.assertEqual(companynames.canon("loftorbital"), "Loft Orbital")
        self.assertEqual(companynames.canon("OpenAI"), "OpenAI")
        self.assertEqual(companynames.judge("loftorbital", "Loft Orbital"), "style")
        self.assertEqual(companynames.judge("applied", "Applied Intuition"), "extends")

    def test_comp_range(self):
        self.assertEqual(jobfacts.comp_from_text("Pay range: $112,000 - $149,000 per year"), "$112K–$149K")

if __name__ == "__main__": unittest.main()
