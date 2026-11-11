"""The steps, in the order they run. Each step reads what the earlier steps wrote to the run folder and
writes its own files there. A step that pays a vendor refuses to run until its controls have passed.

  prepare    count rows and firms, normalise names, match your own contact list, hold-outs   free
  controls   DataForSEO balance before; a known business and an invented one on both endpoints  paid, small
  lookup     Business Info and Maps SERP for every company still without an address             paid
  match      the name-match rule on every listing; a person's written review is applied         free
  crawl      read each matched company's own website for addresses                              free
  people     optional: named people on each website, for the reviewer                            free
  addresses  every candidate address, with where it was found                                  free
  lemlist    is an address or its domain already a lead in any campaign?                        free
  verify     MillionVerifier, both controls in the same upload; credits before and after         paid
  build      one address per company, greeting, sector, and an outcome with a reason per row    free
  check      integrity checks on the result file                                                free
  summary    every figure computed from the files, spend before and after                       free
"""
import os
import re
import time
from collections import Counter, defaultdict

from . import crawl as crawlmod
from . import dataforseo as dfsmod
from . import lemlist as lemmod
from . import millionverifier as mvmod
from .choose import Chooser
from .config import env_value, run_path
from .names import NameRules
from .people import find_names_on_site
from .store import load_json, read_csv, save_json, write_csv, write_text

RESULT_COLUMNS = [
    "row", "company", "outcome", "reason", "email", "verification", "match_strength", "address_source",
    "greeting", "greeting_rule", "named_person", "mailbox_class", "sector", "sector_evidence", "website",
    "maps_title", "maps_category", "phone", "runner_up_addresses", "notes",
]
OUTCOMES = ["ready", "ready: catch-all lane", "held: already a lead", "held: large or group firm",
            "held: needs a ruling", "held: no sector", "no address", "duplicate row"]


class StepRefused(Exception):
    """A step will not run, because something it depends on is missing or a control failed."""


class Clients:
    """Builds the vendor clients on first use, from the keys in the env file. The tests and the demo pass
    offline stand-ins instead."""

    def __init__(self, settings, dataforseo=None, millionverifier=None, lemlist=None, web=None,
                 sleep=time.sleep, clock=time.time):
        self.settings = settings
        self._dfs, self._mv, self._lem, self.web = dataforseo, millionverifier, lemlist, web
        self.sleep, self.clock = sleep, clock

    def _env(self, name):
        return env_value(self.settings["run"]["env_file"], name)

    def dataforseo(self):
        if self._dfs is None:
            self._dfs = dfsmod.DataForSEO(self._env("DATAFORSEO_LOGIN"), self._env("DATAFORSEO_PASSWORD"),
                                          run_path(self.settings, "dfs"), sleep=self.sleep, clock=self.clock)
        return self._dfs

    def millionverifier(self):
        if self._mv is None:
            self._mv = mvmod.MillionVerifier(self._env("MILLIONVERIFIER_API_KEY"), sleep=self.sleep,
                                             clock=self.clock)
        return self._mv

    def lemlist(self):
        if self._lem is None and self._env("LEMLIST_API_KEY"):
            self._lem = lemmod.Lemlist(self._env("LEMLIST_API_KEY"), sleep=self.sleep)
        return self._lem


def name_rules(s):
    return NameRules(s["names"], extra_place_words=[s["market"]["country"], s["market"]["default_city"]])


def chooser(s):
    return Chooser(name_rules(s), s["choose"], s["sectors"])


def reviews(s):
    p = s["run"]["reviews_json"]
    r = load_json(p) if p and os.path.exists(p) else {}
    for k in ("match", "own_list", "exclude_addresses", "accepted_names", "sector", "display_name"):
        r.setdefault(k, {})
    return r


def P(s, *parts):
    return run_path(s, *parts)


