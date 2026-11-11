# Finding a company's email address: the sources, in order

A company is "not found" only after every source below has been searched, and the report names the
sources it searched. Never write "not found anywhere" or "could not find". That is a claim about the
world, made from a handful of sources.

The code in this repo runs sources 1, 3 and 5. The others are method for a person, or for code you add.

## Before you start

| Need | Notes |
|---|---|
| The names as given | Keep the original spelling. A typed list carries slips, extra words after a dash, and look-alike words |
| Sector and city | Decide which register to search and which keyword to send |
| Your own contact list | Every contact list you already hold, as one table with company, email and domain |
| A maps lookup | A maps or search API that returns listing name, phone, website and address (DataForSEO here) |
| A verifier | MillionVerifier here, with its two controls |
| The sending tool's lead lookup | To check whether a found address is already a lead (lemlist here) |

## Normalise each name once

Lower case, then strip legal forms, sector words, punctuation and "and" or "&". What is left is the
distinctive word (or words). Keep both the original and the normalised form. Every search below uses the
distinctive word, and every result is judged against the original.

## The sources

**1. Your own contact list, CLOSE match, never exact match only.** For each company, list every row whose
name contains the distinctive word as a whole word, every row whose email domain contains it, and the
three most similar names. Read every candidate by eye: a shared word is not a match. A short brand name
can be the start of an unrelated firm's name, and two firms with the same family name are different
firms. Prove the matcher first on a company you know is on the list: it must come back as its own closest
name at 1.00. In the code, an exact normalised name is used directly and close names are written to
`00-own-list-review.txt` for a person; a close name is used only after a person accepts it in the review
file.

**2. The official licensing register for the sector.** Many regulators publish every licensed firm, often
with a contact email, a phone and the names of licensed staff. Search by the distinctive word, then by two
or three spelling variants (a dropped letter, a joined or split word, common transliteration variants).
Prove the search filter on a firm you know is there, and run it once with no filter: the known firm must
come back and the unfiltered count must be the whole register, or a zero means nothing. A register you
cannot search (a login wall, a blocked page) is recorded as "not searchable", never as "not found there".
Save every query and its count to a file. A third-party copy of a register is a lead to check, never a
source.

**3. The maps listing.** Name, phone, website and address. A matched listing's website feeds source 5.
Its website field is the START of the trail: it can be empty, a social page or a dead site. In the code
this is DataForSEO's Business Info and Maps SERP endpoints, with the name rule deciding what counts as a
match (see [method.md](method.md), step 5).

**4. Public social profiles.** A public business page often shows an email and a phone in its bio. Search
where the maps listing's website is a social page. Never log in to a social network to do this.

**5. The company website.** Fetch the home page and the contact, about, team and footer pages. Strip form
placeholder text before reading addresses: a sample address in a form field is not a contact address.
In the code this is `leadenrich/crawl.py`, which also reads Cloudflare-protected addresses and
"name [at] domain [dot] com" forms, honours robots.txt and waits between pages.

**6. Guess and verify on a known domain.** Only where the company's own domain is known. Check the domain
has mail records first. Try info, admin, sales, contact, hello, enquiries, office and accounts. Verify the
whole set in one bulk run with the two controls. A catch-all domain cannot be confirmed and stays
catch-all.

**7. A search engine.** The company name in quotes with "email", and with the city. Read only pages that
are clearly the company's own or an official listing; directory sites copy each other and go stale.

**8. Ask whoever gave you the list.** They may hold the contact details it was built from. It costs
nothing and covers every name.

## After a find

1. Verify every address, both controls in the same upload. Re-check an `unknown` once.
2. Check every address against the sending tool, by address AND by business domain. A found address can
   already be a lead in an earlier campaign.
3. One address per firm (see [method.md](method.md), step 8).
4. Mark the match strength: "exact name", "probable" (a spelling variant, or the firm's mail at a parent
   company) or "possible only" (the same distinctive word with a different activity). Show probable and
   possible matches to a person before anything is sent, and record the ruling.
5. Treat placeholder values in a register as empty (a phone of "0", for example).
6. Save as you go. A lookup that times out must not lose the rows before it.

## Reporting

- Per company: the address chosen, its verification result, its source and the match strength.
- For each company still not found: the sources searched, in the words "not found in <sources>".
- A count of finds per source, so the next run knows which sources earn their time.
