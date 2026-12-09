"""Run: python -m unittest discover -s tests   (stdlib only; uses temporary folders, never your real data)"""
import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import profiles, companynames, jobfacts, searchprefs, watchlist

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

class SearchAndWatchlist(unittest.TestCase):
    def test_title_matching(self):
        m = searchprefs.Matcher({"include": ["sourcer", "recruit"], "exclude": ["outsourc", "manager"]})
        self.assertTrue(m.title_ok("Technical Sourcer")); self.assertTrue(m.title_ok("Senior Recruiter"))
        self.assertFalse(m.title_ok("Outsourcing Lead")); self.assertFalse(m.title_ok("Recruiting Manager")); self.assertFalse(m.title_ok("Nurse"))

    def test_work_type_and_remote(self):
        pt = searchprefs.Matcher({"include": ["barista"], "work_type": "part_time"})
        self.assertTrue(pt.ok("Barista (Part-Time)")); self.assertFalse(pt.ok("Barista", "Full time")); self.assertFalse(pt.ok("Barista"))
        pt = searchprefs.Matcher({"include": ["barista"], "work_type": "part_time", "include_unspecified": True})
        self.assertTrue(pt.ok("Barista")); self.assertFalse(pt.ok("Barista - Contract"))
        ft = searchprefs.Matcher({"include": ["engineer"], "work_type": "full_time"})
        self.assertTrue(ft.ok("Engineer")); self.assertFalse(ft.ok("Engineer", "Contract"))
        rm = searchprefs.Matcher({"include": ["engineer"], "remote_only": True})
        self.assertTrue(rm.ok("Engineer", "Remote - US")); self.assertFalse(rm.ok("Engineer", "NYC"))

    def test_save_load_validation(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "search.json"
            self.assertIsNone(searchprefs.load(f))
            with self.assertRaises(ValueError): searchprefs.save({"include": []}, f)
            d = searchprefs.save({"include": "a, b\nc", "exclude": None, "work_type": "nonsense"}, f)
            self.assertEqual(d["include"], ["a", "b", "c"]); self.assertEqual(d["work_type"], "any")
            self.assertEqual(searchprefs.load(f), d)

    def test_company_input_parsing(self):
        r = watchlist.parse_company_input("Stripe\nhttps://jobs.lever.co/palantir, https://boards.greenhouse.io/airbnb/jobs/1")
        self.assertEqual([x[1][0] for x in r], ["stripe", "palantir", "airbnb"]); self.assertEqual([x[2] for x in r], [None, "lv", "gh"])
        bad = watchlist.parse_company_input("https://example.com/careers\nhttps://x.wd5.myworkdayjobs.com/\nhttps://evil.com/?u=a.wd5.myworkdayjobs.com/Site")
        self.assertTrue(all(x[3] and not x[1] for x in bad))

    def test_workday_links(self):
        self.assertEqual(watchlist.parse_workday("https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/job/x"), ("nvidia", "wd5", "NVIDIAExternalCareerSite"))
        self.assertEqual(watchlist.parse_workday("amd.wd1.myworkdayjobs.com/External"), ("amd", "wd1", "External"))
        self.assertIsNone(watchlist.parse_workday("https://evil.com/?u=a.wd5.myworkdayjobs.com/Site"))
        r = watchlist.parse_company_input("https://nvidia.wd5.myworkdayjobs.com/Site")
        self.assertEqual((r[0][1], r[0][2]), (["nvidia|wd5|Site"], "wd"))
        self.assertEqual(watchlist.workday_lines("# c\ncrowdstrike|wd5|crowdstrikecareers|CrowdStrike\nbad line\n"), [("crowdstrike", "wd5", "crowdstrikecareers", "CrowdStrike")])

    def test_remove_names_keeps_comments(self):
        out, n = watchlist.drop_slugs("# keep me\nstripe notion\nfigma\n", {"stripe", "figma"})
        self.assertEqual((out, n), ("# keep me\nnotion\n", 2))


if __name__ == "__main__": unittest.main()