# ====================================================================== prepare
def prepare(s, clients=None, log=print):
    """Read the list. Count rows and distinct firms. Match your own contact list. Apply hold-outs."""
    rules = name_rules(s)
    rows = read_csv(s["run"]["companies_csv"])
    if not rows or "company" not in rows[0]:
        raise StepRefused("the companies CSV needs a header row with a 'company' column")
    out, first_of = [], {}
    for i, r in enumerate(rows, 1):
        company = (r.get("company") or "").strip()
        norm = rules.normalised(company)
        rec = {"idx": i, "company": company, "city": (r.get("city") or "").strip(),
               "website_hint": (r.get("website") or "").strip(), "sector_hint": (r.get("sector") or "").strip(),
               "clean_name": rules.clean_name(company), "normalised": norm,
               "distinctive": [t for t, _ in rules.split_tokens(company)[0]],
               "duplicate_of": first_of.get(norm) if norm else None, "own": None, "own_close": [], "hold": ""}
        if norm and norm not in first_of:
            first_of[norm] = i
        if not company:
            rec["hold"] = "empty company name"
        out.append(rec)
    counts = {"rows": len(out), "distinct_firms": len(first_of),
              "duplicate_rows": sum(1 for o in out if o["duplicate_of"]),
              "empty_names": sum(1 for o in out if not o["company"])}
    log(f"rows {counts['rows']} | distinct firms {counts['distinct_firms']} | "
        f"duplicate rows {counts['duplicate_rows']} | empty names {counts['empty_names']}")

    # ---- your own contact list: exact normalised name only; close names go to a person
    review_lines = []
    own_path = s["run"]["own_contacts_csv"]
    if own_path:
        own = [o for o in read_csv(own_path) if (o.get("email") or "").strip()]
        by_norm = defaultdict(list)
        for o in own:
            by_norm[rules.normalised(o.get("company", ""))].append(o)
        # control: a company on the contact list must come back as its own closest name at 1.00,
        # and an invented name must find nothing exact
        probe = own[0]["company"] if own else ""
        best = max((rules.similarity(probe, o["company"]) for o in own), default=0)
        ctl = {"own list has rows": bool(own),
               "a listed company finds itself at 1.00": best == 1.0 and own[0] in by_norm.get(rules.normalised(probe), []),
               "an invented name finds no exact row": not by_norm.get(rules.normalised("Zxqv Nonexistent Trading"))}
        for k, v in ctl.items():
            log(f"  CONTROL {'PASS' if v else 'FAIL'}: {k}")
        if not all(ctl.values()):
            raise StepRefused("the own-list matcher failed a control")
        rv = reviews(s)
        for rec in out:
            if rec["duplicate_of"] or not rec["normalised"]:
                continue
            exact = by_norm.get(rec["normalised"], [])
            if exact:
                o = exact[0]
                rec["own"] = {"email": o["email"].strip(), "contact_person": (o.get("contact_person") or "").strip(),
                              "sector": (o.get("sector") or "").strip(), "listed_as": o.get("company", ""),
                              "strength": "exact name"}
                continue
            dist = rec["distinctive"]
            close = []
            for o in own:
                on = rules.normalised(o.get("company", ""))
                dom = o["email"].split("@")[-1].lower()
                word_hit = any(d in on.split() or d in dom for d in dist if len(d) >= 3)
                sim = rules.similarity(rec["company"], o.get("company", ""))
                if word_hit or sim >= 0.6:
                    close.append((sim, o.get("company", ""), o["email"].strip()))
            close = sorted(close, reverse=True)[:3]
            rec["own_close"] = [{"similarity": c[0], "listed_as": c[1], "email": c[2]} for c in close]
            accepted = rv["own_list"].get(str(rec["idx"]))
            if accepted:
                o = next((x for x in own if x["email"].strip().lower() == accepted["email"].lower()), None)
                if o is None:
                    raise StepRefused(f"review own_list row {rec['idx']} names an address not on the contact list")
                rec["own"] = {"email": o["email"].strip(), "contact_person": (o.get("contact_person") or "").strip(),
                              "sector": (o.get("sector") or "").strip(), "listed_as": o.get("company", ""),
                              "strength": accepted.get("strength", "probable"),
                              "ruling": accepted.get("reason", "")}
            elif close:
                review_lines.append(f"{rec['idx']:03d} {rec['company']!r}: " + " | ".join(
                    f"{c[1]!r} {c[2]} sim {c[0]}" for c in close))
        log(f"own list: {sum(1 for o in out if o['own'])} rows with an address, "
            f"{len(review_lines)} rows with close names for a person to read")
    write_text(P(s, "00-own-list-review.txt"), "\n".join(review_lines) + "\n")

    # ---- hold-outs before any paid lookup: large or group firms by your own brand list
    brands = [rules.normalised(b) or b.lower() for b in s["run"]["holdout_brands"]]
    for rec in out:
        host = crawlmod.host_of(rec["website_hint"])
        hit = next((b for b in brands if re.search(r"(?<![a-z0-9])" + re.escape(b) + r"(?![a-z0-9])", rec["normalised"])
                    or (host and b.replace(" ", "") in host.split("."))), None)
        if hit and not rec["hold"]:
            rec["hold"] = f"large or group firm: matches '{hit}' on your hold-out list"

    # ---- search keywords: the country goes in the location code, the city and country in the keyword
    city0, country = s["market"]["default_city"], s["market"]["country"]
    for rec in out:
        kws = []
        city = rec["city"] or city0
        if city:
            kws.append(("CITY", f"{rec['clean_name']} {city}"))
        if country:
            kws.append(("CTRY", f"{rec['clean_name']} {country}"))
        if not kws:
            kws.append(("NAME", rec["clean_name"]))
        rec["keywords"] = kws
        rec["needs_lookup"] = not (rec["own"] or rec["hold"] or rec["duplicate_of"])
    save_json(P(s, "00-inputs.json"), out)
    save_json(P(s, "00-counts.json"), counts)
    log(f"to look up: {sum(1 for o in out if o['needs_lookup'])}")
    return out


# ====================================================================== controls
def _control_eval(rules, items, name):
    titles = [it.get("title") for it in items]
    hits = [t for t in titles if rules.name_match(name, t)[0]]
    return hits, len(titles)


