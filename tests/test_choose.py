import unittest

from leadenrich.choose import Chooser
from leadenrich.names import NameRules

FREE = "gmail" + ".com"  # a free-mail domain, kept out of address form in the source
SECTORS = [{"label": "Accounting", "name_pattern": r"\b(accounting|audit)\b", "category_words": ["accountant"]},
           {"label": "Legal", "name_pattern": r"\blegal\b", "category_words": ["law firm"]}]


def cand(email, mv="ok", cls="generic", free=False, senior=False, demoted=False, methods=("mailto",),
         domain_rel="same domain"):
    return {"email": email, "mv": mv, "cls": cls, "free": free, "senior": senior, "demoted": demoted,
            "methods": list(methods), "domain_rel": domain_rel}


class RankTest(unittest.TestCase):
    def setUp(self):
        self.ch = Chooser(NameRules(), sectors=SECTORS)

    def order(self, *cands):
        best, ranked = self.ch.pick(list(cands))
        return [c["email"] for c in ranked]

    def test_each_rule_in_turn(self):
        self.assertEqual(self.order(cand("b@example.org", mv="catch_all"), cand("a@example.org")),
                         ["a@example.org", "b@example.org"])
        self.assertEqual(self.order(cand("info@example.org"), cand("petra@example.org", cls="named")),
                         ["petra@example.org", "info@example.org"])
        self.assertEqual(self.order(cand("p@example.org", free=True), cand("q@example.org")),
                         ["q@example.org", "p@example.org"])
        self.assertEqual(self.order(cand("p@example.org", cls="named"), cand("q@example.org", cls="named", senior=True)),
                         ["q@example.org", "p@example.org"])
        self.assertEqual(self.order(cand("careers@example.org", demoted=True), cand("office@example.org")),
                         ["office@example.org", "careers@example.org"])
        self.assertEqual(self.order(cand("p@example.org", methods=("text",)), cand("q@example.org")),
                         ["q@example.org", "p@example.org"])
        self.assertEqual(self.order(cand("p@example.org", domain_rel="other domain"), cand("q@example.org")),
                         ["q@example.org", "p@example.org"])

    def test_invalid_is_never_chosen(self):
        best, ranked = self.ch.pick([cand("a@example.org", mv="invalid"), cand("b@example.org", mv="disposable")])
        self.assertIsNone(best)
        self.assertEqual(ranked, [])


class MailboxTest(unittest.TestCase):
    def setUp(self):
        self.ch = Chooser(NameRules(), sectors=SECTORS)

    def test_tied(self):
        self.assertTrue(self.ch.tied("petra.quill@example.org", "Petra Quill")[0])
        self.assertTrue(self.ch.tied("pquill@example.org", "Petra Quill")[0])
        self.assertTrue(self.ch.tied("pqm@example.org", "Petra Quill Marsh")[0])
        self.assertTrue(self.ch.tied("owen@example.org", "Owen Marsh")[0])
        self.assertFalse(self.ch.tied("info@example.org", "Petra Quill")[0])
        self.assertFalse(self.ch.tied("info@example.org", "")[0])

    def test_class(self):
        self.assertEqual(self.ch.mailbox_class("info@example.org", "Blue Fern Realty", False), "generic")
        self.assertEqual(self.ch.mailbox_class("bluefern@example.org", "Blue Fern Realty", False), "generic")
        self.assertEqual(self.ch.mailbox_class("enquiries2@example.org", "Blue Fern Realty", False), "generic")
        self.assertEqual(self.ch.mailbox_class("pq@example.org", "Blue Fern Realty", False), "named")
        self.assertEqual(self.ch.mailbox_class("info@example.org", "Blue Fern Realty", True), "named")

    def test_free_mail(self):
        self.assertTrue(self.ch.is_free(f"someone@{FREE}"))
        self.assertFalse(self.ch.is_free(f"someone@{FREE}", {"free": "no"}))
        self.assertFalse(self.ch.is_free("someone@example.org"))

    def test_greeting(self):
        self.assertEqual(self.ch.greeting("Petra Quill", "Northwind Tools"),
                         ("Petra", "first name of the person tied to this mailbox"))
        self.assertEqual(self.ch.greeting("", "Northwind Tools")[0], "Northwind Tools")
        self.assertEqual(self.ch.greeting("Accounts Team", "Northwind Tools")[0], "Northwind Tools")

    def test_sector(self):
        self.assertEqual(self.ch.sector_by_name("Harbor Lane Accounting"), "Accounting")
        self.assertEqual(self.ch.sector_by_name("Northwind Tools"), "")
        self.assertEqual(self.ch.sector_by_category("Law firm"), "Legal")
        self.assertEqual(self.ch.sector_by_category("Shoe store"), "")


if __name__ == "__main__":
    unittest.main()
