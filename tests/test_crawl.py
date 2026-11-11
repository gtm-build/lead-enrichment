import unittest

from leadenrich.crawl import (PLACEHOLDER_EXACT, Crawler, cf_decode, cf_encode, extract, host_of, live_controls,
                              offline_controls)
from leadenrich.offline import FakeWeb, Router

from tests.base import OfflineTestCase


def crawler(pages, **kw):
    return Crawler(session=Router(FakeWeb(pages).handle), sleep=lambda s: None, **kw)


class ExtractTest(unittest.TestCase):
    def test_mailto_text_and_deobfuscated(self):
        html = ('<a href="mailto:SALES@example.org?subject=hi">write</a>'
                '<p>Office: office@example.org</p><p>Accounts: accounts (at) example (dot) org</p>')
        found = extract(html)
        self.assertEqual(sorted(found), ["accounts@example.org", "office@example.org", "sales@example.org"])
        self.assertIn("mailto", found["sales@example.org"]["methods"])
        self.assertIn("deobfuscated", found["accounts@example.org"]["methods"])

    def test_cloudflare_round_trip(self):
        self.assertEqual(cf_decode(cf_encode("cf@example.org")), "cf@example.org")
        found = extract('<span data-cfemail="' + cf_encode("hidden@example.org") + '">[email protected]</span>')
        self.assertIn("hidden@example.org", found)

    def test_form_placeholder_is_never_an_address(self):
        found = extract('<input type="email" placeholder="e.g. form@example.net"><p>real@example.org</p>')
        self.assertEqual(sorted(found), ["real@example.org"])

    def test_a_name_next_to_the_address_is_a_candidate(self):
        found = extract('<div><h4>Owen Marsh</h4><p>Partner</p><a href="mailto:owen@example.org">Email</a></div>')
        self.assertEqual(found["owen@example.org"]["name_candidate"], "Owen Marsh")


class ExclusionTest(unittest.TestCase):
    def test_template_and_file_names_are_dropped(self):
        c = Crawler(session=object())
        for e in sorted(PLACEHOLDER_EXACT):
            self.assertTrue(c.classify_exclusion(e), e)
        self.assertEqual(c.classify_exclusion("logo@2x" + ".png"), "file name, not an address")
        self.assertTrue(c.classify_exclusion("a1b2c3d4e5f6a7b8c9d0@example.test"))
        self.assertEqual(c.classify_exclusion("hello@example.test"), "")

    def test_reserved_example_domains_are_template_text_unless_kept(self):
        self.assertTrue(Crawler(session=object()).classify_exclusion("info@example.com"))
        self.assertEqual(Crawler(session=object(), keep_example_domains=True).classify_exclusion("info@example.com"), "")

    def test_offline_controls_pass(self):
        out = offline_controls(Crawler(session=object()))
        self.assertTrue(all(out.values()), out)


class CrawlSiteTest(OfflineTestCase):
    PAGES = {
        "https://www.example.org/": '<a href="/contact-us">Contact</a><a href="/private/team">Team</a>'
                                    '<a href="https://other.example.net/contact">elsewhere</a>',
        "https://www.example.org/contact-us": '<a href="mailto:info@example.org">info@example.org</a>',
        "https://www.example.org/private/team": '<a href="mailto:secret@example.org">x</a>',
        "https://www.example.org/robots.txt": "User-agent: *\nDisallow: /private/\n",
    }

    def test_reads_contact_pages_and_honours_robots(self):
        r = crawler(self.PAGES, keep_example_domains=True).crawl_site("https://www.example.org")
        self.assertTrue(r["reachable"])
        self.assertEqual(sorted(r["emails"]), ["info@example.org"])
        self.assertIn("https://www.example.org/private/team", r["refused_by_robots"])
        self.assertEqual(r["robots"], "200")
        self.assertFalse(any("other.example.net" in p["url"] for p in r["pages"]))

    def test_unreachable_site_says_why(self):
        r = crawler({}).crawl_site("https://www.example.org")
        self.assertFalse(r["reachable"])
        self.assertIn("http 404", r["reason"])

    def test_skip_hosts(self):
        c = crawler({}, skip_hosts=["facebook.com"])
        self.assertTrue(c.is_skip_host("m.facebook.com"))
        self.assertFalse(c.is_skip_host("example.org"))
        self.assertEqual(host_of("https://www.Example.org/a"), "example.org")


class LiveControlsTest(OfflineTestCase):
    def test_positive_site_and_reachable_negative(self):
        pages = {"https://mysite.example.org/": '<a href="mailto:me@example.org">me</a>',
                 "https://example.com/": "<p>Example Domain</p>"}
        out = live_controls(crawler(pages, keep_example_domains=True), "https://mysite.example.org", "me@example.org")
        self.assertTrue(out["positive_pass"] and out["negative_pass"], out)

    def test_an_unreachable_negative_does_not_pass(self):
        pages = {"https://mysite.example.org/": '<a href="mailto:me@example.org">me</a>'}
        out = live_controls(crawler(pages, keep_example_domains=True), "https://mysite.example.org", "me@example.org")
        self.assertFalse(out["negative_pass"])

    def test_not_configured(self):
        self.assertEqual(live_controls(crawler({}), "", ""), {"positive_site": "not configured"})


if __name__ == "__main__":
    unittest.main()
