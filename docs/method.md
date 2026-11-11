# The method: from a list of company names to a campaign

Every company on a new list ends one of two ways: ready to email, or recorded with the reason it is not.
No company is reported "not found" until every source has been searched, and the report names those
sources.

This is the method the code follows. The code does steps 1 to 9 and the records in step 13. Steps 10 to 12
(loading, launching, watching) are left to you on purpose: each one sends email, so each needs a person's
yes. The sources for finding an address are in [finding-a-company-email.md](finding-a-company-email.md).

Tool names are kept: DataForSEO for the maps lookups, MillionVerifier for verification, lemlist for
sending. Vendor APIs, prices and plans change. Check each vendor's own documentation before a run.

---

## Before you start

| Need | Notes |
|---|---|
| The list | A CSV with a `company` column. `city`, `website` and `sector` columns are used when present |
| Your own contact list | Optional. Every contact list you already hold, as one CSV: `company`, `email`, `contact_person`, `sector` |
| An env file | Read by path inside Python, values never printed: `DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD`, `MILLIONVERIFIER_API_KEY`, `LEMLIST_API_KEY` |
| A settings file | Copy `settings.example.toml`. It holds the market, the controls and your sector rules |
| A person | Reads every probable match, every close name and every address the crawl found, and writes the rulings into the review file |

## Step 1. Intake (`prepare`)

1. Keep the list as delivered. Every row keeps its source spelling in the result file.
2. Count the rows, then count the distinct firms. One firm can sit on two rows. A firm gets one outcome
   and at most one address; its second row is marked "duplicate row" and points at the first.
3. Write both counts down before any search runs. Every later total is checked against them: the outcome
   counts at the end must add up to the row count.

## Step 2. Normalise the names (`prepare`)

Lower case, fold accented letters, strip legal forms, places, stop words and punctuation. Sector words
("real estate", "trading", "consulting") are set aside as generic. What is left is the distinctive word
or words. Every search uses the clean name, and every result is judged against the distinctive words.

- A typed list carries spelling slips: a doubled letter, a joined word, a common word swapped for a
  similar one. That is why matching runs on the distinctive words and allows small slips, never on the
  exact name.
- Spaced initials are one word ("A B C" and "A.B.C." are "abc"), for searching and for the greeting.
- A greeting uses a third, readable form: title case, initialisms kept in capitals.

## Step 3. Sector

The sector decides the campaign and the copy, so every company needs one before it can be sent.

1. A person's ruling in the review file comes first.
2. Then the list, where it gives one. Then your own contact list.
3. Then the company name, through the `name_pattern` of each sector in your settings.
4. Then the maps category, through each sector's `category_words`.
5. Where the name and the maps category disagree, the name decides and the disagreement is written in the
   row's notes.
6. Where nothing gives a sector, the company is held as "held: no sector" until a person rules.

## Step 4. Hold-outs before any paid lookup (`prepare`)

Take out the companies that will not be emailed BEFORE paying for any lookup on them, and write each
one's reason.

1. A large or group firm: match your hold-out list against the name and the website. A person still reads
   every hit.
2. A company already in a campaign: see step 6. Its address is not paid for, and the company is held,
   never moved.

## Step 5. Find the addresses

Run the sources in [finding-a-company-email.md](finding-a-company-email.md), in its order. The code runs
three of them: your own contact list (`prepare`), the maps listings (`controls`, `lookup`, `match`) and the
company website (`crawl`, `addresses`). Write each source's result to disk the moment it returns, so the
reason at the end can name what was searched.

### 5a. The maps lookup, on DataForSEO

- Two endpoints run together: Google Business Info (the profile panel) and the Google Maps SERP (the
  listings).
- Two keywords per company: `<clean name> <city>` and `<clean name> <country>`. The country goes in the
  `location_code`; the city goes in the keyword.
- Read the account balance before the run and after it. The difference must equal the sum of the
  tasks' `cost` fields.
- Every raw response is saved as it arrives, so a re-run pays only for what is missing.

Traps, seen in use in 2026 (behaviour of the service, not text from its documentation):

1. **"No Search Results" on Business Info is not evidence of absence.** Business Info answers when Google
   shows one profile panel for the name. It returns nothing when the name brings up a pack of branches.
   So the Maps SERP always runs as the second source. A retry of a "No Search Results" task is cheap and
   rarely finds more.
2. **The Maps SERP returns Google's best guesses for any string.** A listing is not a match until its
   title passes the name rule. An invented name gets a page of unrelated listings.
3. **Two matched listings with different websites is "ambiguous".** Neither is used until a person
   decides.
4. **A matched listing's website is the start of the trail, not the end.** It can be empty, a social
   page, unreachable, or a site with no address on it.

### 5b. The name rule

Every distinctive word of the company name must appear in the listing title. The rule allows one wrong
letter in a word of 4 to 7 letters and two in a longer word, a word written split in the title, and a
dropped prefix. Initials must match exactly. A match where every word is exact is an "exact name" match.
A match that needed a slip is "probable", and a person confirms it before its address is used.

The code writes `02-review-sheet.txt`: every company with every candidate listing and why the rule kept or
dropped it. A person reads it and writes any change into the review file, with a reason.

