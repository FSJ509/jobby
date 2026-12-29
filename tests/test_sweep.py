"""The career-page sweep: a bad connection must never make Jobby give up on a company or call its jobs closed. No network."""
import csv, sys, tempfile, unittest, urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "sourcer-search"))
import app, sourcer_search as S

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
class Args: hours = 24; include_recruiters = False; selftest = False
def offline(url, timeout=15): raise urllib.error.URLError("no route")
def missing(url, timeout=15): raise urllib.error.HTTPError(url, 404, "nope", {}, None)
def works(url, timeout=15):
    if "greenhouse" not in url: missing(url)
    return {"jobs": [{"id": 1, "title": "Technical Sourcer", "location": {"name": "Remote"}, "first_published": "2026-11-30T10:00:00-05:00", "absolute_url": "https://x/acme/1"}]}


class SweepTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); t = Path(self.tmp.name)
        self.p = [mock.patch.object(S, "STATE", t / "state.json"), mock.patch.object(S, "RESULTS", t / "results"), mock.patch.object(S.time, "sleep")]
        for x in self.p: x.start()
    def tearDown(self):
        for x in self.p: x.stop()
        self.tmp.cleanup()
    def sweep(self, get, day=0):
        jobs = S.run(Args, get, ["acme"], NOW + timedelta(days=day), S._Fallback(S.EXAMPLE_PREFS))[2]
        import json; return len(jobs), json.loads((S.RESULTS / "last_run.json").read_text())
    def test_first_sweep_offline_then_online(self):
        n, last = self.sweep(offline); self.assertEqual(n, 0); self.assertIn("acme", last["unread"]); self.assertEqual(self.sweep(works, 1)[0], 1)
    def test_companies_given_up_on_by_older_versions_come_back(self):
        S.STATE.write_text('{"boards": {"acme": {"ats": [], "checked": "%s"}}}' % NOW.isoformat()); self.assertEqual(self.sweep(works, 1)[0], 1)
    def test_company_that_really_is_missing_is_asked_weekly(self):
        self.sweep(missing); calls = []
        def count(u, timeout=15): calls.append(u); return works(u)
        self.assertEqual(self.sweep(count, 1)[0], 0); self.assertEqual(calls, []); self.assertEqual(self.sweep(count, 6)[0], 0); self.assertEqual(self.sweep(count, 8)[0], 1)
    def test_known_company_offline_is_reported_and_kept(self):
        self.sweep(works); n, last = self.sweep(offline, 1); self.assertIn("connection", last["unread"]["acme"]); self.assertEqual(self.sweep(works, 2)[0], 1)
    def test_busy_site_gets_one_more_try(self):
        tries = []
        def busy(u, timeout=15):
            tries.append(u)
            if len(tries) == 1: raise urllib.error.HTTPError(u, 503, "busy", {}, None)
            return works(u)
        self.assertEqual(self.sweep(busy)[0], 1)


class ImportTests(unittest.TestCase):
    def test_jobs_stay_open_when_their_site_could_not_be_read(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.multiple(app, DATA=Path(t), DB=Path(t) / "j.db", TAILORED=Path(t), ACTIVE="main"):
            app.init(); f = Path(t) / "r.csv"
            def write(names):
                with open(f, "w", newline="", encoding="utf-8") as h:
                    w = csv.writer(h); w.writerow(["posted_pt", "company", "title", "type", "location", "url", "posted_on", "updated_on"])
                    for n in names: w.writerow(["", n, "Recruiter", "", "Remote", f"https://b.example/{n}/1", "", ""])
            write(["acme", "loftorbital", "zed"]); app.import_csv(f, "sweep"); app.fix_company_names()
            write(["zed"]); app.import_csv(f, "sweep", unread={"loftorbital": "no connection"})
            c = app.db(); got = {r["url"].split("/")[3]: r["posting_status"] for r in c.execute("SELECT * FROM roles")}; c.close()
            self.assertEqual(got, {"acme": "possibly_closed", "loftorbital": "open", "zed": "open"})


if __name__ == "__main__": unittest.main()
