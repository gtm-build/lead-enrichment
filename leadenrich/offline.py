"""Offline stand-ins for DataForSEO, MillionVerifier, lemlist and the web, so the tests and the demo run
with no key and no network. They answer at the HTTP layer, so the real clients' code runs unchanged.

Every company, site, person and address here is invented. Addresses use reserved example domains, so
several invented firms share one domain. Costs and balances here are made-up numbers for the demo.
"""
import csv
import io
import json
import re
from urllib.parse import parse_qs, urlparse


class FakeResponse:
    def __init__(self, status_code=200, body="", url="", headers=None, ctype=None):
        self.status_code = status_code
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
            ctype = ctype or "application/json"
        self.text = body
        self.content = body.encode("utf-8")
        self.url = url
        self.headers = dict(headers or {})
        self.headers.setdefault("content-type", ctype or "text/html; charset=utf-8")

    def json(self):
        return json.loads(self.text)


class Router:
    """A requests.Session stand-in. handler(method, url, params, body) -> FakeResponse or None (404)."""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self.headers = {}
        self.auth = None

    def request(self, method, url, params=None, json=None, files=None, **kw):
        q = dict(params or {})
        for k, v in parse_qs(urlparse(url).query).items():
            q.setdefault(k, v[0])
        self.calls.append((method.upper(), url.split("?")[0], q))
        body = json if json is not None else files
        r = self.handler(method.upper(), url.split("?")[0], q, body)
        return r if r is not None else FakeResponse(404, "not found", url)

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)


