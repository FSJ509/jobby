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
    def test_jobs_pasted_without_a_heading_are_still_jobs(self):
        import resumeimport
        r = resumeimport.parse("Acme Corp — Senior Recruiter, 2020–2024\n- Hired 45 engineers in 2023\nSkills: Boolean search")
        exp = [i for i in r["items"] if i["kind"] == "experience"]
        self.assertEqual(len(exp), 1); self.assertTrue(exp[0]["checked"]); self.assertEqual(exp[0]["lines"], ["Hired 45 engineers in 2023"])
    def test_inline_skills_heading_starts_its_own_section(self):
        import resumeimport
        r = resumeimport.parse("Experience\nGlobex — Recruiter, 2017–2020\n- Ran campus recruiting\nSkills: Boolean search, Greenhouse")
        kinds = [i.get("kind") for i in r["items"]]
        self.assertIn("skill", kinds)
        self.assertNotIn("Boolean", " ".join(str(i) for i in r["items"] if i.get("kind") == "experience"))

class StepsTests(unittest.TestCase):
    def setUp(self):
        import steps; self.S = steps
    def test_defaults_when_nothing_saved(self):
        self.assertEqual(self.S.keys({})[0], "not_applied"); self.assertEqual(len(self.S.load({"steps": "junk"})), 9)
    def test_rename_add_delete(self):
        new, moves, bad = self.S.update(self.S.DEFAULT, [{"key": "not_applied", "label": "Saved"}, {"key": "applied", "label": "Applied"},
                                                          {"label": "Take-home task"}, {"key": "offer", "label": "Offer"}])
        self.assertIsNone(bad)
        self.assertEqual(new[0], ("not_applied", "Saved")); self.assertEqual(new[2], ("s_take_home_task", "Take-home task"))
        self.assertEqual(moves["recruiter_screen"], "applied"); self.assertEqual(moves["withdrawn"], "offer")
    def test_refusals(self):
        D = self.S.DEFAULT
        self.assertIsNotNone(self.S.update(D, [{"key": "applied", "label": "Applied"}])[2])                   # Not applied must stay first
        self.assertIsNotNone(self.S.update(D, [{"key": "not_applied", "label": "A"}, {"label": "a"}])[2])     # duplicate names
        self.assertIsNotNone(self.S.update(D, [{"key": "not_applied", "label": ""}])[2])
        self.assertIsNotNone(self.S.update(D, [{"key": "not_applied", "label": "x"}, {"key": "bogus", "label": "y"}])[2])
        self.assertIsNotNone(self.S.update(D, [{"key": "not_applied", "label": "x" * 41}])[2])
    def test_restoring_an_original_step_keeps_its_key(self):
        cut, _, _ = self.S.update(self.S.DEFAULT, [{"key": "not_applied", "label": "Not applied"}])
        back, _, bad = self.S.update(cut, [{"key": "not_applied", "label": "Not applied"}, {"key": "applied", "label": "Applied"}])
        self.assertIsNone(bad); self.assertEqual(back[1][0], "applied")
    def test_saved_steps_are_used(self):
        conf = {"steps": [{"key": "not_applied", "label": "Saved"}, {"key": "s_x", "label": "X"}]}
        self.assertEqual(self.S.keys(conf), ["not_applied", "s_x"])