def controls(s, clients, log=print):
    """Balance before, then a known business and an invented one on both endpoints. lookup refuses to run
    until this passes."""
    c = s["controls"]
    if not s["market"]["location_code"]:
        raise StepRefused("set market.location_code: the DataForSEO location code of the COUNTRY")
    if not c["maps_positive_keyword"] or not c["maps_positive_name"]:
        raise StepRefused("set controls.maps_positive_keyword and maps_positive_name")
    dfs, rules = clients.dataforseo(), name_rules(s)
    bp = P(s, "dfs", "balance-before.json")
    if not os.path.exists(bp):
        save_json(bp, {"balance": dfs.balance(), "read_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    log(f"DataForSEO balance before: {load_json(bp)['balance']}")
    loc, lang = s["market"]["location_code"], s["market"]["language_code"]
    neg_kw = " ".join(x for x in (c["maps_negative_keyword"], s["market"]["default_city"]) if x)
    plan = [("CTRL-POS", c["maps_positive_keyword"]), ("CTRL-NEG", neg_kw)]
    posted = {}
    for kind in ("bi", "maps"):
        pp = P(s, "dfs", f"{kind}-controls-posted.json")
        if os.path.exists(pp):
            posted[kind] = load_json(pp)
            continue
        tasks = []
        for tag, kw in plan:
            t = {"keyword": kw, "location_code": loc, "language_code": lang, "tag": tag}
            if kind == "maps":
                t["depth"] = s["lookup"]["maps_depth"]
            tasks.append(t)
        posted[kind] = dfs.post_tasks(kind, tasks, "controls")
        save_json(pp, posted[kind])
        dfs.collect(kind, {p["id"]: p["tag"] for p in posted[kind] if p["status_code"] == dfsmod.POSTED_OK},
                    max_wait=s["lookup"]["max_wait_seconds"], log=log)
    res = {}
    for kind in ("bi", "maps"):
        for tag, name in (("CTRL-POS", c["maps_positive_name"]), ("CTRL-NEG", c["maps_negative_keyword"])):
            sc, msg, items = dfs.items_of(kind, tag)
            hits, n = _control_eval(rules, items, name)
            res[f"{kind}:{tag}"] = {"status": f"{sc} {msg}", "listings": n, "rule_matched": hits}
    out = {
        "maps_positive_pass": bool(res["maps:CTRL-POS"]["rule_matched"]),
        # the invented name must return listings (Google always guesses) and the rule must reject all of them
        "maps_negative_pass": res["maps:CTRL-NEG"]["listings"] > 0 and not res["maps:CTRL-NEG"]["rule_matched"],
        "bi_positive_pass": bool(res["bi:CTRL-POS"]["rule_matched"]),
        "bi_negative_pass": not res["bi:CTRL-NEG"]["rule_matched"],
        "detail": res,
    }
    if not out["bi_positive_pass"] and c["maps_second_positive_keyword"]:
        # a business shown as a map pack of branches answers "No Search Results" on Business Info by design,
        # so a failed positive gets a second single-panel positive before the endpoint is called down
        pp = P(s, "dfs", "bi-controls2-posted.json")
        if os.path.exists(pp):
            p2 = load_json(pp)
        else:
            p2 = dfs.post_tasks("bi", [{"keyword": c["maps_second_positive_keyword"], "location_code": loc,
                                        "language_code": lang, "tag": "CTRL-POS2"}], "controls2")
            save_json(pp, p2)
            dfs.collect("bi", {p["id"]: p["tag"] for p in p2 if p["status_code"] == dfsmod.POSTED_OK},
                        max_wait=s["lookup"]["max_wait_seconds"], log=log)
        sc, msg, items = dfs.items_of("bi", "CTRL-POS2")
        hits, n = _control_eval(rules, items, c["maps_second_positive_name"])
        out["detail"]["bi:CTRL-POS2"] = {"status": f"{sc} {msg}", "listings": n, "rule_matched": hits}
        out["bi_positive_pass"] = bool(hits)
    out["pass"] = all(out[k] for k in ("maps_positive_pass", "maps_negative_pass", "bi_positive_pass",
                                       "bi_negative_pass"))
    for k in ("maps_positive_pass", "maps_negative_pass", "bi_positive_pass", "bi_negative_pass"):
        log(f"  CONTROL {'PASS' if out[k] else 'FAIL'}: {k}")
    save_json(P(s, "01-controls.json"), out)
    if not out["pass"]:
        raise StepRefused("a DataForSEO control failed; lookup will not run")
    return out


# ====================================================================== lookup
def lookup(s, clients, log=print):
    """Business Info and Maps SERP for every company still without an address. Then one Business Info retry
    for each company whose answer was "No Search Results" (cheap, rarely worth much)."""
    ctl = load_json(P(s, "01-controls.json"), default={})
    if not ctl.get("pass"):
        raise StepRefused("run controls first; lookup will not pay for tasks until the controls pass")
    dfs = clients.dataforseo()
    inputs = load_json(P(s, "00-inputs.json"))
    look = [o for o in inputs if o["needs_lookup"]]
    loc, lang = s["market"]["location_code"], s["market"]["language_code"]
    base = [{"keyword": kw, "tag": f"C{o['idx']:03d}-{v}"} for o in look for v, kw in o["keywords"]]
    for kind in ("bi", "maps"):
        pp = P(s, "dfs", f"{kind}-batch-posted.json")
        posted = load_json(pp, default=[])
        done = {p["tag"] for p in posted}
        todo = [b for b in base if b["tag"] not in done]
        for start in range(0, len(todo), 100):
            chunk = []
            for b in todo[start:start + 100]:
                t = {"keyword": b["keyword"], "location_code": loc, "language_code": lang, "tag": b["tag"]}
                if kind == "maps":
                    t["depth"] = s["lookup"]["maps_depth"]
                chunk.append(t)
            posted += dfs.post_tasks(kind, chunk, f"batch-{start // 100 + 1}")
            save_json(pp, posted)
        log(f"{kind}: {len(posted)} tasks posted, cost {round(sum(p['cost'] for p in posted), 6)}")
        dfs.collect(kind, {p["id"]: p["tag"] for p in posted if p["status_code"] == dfsmod.POSTED_OK},
                    max_wait=s["lookup"]["max_wait_seconds"], log=log)
        log(f"{kind} status distribution: "
            f"{dict(Counter(dfs.items_of(kind, p['tag'])[0] for p in posted))}")
    if s["lookup"]["retry_no_results"]:
        pp = P(s, "dfs", "bi-retry-posted.json")
        posted = load_json(pp, default=[])
        done = {p["tag"] for p in posted}
        for o in look:
            if any(f"C{o['idx']:03d}-{v}-R" in done for v, _kw in o["keywords"]):
                continue
            for v, kw in o["keywords"]:
                tag = f"C{o['idx']:03d}-{v}"
                if dfs.items_of("bi", tag)[0] == dfsmod.NO_RESULTS:
                    posted += dfs.post_tasks("bi", [{"keyword": kw, "location_code": loc, "language_code": lang,
                                                     "tag": tag + "-R"}], tag + "-R")
                    save_json(pp, posted)
                    break  # one retry per company
        dfs.collect("bi", {p["id"]: p["tag"] for p in posted if p["status_code"] == dfsmod.POSTED_OK},
                    max_wait=s["lookup"]["max_wait_seconds"], log=log)
        log(f"Business Info retries: {len(posted)}")


# ====================================================================== match
KEEP = ("title", "category", "additional_categories", "url", "domain", "phone", "address", "cid", "place_id",
        "rating", "is_claimed", "rank_group", "type")


def _gather(dfs_dir, tags):
    out, status = {}, {}
    for kind, tag, label in tags:
        sc, msg, items = dfsmod.items_of(dfs_dir, kind, tag)
        status[label] = f"{sc} {msg}" + (f" ({len(items)} items)" if items else "")
        for pos, it in enumerate(items, 1):
            if kind == "maps" and it.get("type") not in (None, "maps_search"):
                continue
            key = str(it.get("cid") or it.get("place_id") or f"{it.get('title')}|{it.get('address')}")
            rec = out.setdefault(key, {k: it.get(k) for k in KEEP})
            for k in KEEP:
                if rec.get(k) in (None, "", []) and it.get(k) not in (None, "", []):
                    rec[k] = it.get(k)
            rec.setdefault("sources", []).append(f"{label}#{pos}" if kind == "maps" else label)
    return out, status


def _evaluate(rules, company, listings):
    rows = []
    for key, li in listings.items():
        ok, det = rules.name_match(company, li.get("title"))
        rows.append(dict(li, key=key, rule=ok, rule_detail=det, host=crawlmod.host_of(li.get("url"))))

    def order(li):
        bi = any(x.startswith("BI") for x in li["sources"])
        best_rank = min([int(x.split("#")[1]) for x in li["sources"] if "#" in x] or [99])
        return (not li["rule"], not bool(li["host"]), not bi, best_rank)
    rows.sort(key=order)
    matched = [li for li in rows if li["rule"]]
    hosts = {li["host"] for li in matched if li["host"]}
    outcome = "none" if not matched else ("ambiguous" if len(hosts) > 1 else "matched")
    return outcome, rows


def _strength(detail):
    hits = detail.get("hits", [])
    return "exact name" if hits and all(h.endswith("=exact") for h in hits) else "probable"


def match(s, clients=None, log=print):
    """The name rule on every listing. Writes the sheet a person reads, then applies their written review."""
    rules, dfs_dir = name_rules(s), P(s, "dfs")
    inputs = load_json(P(s, "00-inputs.json"))
    look = [o for o in inputs if o["needs_lookup"]]
    cands, sheet = [], []
    for o in look:
        tags = []
        for v, _kw in o["keywords"]:
            tag = f"C{o['idx']:03d}-{v}"
            tags += [("bi", tag, f"BI-{v}"), ("maps", tag, f"M-{v}")]
            if os.path.exists(dfsmod.result_path(dfs_dir, "bi", tag + "-R")):
                tags.append(("bi", tag + "-R", f"BI-{v}-retry"))
        lis, st = _gather(dfs_dir, tags)
        outcome, rows = _evaluate(rules, o["clean_name"], lis)
        cands.append({"idx": o["idx"], "company": o["company"], "status": st, "rule_outcome": outcome,
                      "listings": rows})
        sheet.append(f"\n=== {o['idx']:03d} {o['company']}  [searched as: {o['clean_name']}]  RULE: {outcome}")
        sheet.append("    " + " | ".join(f"{k}: {v}" for k, v in st.items()))
        shown = 0
        for li in rows:
            near = li["rule_detail"]["score"] > 0
            if not (li["rule"] or near) and shown >= 3:
                continue
            shown += 1
            sheet.append(f"    {'MATCH' if li['rule'] else ('near ' if near else '     ')} {li['title']!r} | "
                         f"cat {li['category']} | web {li['url'] or '-'} | tel {li['phone'] or '-'} | "
                         f"key {li['key']} | {li['rule_detail']}")
        if len(rows) > shown:
            sheet.append(f"    ... {len(rows) - shown} more listings with no distinctive word in the title")
    save_json(P(s, "02-candidates.json"), cands)
    write_text(P(s, "02-review-sheet.txt"), "\n".join(sheet) + "\n")
    log(f"rule outcome over {len(cands)} companies: {dict(Counter(c['rule_outcome'] for c in cands))}")

    ov = reviews(s)["match"]
    final = []
    for c in cands:
        rule_pick = next((li for li in c["listings"] if li["rule"]), None)
        o = ov.get(str(c["idx"]))
        decision = c["rule_outcome"]
        pick = rule_pick if decision == "matched" else None
        notes, ruled = [], False
        if o:
            decision, ruled = o["decision"], True
            pick = None
            if decision == "matched":
                pick = next((li for li in c["listings"] if li["key"] == str(o["key"])), None)
                if pick is None:
                    raise StepRefused(f"review match row {c['idx']} names a listing key that is not a candidate")
            notes.append(f"review: {o['reason']}")
            if decision != c["rule_outcome"] or (pick and rule_pick and pick["key"] != rule_pick["key"]):
                notes.append(f"(the rule said {c['rule_outcome']}; a person changed it)")
        rec = {"idx": c["idx"], "company": c["company"], "maps_match": decision, "rule_outcome": c["rule_outcome"],
               "ruled_by_person": ruled, "notes": notes}
        if pick:
            rec.update(title=pick["title"], website=pick["url"] or "", host=pick["host"], phone=pick["phone"] or "",
                       category=pick["category"] or "", key=pick["key"], sources=pick["sources"],
                       strength=_strength(pick["rule_detail"]))
        final.append(rec)
    save_json(P(s, "02-match.json"), final)
    log(f"after the written review: {dict(Counter(f['maps_match'] for f in final))}")
    return final


# ====================================================================== crawl
def _crawler(s, clients):
    c = s["crawl"]
    return crawlmod.Crawler(session=clients.web if clients else None, sleep=clients.sleep if clients else time.sleep,
                            max_pages=c["max_pages"], gap=c["gap_seconds"], timeout=c["timeout_seconds"],
                            skip_hosts=c["skip_hosts"], keep_example_domains=c["keep_example_domains"])


def crawl(s, clients, log=print):
    """Read each matched company's website. The extractor controls run first."""
    cr = _crawler(s, clients)
    ctl = crawlmod.offline_controls(cr)
    ctl.update(crawlmod.live_controls(cr, s["controls"]["crawl_site"], s["controls"]["crawl_site_email"]))
    save_json(P(s, "03-crawl-controls.json"), ctl)
    for k, v in ctl.items():
        if k.endswith("_pass"):
            log(f"  CONTROL {'PASS' if v else 'FAIL'}: {k}")
    if not all(v for k, v in ctl.items() if k.endswith("_pass")):
        raise StepRefused("an extractor control failed; a crawl result would not be reportable")
    inputs = {o["idx"]: o for o in load_json(P(s, "00-inputs.json"))}
    todo = [g for g in load_json(P(s, "02-match.json")) if g["maps_match"] == "matched" and g.get("website")]
    # a website given on the list itself is crawled too, for companies the maps lookup did not match
    matched = {g["idx"] for g in todo}
    for o in inputs.values():
        if o["needs_lookup"] and o["website_hint"] and o["idx"] not in matched:
            todo.append({"idx": o["idx"], "company": o["company"], "website": o["website_hint"], "from_list": True})
    log(f"websites to read: {len(todo)}")
    for g in todo:
        host = crawlmod.host_of(g["website"])
        path = P(s, "crawl", f"{g['idx']:03d}-{host}.json")
        if os.path.exists(path):
            continue
        if cr.is_skip_host(host):
            rec = {"reachable": False, "reason": "website is a social or directory page, not the company's own site",
                   "emails": {}, "excluded": {}, "pages": []}
        else:
            rec = cr.crawl_site(g["website"])
        rec.update(idx=g["idx"], company=g["company"], website=g["website"], host=host,
                   website_from_list=bool(g.get("from_list")))
        save_json(path, rec)
        log(f"  {g['idx']:03d} {host}: reachable={rec['reachable']} pages={len(rec['pages'])} "
            f"addresses={len(rec['emails'])}")


def _crawls(s):
    d, out = P(s, "crawl"), {}
    if os.path.isdir(d):
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".json"):
                r = load_json(os.path.join(d, fn))
                out[r["idx"]] = r
    return out


# ====================================================================== people (optional)
def people(s, clients, log=print):
    """Named people on each crawled website, written for the reviewer. Nothing here is used until a person
    copies a name into accepted_names in the review file."""
    lines, found = [], {}
    for idx, c in sorted(_crawls(s).items()):
        if not c.get("reachable"):
            continue
        r = find_names_on_site(c.get("base") or c["website"], c["company"], session=clients.web,
                               gap=s["crawl"]["gap_seconds"], sleep=clients.sleep)
        found[idx] = r
        save_json(P(s, "03b-people.json"), found)
        lines.append(f"{idx:03d} {c['company']}: {r['status']}")
        for nm, role, url, rank in r["names"][:6]:
            lines.append(f"    {nm} | {role} | {url} | rank {rank}")
    write_text(P(s, "03b-people-review.txt"), "\n".join(lines) + "\n")
    log(f"people: {sum(1 for r in found.values() if r['names'])} of {len(found)} sites show a named person")


# ====================================================================== addresses
def addresses(s, clients=None, log=print):
    """Every candidate address: your own list's address, plus every address the crawl kept."""
    inputs = load_json(P(s, "00-inputs.json"))
    crawls = _crawls(s)
    excl = {k.lower(): v for k, v in reviews(s)["exclude_addresses"].items()}
    recs, review = [], []
    for o in inputs:
        if o["own"]:
            recs.append({"idx": o["idx"], "email": o["own"]["email"].strip().lower(), "source": "own list",
                         "found_on": f"own contact list, listed as {o['own']['listed_as']!r}", "methods": [],
                         "name_candidate": "", "context": "", "domain_rel": "", "strength": o["own"]["strength"]})
        c = crawls.get(o["idx"])
        if not c:
            continue
        site = c.get("host", "")
        for e, info in sorted(c.get("emails", {}).items()):
            d0 = e.split("@")[1]
            d0 = d0[4:] if d0.startswith("www.") else d0
            rel = "same domain" if (d0 == site or d0.endswith("." + site) or site.endswith("." + d0)) else "other domain"
            recs.append({"idx": o["idx"], "email": e, "source": "company website", "found_on": ";".join(info["pages"][:3]),
                         "methods": info["methods"], "name_candidate": info.get("name_candidate", ""),
                         "context": info.get("context", ""), "domain_rel": rel})
            review.append(f"{o['idx']:03d} {o['company']} | site {site} | {e} | {rel} | methods {info['methods']} | "
                          f"name candidate {info.get('name_candidate')!r} | context {info.get('context', '')[:200]!r}")
    unknown = set(excl) - {r["email"] for r in recs}
    if unknown:
        raise StepRefused(f"the review excludes addresses no step found: {sorted(unknown)}")
    for r in recs:
        r["review_excluded"] = excl.get(r["email"], "")
    save_json(P(s, "04-addresses.json"), recs)
    write_text(P(s, "04-address-review.txt"), "\n".join(review) + "\n")
    log(f"candidate addresses: {dict(Counter(r['source'] for r in recs))} | "
        f"excluded by review: {sum(1 for r in recs if r['review_excluded'])}")
    return recs


# ====================================================================== lemlist
def lemlist(s, clients, log=print):
    """Already a lead? Checked live, by address and by business domain, before any address is paid for."""
    recs = [r for r in load_json(P(s, "04-addresses.json")) if not r["review_excluded"]]
    client, known = clients.lemlist(), s["controls"]["lemlist_known_lead"]
    if client is None or not known:
        why = "no LEMLIST_API_KEY in the env file" if client is None else "controls.lemlist_known_lead is not set"
        save_json(P(s, "05-lemlist.json"), {"skipped": why})
        log(f"lemlist check NOT RUN: {why}. Every result row will say so.")
        return None
    free = {d.lower() for d in s["choose"]["free_mail_domains"]}
    res, ctl = lemmod.check(client, [r["email"] for r in recs], known, P(s, "lemlist-exports"), free, log)
    save_json(P(s, "05-lemlist.json"), {"checked_at": time.strftime("%Y-%m-%d %H:%M:%S"), "controls": ctl,
                                        "addresses": res})
    log(f"already leads by address: {sum(1 for v in res.values() if v['lead'])} | "
        f"domain already in a campaign: {sum(1 for v in res.values() if v['domain_campaigns'])}")
    return res


def _lead_hits(s):
    j = load_json(P(s, "05-lemlist.json"), default={})
    return j.get("addresses", {}), j.get("skipped", "")


# ====================================================================== verify
def verify(s, clients, log=print):
    """MillionVerifier: credits before, one upload with both controls, an "unknown" re-checked once with
    the single call (controls first), credits after."""
    c = s["controls"]
    if not c["verify_known_good"]:
        raise StepRefused("set controls.verify_known_good: a live address you own")
    if not os.path.exists(P(s, "05-lemlist.json")):
        raise StepRefused("run lemlist first, so no credit is spent on an address that is already a lead")
    leads, _skipped = _lead_hits(s)
    recs = [r for r in load_json(P(s, "04-addresses.json")) if not r["review_excluded"]]
    blocked = {e for e, v in leads.items() if v["lead"] or v["domain_campaigns"]}
    emails = sorted({r["email"] for r in recs} - blocked)
    mv = clients.millionverifier()
    cp = P(s, "06-credits.json")
    credits = load_json(cp, default={})
    if "before" not in credits:
        credits["before"] = {"credits": mv.credits(), "read_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        save_json(cp, credits)
    log(f"MillionVerifier credits before: {credits['before']['credits']} | addresses to verify: {len(emails)}")
    res = {}
    if emails:
        res = mvmod.bulk_verify(mv, emails, c["verify_known_good"], c["verify_known_bad"], P(s, "06-verify-state.json"),
                                max_wait=s["verify"]["max_wait_seconds"], log=log)
        res = {e: {"result": r.get("result", "missing"), "free": r.get("free", ""), "role": r.get("role", "")}
               for e, r in res.items()}
        # an "unknown" is checked once more; the answer is kept, so a re-run does not pay for it again
        rp = P(s, "06-recheck.json")
        again = load_json(rp, default={})
        unknown = [e for e, r in res.items() if r["result"] == "unknown" and e not in again]
        if unknown:
            for e, r in mvmod.recheck(mv, unknown, c["verify_known_good"], c["verify_known_bad"], log).items():
                again[e] = {"result": r.get("result", "unknown")}
            save_json(rp, again)
        for e, r in again.items():
            if e in res and res[e]["result"] == "unknown":
                res[e]["first_result"] = "unknown"
                res[e]["result"] = r["result"]
    save_json(P(s, "06-verified.json"), res)
    credits["after"] = {"credits": mv.credits(), "read_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    save_json(cp, credits)
    log(f"verification results: {dict(Counter(r['result'] for r in res.values()))}")
    log(f"MillionVerifier credits after: {credits['after']['credits']}")
    return res


# ====================================================================== build
def _sources_searched(o, g, c, ready_cands):
    parts = []
    if o["own"]:
        return ("the own contact list address failed verification, and a company with an own-list address is "
                "not looked up anywhere else")
    if o["own_close"]:
        parts.append("own contact list (close names only, none accepted in the review)")
    else:
        parts.append("own contact list (no row with this name)")
    if not g or g["maps_match"] == "none":
        parts.append("maps listings (no listing matched the name)")
    elif g["maps_match"] == "ambiguous":
        parts.append("maps listings (more than one listing matched, with different websites; none used)")
    elif not g.get("website") and not o["website_hint"]:
        parts.append("maps listings (matched, but the listing has no website)")
    if c:
        if not c.get("reachable"):
            parts.append(f"company website ({c.get('reason', 'unreachable')})")
        elif not c.get("emails"):
            parts.append(f"company website (no address on the {len(c.get('pages', []))} pages read)")
        elif not ready_cands:
            parts.append("company website (every address found failed verification)")
    return "not found in: " + "; ".join(parts)


def build(s, clients=None, log=print):
    """One outcome per row, with a reason on every row that is not ready."""
    rules, ch, rv = name_rules(s), chooser(s), reviews(s)
    inputs = load_json(P(s, "00-inputs.json"))
    gm = {g["idx"]: g for g in load_json(P(s, "02-match.json"), default=[])}
    crawls = _crawls(s)
    recs = load_json(P(s, "04-addresses.json"))
    mv = load_json(P(s, "06-verified.json"))
    leads, lem_skipped = _lead_hits(s)
    names_ok = {k.lower(): v for k, v in rv["accepted_names"].items()}
    by_idx = defaultdict(list)
    for r in recs:
        by_idx[r["idx"]].append(r)
    first_row_out = {}
    rows = []
    for o in inputs:
        i = o["idx"]
        g, c = gm.get(i), crawls.get(i)
        display = rv["display_name"].get(str(i)) or rules.display_name(o["company"])
        row = {k: "" for k in RESULT_COLUMNS}
        row.update(row=i, company=o["company"])
        notes = list((g or {}).get("notes", []))
        if g:
            row.update(website=g.get("website", ""), maps_title=g.get("title", ""), maps_category=g.get("category", ""),
                       phone=g.get("phone", ""))
        if not row["website"] and o["website_hint"]:
            row["website"] = o["website_hint"]

        # ---- sector: a person's ruling, then the list, then the name, then the maps category
        sec_name = ch.sector_by_name(o["company"])
        sec_cat = ch.sector_by_category((g or {}).get("category", ""))
        ruled = rv["sector"].get(str(i))
        if ruled:
            sector, evidence = ruled["sector"], f"review: {ruled['reason']}"
        elif o["sector_hint"]:
            sector, evidence = o["sector_hint"], "given on the list"
        elif o["own"] and o["own"].get("sector"):
            sector, evidence = o["own"]["sector"], "own contact list"
        elif sec_name:
            sector, evidence = sec_name, "company name"
        elif sec_cat:
            sector, evidence = sec_cat, f"maps category {(g or {}).get('category')!r}"
        else:
            sector, evidence = "", "no evidence"
        if sec_name and sec_cat and sec_name != sec_cat and not ruled and not o["sector_hint"]:
            notes.append(f"sector: the name says {sec_name}, the maps category says {sec_cat}; the name decides")
        row.update(sector=sector, sector_evidence=evidence)

        if o["duplicate_of"]:
            row.update(outcome="duplicate row", reason=f"same firm as row {o['duplicate_of']}; one firm gets one "
                                                        f"outcome and at most one address")
            rows.append(row)
            continue
        if o["hold"]:
            row.update(outcome="held: large or group firm" if o["hold"].startswith("large") else "no address",
                       reason=o["hold"])
            rows.append(row)
            continue

        # ---- candidates with their verification result
        cands = []
        for r in by_idx.get(i, []):
            e = r["email"]
            if r["review_excluded"]:
                notes.append(f"{e} excluded by review: {r['review_excluded']}")
                continue
            if e in leads and (leads[e]["lead"] or leads[e]["domain_campaigns"]):
                continue
            m = mv.get(e, {})
            if r["source"] == "own list":
                person = o["own"]["contact_person"]
                tied, why = ch.tied(e, person)
                person = person if tied else ""
            else:
                acc = names_ok.get(e)
                person, why = (acc["person"], f"review: {acc['reason']}") if acc else ("", "")
                tied = bool(person)
            if tied:
                notes.append(f"named person for {e}: {why}")
            cands.append(dict(r, mv=m.get("result", "not verified"), person=person, cls=ch.mailbox_class(e, o["company"], tied),
                              free=ch.is_free(e, m), senior=bool(person) and ch.is_senior(r.get("context", "")),
                              demoted=ch.is_demoted(e)))
        for e, v in leads.items():
            if any(r["email"] == e for r in by_idx.get(i, [])) and (v["lead"] or v["domain_campaigns"]):
                where = (f"is a lead in campaign {v['campaign']}" if v["lead"]
                         else f"shares its domain with leads in campaigns {', '.join(v['domain_campaigns'])}")
                row.update(outcome="held: already a lead", reason=f"{e} {where}; held, never moved")
                break
        if row["outcome"]:
            row["notes"] = " | ".join(dict.fromkeys(notes))
            rows.append(row)
            continue
        best, ranked = ch.pick(cands)
        for x in cands:
            if x["mv"] not in ("ok", "catch_all", "unknown"):
                notes.append(f"{x['email']} not used: verification {x['mv']}")
        row["runner_up_addresses"] = ";".join(f"{x['email']}:{x['mv']}" for x in ranked[1:])
        if best is None:
            row.update(outcome="no address", reason=_sources_searched(o, g, c, ranked))
            row["notes"] = " | ".join(dict.fromkeys(notes))
            rows.append(row)
            continue
        if best["email"] in first_row_out and first_row_out[best["email"]] != i:
            notes.append(f"this address was also found for row {first_row_out[best['email']]}")
        first_row_out.setdefault(best["email"], i)
        strength = best.get("strength") if best["source"] == "own list" else (g or {}).get("strength", "exact name")
        if best["source"] == "company website" and c and c.get("website_from_list"):
            strength = "exact name"  # the list itself named this website
        greeting, grule = ch.greeting(best["person"], display)
        row.update(email=best["email"], verification=best["mv"], match_strength=strength,
                   address_source=best["source"], greeting=greeting, greeting_rule=grule,
                   named_person=best["person"], mailbox_class=best["cls"])
        own_ruled = best["source"] == "own list" and o["own"].get("ruling")
        maps_ruled = best["source"] == "company website" and (g or {}).get("ruled_by_person")
        if strength != "exact name" and not (own_ruled or maps_ruled):
            row.update(outcome="held: needs a ruling",
                       reason=f"match strength is {strength}: a person confirms the company before this address is used")
        elif s["sectors"] and not sector:
            row.update(outcome="held: no sector", reason="no sector from the list, the name or the maps category, "
                                                         "and no ruling; the sector decides the campaign")
        elif best["mv"] == "ok":
            row.update(outcome="ready", reason="")
        else:
            row.update(outcome="ready: catch-all lane",
                       reason=f"verification {best['mv']}: send from the catch-all campaign only")
        if lem_skipped and row["outcome"].startswith("ready"):
            notes.append(f"lemlist check not run ({lem_skipped})")
        row["notes"] = " | ".join(dict.fromkeys(notes))
        rows.append(row)

    # duplicate rows inherit nothing: they point at their first row, which carries the firm's one outcome
    write_csv(P(s, "07-result.csv"), rows, RESULT_COLUMNS)
    log(f"outcomes: {dict(Counter(r['outcome'] for r in rows))}")
    return rows


# ====================================================================== check
def check(s, clients=None, log=print):
    """Integrity of the result file, each check proved on a planted failure first."""
    path = P(s, "07-result.csv")
    rows = read_csv(path)
    inputs = load_json(P(s, "00-inputs.json"))
    excluded = {r["email"] for r in load_json(P(s, "04-addresses.json")) if r["review_excluded"]}

    with_address = {"ready", "ready: catch-all lane", "held: needs a ruling", "held: no sector"}
    msg = {"email": "an address is missing where the outcome needs one, or present where it must not be",
           "twice": "one address is used for two firms",
           "reason": "a row that is not ready has no reason",
           "leak": "an address a person excluded is used",
           "greeting": "a ready row has an empty greeting or one that starts in lower case"}

    def problems(rs):
        bad = []
        if not rs or list(rs[0].keys()) != RESULT_COLUMNS:
            bad.append("header is not the expected columns in order")
        if [int(r["row"]) for r in rs] != [o["idx"] for o in inputs]:
            bad.append("rows are not one per input row, in input order")
        out_of_set = sorted({r["outcome"] for r in rs} - set(OUTCOMES))
        if out_of_set:
            bad.append(f"outcomes outside the allowed set: {out_of_set}")
        if any(not r["outcome"].startswith("ready") and not r["reason"] for r in rs):
            bad.append(msg["reason"])
        if any((r["outcome"] in with_address) != bool(r["email"]) for r in rs):
            bad.append(msg["email"])
        mails = [r["email"] for r in rs if r["email"]]
        if len(mails) != len(set(mails)):
            bad.append(msg["twice"])
        if excluded & set(mails):
            bad.append(msg["leak"])
        if any(r["outcome"].startswith("ready") and (not r["greeting"].strip() or r["greeting"][:1].islower())
               for r in rs):
            bad.append(msg["greeting"])
        return bad

    # controls: each check must fire on a copy of the file with that one error planted in it
    ctl = {}
    if rows:
        p = [dict(r) for r in rows]
        p[0].update(outcome="ready", email="", reason="")
        ctl["missing address caught"] = msg["email"] in problems(p)
        p = [dict(r) for r in rows]
        p[0].update(outcome="held: no sector", reason="")
        ctl["missing reason caught"] = msg["reason"] in problems(p)
        p = [dict(r) for r in rows]
        p[0].update(outcome="ready", email="planted@example.org", greeting="northwind tools")
        ctl["lower-case greeting caught"] = msg["greeting"] in problems(p)
        if len(rows) > 1:
            p = [dict(r) for r in rows]
            for r in (p[0], p[-1]):
                r.update(outcome="ready", email="planted@example.org")
            ctl["one address on two firms caught"] = msg["twice"] in problems(p)
        if excluded:
            p = [dict(r) for r in rows]
            p[0].update(outcome="ready", email=sorted(excluded)[0])
            ctl["excluded address caught"] = msg["leak"] in problems(p)
    for k, v in ctl.items():
        log(f"  CONTROL {'PASS' if v else 'FAIL'}: {k}")
    control_ok = bool(ctl) and all(ctl.values())
    found = problems(rows)
    out = {"controls": ctl, "problems": found, "rows": len(rows),
           "outcomes": dict(Counter(r["outcome"] for r in rows))}
    save_json(P(s, "08-checks.json"), out)
    log("checks: " + ("all passed" if not found else "; ".join(found)))
    if not control_ok or found:
        raise StepRefused("the result file failed its checks")
    return out


# ====================================================================== summary
def summary(s, clients=None, log=print):
    """Every figure computed from the files on disk. Reads the DataForSEO balance after, once."""
    rows = read_csv(P(s, "07-result.csv"))
    counts = load_json(P(s, "00-counts.json"))
    lines = ["# Run summary", "", f"Rows: {counts['rows']}. Distinct firms: {counts['distinct_firms']}.", "",
             "## Outcomes", "", "| Outcome | Rows |", "|---|---|"]
    oc = Counter(r["outcome"] for r in rows)
    for k in OUTCOMES:
        lines.append(f"| {k} | {oc.get(k, 0)} |")
    lines.append(f"| total | {sum(oc.values())} |")
    lines += ["", "## Where each chosen address came from", "", "| Source | Rows |", "|---|---|"]
    for k, n in sorted(Counter(r["address_source"] for r in rows if r["email"]).items()):
        lines.append(f"| {k} | {n} |")
    lines += ["", "## Spend, read before and after", ""]
    bb = P(s, "dfs", "balance-before.json")
    if os.path.exists(bb):
        ba = P(s, "dfs", "balance-after.json")
        if not os.path.exists(ba) and clients is not None:
            save_json(ba, {"balance": clients.dataforseo().balance(), "read_at": time.strftime("%Y-%m-%d %H:%M:%S")})
        posted = []
        for fn in sorted(os.listdir(P(s, "dfs"))):
            if fn.endswith("-posted.json"):
                posted += load_json(P(s, "dfs", fn))
        task_cost = round(sum(p.get("cost", 0) for p in posted), 6)
        b0 = load_json(bb)["balance"]
        if os.path.exists(ba):
            b1 = load_json(ba)["balance"]
            lines.append(f"DataForSEO: balance before {b0}, after {b1}, difference {round(b0 - b1, 6)}; "
                         f"sum of task costs {task_cost} over {len(posted)} tasks.")
        else:
            lines.append(f"DataForSEO: balance before {b0}; balance after not read; sum of task costs {task_cost}.")
    cr = load_json(P(s, "06-credits.json"), default={})
    if cr:
        b0, b1 = cr.get("before", {}).get("credits"), cr.get("after", {}).get("credits")
        diff = (b0 - b1) if isinstance(b0, (int, float)) and isinstance(b1, (int, float)) else "n/a"
        lines.append(f"MillionVerifier: credits before {b0}, after {b1}, used {diff}.")
    lem = load_json(P(s, "05-lemlist.json"), default={})
    lines += ["", "## Checks", "",
              f"lemlist lead check: {'NOT RUN (' + lem['skipped'] + ')' if lem.get('skipped') else 'run, controls passed'}.",
              f"Result file checks: {'passed' if not load_json(P(s, '08-checks.json'), default={}).get('problems') else 'FAILED'}."]
    text = "\n".join(lines) + "\n"
    write_text(P(s, "09-summary.md"), text)
    log(text)
    return text


STEPS = [("prepare", prepare), ("controls", controls), ("lookup", lookup), ("match", match), ("crawl", crawl),
         ("people", people), ("addresses", addresses), ("lemlist", lemlist), ("verify", verify),
         ("build", build), ("check", check), ("summary", summary)]
