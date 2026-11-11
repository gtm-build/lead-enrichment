import unittest

from leadenrich.offline import FakeWeb, Router
from leadenrich.people import clean_first_name, extract_names, find_names_on_site, is_testimonial, looks_like_person

from tests.base import OfflineTestCase


class FirstNameRuleTest(unittest.TestCase):
    # every name here is invented
    CASES = [
        ("Petra Quill", "Petra"),
        ("MR. OWEN T MARSH", "Owen"),
        ("Dr. Dana Ridge", "Dana"),
        ("ilse varga", "Ilse"),
        ("0000 000 0000", ""),
        ("info@example.com", ""),
        ("Real Estate Brokers", ""),
        ("Accounts Department", ""),
        ("", ""),
        ("Mr.", ""),
        ("Al Hambra", ""),
        ("J. Example", ""),
    ]

    def test_every_case(self):
        for raw, want in self.CASES:
            got, why = clean_first_name(raw)
            self.assertEqual(got, want, (raw, why))
            if not want:
                self.assertTrue(why, raw)


class LooksLikePersonTest(unittest.TestCase):
    def test_people(self):
        self.assertEqual(looks_like_person("Petra Quill"), "Petra Quill")
        self.assertEqual(looks_like_person("OWEN MARSH"), "Owen Marsh")
        self.assertEqual(looks_like_person("Dana van Ridge"), "Dana Van Ridge")

    def test_not_people(self):
        for s in ("Our Team", "Contact Us", "Managing Director", "Blue Fern Realty", "Petra", "Read More Here",
                  "Tax Consulting Solutions", "Lorem Ipsum"):
            self.assertIsNone(looks_like_person(s), s)


class ExtractNamesTest(unittest.TestCase):
    def test_name_then_role_in_the_next_text_node(self):
        html = "<div><h3>Petra Quill</h3><p>Managing Director</p></div><div><h3>Owen Marsh</h3><p>Accountant</p></div>"
        names = extract_names(html, "https://www.example.com/team")
        self.assertEqual([(n, r, k) for n, r, _u, k in names],
                         [("Petra Quill", "Managing Director", 1), ("Owen Marsh", "Accountant", 4)])

    def test_name_comma_role_on_one_line(self):
        names = extract_names("<p>Dana Ridge, Founder</p>", "u")
        self.assertEqual(names[0][:2], ("Dana Ridge", "Founder"))

    def test_schema_org_person(self):
        html = ('<script type="application/ld+json">{"@type": "Organization", "founder": '
                '{"@type": "Person", "name": "Ilse Varga", "jobTitle": "Founder"}}</script>')
        names = extract_names(html, "u")
        self.assertIn("Ilse Varga", [n for n, *_ in names])

    def test_a_client_quote_is_not_staff(self):
        self.assertTrue(is_testimonial("CEO of Some Other Firm", ["northwind"]))
        self.assertFalse(is_testimonial("CEO of Northwind Tools", ["northwind"]))
        names = extract_names("<p>Dana Ridge</p><p>CEO of Some Other Firm</p>", "u", ["northwind"])
        self.assertEqual(names, [])

    def test_a_template_page_gives_nothing(self):
        html = "<p>Lorem ipsum dolor sit amet</p><p>Petra Quill</p><p>Director</p>"
        self.assertEqual(extract_names(html, "u"), [])

    def test_a_form_placeholder_does_not_make_a_page_look_like_a_template(self):
        html = '<input placeholder="John Doe"><p>Petra Quill</p><p>Director</p>'
        self.assertEqual(len(extract_names(html, "u")), 1)


class FindNamesOnSiteTest(OfflineTestCase):
    def test_reads_the_team_page(self):
        web = FakeWeb({
            "https://www.example.com/": '<a href="/about">About</a><a href="/team">Team</a><a href="/x.pdf">team pdf</a>',
            "https://www.example.com/team": "<h3>Petra Quill</h3><p>Managing Director</p>",
            "https://www.example.com/about": "<p>We sell tools.</p>",
        })
        r = find_names_on_site("www.example.com", "Northwind Tools", session=Router(web.handle), sleep=lambda s: None)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["best"][0], "Petra Quill")
        self.assertEqual(len(r["pages"]), 3)

    def test_unreachable(self):
        r = find_names_on_site("https://nothing.example.com", session=Router(FakeWeb({}).handle), sleep=lambda s: None)
        self.assertTrue(r["status"].startswith("unreachable"))


if __name__ == "__main__":
    unittest.main()
