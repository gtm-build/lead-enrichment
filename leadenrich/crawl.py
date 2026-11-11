"""Read a company's own website for contact addresses.

Home page plus up to 8 pages on the same host whose path or link text says contact, about, team, people,
management, partners, staff, leadership, who-we-are or meet. Browser User-Agent, 15 second timeout,
1 second gap between pages, robots.txt honoured.

It reads mailto links, plain-text addresses, Cloudflare-protected addresses and "name [at] domain [dot] com"
forms. It drops template text (form placeholders, sample addresses, file names that look like addresses).
A person name found next to an address is kept only as a CANDIDATE with its context; a person accepts or
rejects it later.

The extractor is proved on known inputs before any crawl result is reported (run_controls).
"""
import html as htmlmod
import re
import time
import urllib.robotparser
from urllib.parse import unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .people import looks_like_person

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/128.0.0.0 Safari/537.36")
HDR = {"User-Agent": UA, "Accept-Language": "en-GB,en;q=0.9",
       "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
KEYWORDS = ["contact", "team", "people", "leadership", "management", "partners", "staff", "meet", "who-we-are",
            "about"]
FALLBACK_PATHS = ["/contact-us", "/contact", "/about-us", "/about", "/our-team", "/team"]
EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24})"
                      r"(?![A-Za-z0-9-])")

# Sample addresses that site templates ship with. Kept as (local part, domain) pairs and joined at run
# time; none of them is a real person's address.
_PLACEHOLDER_PAIRS = [
    ("email", "email.com"), ("name", "domain.com"), ("filler", "godaddy.com"), ("info", "gmail.com"),
    ("user", "domain.com"), ("your", "email.com"), ("youremail", "domain.com"), ("test", "test.com"),
    ("email", "domain.com"), ("name", "email.com"), ("yourname", "domain.com"), ("john", "doe.com"),
    ("blucorp", "support.com"), ("info", "yourdomain.com"), ("contact", "yourdomain.com"), ("you", "yourmail.com"),
]
PLACEHOLDER_EXACT = {a + "@" + b for a, b in _PLACEHOLDER_PAIRS}
PLACEHOLDER_DOMAINS = {"domain.com", "yourdomain.com", "email.com", "yoursite.com", "website.com", "company.com",
                       "test.com", "sentry.io", "wixpress.com", "wix.com", "wordpress.org", "wordpress.com", "w3.org",
                       "schema.org", "godaddy.com", "mysite.com", "yourcompany.com", "site.com",
                       "sentry-next.wixpress.com", "yourmail.com", "mail.com", "email.address", "doe.com", "acme.com",
                       "youremail.com", "yourwebsite.com", "emailaddress.com", "yourbusiness.com"}
# Reserved documentation domains. A real site that shows one is showing template text. The sample data in
# this repo lives on them, so the demo turns this off with keep_example_domains.
EXAMPLE_DOMAINS = {"example.com", "example.org", "example.net"}
PLACEHOLDER_ATTR = re.compile(r"""\s(?:data-|aria-)?placeholder\s*=\s*(?:"[^"]*"|'[^']*')""", re.I)
FILE_TLDS = {"png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "bmp", "tif", "tiff", "avif", "css", "js", "mp4",
             "webm", "woff", "woff2", "ttf", "eot", "pdf", "php", "html", "htm", "json", "xml"}


def norm_host(h):
    h = (h or "").lower().split(":")[0]
    return h[4:] if h.startswith("www.") else h


def host_of(url):
    if not url:
        return ""
    return norm_host(urlparse(url if "://" in url else "https://" + url).netloc)


def cf_decode(hexstr):
    """Cloudflare email protection: the first byte is the key, every later byte is XORed with it."""
    try:
        k = int(hexstr[:2], 16)
        return "".join(chr(int(hexstr[i:i + 2], 16) ^ k) for i in range(2, len(hexstr), 2))
    except ValueError:
        return ""


def cf_encode(email, key=0x42):
    """The reverse of cf_decode, used by the controls."""
    return "".join(f"{b:02x}" for b in [key] + [ord(c) ^ key for c in email])


def name_near(node):
    """Walk up from a node to a compact container (400 characters or less) and return
    (candidate person name, context)."""
    cur = node
    for _ in range(6):
        cur = cur.parent if cur is not None else None
        if cur is None or getattr(cur, "name", None) in (None, "[document]", "body", "html"):
            break
        txt = cur.get_text(" ", strip=True)
        if len(txt) > 400:
            break
        els = cur.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "strong", "b"]) + \
            cur.find_all(class_=re.compile(r"name", re.I))
        for el in els:
            nm = looks_like_person(el.get_text(" ", strip=True))
            if nm:
                return nm, txt[:300]
    return "", ""


