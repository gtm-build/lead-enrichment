"""One address per company, by rule, and the greeting that goes with it.

Ranking, best first:
1. the verification result: "ok" before "catch_all" or "unknown" (anything else is never chosen);
2. a mailbox tied to a named person before a role mailbox (info, sales and so on);
3. a business domain before a free-mail domain;
4. a person with a senior title (founder, owner, director, partner...) before anyone else;
5. a general mailbox before careers, HR, support, marketing or no-reply;
6. an address published as a mailto link before one found in plain text;
7. an address on the company's own website domain before one on another domain.

A first name goes into the greeting only when the data ties that person to the mailbox: the person's
name or initials are in the address, or a person reviewed the page and accepted the name. Otherwise the
greeting is the company name in title case.
"""
import re

from .config import DEFAULTS, _merge
from .people import clean_first_name

TIER = {"ok": 0, "catch_all": 1, "unknown": 1}


class Chooser:
    def __init__(self, name_rules, choose_settings=None, sectors=()):
        c = _merge(DEFAULTS["choose"], choose_settings or {})
        self.rules = name_rules
        self.role = {w.lower() for w in c["role_words"]}
        self.demote = {w.lower() for w in c["demote_words"]}
        self.free = {d.lower() for d in c["free_mail_domains"]}
        self.senior = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in c["senior_titles"]) + r")\b", re.I)
        self.sectors = [(s["label"], re.compile(s["name_pattern"], re.I) if s.get("name_pattern") else None,
                         [w.lower() for w in s.get("category_words", [])]) for s in sectors]

    # ------------------------------------------------------------------ the mailbox
    def is_free(self, email, mv_row=None):
        f = str((mv_row or {}).get("free", "")).strip().lower()
        if f in ("yes", "true", "1"):
            return True
        if f in ("no", "false", "0"):
            return False
        return email.split("@")[-1].lower() in self.free

    @staticmethod
    def tied(email, person):
        """Does this address belong to this person? A name word, the start of a name, or 3+ initials."""
        if not person:
            return False, ""
        local = email.split("@")[0].lower()
        ltoks = [t for t in re.split(r"[._\-+0-9]+", local) if t]
        words = re.findall(r"[a-z]+", person.lower())
        ntoks = [t for t in words if len(t) >= 3]
        for nt in ntoks:
            if nt in local:
                return True, f"the address carries the person's name '{nt}'"
        for lt in ltoks:
            if len(lt) >= 4 and any(nt.startswith(lt) for nt in ntoks):
                return True, f"the address starts like the person's name ('{lt}')"
        ini = "".join(t[0] for t in words)
        for k in range(len(ini), 2, -1):
            if ini[:k] in ltoks:
                return True, f"the address carries the person's initials '{ini[:k]}'"
        return False, ""

    def mailbox_class(self, email, company, tied):
        """"named" for a person's mailbox, "generic" for a role or company mailbox."""
        if tied:
            return "named"
        local = email.split("@")[0].lower()
        toks = [t for t in re.split(r"[._\-+0-9]+", local) if t]
        if any(t in self.role for t in toks) or any(r in local for r in self.role if len(r) >= 5):
            return "generic"
        dist, gen, _k = self.rules.split_tokens(company)
        comp = [t for t, _ in dist if len(t) >= 4] + [g for g in gen if len(g) >= 5]
        if any(c in local for c in comp) or any(lt in toks for lt in self.rules.legal_tokens if len(lt) >= 3):
            return "generic"
        return "named"

    def is_senior(self, context):
        return bool(self.senior.search(context or ""))

    def is_demoted(self, email):
        return bool(set(re.split(r"[._\-+0-9]+", email.split("@")[0].lower())) & self.demote)

    @staticmethod
    def rank_key(c):
        return (TIER[c["mv"]], c["cls"] != "named", c["free"], not c["senior"], c["demoted"],
                "mailto" not in c.get("methods", []), c.get("domain_rel") == "other domain", c["email"])

    def pick(self, cands):
        """cands: dicts with email, mv, cls, free, senior, demoted, methods, domain_rel.
        -> (best or None, ranked list)"""
        live = [c for c in cands if c["mv"] in TIER]
        live.sort(key=self.rank_key)
        return (live[0] if live else None), live

    # ------------------------------------------------------------------ greeting
    def greeting(self, person, company_display):
        if person:
            first, why = clean_first_name(person)
            if first:
                return first, "first name of the person tied to this mailbox"
            return company_display, f"company name: the tied person's name is not usable ({why})"
        return company_display, "company name: no person is tied to this mailbox"

    # ------------------------------------------------------------------ sector
    def sector_by_name(self, name):
        for label, rx, _words in self.sectors:
            if rx is not None and rx.search(name or ""):
                return label
        return ""

    def sector_by_category(self, category):
        c = (category or "").lower()
        for label, _rx, words in self.sectors:
            if any(w in c for w in words):
                return label
        return ""
