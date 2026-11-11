"""MillionVerifier client: credits, bulk verification and the single-address check.

The two controls ride inside the same paid upload: a known-good address you own must come back "ok" and a
known-bad address must come back "invalid". If either does not, nothing from that upload is reported.

The API key travels as a query parameter, so error messages here never include the URL. MillionVerifier
sits behind Cloudflare, which refuses a script User-Agent; every call sends a browser one.
"""
import csv
import io
import json
import os
import time

import requests

BULK = "https://bulkapi.millionverifier.com/bulkapi/v2"
SINGLE = "https://api.millionverifier.com/api/v3/"
CREDITS = "https://api.millionverifier.com/api/v3/credits"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/128.0 Safari/537.36"}
RESULTS = ("ok", "catch_all", "unknown", "invalid", "disposable")


class VendorError(Exception):
    pass


class ControlFailed(Exception):
    pass


class StillRunning(Exception):
    pass


class MillionVerifier:
    def __init__(self, key, session=None, sleep=time.sleep, clock=time.time, poll_seconds=15):
        if not key:
            raise VendorError("MILLIONVERIFIER_API_KEY is empty in the env file")
        self.key = key
        self.s = session or requests.Session()
        self.sleep = sleep
        self.clock = clock
        self.poll_seconds = poll_seconds

    def _call(self, method, url, what, **kw):
        try:
            r = self.s.request(method, url, headers=UA, timeout=120, **kw)
        except requests.RequestException as e:
            raise VendorError(f"MillionVerifier {what}: {type(e).__name__}") from None
        if r.status_code != 200:
            raise VendorError(f"MillionVerifier {what} answered HTTP {r.status_code}")
        return r

    def credits(self):
        """Credits left. Reading it uses no credit."""
        j = self._call("GET", CREDITS, "credits", params={"api": self.key}).json()
        return j.get("credits")

    def upload(self, emails):
        payload = ("\n".join(emails) + "\n").encode()
        j = self._call("POST", f"{BULK}/upload", "upload", params={"key": self.key},
                       files={"file_contents": ("upload.txt", payload, "text/plain")}).json()
        if "file_id" not in j:
            raise VendorError("MillionVerifier upload returned no file_id (credits or key)")
        return j["file_id"]

    def fileinfo(self, file_id):
        return self._call("GET", f"{BULK}/fileinfo", "fileinfo", params={"key": self.key, "file_id": file_id}).json()

    def download(self, file_id):
        r = self._call("GET", f"{BULK}/download", "download",
                       params={"key": self.key, "file_id": file_id, "filter": "all"})
        text = r.content.decode("utf-8-sig", errors="replace")
        return {x["email"].strip().lower(): x for x in csv.DictReader(io.StringIO(text))}

    def single(self, email):
        return self._call("GET", SINGLE, "single check", params={"api": self.key, "email": email}).json()


def bulk_verify(mv, emails, good, bad, state_path, max_wait=540, log=print):
    """Upload emails plus both controls, wait for "finished", download, check the controls.
    A re-run with the same state file polls the same upload again and costs nothing.
    -> {email: {result, quality, free, role}}"""
    emails = sorted({e.strip().lower() for e in emails if e.strip()})
    good, bad = good.lower(), bad.lower()
    if not good or not bad:
        raise ValueError("both controls are needed: set verify_known_good and verify_known_bad")
    if good in emails or bad in emails:
        raise ValueError("a control address is already in the list to verify")
    state = {}
    if os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
    if "file_id" in state:
        # a resumed run checks the controls that were uploaded, not the ones in today's settings
        good, bad = state["control_good"], state["control_bad"]
    else:
        fid = mv.upload(emails + [good, bad])
        state = {"file_id": fid, "control_good": good, "control_bad": bad, "addresses": len(emails)}
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(state, f)
    fid = state["file_id"]
    t0 = mv.clock()
    while True:
        j = mv.fileinfo(fid)
        st = j.get("status")
        log(f"  status={st} verified={j.get('verified')} unverified={j.get('unverified')}")
        if st == "finished":
            break
        if st in ("error", "canceled"):
            raise VendorError(f"MillionVerifier file status {st}")
        if mv.clock() - t0 > max_wait:
            raise StillRunning(f"still running after {max_wait}s; run the step again to keep polling")
        mv.sleep(mv.poll_seconds)
    res = mv.download(fid)
    got_good = res.get(good, {}).get("result")
    got_bad = res.get(bad, {}).get("result")
    log(f"  CONTROL known-good -> {got_good} (want ok) | known-bad -> {got_bad} (want invalid)")
    if got_good != "ok" or got_bad != "invalid":
        raise ControlFailed("a control did not behave; this upload's results are not reportable")
    return {e: res[e] for e in emails if e in res}


def recheck(mv, emails, good, bad, log=print):
    """Check each address once more with the single-address call. The same two controls run first."""
    g, b = mv.single(good).get("result"), mv.single(bad).get("result")
    log(f"  CONTROL single known-good -> {g} (want ok) | known-bad -> {b} (want invalid)")
    if g != "ok" or b != "invalid":
        raise ControlFailed("a single-check control did not behave; no re-check is reportable")
    return {e: mv.single(e) for e in emails}
