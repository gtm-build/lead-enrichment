"""lemlist, read only: is this address, or this business domain, already a lead in ANY campaign?

Checked live, never from a saved index, because campaigns built earlier the same day are missing from
any index saved that morning. A company already in a campaign is HELD, never moved: moving a lead between
campaigns loses its activity history, and lemlist refuses to add a lead that sits in another campaign.

This module has no write call. Loading leads into a campaign is left to you (see docs/method.md, steps 10
and 11): every load and launch needs a person's yes for that exact set.
"""
import csv
import io
import os
import time
from urllib.parse import quote

import requests

API = "https://api.lemlist.com/api"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/128.0 Safari/537.36"}


class VendorError(Exception):
    pass


class ControlFailed(Exception):
    pass


class Lemlist:
    def __init__(self, key, session=None, sleep=time.sleep):
        if not key:
            raise VendorError("LEMLIST_API_KEY is empty in the env file")
        self.auth = ("", key)
        self.s = session or requests.Session()
        self.sleep = sleep

    def raw(self, method, path, **kw):
        """One call with a back-off on HTTP 429. Only GET is used in this module."""
        for attempt in range(6):
            try:
                r = self.s.request(method, API + path, auth=self.auth, headers=UA, timeout=60, **kw)
            except requests.exceptions.ConnectionError:
                self.sleep(4 * (attempt + 1))
                continue
            if r.status_code == 429:
                self.sleep(int(r.headers.get("Retry-After", "2")) + 1 + attempt)
                continue
            return r
        raise VendorError("lemlist unreachable after 6 attempts")

    def lead(self, email):
        """-> (True, [campaign ids]) when the address is a lead, (False, []) when lemlist answers 404.
        Reads both answer shapes: a list of lead records each with a "campaign" object (the documented
        version=v2 shape), or one flat record with a "campaignId"."""
        r = self.raw("GET", "/leads/" + quote(email, safe="@"), params={"version": "v2"})
        if r.status_code == 404:
            return False, []
        if r.status_code != 200:
            raise VendorError(f"lemlist GET /leads answered HTTP {r.status_code}")
        j = r.json()
        ids = []
        for rec in (j if isinstance(j, list) else [j]):
            if not isinstance(rec, dict):
                continue
            cid = (rec.get("campaign") or {}).get("id") if isinstance(rec.get("campaign"), dict) else None
            cid = cid or rec.get("campaignId")
            if cid and cid not in ids:
                ids.append(cid)
        return True, ids

    def campaigns(self):
        """Every campaign, 100 per page (the documented maximum)."""
        out = []
        for page in range(1000):
            r = self.raw("GET", "/campaigns", params={"limit": 100, "offset": 100 * page, "version": "v2"})
            if r.status_code != 200:
                raise VendorError(f"lemlist GET /campaigns answered HTTP {r.status_code}")
            c = r.json()
            batch = c.get("campaigns", []) if isinstance(c, dict) else c
            out += batch
            if len(batch) < 100:
                break
        return out

    def export_leads(self, campaign_id):
        """One campaign's leads as CSV, every state."""
        r = self.raw("GET", f"/v2/campaigns/{campaign_id}/export/leads", params={"state": "all"})
        if r.status_code != 200:
            return None
        return r.text


def domain_index(client, save_dir, free_domains, log=print):
    """Export every campaign's leads (each export saved as it returns) and index every business domain.
    Free-mail domains are not indexed: they can only match by full address."""
    os.makedirs(save_dir, exist_ok=True)
    by_email, by_domain, failed = {}, {}, []
    for c in client.campaigns():
        cid, name = c.get("_id"), c.get("name", "")
        text = client.export_leads(cid)
        if text is None:
            failed.append(cid)
            log(f"  EXPORT FAILED for campaign {cid}")
            continue
        with open(os.path.join(save_dir, f"{cid}.csv"), "w", encoding="utf-8", newline="") as f:
            f.write(text)
        for row in csv.DictReader(io.StringIO(text)):
            em = (row.get("email") or "").strip().lower()
            if "@" not in em:
                continue
            by_email.setdefault(em, set()).add(cid)
            dom = em.split("@")[-1]
            if dom not in free_domains:
                by_domain.setdefault(dom, set()).add(cid)
    return ({k: sorted(v) for k, v in by_email.items()}, {k: sorted(v) for k, v in by_domain.items()}, failed)


def check(client, emails, known_lead, save_dir, free_domains, log=print):
    """Check every address by address AND by business domain. The known lead must be found both ways
    and an invented address must not be, or nothing here is reportable."""
    invented = "nobody-zq9x7@example.invalid"
    is_lead, _cid = client.lead(known_lead)
    not_lead, _ = client.lead(invented)
    by_email, by_domain, failed = domain_index(client, save_dir, free_domains, log)
    ctl = {
        "known lead found by address": is_lead,
        "invented address not found": not not_lead,
        "known lead's domain found in exports": known_lead.split("@")[-1].lower() in by_domain
                                                 or known_lead.split("@")[-1].lower() in free_domains,
        "every campaign export answered": not failed,
    }
    for k, v in ctl.items():
        log(f"  CONTROL {'PASS' if v else 'FAIL'}: {k}")
    if not all(ctl.values()):
        raise ControlFailed("a lemlist control failed; the lead check is not usable")
    out = {}
    for e in sorted({e.strip().lower() for e in emails if e.strip()}):
        hit, cids = client.lead(e)
        dom = e.split("@")[-1]
        out[e] = {"lead": hit, "campaign": ", ".join(cids),
                  "domain_campaigns": [] if dom in free_domains else by_domain.get(dom, [])}
    return out, ctl
