"""The three vendor clients, each run against an offline stand-in that answers at the HTTP layer."""
import os

from leadenrich import dataforseo as dfsmod
from leadenrich import lemlist as lemmod
from leadenrich import millionverifier as mvmod
from leadenrich.store import load_json
from leadenrich.offline import (Clock, FakeDataForSEO, FakeLemlist, FakeMillionVerifier, FakeResponse, Router)

from tests.base import OfflineTestCase

LISTING = {"title": "Northwind Tools", "url": "https://www.example.com", "cid": "1"}


class LiveCallGuardTest(OfflineTestCase):
    def test_a_real_request_fails_the_test(self):
        import requests
        with self.assertRaises(AssertionError):
            requests.get("https://example.com")


class DataForSEOTest(OfflineTestCase):
    def client(self, fake):
        clock = Clock()
        return dfsmod.DataForSEO("login", "password", os.path.join(self.tmp, "dfs"), session=Router(fake.handle),
                                 sleep=clock.sleep, clock=clock)

    def test_balance_falls_by_the_task_costs(self):
        fake = FakeDataForSEO({"northwind": [LISTING]}, balance=10.0, bi_cost=0.5)
        c = self.client(fake)
        b0 = c.balance()
        posted = c.post_tasks("bi", [{"keyword": "Northwind Tools", "tag": "T1"}], "t")
        self.assertEqual(round(b0 - c.balance(), 6), round(sum(p["cost"] for p in posted), 6))

    def test_post_collect_and_read(self):
        c = self.client(FakeDataForSEO({"northwind": [LISTING]}))
        posted = c.post_tasks("maps", [{"keyword": "Northwind Tools", "tag": "A"},
                                       {"keyword": "Nothing Here", "tag": "B"}], "t")
        self.assertEqual([p["status_code"] for p in posted], [dfsmod.POSTED_OK] * 2)
        got = c.collect("maps", {p["id"]: p["tag"] for p in posted}, log=lambda *a: None)
        self.assertEqual(len(got), 2)
        self.assertEqual(c.items_of("maps", "A")[0], dfsmod.DONE_WITH_ITEMS)
        self.assertEqual(c.items_of("maps", "B")[0], dfsmod.NO_RESULTS)
        self.assertEqual(c.items_of("maps", "C"), (None, "not collected", []))

    def test_collect_is_resumable_and_skips_what_is_on_disk(self):
        fake = FakeDataForSEO({"northwind": [LISTING]})
        c = self.client(fake)
        posted = c.post_tasks("bi", [{"keyword": "Northwind Tools", "tag": "A"}], "t")
        c.collect("bi", {p["id"]: p["tag"] for p in posted}, log=lambda *a: None)
        router = c.s
        before = len(router.calls)
        c.collect("bi", {p["id"]: p["tag"] for p in posted}, log=lambda *a: None)
        self.assertEqual(len(router.calls), before)  # nothing fetched again

    def test_a_queued_task_is_fetched_again_later(self):
        fake = FakeDataForSEO({"northwind": [LISTING]})
        c = self.client(fake)
        posted = c.post_tasks("bi", [{"keyword": "Northwind Tools", "tag": "A"}], "t")
        real = fake.handle
        state = {"n": 0}

        def queued_first(method, url, params, body):
            if "/task_get/" in url and state["n"] == 0:
                state["n"] += 1
                return FakeResponse(200, {"tasks": [{"id": posted[0]["id"], "status_code": 40602,
                                                     "status_message": "Task In Queue."}]})
            return real(method, url, params, body)
        c.s.handler = queued_first
        got = c.collect("bi", {p["id"]: p["tag"] for p in posted}, log=lambda *a: None)
        self.assertEqual(len(got), 1)
        self.assertEqual(c.items_of("bi", "A")[0], dfsmod.DONE_WITH_ITEMS)

    def test_more_than_100_tasks_is_refused(self):
        c = self.client(FakeDataForSEO({}))
        with self.assertRaises(ValueError):
            c.post_tasks("bi", [{"keyword": str(i)} for i in range(101)], "t")

    def test_http_error_and_empty_login(self):
        c = self.client(FakeDataForSEO({}))
        c.s.handler = lambda *a: FakeResponse(401, "no")
        with self.assertRaises(dfsmod.VendorError):
            c.balance()
        with self.assertRaises(dfsmod.VendorError):
            dfsmod.DataForSEO("", "", self.tmp, session=Router(lambda *a: None))


