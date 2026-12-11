"""Fake job boards for the automatic browser tests. Serves made-up jobs in the same shape the real sites use,
so a test sweep finds the same jobs every time and never touches the internet.

  python tests/e2e/fake_boards.py 8799

Requests arrive as /<real host>/<real path> (see fakenet/sitecustomize.py). Anything not listed here answers 404,
like a company that does not use that job site.
"""
import json, re, sys
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def ago(days, hours=0):
    return (datetime.now(timezone.utc) - timedelta(days=days, hours=hours)).replace(microsecond=0)


def iso(d): return d.isoformat().replace("+00:00", "Z")


def greenhouse(slug):
    if slug != "testco": return None
    return {"jobs": [
        {"id": 1001, "title": "Senior Technical Recruiter", "location": {"name": "Remote - US"}, "first_published": iso(ago(0, 3)),
         "updated_at": iso(ago(0, 1)), "absolute_url": "https://boards.greenhouse.io/testco/jobs/1001"},
        {"id": 1002, "title": "Recruiting Coordinator", "location": {"name": "Seattle, WA"}, "first_published": iso(ago(2)),
         "updated_at": iso(ago(2)), "absolute_url": "https://boards.greenhouse.io/testco/jobs/1002"},
        {"id": 1003, "title": "Staff Software Engineer", "location": {"name": "New York, NY"}, "first_published": iso(ago(1)),
         "updated_at": iso(ago(1)), "absolute_url": "https://boards.greenhouse.io/testco/jobs/1003"},
    ]}


def greenhouse_job(slug, jid):
    if slug != "testco": return None
    return {"id": int(jid), "title": "Senior Technical Recruiter", "location": {"name": "Remote - US"},
            "absolute_url": f"https://boards.greenhouse.io/testco/jobs/{jid}", "updated_at": iso(ago(0, 1)),
            "content": "&lt;p&gt;Hire great engineers. Pay range $120,000 - $150,000 a year. Remote in the US.&lt;/p&gt;",
            "company_name": "Test Co"}


def lever(slug):
    if slug != "leverco": return None
    return [{"id": "lv-1", "text": "Talent Sourcer", "categories": {"location": "Austin, TX", "commitment": "Full-time"},
             "workplaceType": "hybrid", "createdAt": int(ago(1).timestamp() * 1000), "hostedUrl": "https://jobs.lever.co/leverco/lv-1"}]


def ashby(slug):
    if slug != "ashco": return None
    return {"jobs": [{"id": "ab-1", "title": "Recruiter, Go-To-Market", "location": "San Francisco, CA", "isListed": True,
                      "workplaceType": "Hybrid", "employmentType": "FullTime", "publishedAt": iso(ago(0, 5)),
                      "jobUrl": "https://jobs.ashbyhq.com/ashco/ab-1"}]}


def workday(tenant):
    if tenant == "blockedwd": return 429, {"error": "too many requests"}, {"Cf-Mitigated": "challenge"}
    if tenant != "fakewd": return 404, {"error": "not found"}, {}
    return 200, {"total": 2, "jobPostings": [
        {"title": "University Recruiter", "locationsText": "Chicago, IL", "postedOn": "Posted Today", "externalPath": "/job/Chicago/University-Recruiter_R1"},
        {"title": "Payroll Analyst", "locationsText": "Chicago, IL", "postedOn": "Posted 3 Days Ago", "externalPath": "/job/Chicago/Payroll_R2"},
    ]}, {}


def amazon():
    return {"jobs": [{"title": "Recruiter, AWS", "location": "Seattle, WA, USA", "posted_date": ago(1).strftime("%B %d, %Y"),
                      "job_path": "/en/jobs/999/recruiter-aws", "company_name": "Amazon.com Services LLC"}]}


def remoteok():
    return [{"legal": "fake"}, {"position": "Remote Recruiter", "company": "Board Only Co", "location": "Remote", "url": "https://remoteok.com/l/1",
                                 "date": iso(ago(1))}]


def jobicy():
    return {"jobs": [{"jobTitle": "Recruiter (Contract)", "companyName": "Board Only Co", "jobGeo": "USA", "url": "https://jobicy.com/jobs/1",
                      "pubDate": ago(2).strftime("%Y-%m-%d %H:%M:%S"), "jobType": ["contract"]}]}


POSTING_PAGE = """<!doctype html><html><head><title>Senior Technical Sourcer - WidgetCorp</title></head><body>
<h1>Senior Technical Sourcer</h1><p>WidgetCorp</p><p>Seattle, WA (Hybrid, 3 days in office)</p><p>$120,000 - $150,000 a year</p>
<p>About the role: You will source engineers. Requirements: 5+ years sourcing, Boolean search.</p></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def reply(self, code, body, ctype="application/json", extra=None):
        b = body if isinstance(body, bytes) else (body.encode() if isinstance(body, str) else json.dumps(body).encode())
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)

    def route(self):
        host, _, path = self.path.lstrip("/").partition("/")
        path = "/" + path.split("?")[0]
        if host == "boards-api.greenhouse.io":
            m = re.match(r"/v1/boards/([^/]+)/jobs/(\d+)$", path)
            if m: return greenhouse_job(*m.groups())
            m = re.match(r"/v1/boards/([^/]+)/jobs$", path)
            if m: return greenhouse(m.group(1))
            m = re.match(r"/v1/boards/([^/]+)$", path)
            if m: return {"name": "Test Co"} if m.group(1) == "testco" else None
        if host == "api.lever.co":
            m = re.match(r"/v0/postings/([^/]+)$", path)
            if m: return lever(m.group(1))
        if host == "api.ashbyhq.com":
            m = re.match(r"/posting-api/job-board/([^/]+)$", path)
            if m: return ashby(m.group(1))
        if host == "www.amazon.jobs" and path == "/en/search.json": return amazon()
        if host == "remoteok.com" and path == "/api": return remoteok()
        if host == "jobicy.com" and path.startswith("/api/"): return jobicy()
        if host == "careers.widgetcorp.example": return ("html", POSTING_PAGE)
        return None

    def do_GET(self):
        r = self.route()
        if r is None: return self.reply(404, {"error": "not found"})
        if isinstance(r, tuple): return self.reply(200, r[1], "text/html; charset=utf-8")
        self.reply(200, r)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); self.rfile.read(n)
        m = re.match(r"^/([a-z0-9-]+)\.wd\d+\.myworkdayjobs\.com/wday/cxs/", self.path)
        if m:
            code, body, extra = workday(m.group(1)); return self.reply(code, body, extra=extra)
        self.reply(404, {"error": "not found"})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8799
    print(f"fake job boards on http://127.0.0.1:{port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