### 5c. Prove every source before reporting its zero

Every paid step runs a known-good and a known-bad control first, in the same run:

| Step | Known good | Known bad |
|---|---|---|
| `controls` (DataForSEO) | a business you know, whose listing title must pass the name rule | an invented name, whose listings must all fail the rule |
| `prepare` (own list) | a company on your list must find itself at a similarity of 1.00 | an invented name must find no exact row |
| `crawl` (website reader) | sample pages with a mailto link, a protected address and an "[at]" address must give back exactly those | a form placeholder and plain words must give back nothing; optionally, a site you own must give back its known address |
| `lemlist` | a known lead must be found by address and by domain | an invented address must not be found |
| `verify` (MillionVerifier) | an address you own must come back `ok` | an address on a domain that cannot exist must come back `invalid` |
| `check` (result file) | a copy of the file with one planted error per check must fail that check | the real file must pass |

A step whose control fails stops, and the step after it refuses to run. The DataForSEO controls cost a
few tasks. For Business Info, pick a business with one profile panel (a bank's head office, a
single-office firm), because a business with many branches fails on Business Info by design (trap 1). If
the first positive fails, a second one runs before the endpoint is called down.

## Step 6. Already a lead? (`lemlist`)

Checked live, by address and by business domain, across every campaign in the account, before any
address is paid for. Never from a saved index: campaigns built earlier the same day are missing from an
index saved that morning.

- By address: lemlist's lead lookup answers 404 for an address that is not a lead (the vendor calls and
  their sources are listed in the README).
- By business domain: every campaign's leads are exported (each export saved as it returns) and every
  address's domain is matched. Free-mail domains match by full address only.
- Hold, never move. Seen in use in 2026: a lead moved between campaigns lost its activity history, and
  lemlist refused to add a lead that sat in another campaign. Whether to approach a held company another
  way is a person's call.
- Re-run this check just before any load, because the account changes during a run.

## Step 7. Verify (`verify`)

1. Every candidate address goes through MillionVerifier in one bulk upload, with both controls inside the
   same upload. The result is reportable only when the known-good reads `ok` and the known-bad reads
   `invalid`.
2. An `unknown` is checked once more with the single-address call, after the same two controls. An
   address `unknown` twice goes to the catch-all lane.
3. Credits are read before and after.

## Step 8. One address per firm, and its greeting (`build`)

1. One address per firm, by the ranking in `leadenrich/choose.py`: `ok` first, a person's mailbox before a
   role mailbox, a business domain before free mail, a senior title first, a general mailbox before
   careers or HR, a mailto link before plain text, the site's own domain before another.
2. A first name only where the data ties a named person to the mailbox: the person's name or initials are
   in the address, or a person reviewed the page and accepted the name. Otherwise the company name.
3. Every greeting needs a fallback value in the sending tool's template, so an empty value never sends
   "Dear ,".
4. Check the greetings over every lead, never a sample: no empty greeting, none that starts in lower
   case. The `check` step does this for every ready row.

## Step 9. Campaign lanes

1. The sector decides the campaign. A company goes into a sector campaign only if that campaign's copy
   fits it. A company the copy would misdescribe goes to a person.
2. Addresses that cannot be confirmed (`catch_all`, or `unknown` twice) go to a catch-all campaign per
   sector that sends from ONE mailbox, so a late bounce lands on one mailbox and not on every sender.

## Steps 10 to 12. Load, launch, watch (by hand, with a person's yes)

The code does not load or launch. When you do:

1. Every load into a running campaign and every launch needs a person's yes for THAT set. A stated default
   ("I will load these unless you say stop") is not a yes.
2. Before any write, assert that each address is verified, sits in the lane its result allows, is not
   already a lead (step 6, re-run now), and that every target campaign reads the status you expect.
3. Write one lead at a time and read each one back.
4. Snapshot every campaign's status before and after a launch, and assert that only the intended
   campaigns changed.
5. Count sends from the sending tool's activity feed, and count replies from the tool AND from the
   mailboxes, because a reply from a colleague of the lead can sit on the lead's record.

## Step 13. The record (`build`, `check`, `summary`)

1. One file holds every company: `07-result.csv`, one row per input row, in input order. Each row carries
   its outcome, and every row that is not ready carries its reason.
2. Outcomes: ready; ready: catch-all lane; held: already a lead; held: large or group firm; held: needs a
   ruling; held: no sector; no address; duplicate row. Their counts add up to the row count.
3. A company still without an address reads "not found in: <each source, and what happened there>".
   Never "anywhere", never "could not find".
4. `09-summary.md` is computed from the files on disk, never typed by hand: outcomes, where each address
   came from, and spend read before and after.

## Step 14. Order

1. Steps 1 to 4 before any paid lookup.
2. Controls before every paid step. A failed control stops the run.
3. The lemlist check before verification, so no credit is spent on an address that is already a lead.
4. A person's rulings before anything is sent.
5. Run every source before anything is reported as not found. A partial result goes out labelled
   partial, with the sources still to run.

## Done

The list is done when the result file holds one outcome per row and the counts add up to the row count,
every hold carries its reason, and every company without an address says which sources were searched.