class MillionVerifierTest(OfflineTestCase):
    GOOD, BAD = "you@example.com", "nobody@example.invalid"

    def client(self, fake):
        clock = Clock()
        return mvmod.MillionVerifier("secret-key-value", session=Router(fake.handle), sleep=clock.sleep, clock=clock)

    def test_bulk_with_both_controls(self):
        fake = FakeMillionVerifier({"a@example.org": "ok", "b@example.org": "catch_all"}, known_good=self.GOOD,
                                   known_bad=self.BAD)
        mv = self.client(fake)
        state = os.path.join(self.tmp, "state.json")
        res = mvmod.bulk_verify(mv, ["A@example.org", "b@example.org"], self.GOOD, self.BAD, state, log=lambda *a: None)
        self.assertEqual({e: r["result"] for e, r in res.items()}, {"a@example.org": "ok", "b@example.org": "catch_all"})
        self.assertEqual(fake.files["1"], ["a@example.org", "b@example.org", self.GOOD, self.BAD])

    def test_a_failed_control_makes_the_upload_unreportable(self):
        fake = FakeMillionVerifier({"a@example.org": "ok", self.GOOD: "unknown"}, known_bad=self.BAD)
        with self.assertRaises(mvmod.ControlFailed):
            mvmod.bulk_verify(self.client(fake), ["a@example.org"], self.GOOD, self.BAD,
                              os.path.join(self.tmp, "s.json"), log=lambda *a: None)

    def test_a_resumed_run_checks_the_controls_it_uploaded_and_does_not_pay_again(self):
        fake = FakeMillionVerifier({"a@example.org": "ok"}, known_good=self.GOOD, known_bad=self.BAD)
        mv = self.client(fake)
        state = os.path.join(self.tmp, "s.json")
        mvmod.bulk_verify(mv, ["a@example.org"], self.GOOD, self.BAD, state, log=lambda *a: None)
        credits = fake.credits
        res = mvmod.bulk_verify(mv, ["a@example.org"], "other@example.com", self.BAD, state, log=lambda *a: None)
        self.assertEqual(fake.credits, credits)
        self.assertEqual(res["a@example.org"]["result"], "ok")
        self.assertEqual(load_json(state)["control_good"], self.GOOD)

    def test_a_control_already_in_the_list_is_refused(self):
        with self.assertRaises(ValueError):
            mvmod.bulk_verify(self.client(FakeMillionVerifier({})), [self.GOOD], self.GOOD, self.BAD,
                              os.path.join(self.tmp, "s.json"))

    def test_still_running_past_the_wait(self):
        fake = FakeMillionVerifier({}, known_good=self.GOOD, known_bad=self.BAD)
        real = fake.handle
        fake.handle = lambda m, u, p, b: (FakeResponse(200, {"status": "in_progress", "verified": 0, "unverified": 1})
                                          if u.endswith("/fileinfo") else real(m, u, p, b))
        with self.assertRaises(mvmod.StillRunning):
            mvmod.bulk_verify(self.client(fake), ["a@example.org"], self.GOOD, self.BAD,
                              os.path.join(self.tmp, "s.json"), max_wait=60, log=lambda *a: None)

    def test_recheck_runs_the_controls_first(self):
        fake = FakeMillionVerifier({"u@example.org": "unknown"}, single_results={"u@example.org": "ok"},
                                   known_good=self.GOOD, known_bad=self.BAD)
        mv = self.client(fake)
        res = mvmod.recheck(mv, ["u@example.org"], self.GOOD, self.BAD, log=lambda *a: None)
        self.assertEqual(res["u@example.org"]["result"], "ok")
        singles = [q["email"] for m, u, q in mv.s.calls if u.endswith("/api/v3/")]
        self.assertEqual(singles, [self.GOOD, self.BAD, "u@example.org"])

    def test_the_key_never_appears_in_an_error(self):
        mv = self.client(FakeMillionVerifier({}))
        mv.s.handler = lambda *a: FakeResponse(403, "error code: 1010")
        with self.assertRaises(mvmod.VendorError) as cm:
            mv.credits()
        self.assertNotIn("secret-key-value", str(cm.exception))


