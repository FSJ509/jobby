"""Server-side checks that need no network and touch no real data. Run: python -m unittest discover -s tests"""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app, smart_add

class EditValidationTests(unittest.TestCase):
    def test_keeps_known_good_fields(self):
        sets, bad = app.clean_edits({"tier": "A", "followup": "2026-12-20", "notes": "Called Sam", "event_at": "2026-12-18T10:00", "archived": True})
        self.assertIsNone(bad); self.assertEqual(sets["archived"], 1); self.assertEqual(sets["tier"], "A")
    def test_drops_unknown_fields(self):
        sets, bad = app.clean_edits({"id": "x", "company": "Evil", "notes": "ok"})
        self.assertEqual(sets, {"notes": "ok"})
    def test_refuses_bad_values(self):
        for b in ({"tier": "<img src=x>"}, {"app_status": "hired!"}, {"followup": "next tuesday"}, {"event_at": "<b>"}, {"archived": "yes"}, {"notes": ["a"]}):
            self.assertIsNotNone(app.clean_edits(b)[1], b)
    def test_clearing_dates_allowed(self):
        self.assertIsNone(app.clean_edits({"followup": "", "event_at": None})[1])

class PastedPostingTests(unittest.TestCase):
    def test_company_from_line_under_title(self):
        r = smart_add.from_text("Senior Technical Sourcer\nWidgetCorp\nSeattle, WA (Hybrid)\n$120,000 - $150,000 a year\nAbout the role: You will source engineers.")
        self.assertEqual((r["title"], r["company"], r["location"]), ("Senior Technical Sourcer", "WidgetCorp", "Seattle, WA"))
    def test_about_the_role_is_not_a_company(self):
        r = smart_add.from_text("Recruiter\nSeattle, WA\nAbout the role: hiring\nAbout Globex\nWe build things")
        self.assertEqual(r["company"], "Globex")
    def test_title_at_company(self):
        self.assertEqual(smart_add.from_text("Senior Recruiter at Acme Inc\nRemote")["company"], "Acme Inc")

class ResumeImportTests(unittest.TestCase):
    def test_inline_skills_heading_starts_its_own_section(self):
        import resumeimport
        r = resumeimport.parse("Experience\nGlobex — Recruiter, 2017–2020\n- Ran campus recruiting\nSkills: Boolean search, Greenhouse")
        kinds = [i.get("kind") for i in r["items"]]
        self.assertIn("skill", kinds)
        self.assertNotIn("Boolean", " ".join(str(i) for i in r["items"] if i.get("kind") == "experience"))