def extract(html_text):
    """-> {email: {methods: set, name_candidate, context, raw_context}}"""
    found = {}

    def add(e, method, name="", ctx=""):
        e = e.strip().strip(".").lower()
        if method == "html-regex":
            e = re.sub(r"^(u003e|u003c|x3e|20)(?=[a-z])", "", e)
        if not EMAIL_RE.fullmatch(e):
            return
        rec = found.setdefault(e, {"methods": set(), "name_candidate": "", "context": ""})
        rec["methods"].add(method)
        if name and not rec["name_candidate"]:
            rec["name_candidate"], rec["context"] = name, ctx

    soup = BeautifulSoup(html_text, "html.parser")
    for a in soup.find_all("a", href=True):
        h = a["href"].strip()
        if h.lower().startswith("mailto:"):
            for e in re.split(r"[,;\s]+", unquote(h[7:]).split("?")[0]):
                if "@" in e:
                    n, c = name_near(a)
                    add(e, "mailto", n, c)
        m = re.search(r"/cdn-cgi/l/email-protection#([0-9a-fA-F]+)", h)
        if m:
            e = cf_decode(m.group(1))
            if "@" in e:
                n, c = name_near(a)
                add(e, "cloudflare", n, c)
    for el in soup.find_all(attrs={"data-cfemail": True}):
        e = cf_decode(el["data-cfemail"])
        if "@" in e:
            n, c = name_near(el)
            add(e, "cloudflare", n, c)
    for s in soup(["script", "style", "noscript"]):
        s.extract()
    text = soup.get_text(" ", strip=True)
    deob = re.sub(r"\s*[\[\(\{]\s*at\s*[\]\)\}]\s*", "@", text, flags=re.I)
    deob = re.sub(r"\s*[\[\(\{]\s*dot\s*[\]\)\}]\s*", ".", deob, flags=re.I)
    for e in EMAIL_RE.findall(deob):
        add(e, "text" if e in text else "deobfuscated")
    # form placeholders ("e.g. you@site") are sample text, never a contact address
    raw = htmlmod.unescape(PLACEHOLDER_ATTR.sub(" ", html_text))
    raw = raw.replace("\\u0040", "@").replace("\\u003e", " ").replace("\\u003c", " ")
    for m in EMAIL_RE.finditer(raw):
        e = m.group(1)
        add(e, "html-regex")
        key = e.strip().strip(".").lower()
        if key in found and not found[key].get("raw_context"):
            found[key]["raw_context"] = re.sub(r"\s+", " ", raw[max(0, m.start() - 100): m.end() + 60])
    for e, rec in found.items():
        if rec["name_candidate"]:
            continue
        el = soup.find(string=re.compile(re.escape(e), re.I))
        if el is not None:
            n, c = name_near(el)
            if n:
                rec["name_candidate"], rec["context"] = n, c
    return found


