"""Test-only: when JOBBY_FAKE_NET is set, every web request Jobby makes goes to the local fake job boards instead.

Python loads this file automatically at start-up when its folder is on PYTHONPATH, so Jobby and the sweep helper
programs it starts are all redirected without any change to Jobby's own code. A request for
https://boards-api.greenhouse.io/v1/boards/x/jobs becomes http://127.0.0.1:<port>/boards-api.greenhouse.io/v1/boards/x/jobs.
"""
import os

FAKE = os.environ.get("JOBBY_FAKE_NET", "").rstrip("/")
if FAKE:
    import socket, urllib.request
    from urllib.parse import urlsplit

    LOCAL = {"127.0.0.1", "localhost", "::1"}

    def _rewrite(url):
        u = urlsplit(url)
        if u.hostname in LOCAL or not u.hostname: return url
        return f"{FAKE}/{u.hostname}{u.path or '/'}" + (f"?{u.query}" if u.query else "")

    _open = urllib.request.OpenerDirector.open
    def open(self, fullurl, data=None, timeout=socket._GLOBAL_DEFAULT_TIMEOUT):
        orig = fullurl if isinstance(fullurl, str) else fullurl.full_url
        if isinstance(fullurl, str): fullurl = _rewrite(fullurl)
        else: fullurl.full_url = _rewrite(fullurl.full_url)
        r = _open(self, fullurl, data, timeout)
        try: r.url = orig                       # Jobby sees the address it asked for, as it would for real
        except Exception: pass
        return r
    urllib.request.OpenerDirector.open = open

    # Jobby refuses links that point into your own network. Fake job-site names must look public to pass that check.
    _gai = socket.getaddrinfo
    def getaddrinfo(host, *a, **k):
        if host in LOCAL or host is None or str(host).replace(".", "").isdigit(): return _gai(host, *a, **k)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    socket.getaddrinfo = getaddrinfo
