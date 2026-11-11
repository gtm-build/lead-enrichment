"""Company names: normalise them, and decide whether a listing title is the same company.

The match rule: every DISTINCTIVE word of the company name must appear in the listing title. A word is
distinctive when it is not a legal form, a place, a stop word or a sector word ("real", "estate",
"trading" and so on). The rule allows small spelling slips because typed lists carry them:

- one wrong letter in a word of 4 to 7 letters, two in a longer word;
- a word written joined or split ("bluefern" against "blue fern");
- a dropped prefix that some names carry and some listings leave off (default: "al");
- initials ("A B C" or "A.B.C.") are joined into one word and must match exactly.

A maps search returns best guesses for any string, so a listing is not a match until this rule says so,
and a person still reads every candidate before an address is taken from it.
"""
import difflib
import re
import unicodedata

from .config import DEFAULTS, _merge


def fold(s):
    """Accented letters to their base letter, so an accented spelling matches the plain one."""
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def _legal_regex(form):
    """'llc' -> a pattern that also matches 'L.L.C', 'L L C' and 'LLC.'. It never takes letters out of a
    longer run of initials, so 'A.B.C. Homes' keeps its 'A.B' even though 'ab' is a legal form."""
    words = []
    for w in form.split():
        words.append(r"\.?\s?".join(re.escape(ch) for ch in w) + r"\.?")
    return re.compile(r"(?<![a-z0-9])(?<!\b[a-z][.\s])" + r"\s+".join(words)
                      + r"(?![a-z0-9])(?!\.?\s?[a-z](?:[.\s]|$))", re.I)


def lev(a, b):
    """Edit distance, cut off early once it is clearly above 2."""
    if a == b:
        return 0
    if abs(len(a) - len(b)) > 2:
        return 3
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