class Crawler:
    def __init__(self, session=None, sleep=time.sleep, max_pages=8, gap=1.0, timeout=15, skip_hosts=(),
                 keep_example_domains=False):
        self.session = session or requests.Session()
        self.sleep = sleep
        self.max_pages = max_pages
        self.gap = gap
        self.timeout = timeout
        self.skip_hosts = tuple(skip_hosts)
        self.placeholder_domains = set(PLACEHOLDER_DOMAINS)
        if not keep_example_domains:
            self.placeholder_domains |= EXAMPLE_DOMAINS

    def classify_exclusion(self, e):
        """Why an address is not a contact address, or "" when it is one."""
        e = e.lower()
        local, _, dom = e.partition("@")
        if e in PLACEHOLDER_EXACT:
            return "template placeholder"
        if dom.rsplit(".", 1)[-1] in FILE_TLDS or re.search(r"@\d+x\.", e):
            return "file name, not an address"
        for d in self.placeholder_domains:
            if dom == d or dom.endswith("." + d):
                return f"placeholder or system domain ({d})"
        if re.fullmatch(r"[0-9a-f]{16,}", local):
            return "hash-like system local part"
        return ""

    def is_skip_host(self, host):
        return any(host == s or host.endswith("." + s) for s in self.skip_hosts)

    def fetch(self, url):
        try:
            r = self.session.get(url, headers=HDR, timeout=self.timeout, allow_redirects=True)
            ct = r.headers.get("content-type", "")
            if r.status_code == 200 and ("html" in ct or r.text.lstrip()[:1] == "<"):
                return r.text, r.url, "200"
            return None, r.url, f"http {r.status_code}"
        except requests.exceptions.SSLError as e:
            return None, url, f"SSLError: {str(e)[:120]}"
        except requests.RequestException as e:
            return None, url, f"{type(e).__name__}: {str(e)[:120]}"

    def robots_for(self, scheme, host):
        url = f"{scheme}://{host}/robots.txt"
        try:
            r = self.session.get(url, headers=HDR, timeout=self.timeout)
            if r.status_code == 200 and "<html" not in r.text[:500].lower():
                rp = urllib.robotparser.RobotFileParser()
                rp.parse(r.text.splitlines())
                return rp, "200"
            return None, f"http {r.status_code} (crawled without rules)"
        except requests.RequestException as e:
            return None, f"{type(e).__name__} (crawled without rules)"

    def crawl_site(self, start_url):
        res = {"start_url": start_url, "reachable": False, "pages": [], "robots": "", "refused_by_robots": [],
               "emails": {}, "excluded": {}}
        p = urlparse(start_url if "://" in start_url else "https://" + start_url)
        host = p.netloc
        cands = [f"{p.scheme}://{host}{p.path or '/'}"]
        for sch in ("https", "http"):
            for h in (host, "www." + norm_host(host), norm_host(host)):
                u = f"{sch}://{h}/"
                if u not in cands:
                    cands.append(u)
        html0, final, tried = None, None, []
        for u in cands:
            html0, final, why = self.fetch(u)
            tried.append(f"{u} -> {why}")
            if html0:
                break
        res["home_attempts"] = tried
        if not html0:
            res["reason"] = tried[-1] if tried else "no attempt"
            return res
        res["reachable"], res["base"] = True, final
        fp = urlparse(final)
        root = f"{fp.scheme}://{fp.netloc}"
        rp, rstat = self.robots_for(fp.scheme, fp.netloc)
        res["robots"] = rstat
        base_host = norm_host(fp.netloc)
        soup = BeautifulSoup(html0, "html.parser")
        picks = {}
        for a in soup.find_all("a", href=True):
            u = urljoin(final, a["href"].strip()).split("#")[0]
            pu = urlparse(u)
            if pu.scheme not in ("http", "https") or norm_host(pu.netloc) != base_host:
                continue
            hay = (pu.path + " " + a.get_text(" ", strip=True)).lower()
            for rank, k in enumerate(KEYWORDS):
                if k in hay or k.replace("-", " ") in hay:
                    if u.rstrip("/") != final.rstrip("/") and u not in picks:
                        picks[u] = rank
                    break
        chosen = sorted(picks, key=lambda u: (picks[u], len(u)))[:self.max_pages]
        for fpth in FALLBACK_PATHS:
            if len(chosen) >= self.max_pages:
                break
            if all(urlparse(c).path.rstrip("/") != fpth for c in chosen):
                chosen.append(root + fpth)
        for u, h in [(final, html0)] + [(u, None) for u in chosen]:
            if rp is not None and not (rp.can_fetch(UA, u) and rp.can_fetch("*", u)):
                res["refused_by_robots"].append(u)
                continue
            if h is None:
                self.sleep(self.gap)
                h, _f, why = self.fetch(u)
                if not h:
                    res["pages"].append({"url": u, "status": why, "emails": []})
                    continue
            page_emails = []
            for e, rec in extract(h).items():
                why_ex = self.classify_exclusion(e)
                if why_ex:
                    res["excluded"].setdefault(e, why_ex)
                    continue
                page_emails.append(e)
                cur = res["emails"].setdefault(e, {"methods": [], "pages": [], "name_candidate": "", "context": "",
                                                   "raw_context": ""})
                cur["methods"] = sorted(set(cur["methods"]) | rec["methods"])
                cur["pages"].append(u)
                if rec.get("raw_context") and not cur["raw_context"]:
                    cur["raw_context"] = rec["raw_context"]
                if rec["name_candidate"] and not cur["name_candidate"]:
                    cur["name_candidate"], cur["context"] = rec["name_candidate"], rec["context"]
            res["pages"].append({"url": u, "status": "200", "emails": sorted(page_emails)})
        return res


def offline_controls(crawler):
    """Prove the extractor on known inputs, both ways. No network."""
    out = {}
    page = ('<p>Write to sales [at] example [dot] org</p>'
            '<a href="/cdn-cgi/l/email-protection#' + cf_encode("cf@example.org") + '">x</a>'
            '<input type="email" placeholder="e.g. form@example.net">'
            '<p>No address here, just words at dot com.</p>')
    t = extract(page)
    out["deobfuscation_pass"] = "sales@example.org" in t and "cf@example.org" in t
    out["placeholder_attribute_pass"] = "form@example.net" not in t
    out["no_false_address_pass"] = len(t) == 2
    image_name = "logo@2x" + ".png"  # a retina image file name, split so it never reads as an address
    out["exclusion_filter_pass"] = (crawler.classify_exclusion(sorted(PLACEHOLDER_EXACT)[0]) != ""
                                    and crawler.classify_exclusion(image_name) != ""
                                    and crawler.classify_exclusion("hello@example.test") == "")
    return out


def live_controls(crawler, site, site_email, negative_site="https://example.com"):
    """Optional: a site you own must give back its known address, and a reserved example site must give
    back none."""
    out = {}
    if site and site_email:
        pos = crawler.crawl_site(site)
        out["positive_site"] = site
        out["positive_pass"] = site_email.lower() in pos["emails"]
        neg = crawler.crawl_site(negative_site)
        out["negative_site"] = negative_site
        # an unreachable page also has no address, so the negative only counts when the page was read
        out["negative_pass"] = neg["reachable"] and len(neg["emails"]) == 0
    else:
        out["positive_site"] = "not configured"
    return out
