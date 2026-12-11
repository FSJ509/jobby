"""Offline tests for the sweep sources (no network). Run: python -m unittest discover -s tests"""
import io, sys, unittest, urllib.error
from datetime import date
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import extra_sources as X, board_sources as B, searchprefs
X.WD_PAUSE = 0

class _M:  # matcher stand-in: keep titles containing "engineer"
    def ok(self, t, *more): return "engineer" in t.lower()
    def terms(self): return ["engineer"]

def http_error(code):
    return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(b""))

class PostedLabelTests(unittest.TestCase):
    T = date(2026, 12, 10)
    def test_workday_relative(self):
        self.assertEqual(X.posted_label("Posted Today", self.T), "Thu Dec 10")
        self.assertEqual(X.posted_label("Posted Yesterday", self.T), "Wed Dec 9")
        self.assertEqual(X.posted_label("Posted 3 Days Ago", self.T), "Mon Dec 7")
        self.assertEqual(X.posted_label("Posted 30+ Days Ago", self.T), "Tue Nov 10 or earlier")
    def test_amazon_date(self):
        self.assertEqual(X.posted_label("December  8, 2026"), "Tue Dec 8")
    def test_unknown_kept(self):
        self.assertEqual(X.posted_label("sometime"), "sometime")
        self.assertEqual(X.posted_label(None), "")

class WorkdayTests(unittest.TestCase):
    def setUp(self): self._m = X.M; X.M = _M()
    def tearDown(self): X.M = self._m

    def test_pages_and_filters(self):
        pages = [{"total": 25, "jobPostings": [{"title": f"Engineer {i}", "externalPath": f"/job/{i}", "postedOn": "Posted Today", "locationsText": "Remote"} for i in range(20)]},
                 {"total": 25, "jobPostings": [{"title": "Chef", "externalPath": "/job/x"}, {"title": "Data Engineer", "externalPath": "/job/y"}]}]
        calls = []
        def call(url, body): calls.append(body["offset"]); return pages[len(calls) - 1]
        rows = X.workday("acme", "wd5", "Careers", "Acme", call=call, term="engineer")
        self.assertEqual(calls, [0, 20]); self.assertEqual(len(rows), 21)
        self.assertEqual(rows[0][5], "https://acme.wd5.myworkdayjobs.com/Careers/job/0")
        self.assertNotIn("Posted", rows[0][0])

    def test_blocked_gives_plain_reason(self):
        X.time.sleep, real = (lambda s: None), X.time.sleep
        try:
            def call(url, body): raise http_error(429)
            with self.assertRaises(X.Blocked): X.workday("acme", "wd5", "Careers", "Acme", call=call, term="x")
            def call404(url, body): raise http_error(404)
            with self.assertRaises(LookupError): X.workday("acme", "wd5", "Careers", "Acme", call=call404, term="x")
        finally: X.time.sleep = real

    def test_retry_once_after_429(self):
        X.time.sleep, real = (lambda s: None), X.time.sleep
        n = []
        def call(url, body):
            n.append(1)
            if len(n) == 1: raise http_error(429)
            return {"jobPostings": []}
        try: self.assertEqual(X.workday("a", "wd1", "S", "A", call=call, term="x"), [])
        finally: X.time.sleep = real
        self.assertEqual(len(n), 2)

class BoardTests(unittest.TestCase):
    def test_verify_matches_company_feed(self):
        lead = {"company": "Acme Inc", "title": "Senior Software Engineer"}
        fetchers = {"gh": lambda slug: [{"title": "Senior Software Engineer", "url": "u"}] if slug == "acme" else (_ for _ in ()).throw(Exception())}
        j, slug, ats = B.verify(lead, fetchers, {})
        self.assertEqual((slug, ats), ("acme", "gh")); self.assertEqual(j["url"], "u")

if __name__ == "__main__": unittest.main()

class WorkdayDirectoryTests(unittest.TestCase):
    def setUp(self):
        import json, watchlist
        self.w = watchlist
        self.d = json.loads((Path(__file__).resolve().parent.parent / "workday_directory.json").read_text(encoding="utf-8"))["companies"]
    def test_every_entry_is_valid(self):
        for name in self.d: self.assertIsNotNone(self.w.workday_lookup(name, self.d), name)
    def test_names_and_aliases(self):
        self.assertEqual(self.w.workday_lookup("capital one", self.d)[1:], ("capitalone", "wd12", "Capital_One"))
        self.assertEqual(self.w.workday_lookup("Capital One, Inc.", self.d)[0], "Capital One")
        self.assertEqual(self.w.workday_lookup("t mobile", self.d)[0], "T-Mobile")
        self.assertIsNone(self.w.workday_lookup("Stripe", self.d))
        self.assertIsNone(self.w.workday_lookup("", self.d))
    def test_bad_entry_refused(self):
        self.assertIsNone(self.w.workday_lookup("Evil", {"Evil": {"site": "evil.com/x|wd1|S"}}))

class StarterListTests(unittest.TestCase):
    def test_starter_file_has_names(self):
        f = Path(__file__).resolve().parent.parent / "sourcer-search" / "companies.starter.txt"
        names = [w for l in f.read_text(encoding="utf-8").splitlines() if not l.startswith("#") for w in l.split()]
        self.assertGreater(len(names), 20)
        import watchlist
        for n in names: self.assertRegex(n, watchlist.SLUG_OK)

class DateTests(unittest.TestCase):
    def test_formats(self):
        import dates
        R = date(2026, 12, 10)
        self.assertEqual(dates.to_iso("2026-12-08", R), "2026-12-08")
        self.assertEqual(dates.to_iso("2026-12-09 10:00:00", R), "2026-12-09")
        self.assertRegex(dates.to_iso("2026-12-08T11:01:19-05:00", R), r"2026-12-0[89]")
        self.assertEqual(dates.to_iso("Wed Dec 9, 1:46 PM PT", R), "2026-12-09")
        self.assertEqual(dates.to_iso("Tue Nov 10 or earlier", R), "2026-11-10")
        self.assertEqual(dates.to_iso("Mon Dec 29", R), "2025-12-29")     # no year and later than today: last year
        self.assertEqual(dates.to_iso("December  8, 2026", R), "2026-12-08")
        self.assertEqual(dates.to_iso("Posted 3 Days Ago", R), "2026-12-07")
        self.assertEqual(dates.to_iso("2 months", R), "2026-10-11")
        self.assertEqual(dates.to_iso("Posted Today", R), "2026-12-10")
        self.assertTrue(dates.to_iso(1786469891368, R).startswith("2026-"))
        self.assertEqual(dates.to_iso("unknown", R), "")
        self.assertEqual(dates.to_iso(None, R), "")
