"""DataForSEO client for the two maps sources: Google Business Info (the profile panel) and the Google Maps
SERP (the listings). Both are queued endpoints: post the tasks, then collect them when they are ready.

Every raw response is written to disk the moment it arrives, so a re-run skips what is already there and
pays only for what is missing. The login and password are passed in by the caller and never printed.
"""
import os
import time

import requests

from .store import load_json, save_json

BASE = "https://api.dataforseo.com/v3"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/128.0.0.0 Safari/537.36")
EP = {
    "bi": {"post": "/business_data/google/my_business_info/task_post",
           "ready": "/business_data/google/my_business_info/tasks_ready",
           "get": "/business_data/google/my_business_info/task_get/{}"},
    "maps": {"post": "/serp/google/maps/task_post",
             "ready": "/serp/google/maps/tasks_ready",
             "get": "/serp/google/maps/task_get/advanced/{}"},
}
POSTED_OK = 20100       # task accepted
DONE_WITH_ITEMS = 20000
NO_RESULTS = 40102      # on Business Info this does NOT mean the company is absent (see docs/method.md)
PENDING = (40601, 40602)  # still queued: fetch again later


class VendorError(Exception):
    pass


class DataForSEO:
    def __init__(self, login, password, out_dir, session=None, sleep=time.sleep, clock=time.time,
                 poll_seconds=15):
        if not login or not password:
            raise VendorError("DataForSEO login or password is empty in the env file")
        self.s = session or requests.Session()
        self.s.auth = (login, password)
        self.s.headers["User-Agent"] = UA
        self.out_dir = out_dir
        self.sleep = sleep
        self.clock = clock
        self.poll_seconds = poll_seconds

    def _get(self, path):
        r = self.s.get(BASE + path, timeout=120)
        if r.status_code != 200:
            raise VendorError(f"DataForSEO GET {path} answered HTTP {r.status_code}")
        return r.json()

    def _post(self, path, payload):
        r = self.s.post(BASE + path, json=payload, timeout=120)
        if r.status_code != 200:
            raise VendorError(f"DataForSEO POST {path} answered HTTP {r.status_code}")
        return r.json()

    def balance(self):
        """Account balance in USD. Read before and after every run; the difference is the run's cost."""
        j = self._get("/appendix/user_data")
        return j["tasks"][0]["result"][0]["money"]["balance"]

    def post_tasks(self, kind, tasks, label):
        """POST up to 100 tasks in one call. Saves the raw response. -> [{id, tag, status_code, cost, keyword}]"""
        if len(tasks) > 100:
            raise ValueError("DataForSEO takes at most 100 tasks per POST")
        j = self._post(EP[kind]["post"], tasks)
        save_json(os.path.join(self.out_dir, f"{kind}-post-{label}.json"), j)
        out = []
        for t in j["tasks"]:
            data = t.get("data") or {}
            out.append({"id": t["id"], "tag": data.get("tag"), "status_code": t["status_code"],
                        "status_message": t["status_message"], "cost": t.get("cost", 0),
                        "keyword": data.get("keyword")})
        return out

    def result_path(self, kind, tag):
        return result_path(self.out_dir, kind, tag)

    def collect(self, kind, id_tag, max_wait=540, log=print):
        """Collect finished tasks. Each task_get response is saved the moment it arrives. Resumable:
        a task already on disk with a final status is skipped. Every fourth poll fetches every
        outstanding id directly, because tasks_ready can lag behind."""
        got = {}
        for id_, tag in id_tag.items():
            p = self.result_path(kind, tag)
            if os.path.exists(p):
                t = load_json(p)["tasks"][0]
                if t["id"] == id_ and t["status_code"] not in PENDING:
                    got[id_] = tag
        t0, cycle = self.clock(), 0
        while len(got) < len(id_tag) and self.clock() - t0 < max_wait:
            cycle += 1
            r = self._get(EP[kind]["ready"])
            ready = {x["id"] for tk in r["tasks"] for x in (tk.get("result") or [])
                     if x.get("id") in id_tag and x["id"] not in got}
            if cycle % 4 == 0:
                ready |= {i for i in id_tag if i not in got}
            for id_ in sorted(ready):
                g = self._get(EP[kind]["get"].format(id_))
                if g["tasks"][0]["status_code"] in PENDING:
                    continue
                save_json(self.result_path(kind, id_tag[id_]), g)
                got[id_] = id_tag[id_]
            log(f"  {kind} collected {len(got)} of {len(id_tag)}")
            if len(got) < len(id_tag):
                self.sleep(self.poll_seconds)
        return got

    def items_of(self, kind, tag):
        return items_of(self.out_dir, kind, tag)


def result_path(out_dir, kind, tag):
    return os.path.join(out_dir, kind, f"{tag}.json")


def items_of(out_dir, kind, tag):
    """(status_code, status_message, items) for one saved task. Reads disk only."""
    p = result_path(out_dir, kind, tag)
    if not os.path.exists(p):
        return None, "not collected", []
    t = load_json(p)["tasks"][0]
    items = [it for rr in (t.get("result") or []) for it in (rr.get("items") or [])]
    return t["status_code"], t["status_message"], items
