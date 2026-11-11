"""People: the first-name rule for greetings, and a finder for named people on a company website.

clean_first_name(raw) -> (first_name or "", reason it is empty)
find_names_on_site(url, entity, session) -> {status, pages, names: [(full name, role, page, rank)], best}

A first name is used in a greeting only when the data ties that person to the mailbox (see choose.py).
The finder only proposes names. A person reviews them before any of them is used.
"""
import json
import re
import time
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

TITLES = {"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "sir", "madam", "eng", "engr", "capt", "rev"}

# particles that sit inside a name but never start a first name on their own
CONNECTORS = {"al", "el", "bin", "bint", "ibn", "abu", "van", "von", "de", "der", "den", "da", "di", "du", "la",
              "le", "mac", "mc", "ben", "abdul", "abdel", "abd"}

# company, role and mailbox words that are never a first name
COMPANY_WORDS = {
    "real", "estate", "gold", "llc", "trading", "group", "company", "co", "accounts", "admin", "info", "sales",
    "office", "manager", "management", "properties", "property", "consultancy", "consultants", "consulting",
    "services", "service", "business", "corporate", "legal", "accounting", "auditing", "audit", "auditors",
    "accountants", "accountant", "finance", "financial", "general", "international", "global", "holdings",
    "holding", "limited", "ltd", "inc", "gmbh", "plc", "est", "establishment", "centre", "center", "director",
    "managing", "partner", "partners", "owner", "ceo", "cfo", "coo", "chairman", "head", "team", "support",
    "contact", "hello", "enquiry", "enquiries", "marketing", "hr", "compliance", "operations", "reception",
    "secretary", "staff", "the", "and", "broker", "brokers", "brokerage", "agent", "agents", "realty", "homes",
    "home", "luxury", "capital", "investments", "investment", "ventures", "venture", "solutions", "advisory",
    "advisors", "tax", "dealers", "dealer", "documents", "document", "chartered", "associates", "associate",
    "officer", "executive", "senior", "assistant", "agency", "agencies", "branch", "firm", "law", "lawyer",
    "lawyers", "attorney", "client", "clients", "customer", "care", "welcome", "our", "about", "meet",
    "founder", "founders", "cofounder", "principal", "licensed", "registered", "specialist", "consultant",
    "advisor", "bookkeeping", "trade", "commercial", "privacy", "policy", "terms", "cookie", "cookies",
    "copyright", "all", "rights", "reserved", "read", "more", "view", "learn", "get", "call", "email", "phone",
    "whatsapp", "name", "first", "last", "your", "submit", "send", "message", "address", "new", "best", "top",
    "one", "prime", "star", "royal", "golden", "silver", "platinum", "blue", "green", "red", "black", "white",
    "north", "south", "east", "west", "middle", "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december", "monday", "tuesday", "wednesday", "thursday",
    "friday", "saturday", "sunday", "wealth", "asset", "assets", "trust", "fund", "funds", "bank", "banking",
    "insurance", "developer", "developers", "development", "developments", "construction", "contracting",
    "design", "designs", "media", "digital", "technology", "technologies", "tech", "systems", "system",
    "solution", "network", "networks", "world", "worldwide", "universal", "national", "regional", "local",
    "city", "town", "village", "tower", "plaza", "mall", "square", "street", "road", "building", "floor",
    "suite", "unit", "box", "po", "pobox", "free", "zone", "authority", "department", "economy", "government",
    "ministry", "na", "n/a", "none", "null", "nil", "unknown", "test", "sample", "demo", "lorem", "ipsum",
    "dolor", "sit", "amet", "john", "doe",
}

# accented Latin letters, built at run time so the source stays plain ASCII
_LATIN = chr(0xC0) + "-" + chr(0x24F)
_DASHES = "\\-" + chr(0x2013) + chr(0x2014)
_letters = re.compile("^[A-Za-z" + _LATIN + "]+$")


def clean_first_name(raw):
    """Return (first_name, reason_none). first_name is "" when the text is not a usable person name."""
    if raw is None:
        return "", "empty"
    s = raw.strip()
    if not s:
        return "", "empty"
    if "@" in s:
        return "", "contact is an email address"
    if sum(ch.isdigit() for ch in s) >= 6:
        return "", "contact is a phone number"
    tokens = [t.strip(".,;:()[]\"'") for t in s.replace("/", " ").split()]
    tokens = [t for t in tokens if t]
    while tokens and tokens[0].lower().rstrip(".") in TITLES:
        tokens = tokens[1:]
    if not tokens:
        return "", "contact is a title only"
    first = tokens[0]
    if first.lower() in COMPANY_WORDS:
        return "", "contact is a company or role word (%s)" % first
    if first.lower() in CONNECTORS:
        return "", "first word is a name particle (%s)" % first
    if not _letters.match(first):
        return "", "first word has non-letters (%s)" % first
    if not (2 <= len(first) <= 20):
        return "", "first word length out of range (%s)" % first
    return first[0].upper() + first[1:].lower(), ""


# ---------------------------------------------------------------------- the website finder
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/128.0.0.0 Safari/537.36")
HEADERS = {"User-Agent": UA, "Accept-Language": "en-GB,en;q=0.9", "Accept": "text/html,application/xhtml+xml"}
LINK_WORDS = re.compile(r"about|team|people|management|partner|staff|leadership|who-we-are|whoweare|meet|founder|"
                        r"our-story|contact|company|profile|director", re.I)
ROLE_RE = re.compile(
    r"\b(founder|co-?founder|ceo|chief\s+\w+\s+officer|managing\s+director|managing\s+partner|director|partner|"
    r"owner|proprietor|chairman|chairperson|president|general\s+manager|manager|head\s+of|principal|"
    r"consultant|broker|agent|officer|advisor|adviser|accountant|auditor|lawyer|counsel|attorney|"
    r"associate|executive|specialist|coordinator|md|gm|coo|cfo|cto|cmo|secretary|"
    r"analyst|engineer|architect|designer|valuer|surveyor|notary|paralegal|bookkeeper)\b", re.I)
ROLE_BAD = re.compile(r"\b(questions?|answered|monitoring|support|training|procedures?|services?|solutions?|reporting|"
                      r"programme|program|package|packages|plans?|pricing|fees?|process|checklist|guide|overview|"
                      r"requirements?|documents?|application|registration|renewal|appointment|assessment|review|"
                      r"audit|audits|filing|returns?|obligations?|framework|policy|policies|manual|template)\b", re.I)
# word endings that mark a common noun ("solution", "consulting"), with a list of names that end the same way
SUFFIX_BAD = re.compile(r"(tion|ions|sion|ing|ment|ance|ence|ure|ory|ual|ous|ies|ity|ers|ly|ics|ism|ist|ists|"
                        r"ness|ship|ware)$", re.I)
SUFFIX_OK = {
    "fleming", "manning", "kelly", "rogers", "peters", "lawrence", "gregory", "summers", "myers", "sanders",
    "anders", "rivers", "powers", "chambers", "waters", "flowers", "sterling", "constance", "florence",
    "clarence", "mallory", "cory", "rory", "emily", "lily", "molly", "polly", "sally", "holly", "kimberly",
    "beverly", "ashley", "shirley", "stanley", "bradley", "riley", "harley", "wesley", "lesley", "dudley",
    "billy", "willy", "ricky", "lucy", "nancy", "tracy", "stacy", "henry", "avery", "zachary", "jeffery",
    "rosemary", "hilary", "anthony", "timothy", "dorothy", "kathy", "cathy", "jenny", "penny", "danny",
    "johnny", "tony", "sunny", "ernest", "forest", "august", "thomas", "douglas", "nicholas", "lucas", "jonas",
    "elias", "silas", "tobias", "andreas", "francis", "davies", "dennis", "curtis", "travis", "otis", "lewis",
    "louis", "morris", "harris", "ellis", "willis", "davis", "chris", "iris", "doris", "boris", "ross",
    "sinclair", "edmund", "freeman", "newman", "goodman", "kennedy", "murphy", "daly", "healy", "reilly",
    "connolly", "donnelly", "bentley", "crosby", "darcy", "percy", "ramsey", "lindsey", "mackenzie",
    "mahoney", "delaney", "rooney", "sweeney", "downey", "carney", "kearney", "tierney", "lowry", "emery",
    "jeffrey", "geoffrey", "audrey", "bailey", "hayley", "paisley", "presley", "oakley", "buckley", "shelley",
    "kelley", "finley", "huxley", "hurley", "hardy", "brady", "grady", "cassidy", "moody", "ramos", "santos",
    "carlos", "marcos",
}
JUNK_NAME_WORDS = {
    "content", "creator", "market", "notes", "notary", "public", "approved", "medical", "devices", "analytical",
    "reports", "internal", "precision", "growth", "multi", "currency", "banking", "assistance", "can", "why",
    "how", "what", "who", "when", "where", "our", "we", "you", "quick", "links", "useful", "follow", "us",
    "social", "connect", "join", "apply", "now", "book", "free", "consultation", "request", "quote",
    "download", "brochure", "latest", "news", "blog", "faq", "faqs", "careers", "career", "vacancies", "jobs",
    "testimonials", "testimonial", "reviews", "review", "clients", "happy", "customers", "projects",
    "portfolio", "gallery", "video", "videos", "image", "images", "photo", "photos", "award", "awards",
    "winner", "certified", "iso", "years", "experience", "expert", "experts", "expertise", "vision",
    "mission", "values", "value", "core", "quality", "excellence", "integrity", "commitment", "dedicated",
    "professional", "professionals", "trusted", "reliable", "leading", "premier", "exclusive", "featured",
    "popular", "recent", "upcoming", "off", "plan", "ready", "rent", "sale", "buy", "sell", "lease", "villa",
    "villas", "apartment", "apartments", "townhouse", "penthouse", "plot", "plots", "land", "commercial",
    "residential", "community", "communities", "area", "areas", "location", "locations", "park", "bay",
    "lake", "island", "beach", "gate", "heights", "residence", "residences", "business", "setup", "set", "up",
    "formation", "visa", "visas", "licence", "license", "licensing", "pro", "services", "vat", "tax",
    "corporate", "audit", "accounting", "bookkeeping", "payroll", "aml", "kyc", "gold", "silver",
    "jewellery", "jewelry", "collection", "collections", "shop", "store", "online", "cart", "checkout",
    "login", "register", "sign", "account", "my", "wishlist", "compare", "search", "menu", "home", "page",
    "pages", "site", "map", "sitemap", "privacy", "policy", "terms", "conditions", "disclaimer",
    "copyright", "rights", "reserved", "powered", "by", "designed", "developed", "error", "not", "found",
    "coming", "soon", "under", "maintenance", "loading", "please", "wait", "thank", "thanks", "welcome",
    "hello", "hi", "dear", "sir", "madam", "team", "meet", "get", "in", "touch", "contact", "call", "email",
    "phone", "whatsapp", "send", "message", "enquire", "enquiry", "subscribe", "newsletter", "stay",
    "updated", "read", "more", "learn", "view", "all", "see", "explore", "discover", "start", "begin",
    "today", "open", "close", "closed", "hours", "working", "about", "company", "overview", "history",
    "story", "journey", "legacy", "heritage", "word", "words", "from", "the", "desk", "of", "and", "or",
    "with", "for", "to", "a", "an", "is", "are", "was", "were", "be", "trade", "centre", "center", "tower",
    "towers", "building", "office", "offices", "floor", "suite", "road", "street", "boulevard", "mall",
    "airport", "media", "city", "internet", "knowledge", "village", "international", "financial", "global",
    "world", "best", "top", "number", "one", "first", "largest", "biggest", "fastest", "most", "winning",
    "wide", "range", "full", "end", "complete", "comprehensive", "affordable", "cheap", "low", "cost", "high",
    "premium", "luxury", "limited", "special", "offer", "offers", "deal", "deals", "discount", "promotion",
    "chief", "operating", "technology", "marketing", "sales", "human", "resources", "legal", "operations",
    "customer", "service", "client", "relations", "press", "investor", "partner", "partners", "partnership",
    "strategic", "alliance", "network", "group", "holding", "holdings", "llc", "ltd", "inc", "plc", "co",
    "corp", "corporation", "est", "general", "trading", "industries", "industrial", "manufacturing",
    "construction", "contracting", "engineering", "consulting", "consultancy", "consultants", "advisory",
    "advisors", "management", "development", "developers", "investment", "investments", "capital",
    "ventures", "venture", "enterprises", "enterprise", "solutions", "solution", "systems", "system",
    "technologies", "tech", "digital", "software", "cloud", "data", "analytics", "intelligence",
    "artificial", "machine", "learning", "ai", "blockchain", "crypto", "web", "app", "apps", "mobile",
    "google", "facebook", "linkedin", "instagram", "youtube", "twitter", "tiktok", "wordpress", "wix",
    "shopify", "godaddy", "real", "estate", "realty", "properties", "property", "homes", "brokers", "broker",
    "brokerage", "agents", "agency", "agencies", "developer", "mortgage", "mortgages", "valuation",
    "valuations", "listing", "listings", "agent", "ceo", "founder", "director", "manager", "owner",
    "chairman", "head", "senior", "junior", "executive", "officer", "consultant", "advisor", "specialist",
    "associate", "assistant", "secretary", "staff", "employee", "employees", "member", "members",
}
ROLE_PRIORITY = [
    (re.compile(r"founder|owner|proprietor|chairman|chairperson|ceo|chief executive|managing director|"
                r"managing partner|president", re.I), 1),
    (re.compile(r"\bmd\b|\bgm\b|general manager|partner|director|coo|cfo|chief", re.I), 2),
    (re.compile(r"head|manager|principal|compliance", re.I), 3),
]
NAME_TOKEN = re.compile("^[A-Za-z" + _LATIN + "][A-Za-z" + _LATIN + "'\\-]*\\.?$")
_NAME_ROLE_LINE = re.compile("^([A-Za-z" + _LATIN + "][A-Za-z" + _LATIN + "'\\-. ]{2,40}?)\\s*[,"
                             + _DASHES + "|:]\\s*(.{3,60})$")
TEMPLATE_MARKERS = ("lorem ipsum", "your company name", "john doe", "jane doe", "dolor sit amet")


def normalise_url(u):
    u = (u or "").strip().strip('"').strip("'")
    if not u or u.lower() in ("na", "n/a", "-", "none", "null"):
        return ""
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u
    return u


def role_rank(role):
    for rx, rank in ROLE_PRIORITY:
        if rx.search(role):
            return rank
    return 4


def looks_like_person(s):
    """A person name: 2 to 4 words of letters, the first passes the first-name rule, no junk words.
    Returns the name in a tidy case, or None."""
    s = (s or "").strip().strip(".,:;|-")
    toks = s.split()
    if not 2 <= len(toks) <= 4:
        return None
    for t in toks:
        if not NAME_TOKEN.match(t) or len(t.rstrip(".")) > 20:
            return None
    first, _why = clean_first_name(s)
    if not first:
        return None
    low = [t.lower().rstrip(".") for t in toks]
    for t in low[1:]:
        if t in CONNECTORS:
            continue
        if t in COMPANY_WORDS or t in JUNK_NAME_WORDS:
            return None
    if low[0] in JUNK_NAME_WORDS:
        return None
    for t in low:
        if t in CONNECTORS or t in SUFFIX_OK:
            continue
        if SUFFIX_BAD.search(t):
            return None
    if len(toks[0].rstrip(".")) <= 3 and toks[0].isupper():
        return None
    if sum(1 for t in toks if t[0].isupper()) < len(toks) - 1:
        return None
    if low[-1] in ("is", "are", "was", "and", "or", "of", "the", "to", "in", "at", "for", "with"):
        return None
    return " ".join(t[0].upper() + t[1:].lower() if t.isupper()
                    else (t[0].upper() + t[1:] if t.islower() else t) for t in toks)


def is_testimonial(role, entity_tokens):
    """A role that names ANOTHER organisation ("CEO of Some Other Firm") is a client quote, not staff."""
    m = re.search(r"\b(of|at|from)\s+(.+)$", role, re.I)
    if m:
        tail = m.group(2).lower()
        return not any(t in tail for t in entity_tokens if len(t) > 3)
    if "," in role:
        tail = role.split(",", 1)[1].lower()
        return not any(t in tail for t in entity_tokens if len(t) > 3)
    return False


def good_role(s):
    return bool(len(s) <= 60 and len(s.split()) <= 6 and ROLE_RE.search(s) and not ROLE_BAD.search(s))


def is_template_page(html):
    """Template markers are tested on the VISIBLE TEXT only. Testing raw HTML would also hit every
    form field's placeholder attribute and blank out real sites."""
    low = BeautifulSoup(html, "html.parser").get_text(" ").lower()
    return [m for m in TEMPLATE_MARKERS if m in low]


def extract_names(html, page_url, entity_tokens=()):
    """-> [(full_name, role, page_url, rank)]. Reads schema.org Person data, "Name, Role" lines, and a
    name followed by a role in the next one or two text nodes."""
    out, seen = [], set()
    if is_template_page(html):
        return out
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except ValueError:
            continue
        stack = [data]
        while stack:
            d = stack.pop()
            if isinstance(d, dict):
                if d.get("@type") == "Person" and d.get("name"):
                    nm = looks_like_person(str(d["name"]))
                    if nm and nm not in seen:
                        seen.add(nm)
                        jt = str(d.get("jobTitle", "") or "")
                        out.append((nm, (jt or "Person") + " (schema.org)", page_url, role_rank(jt) if jt else 3))
                for k in ("founder", "founders", "employee", "employees", "member", "author"):
                    v = d.get(k)
                    for it in (v if isinstance(v, list) else [v]):
                        name = it.get("name", "") if isinstance(it, dict) else (it if isinstance(it, str) else "")
                        nm = looks_like_person(str(name))
                        if nm and nm not in seen:
                            seen.add(nm)
                            out.append((nm, k + " (schema.org)", page_url, 1 if k.startswith("founder") else 3))
                stack.extend(d.values())
            elif isinstance(d, list):
                stack.extend(d)
    for t in soup(["script", "style", "noscript", "svg", "form", "select", "option", "nav", "footer"]):
        t.decompose()
    strings = [re.sub(r"\s+", " ", s.strip()) for s in soup.stripped_strings]
    strings = [s for s in strings if s]
    for i, s in enumerate(strings):
        if len(s) > 80:
            continue
        m = _NAME_ROLE_LINE.match(s)
        if m and good_role(m.group(2)):
            nm = looks_like_person(m.group(1))
            if nm and nm not in seen and not is_testimonial(m.group(2), entity_tokens):
                seen.add(nm)
                out.append((nm, m.group(2).strip(), page_url, role_rank(m.group(2))))
                continue
        nm = looks_like_person(s)
        if not nm or nm in seen:
            continue
        for j in (i + 1, i + 2):
            if j < len(strings) and good_role(strings[j]) and not looks_like_person(strings[j]):
                role = strings[j]
                if is_testimonial(role, entity_tokens):
                    break
                seen.add(nm)
                out.append((nm, role, page_url, role_rank(role)))
                break
    return out


def fetch(url, session, timeout=15):
    """GET a page with a browser User-Agent. Returns (final_url, html or None, note)."""
    try:
        r = session.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
    except requests.RequestException as e:
        return url, None, "fetch error: %s" % type(e).__name__
    if r.status_code >= 400:
        return r.url, None, "http %d" % r.status_code
    ctype = r.headers.get("content-type", "")
    if "html" not in ctype and "text" not in ctype:
        return r.url, None, "non-html %s" % ctype[:30]
    return r.url, r.text, "ok"


def find_names_on_site(url, entity="", session=None, max_pages=7, gap=1.0, sleep=time.sleep):
    """Home page plus up to max_pages - 1 about, team or contact pages on the same host."""
    session = session or requests.Session()
    url = normalise_url(url)
    result = {"input_url": url, "status": "", "pages": [], "names": [], "best": None}
    if not url:
        result["status"] = "no url"
        return result
    ent_tokens = [t for t in re.findall(r"[a-z]+", entity.lower()) if t not in COMPANY_WORDS]
    final, html, note = fetch(url, session)
    if html is None and url.startswith("https://"):
        sleep(gap)
        final, html, note = fetch("http://" + url[8:], session)
    if html is None:
        result["status"] = "unreachable: " + note
        return result
    host = urlparse(final).netloc.lower().replace("www.", "")
    result["pages"].append(final)
    names = extract_names(html, final, ent_tokens)
    soup = BeautifulSoup(html, "html.parser")
    cands = []
    for a in soup.find_all("a", href=True):
        href = urljoin(final, a["href"].strip())
        p = urlparse(href)
        if p.scheme not in ("http", "https") or p.netloc.lower().replace("www.", "") != host:
            continue
        if LINK_WORDS.search(p.path) or LINK_WORDS.search(a.get_text(" ", strip=True)):
            clean = p.scheme + "://" + p.netloc + p.path
            if (clean.rstrip("/") != final.rstrip("/") and clean not in cands
                    and not re.search(r"\.(pdf|jpg|png|zip|docx?)$", clean, re.I)):
                cands.append(clean)
    cands.sort(key=lambda u: (0 if re.search(r"team|people|staff|leadership|management|founder|director", u, re.I)
                              else 1 if re.search(r"about|who|story|profile|company", u, re.I) else 2))
    for c in cands[:max_pages - 1]:
        sleep(gap)
        f2, h2, _n2 = fetch(c, session)
        if h2 is None:
            continue
        result["pages"].append(f2)
        names.extend(extract_names(h2, f2, ent_tokens))
    best = {}
    for nm, role, purl, rank in names:
        if nm not in best or rank < best[nm][3]:
            best[nm] = (nm, role, purl, rank)
    result["names"] = sorted(best.values(), key=lambda x: (x[3], x[0]))
    result["status"] = "ok" if result["names"] else "no name on pages crawled (%d pages)" % len(result["pages"])
    result["best"] = result["names"][0] if result["names"] else None
    return result
