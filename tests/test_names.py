import unittest

from leadenrich.names import NameRules, fold, lev


class NameRulesTest(unittest.TestCase):
    def setUp(self):
        self.r = NameRules({"place_words": ["sampletown", "exampleland"]})

    def test_clean_name_strips_legal_forms_in_every_spelling(self):
        for raw in ("Blue Fern Realty LLC", "Blue Fern Realty L.L.C.", "Blue Fern Realty L L C",
                    "Blue Fern Realty - LLC", "Blue Fern Realty (LLC) 2"):
            self.assertEqual(self.r.clean_name(raw), "Blue Fern Realty", raw)

    def test_clean_name_keeps_words_that_only_contain_a_legal_form(self):
        self.assertEqual(self.r.clean_name("Cobalt Coastal Supplies"), "Cobalt Coastal Supplies")
        self.assertEqual(self.r.clean_name("Saga Agri Abacus"), "Saga Agri Abacus")

    def test_clean_name_never_breaks_a_run_of_initials(self):
        # "ab" and "co" are legal forms, but here they are part of a company's initials
        self.assertEqual(self.r.clean_name("A.B.C. Homes"), "A.B.C. Homes")
        self.assertEqual(self.r.clean_name("C O D Logistics"), "C O D Logistics")
        self.assertEqual(self.r.clean_name("Quietbrook Bakery Co. Ltd"), "Quietbrook Bakery")

    def test_initials_are_joined_and_flagged(self):
        toks = self.r.raw_tokens("A.B.C. Homes")
        self.assertIn(("abc", True), toks)
        self.assertEqual(self.r.raw_tokens("A B C Homes"), toks)

    def test_split_tokens_separates_distinctive_from_generic_and_places(self):
        dist, gen, kept = self.r.split_tokens("Harbor Lane Accounting Sampletown LLC")
        self.assertEqual([t for t, _ in dist], ["harbor", "lane"])
        self.assertEqual(gen, ["accounting"])
        self.assertNotIn("sampletown", kept)

    def test_normalised_finds_the_same_firm_on_two_rows(self):
        self.assertEqual(self.r.normalised("Northwind Tools Ltd"), self.r.normalised("Northwind Tools Limited"))
        self.assertNotEqual(self.r.normalised("Northwind Tools"), self.r.normalised("Northgate Tools"))

    def test_fold_removes_accents(self):
        self.assertEqual(fold("Caf" + chr(0xE9)), "Cafe")

    def test_lev(self):
        self.assertEqual(lev("lakeside", "lakesyde"), 1)
        self.assertEqual(lev("abc", "abcdef"), 3)  # cut off early: more than 2 apart in length


class NameMatchTest(unittest.TestCase):
    def setUp(self):
        self.r = NameRules({"place_words": ["sampletown"]})

    def check(self, company, title, want):
        ok, det = self.r.name_match(company, title)
        self.assertEqual(ok, want, (company, title, det))
        return det

    def test_exact(self):
        det = self.check("Northwind Tools Ltd", "Northwind Tools - Sampletown", True)
        self.assertEqual(det["hits"], ["northwind=exact", "tools=exact"])

    def test_one_wrong_letter_in_a_short_word(self):
        self.check("Lakeside Dental Studio", "Lakesyde Dental Studio", True)

    def test_two_wrong_letters_only_in_a_long_word(self):
        self.check("Fernhill Bakery", "Fornhull Bakery", True)   # 8 letters allow 2 slips
        self.check("Fernie Bakery", "Farnie Bakery", True)       # 6 letters allow 1 slip
        self.check("Fernie Bakery", "Farnia Bakery", False)      # ... but not 2
        self.check("Fern Bakery", "Fyrn Bakery", True)           # 4 letters allow 1 slip
        self.check("Fen Bakery", "Fan Bakery", False)            # 3 letters allow none

    def test_joined_and_split_words(self):
        self.check("Bluefern Realty", "Blue Fern Realty", True)   # one word, written split in the title
        self.check("Silverlake Dental", "Silver Lake Dental", True)
        # the other way round only works for words of 5 letters or more; "fern" is too short to look inside
        self.check("Blue Fern Realty", "Bluefern Realty", False)

    def test_dropped_prefix(self):
        self.check("Alhambra Foods", "Hambra Foods", True)
        self.check("Al Hambra Foods", "Hambra Foods", True)
        self.check("Hambra Foods", "Alhambra Foods", True)

    def test_initials_must_match_exactly(self):
        self.check("B.F.G. Legal", "BFG Legal Partners", True)
        self.check("B.F.G. Legal", "BFH Legal Partners", False)

    def test_an_invented_name_matches_none_of_googles_guesses(self):
        for title in ("Corner Hardware", "Riverside Laundry", "Sampletown Library"):
            self.check("Zxqv Nonexistent Trading", title, False)

    def test_a_shared_generic_word_is_not_a_match(self):
        self.check("Harbor Lane Accounting", "Riverside Accounting", False)


class DisplayNameTest(unittest.TestCase):
    def test_title_case_and_initialisms(self):
        r = NameRules()
        self.assertEqual(r.display_name("BLUE FERN REALTY LLC"), "Blue Fern Realty")
        self.assertEqual(r.display_name("a b c homes"), "ABC Homes")
        self.assertEqual(r.display_name("B.F.G. Legal Partners"), "BFG Legal Partners")
        self.assertEqual(r.display_name("harbor lane accounting and tax"), "Harbor Lane Accounting and Tax")


if __name__ == "__main__":
    unittest.main()