class Clock:
    """A clock that moves forward a little on every read and on every sleep, so wait loops end."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 1.0
        return self.t

    def sleep(self, seconds):
        self.t += seconds


# ---------------------------------------------------------------------------- DataForSEO
class FakeDataForSEO:
    """listings: {keyword prefix (lower case): [listing dicts]}. A Business Info keyword listed in
    bi_no_results answers 40102 with no items."""

    def __init__(self, listings, bi_no_results=(), balance=50.0, bi_cost=0.0015, maps_cost=0.0006):
        self.listings = {k.lower(): v for k, v in listings.items()}
        self.bi_no_results = {k.lower() for k in bi_no_results}
        self.balance = balance
        self.cost = {"bi": bi_cost, "maps": maps_cost}
        self.tasks = {}
        self.n = 0

    def _items(self, kind, kw):
        k = kw.lower()
        if kind == "bi" and any(k.startswith(p) for p in self.bi_no_results):
            return []
        for prefix, items in self.listings.items():
            if k.startswith(prefix):
                return items if kind == "maps" else items[:1]
        return []

    def handle(self, method, url, params, body):
        path = url.replace("https://api.dataforseo.com/v3", "")
        if path == "/appendix/user_data":
            return FakeResponse(200, {"tasks": [{"result": [{"money": {"balance": round(self.balance, 6)}}]}]})
        kind = "bi" if path.startswith("/business_data") else "maps"
        if path.endswith("/task_post") and method == "POST":
            out = []
            for t in body:
                self.n += 1
                tid = f"task-{self.n:05d}"
                self.tasks[tid] = (kind, t)
                self.balance -= self.cost[kind]
                out.append({"id": tid, "status_code": 20100, "status_message": "Task Created.",
                            "cost": self.cost[kind], "data": t})
            return FakeResponse(200, {"tasks": out})
        if path.endswith("/tasks_ready"):
            ids = [{"id": i} for i, (k, _t) in self.tasks.items() if k == kind]
            return FakeResponse(200, {"tasks": [{"result": ids}]})
        m = re.search(r"/task_get/(?:advanced/)?(task-\d+)$", path)
        if m:
            k, t = self.tasks[m.group(1)]
            items = [dict(it, type="maps_search") for it in self._items(k, t["keyword"])]
            if not items:
                task = {"id": m.group(1), "status_code": 40102, "status_message": "No Search Results.",
                        "data": t, "result": None}
            else:
                task = {"id": m.group(1), "status_code": 20000, "status_message": "Ok.", "data": t,
                        "result": [{"items": items}]}
            return FakeResponse(200, {"tasks": [task]})
        return None


# ---------------------------------------------------------------------------- MillionVerifier
class FakeMillionVerifier:
    def __init__(self, results, single_results=None, credits=1000, known_good="", known_bad=""):
        self.results = {k.lower(): v for k, v in results.items()}
        self.single_results = {k.lower(): v for k, v in (single_results or {}).items()}
        if known_good:
            self.results.setdefault(known_good.lower(), "ok")
            self.single_results.setdefault(known_good.lower(), "ok")
        if known_bad:
            self.results.setdefault(known_bad.lower(), "invalid")
            self.single_results.setdefault(known_bad.lower(), "invalid")
        self.credits = credits
        self.files = {}

    def _row(self, e, result):
        free = e.split("@")[-1] in ("gmail.com", "hotmail.com", "outlook.com", "yahoo.com")
        return {"email": e, "quality": "good" if result == "ok" else "risky", "result": result,
                "free": "yes" if free else "no", "role": "no"}

    def handle(self, method, url, params, body):
        if url.endswith("/api/v3/credits"):
            return FakeResponse(200, {"credits": self.credits})
        if url.endswith("/bulkapi/v2/upload"):
            emails = [e for e in body["file_contents"][1].decode().splitlines() if e]
            fid = str(len(self.files) + 1)
            self.files[fid] = emails
            self.credits -= len(emails)
            return FakeResponse(200, {"file_id": fid, "status": "unknown"})
        if url.endswith("/bulkapi/v2/fileinfo"):
            n = len(self.files[params["file_id"]])
            return FakeResponse(200, {"status": "finished", "verified": n, "unverified": 0, "percent": 100})
        if url.endswith("/bulkapi/v2/download"):
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=["email", "quality", "result", "free", "role"])
            w.writeheader()
            for e in self.files[params["file_id"]]:
                w.writerow(self._row(e, self.results.get(e.lower(), "invalid")))
            return FakeResponse(200, buf.getvalue(), ctype="text/csv")
        if url.endswith("/api/v3/"):
            e = params["email"].lower()
            self.credits -= 1
            r = self.single_results.get(e, self.results.get(e, "invalid"))
            return FakeResponse(200, self._row(e, r))
        return None


# ---------------------------------------------------------------------------- lemlist
class FakeLemlist:
    """campaigns: {campaign id: [lead addresses]}"""

    def __init__(self, campaigns):
        self.campaigns = campaigns

    def handle(self, method, url, params, body):
        path = url.replace("https://api.lemlist.com/api", "")
        if method != "GET":
            raise AssertionError("the lead check must only read from lemlist")
        if path.startswith("/leads/"):
            e = path[len("/leads/"):].lower()
            recs = [{"_id": f"lea_{i}", "email": e, "campaign": {"id": cid, "name": f"Campaign {cid}", "status": "running"}}
                    for i, (cid, leads) in enumerate(self.campaigns.items()) if e in [x.lower() for x in leads]]
            return FakeResponse(200, recs) if recs else FakeResponse(404, "Lead not found", ctype="text/plain")
        if path == "/campaigns":
            ids = list(self.campaigns)
            start, limit = int(params.get("offset", 0)), int(params.get("limit", 100))
            return FakeResponse(200, [{"_id": cid, "name": f"Campaign {cid}", "status": "running"}
                                      for cid in ids[start:start + limit]])
        m = re.match(r"^/v2/campaigns/([^/]+)/export/leads$", path)
        if m and m.group(1) in self.campaigns:
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=["email", "companyName"])
            w.writeheader()
            for e in self.campaigns[m.group(1)]:
                w.writerow({"email": e, "companyName": ""})
            return FakeResponse(200, buf.getvalue(), ctype="text/csv")
        return None


# ---------------------------------------------------------------------------- the web
class FakeWeb:
    """pages: {url: html}. A url with or without a trailing slash finds the same page."""

    def __init__(self, pages):
        self.pages = {u.rstrip("/"): h for u, h in pages.items()}

    def handle(self, method, url, params, body):
        html = self.pages.get(url.rstrip("/"))
        if html is None:
            return FakeResponse(404, "not found", url)
        ctype = "text/plain" if url.endswith("robots.txt") else "text/html; charset=utf-8"
        return FakeResponse(200, html, url, ctype=ctype)


# ---------------------------------------------------------------------------- the demo world
def demo_world(settings):
    """The invented companies behind sample/companies.csv, as the four vendors would answer for them."""
    listing = lambda title, url="", cat="", cid="": {  # noqa: E731
        "title": title, "url": url, "category": cat, "phone": "+00 0000 0000", "address": "1 Example Street",
        "cid": cid or title.lower().replace(" ", "-")}
    dfs = FakeDataForSEO(
        listings={
            "example bank head office": [listing("Example Bank Head Office", "https://bank.example.com", "Bank")],
            "zxqv nonexistent trading": [listing("Corner Hardware"), listing("Riverside Laundry"),
                                         listing("Sampletown Library")],
            "northwind tools": [listing("Northwind Tools", "https://www.example.com", "Tool store"),
                                listing("Northgate Garden Supply")],
            "harbor lane accounting": [listing("Harbor Lane Accounting", "https://www.example.org", "Accounting firm")],
            "blue fern realty": [listing("Blue Fern Realty", "https://www.example.net", "Real estate agency")],
            "b.f.g. legal partners": [listing("BFG Legal Partners", "", "Law firm")],
            "quietbrook bakery": [listing("Brookside Cafe"), listing("Quiet Corner Books")],
            "lakeside dental studio": [listing("Lakesyde Dental Studio", "https://lakeside.example.org", "Dentist")],
        },
        bi_no_results=["blue fern realty"])
    web = FakeWeb({
        "https://www.example.com/": '<a href="/contact">Contact us</a> <a href="/team">Our team</a>',
        "https://www.example.com/contact": '<p>Write to us: <a href="mailto:info@example.com">info@example.com</a></p>',
        "https://www.example.com/team": ('<div class="member"><h3>Petra Quill</h3><p>Managing Director</p>'
                                         '<a href="mailto:petra.quill@example.com">Email Petra</a></div>'),
        "https://www.example.org/": '<a href="/contact-us">Contact</a>',
        "https://www.example.org/contact-us": ('<p>Accounts: accounts [at] example [dot] org</p>'
                                               '<p>General: info@example.org</p>'
                                               '<form><input placeholder="you@example.org"></form>'),
        "https://www.example.net/": ('<p><a href="mailto:hello@example.net">hello@example.net</a></p>'
                                     '<footer>Site by studio@example.test</footer>'),
        "https://lakeside.example.org/": '<p>Book a visit: <a href="mailto:frontdesk@example.org">email us</a></p>',
    })
    c = settings["controls"]
    mv = FakeMillionVerifier(
        results={"petra.quill@example.com": "ok", "info@example.com": "ok", "accounts@example.org": "catch_all",
                 "info@example.org": "unknown", "hello@example.net": "ok", "frontdesk@example.org": "ok",
                 "info@example.test": "ok"},
        single_results={"info@example.org": "invalid"},
        known_good=c["verify_known_good"], known_bad=c["verify_known_bad"])
    lem = FakeLemlist({"cmp-demo-1": ["info@example.test"]})
    return {"dataforseo": dfs, "web": web, "millionverifier": mv, "lemlist": lem}


def demo_clients(settings, world=None):
    """Real clients wired to the offline world."""
    from .dataforseo import DataForSEO
    from .lemlist import Lemlist
    from .millionverifier import MillionVerifier
    from .config import run_path
    from .pipeline import Clients
    world = world or demo_world(settings)
    clock = Clock()
    dfs = DataForSEO("demo-login", "demo-password", run_path(settings, "dfs"), session=Router(world["dataforseo"].handle),
                     sleep=clock.sleep, clock=clock)
    mv = MillionVerifier("demo-key", session=Router(world["millionverifier"].handle), sleep=clock.sleep, clock=clock)
    lem = Lemlist("demo-key", session=Router(world["lemlist"].handle), sleep=clock.sleep)
    return Clients(settings, dataforseo=dfs, millionverifier=mv, lemlist=lem, web=Router(world["web"].handle),
                   sleep=clock.sleep, clock=clock)