class NameRules:
    def __init__(self, names_settings=None, extra_place_words=()):
        n = _merge(DEFAULTS["names"], names_settings or {})
        forms = sorted({f.lower().strip() for f in n["legal_forms"] if f.strip()}, key=len, reverse=True)
        self.legal_re = [_legal_regex(f) for f in forms]
        self.legal_tokens = ({re.sub(r"[^a-z0-9]", "", f) for f in forms}
                             | {re.sub(r"[^a-z0-9]", "", w) for f in forms for w in f.split()})
        self.place = {w.lower() for w in n["place_words"]}
        for phrase in extra_place_words:
            self.place |= {w for w in re.split(r"[^a-z0-9]+", fold(phrase).lower()) if w}
        self.generic = {w.lower() for w in n["generic_words"]}
        self.stop = {w.lower() for w in n["stop_words"]}
        self.prefixes = [p.lower() for p in n["droppable_prefixes"]]

    # ------------------------------------------------------------------ cleaning
    def clean_name(self, name):
        """The name without legal forms, trailing numbers or stray punctuation. Used for search keywords."""
        s = name or ""
        for rx in self.legal_re:
            s = rx.sub(" ", s)
        s = re.sub(r"\s+\d+\s*$", " ", s)
        s = re.sub(r"[()\[\],]", " ", s)
        s = re.sub(r"\s+-\s+|\s+-$|^-\s+", " ", s)
        s = re.sub(r"\s+", " ", s).strip(" -.")
        return s

    def raw_tokens(self, name, strip_legal_forms=True):
        """Lower-case ASCII tokens. Runs of single letters are joined ("A G R" -> "agr").
        Returns [(token, is_initials)]."""
        s = fold(name).lower().replace("&", " and ")
        if strip_legal_forms:
            for rx in self.legal_re:
                s = rx.sub(" ", s)
        s = re.sub(r"[^a-z0-9]+", " ", s)
        toks = [t for t in s.split() if t]
        out, run = [], []
        for t in toks + [""]:
            if len(t) == 1 and t.isalpha():
                run.append(t)
                continue
            if run:
                out.append(("".join(run), True) if len(run) >= 2 else (run[0], False))
                run = []
            if t:
                out.append((t, False))
        return [(t, ini) for t, ini in out if not t.isdigit()]

    def split_tokens(self, name):
        """-> (distinctive [(token, is_initials)], generic [token], kept [token])"""
        dist, gen, kept = [], [], []
        for t, ini in self.raw_tokens(name):
            if t in self.stop or t in self.place or t in self.legal_tokens or t in self.prefixes:
                continue
            kept.append(t)
            if t in self.generic:
                gen.append(t)
            else:
                dist.append((t, ini))
        return dist, gen, kept

    def normalised(self, name):
        """One string per firm, used to find the same firm on two rows and to match a contact list."""
        return " ".join(self.split_tokens(name)[2])

    def similarity(self, a, b):
        return round(difflib.SequenceMatcher(None, self.normalised(a), self.normalised(b)).ratio(), 2)

    def display_name(self, name):
        """A readable company name for a greeting: title case, initialisms kept upper case, spaced
        initials joined ("A B C Homes" -> "ABC Homes")."""
        s = self.clean_name(name)
        s = re.sub(r"\b([A-Za-z])\.", r"\1 ", s)
        all_upper = s.upper() == s
        words, out, run = s.split(), [], []
        for w in words + [""]:
            if len(w.strip(".")) == 1 and w.strip(".").isalpha():
                run.append(w.strip(".").upper())
                continue
            if run:
                out.append("".join(run))
                run = []
            if not w:
                continue
            core = re.sub(r"[^A-Za-z]", "", w)
            # an upper-case short word is an initialism, unless the whole name is in capitals, where only
            # a word with no vowel ("BFG") still reads as one
            if core.isupper() and 2 <= len(core) <= 4 and (not all_upper or not re.search(r"[AEIOU]", core)):
                out.append(w)
            elif w.lower() in ("and", "of", "the", "for") and out:
                out.append(w.lower())
            else:
                out.append(w[:1].upper() + w[1:].lower())
        return " ".join(out)

    # ------------------------------------------------------------------ matching
    def token_hit(self, d, is_ini, title_toks, title_seq):
        """Does company token d appear in the title? Returns how, or None."""
        if d in title_toks:
            return "exact"
        if is_ini:
            return None  # initials must match exactly
        tol = 1 if len(d) <= 7 else 2
        if len(d) >= 4:
            for t in title_toks:
                if len(t) >= 4 and lev(d, t) <= tol:
                    return f"typo:{t}"
        variants = {d}
        for p in self.prefixes:
            if d.startswith(p) and len(d) >= len(p) + 4:
                variants.add(d[len(p):])
        for v in variants:
            if len(v) >= 5:
                for t in title_seq:
                    if v in t:
                        return f"within:{t}"
                    for p in self.prefixes:
                        if t.startswith(p) and len(t) >= len(p) + 4 and v == t[len(p):]:
                            return f"within:{t}"
            for a, b in zip(title_seq, title_seq[1:]):
                if len(v) >= 4 and v == a + b:
                    return f"merged:{a}+{b}"
        return None

    def name_match(self, company, title):
        """Rule: every distinctive company token appears in the title. Returns (bool, detail)."""
        dist, _gen, kept = self.split_tokens(company)
        if not dist:  # nothing distinctive: fall back to every kept token
            dist = [(t, False) for t in kept]
        tdist, _tg, _tk = self.split_tokens(title or "")
        ttoks = {t for t, _ in tdist}
        tseq = [t for t, _ in self.raw_tokens(title or "")]
        hits, miss = [], []
        for d, ini in dist:
            h = self.token_hit(d, ini, ttoks, tseq)
            (hits if h else miss).append(f"{d}={h}" if h else d)
        ok = len(miss) == 0 and len(dist) > 0
        return ok, {"hits": hits, "miss": miss, "score": round(len(hits) / max(len(dist), 1), 2)}