class LemlistTest(OfflineTestCase):
    def client(self, campaigns):
        return lemmod.Lemlist("key", session=Router(FakeLemlist(campaigns).handle), sleep=lambda s: None)

    def test_lead_lookup(self):
        c = self.client({"c1": ["lead@example.org"], "c2": ["lead@example.org"]})
        self.assertEqual(c.lead("lead@example.org"), (True, ["c1", "c2"]))
        self.assertEqual(c.lead("new@example.org"), (False, []))
        self.assertEqual(c.s.calls[0][2].get("version"), "v2")

    def test_a_flat_lead_record_is_read_too(self):
        c = lemmod.Lemlist("key", session=Router(lambda *a: FakeResponse(200, {"campaignId": "c9"})),
                           sleep=lambda s: None)
        self.assertEqual(c.lead("lead@example.org"), (True, ["c9"]))

    def test_campaigns_are_read_100_at_a_time(self):
        c = self.client({f"c{i}": [] for i in range(101)})
        self.assertEqual(len(c.campaigns()), 101)
        self.assertEqual([q["offset"] for m, u, q in c.s.calls], [0, 100])

    def test_check_by_address_and_by_domain(self):
        free = "gmail" + ".com"  # a free-mail domain, kept out of address form in the source
        c = self.client({"c1": ["lead@example.org", f"person@{free}"], "c2": ["x@example.net"]})
        res, ctl = lemmod.check(c, ["new@example.org", "fresh@example.com", f"other@{free}"], "x@example.net",
                                os.path.join(self.tmp, "exports"), {free}, log=lambda *a: None)
        self.assertTrue(all(ctl.values()))
        self.assertEqual(res["new@example.org"]["domain_campaigns"], ["c1"])   # same business domain as a lead
        self.assertEqual(res["fresh@example.com"], {"lead": False, "campaign": "", "domain_campaigns": []})
        self.assertEqual(res[f"other@{free}"]["domain_campaigns"], [])         # free mail matches by address only
        self.assertTrue(os.path.exists(os.path.join(self.tmp, "exports", "c1.csv")))

    def test_a_known_lead_that_is_not_found_stops_the_check(self):
        c = self.client({"c1": ["lead@example.org"]})
        with self.assertRaises(lemmod.ControlFailed):
            lemmod.check(c, ["a@example.org"], "missing@example.org", os.path.join(self.tmp, "e"), set(),
                         log=lambda *a: None)

    def test_backs_off_on_429_and_never_writes(self):
        fake = FakeLemlist({"c1": ["lead@example.org"]})
        calls = {"n": 0}

        def busy_once(method, url, params, body):
            calls["n"] += 1
            if calls["n"] == 1:
                return FakeResponse(429, "slow down", headers={"Retry-After": "0"})
            return fake.handle(method, url, params, body)
        waits = []
        c = lemmod.Lemlist("key", session=Router(busy_once), sleep=waits.append)
        self.assertEqual(c.lead("lead@example.org"), (True, ["c1"]))
        self.assertEqual(waits, [1])
        with self.assertRaises(AssertionError):
            fake.handle("POST", "https://api.lemlist.com/api/campaigns/c1/leads/a@example.org", {}, {})
