"""The whole run on the invented sample, with every vendor answered offline."""
import os

from leadenrich import pipeline as pl
from leadenrich.config import load_settings
from leadenrich.offline import demo_clients, demo_world
from leadenrich.store import load_json, read_csv, save_json, write_csv

from tests.base import OfflineTestCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "sample", "demo-settings.toml")
QUIET = lambda *a, **k: None  # noqa: E731

EXPECTED = {
    1: ("ready", "petra.quill@example.com", "Petra"),
    2: ("ready: catch-all lane", "accounts@example.org", "Harbor Lane Accounting"),
    3: ("ready", "hello@example.net", "Blue Fern Realty"),
    4: ("no address", "", ""),
    5: ("duplicate row", "", ""),
    6: ("no address", "", ""),
    7: ("held: already a lead", "", ""),
    8: ("held: large or group firm", "", ""),
    9: ("held: needs a ruling", "frontdesk@example.org", "Lakeside Dental Studio"),
}


class PipelineTest(OfflineTestCase):
    def settings(self):
        s = load_settings(DEMO)
        s["run"]["folder"] = os.path.join(self.tmp, "run")
        return s

    def run_all(self, s, clients, skip=()):
        for name, fn in pl.STEPS:
            if name not in skip:
                fn(s, clients, log=QUIET)
        return {int(r["row"]): r for r in read_csv(os.path.join(s["run"]["folder"], "07-result.csv"))}

    def test_whole_run_gives_one_outcome_per_row(self):
        s = self.settings()
        rows = self.run_all(s, demo_clients(s))
        self.assertEqual(sorted(rows), list(range(1, 10)))
        for i, (outcome, email, greeting) in EXPECTED.items():
            self.assertEqual((rows[i]["outcome"], rows[i]["email"], rows[i]["greeting"]), (outcome, email, greeting), i)
        for r in rows.values():
            if not r["outcome"].startswith("ready"):
                self.assertTrue(r["reason"], r["row"])

    def test_reasons_name_what_was_searched(self):
        s = self.settings()
        rows = self.run_all(s, demo_clients(s))
        self.assertIn("maps listings (matched, but the listing has no website)", rows[4]["reason"])
        self.assertIn("close names only", rows[6]["reason"])
        self.assertIn("maps listings (no listing matched the name)", rows[6]["reason"])
        self.assertIn("is a lead in campaign cmp-demo-1", rows[7]["reason"])
        self.assertIn("same firm as row 1", rows[5]["reason"])
        self.assertIn("studio@example.test excluded by review", rows[3]["notes"])

    def test_spend_is_read_before_and_after(self):
        s = self.settings()
        self.run_all(s, demo_clients(s))
        folder = s["run"]["folder"]
        with open(os.path.join(folder, "09-summary.md"), encoding="utf-8") as f:
            text = f.read()
        b0 = load_json(os.path.join(folder, "dfs", "balance-before.json"))["balance"]
        b1 = load_json(os.path.join(folder, "dfs", "balance-after.json"))["balance"]
        cost = 0.0
        for fn in os.listdir(os.path.join(folder, "dfs")):
            if fn.endswith("-posted.json"):
                cost += sum(p["cost"] for p in load_json(os.path.join(folder, "dfs", fn)))
        self.assertAlmostEqual(b0 - b1, cost, places=6)
        cr = load_json(os.path.join(folder, "06-credits.json"))
        self.assertGreater(cr["before"]["credits"], cr["after"]["credits"])
        self.assertIn("MillionVerifier: credits before", text)

    def test_a_rerun_pays_for_nothing_new(self):
        s = self.settings()
        world = demo_world(s)
        self.run_all(s, demo_clients(s, world))
        balance, credits, uploads = world["dataforseo"].balance, world["millionverifier"].credits, len(world["millionverifier"].files)
        for name in ("controls", "lookup", "verify"):
            dict(pl.STEPS)[name](s, demo_clients(s, world), log=QUIET)
        self.assertEqual(world["dataforseo"].balance, balance)
        self.assertEqual(len(world["millionverifier"].files), uploads)
        self.assertEqual(world["millionverifier"].credits, credits)

    def test_lookup_refuses_before_its_controls_pass(self):
        s = self.settings()
        c = demo_clients(s)
        pl.prepare(s, c, log=QUIET)
        with self.assertRaises(pl.StepRefused):
            pl.lookup(s, c, log=QUIET)

    def test_a_failed_control_stops_the_paid_lookup(self):
        s = self.settings()
        world = demo_world(s)
        world["dataforseo"].listings["zxqv nonexistent trading"] = [{"title": "Zxqv Nonexistent Trading", "cid": "z"}]
        c = demo_clients(s, world)
        pl.prepare(s, c, log=QUIET)
        with self.assertRaises(pl.StepRefused):
            pl.controls(s, c, log=QUIET)
        posted = world["dataforseo"].n
        with self.assertRaises(pl.StepRefused):
            pl.lookup(s, c, log=QUIET)
        self.assertEqual(world["dataforseo"].n, posted)

    def test_controls_need_a_location_code(self):
        s = self.settings()
        s["market"]["location_code"] = 0
        with self.assertRaises(pl.StepRefused):
            pl.controls(s, demo_clients(s), log=QUIET)

    def test_verify_refuses_before_the_lead_check(self):
        s = self.settings()
        c = demo_clients(s)
        for name in ("prepare", "controls", "lookup", "match", "crawl", "addresses"):
            dict(pl.STEPS)[name](s, c, log=QUIET)
        with self.assertRaises(pl.StepRefused):
            pl.verify(s, c, log=QUIET)

    def test_without_lemlist_every_ready_row_says_the_check_did_not_run(self):
        s = self.settings()
        s["controls"]["lemlist_known_lead"] = ""
        rows = self.run_all(s, demo_clients(s))
        self.assertEqual(rows[7]["outcome"], "ready")  # the address that is a lead now goes through
        for r in rows.values():
            if r["outcome"].startswith("ready"):
                self.assertIn("lemlist check not run", r["notes"])

    def test_a_row_with_no_sector_is_held(self):
        s = self.settings()
        path = os.path.join(self.tmp, "companies.csv")
        rows = read_csv(s["run"]["companies_csv"])
        rows[0]["sector"] = ""
        write_csv(path, rows, ["company", "city", "website", "sector"])
        s["run"]["companies_csv"] = path
        out = self.run_all(s, demo_clients(s))
        self.assertEqual(out[1]["outcome"], "held: no sector")
        self.assertTrue(out[1]["reason"])

    def test_a_persons_ruling_releases_a_probable_match(self):
        s = self.settings()
        rv = load_json(s["run"]["reviews_json"])
        rv["match"] = {"9": {"decision": "matched", "key": "lakesyde-dental-studio",
                             "reason": "the listing's site names the same practice"}}
        path = os.path.join(self.tmp, "reviews.json")
        save_json(path, rv)
        s["run"]["reviews_json"] = path
        out = self.run_all(s, demo_clients(s))
        self.assertEqual(out[9]["outcome"], "ready")
        self.assertIn("review: the listing's site names the same practice", out[9]["notes"])

    def test_check_catches_a_corrupted_result_file(self):
        s = self.settings()
        self.run_all(s, demo_clients(s))
        path = os.path.join(s["run"]["folder"], "07-result.csv")
        rows = read_csv(path)
        rows[3]["outcome"], rows[3]["reason"] = "held: no sector", ""
        write_csv(path, rows, pl.RESULT_COLUMNS)
        with self.assertRaises(pl.StepRefused):
            pl.check(s, None, log=QUIET)
