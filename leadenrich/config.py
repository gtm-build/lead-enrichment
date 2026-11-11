"""Settings and keys.

Settings come from a TOML file (see settings.example.toml). Paths in it are read relative to the folder
that holds the settings file. Keys come from an env file read by path inside Python. A key value is
never printed, logged or written to a result file.
"""
import copy
import os
import tomllib

GENERIC_WORDS = [
    # sector and filler words that appear in many company names and so cannot tell two firms apart
    "real", "estate", "realestate", "properties", "property", "realty", "homes", "brokerage", "brokers", "broker",
    "trading", "trade", "traders", "general", "consultancy", "consultants", "consultant", "consulting",
    "management", "services", "service", "accounting", "accountants", "accountant", "auditing", "auditors",
    "auditor", "audit", "tax", "taxation", "bookkeeping", "corporate", "international", "intl", "group",
    "global", "maintenance", "manufacturing", "business", "investment", "investments", "development",
    "developers", "developer", "holding", "holdings", "agency", "agents", "agent", "office", "head", "center",
    "centre", "solutions", "chartered", "partners", "associates", "advisory", "advisors", "capital",
    "ventures", "enterprises", "industries", "systems", "technologies", "technology", "digital", "media",
    "logistics", "supply", "supplies", "engineering", "construction", "contracting", "design", "studio",
    "law", "legal", "clinic", "medical", "dental",
]

LEGAL_FORMS = [
    "sole proprietorship", "limited", "llc", "llp", "ltd", "inc", "incorporated", "corp", "corporation",
    "plc", "gmbh", "ag", "sa", "sarl", "srl", "bv", "nv", "oy", "ab", "pty", "pvt", "co", "company",
    "branch", "est", "establishment",
]

SKIP_HOSTS = [
    # a listing whose "website" is one of these is a social page or a directory, not the company's own site
    "facebook.com", "instagram.com", "linkedin.com", "twitter.com", "x.com", "wa.me", "whatsapp.com",
    "linktr.ee", "youtube.com", "tiktok.com", "google.com", "goo.gl", "g.page", "business.site", "t.me",
]

FREE_MAIL = [
    "gmail.com", "googlemail.com", "hotmail.com", "hotmail.co.uk", "outlook.com", "live.com", "msn.com",
    "yahoo.com", "yahoo.co.uk", "yahoo.co.in", "ymail.com", "icloud.com", "me.com", "aol.com",
    "protonmail.com", "proton.me", "gmx.com", "gmx.de", "web.de", "mail.com", "zoho.com", "yandex.com",
    "yandex.ru", "mail.ru", "rediffmail.com", "qq.com", "163.com", "126.com", "naver.com",
]

ROLE_WORDS = [
    # mailbox local parts that name a function, not a person
    "info", "admin", "sales", "accounts", "account", "accounting", "compliance", "finance", "contact",
    "contactus", "contacts", "hello", "office", "enquiry", "enquiries", "inquiry", "inquiries", "enquire",
    "support", "hr", "marketing", "reception", "mail", "team", "careers", "career", "jobs", "legal",
    "billing", "media", "press", "operations", "ops", "service", "services", "customerservice", "booking",
    "bookings", "reservations", "general", "management", "manager", "director", "ceo", "md", "gm", "noreply",
    "webmaster", "web", "it", "tax", "audit", "crm", "cs", "customercare", "care", "feedback", "partner",
    "partners", "invest", "investment", "desk", "frontdesk", "business", "corporate", "company", "group",
    "consulting", "trading", "listings", "agent", "agents", "recruitment", "hiring",
]

DEMOTE_WORDS = ["career", "careers", "jobs", "hr", "recruitment", "hiring", "support", "marketing", "media",
                "press", "noreply", "no-reply", "webmaster", "billing"]

SENIOR_TITLES = ["founder", "co-founder", "ceo", "chief executive", "owner", "managing director",
                 "managing partner", "general manager", "director", "partner", "chairman", "president"]

DEFAULTS = {
    "run": {
        "folder": "runs/run-1",
        "companies_csv": "",
        "own_contacts_csv": "",
        "reviews_json": "",
        "holdout_brands": [],
        "env_file": ".env",
    },
    "market": {
        "location_code": 0,
        "language_code": "en",
        "country": "",
        "default_city": "",
    },
    "controls": {
        "maps_positive_keyword": "",
        "maps_positive_name": "",
        "maps_second_positive_keyword": "",
        "maps_second_positive_name": "",
        "maps_negative_keyword": "Zxqv Nonexistent Trading",
        "verify_known_good": "",
        "verify_known_bad": "nobody@example.invalid",
        "lemlist_known_lead": "",
        "crawl_site": "",
        "crawl_site_email": "",
    },
    "lookup": {
        "maps_depth": 20,
        "retry_no_results": True,
        "max_wait_seconds": 540,
    },
    "crawl": {
        "max_pages": 8,
        "gap_seconds": 1.0,
        "timeout_seconds": 15,
        "skip_hosts": SKIP_HOSTS,
        "keep_example_domains": False,
    },
    "verify": {
        "max_wait_seconds": 540,
    },
    "names": {
        "legal_forms": LEGAL_FORMS,
        "place_words": [],
        "generic_words": GENERIC_WORDS,
        "stop_words": ["and", "of", "the", "for", "in", "at", "by", "from", "to"],
        "droppable_prefixes": ["al"],
    },
    "choose": {
        "senior_titles": SENIOR_TITLES,
        "demote_words": DEMOTE_WORDS,
        "role_words": ROLE_WORDS,
        "free_mail_domains": FREE_MAIL,
    },
    "sectors": [],
}

KEYS = ("DATAFORSEO_LOGIN", "DATAFORSEO_PASSWORD", "MILLIONVERIFIER_API_KEY", "LEMLIST_API_KEY")


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_settings(path):
    """Read a settings file and fill every missing value from DEFAULTS. Paths become absolute."""
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    s = _merge(DEFAULTS, raw)
    base = os.path.dirname(os.path.abspath(path))
    for key in ("folder", "companies_csv", "own_contacts_csv", "reviews_json", "env_file"):
        v = s["run"].get(key) or ""
        if v and not os.path.isabs(v):
            s["run"][key] = os.path.normpath(os.path.join(base, v))
    return s


def settings_from_dict(d, base_dir="."):
    """Same as load_settings, for a dict (used by the tests)."""
    s = _merge(DEFAULTS, d)
    for key in ("folder", "companies_csv", "own_contacts_csv", "reviews_json", "env_file"):
        v = s["run"].get(key) or ""
        if v and not os.path.isabs(v):
            s["run"][key] = os.path.normpath(os.path.join(base_dir, v))
    return s


def env_value(env_path, name):
    """Read one value from an env file by path. Falls back to the process environment. Never printed."""
    if env_path and os.path.exists(env_path):
        with open(env_path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line.startswith(name + "="):
                    v = line.split("=", 1)[1].strip()
                    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                        v = v[1:-1]
                    return v
    return os.environ.get(name, "")


def run_path(settings, *parts):
    return os.path.join(settings["run"]["folder"], *parts)
