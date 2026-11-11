# lead-enrichment

Give it a list of company names. You get back one checked email address per company that can go into a campaign, and a written reason for every company that cannot.

Each paid step runs a known-good and a known-bad test first, and stops if either one fails. It reads your account balance before and after, so you see what the run cost.

## Why it exists

When a list of target accounts arrives as names only, someone has to find an address for each one before a campaign can start. Done by hand, three things go wrong.

- A company gets marked "not found" after two or three searches, when it was findable in a fourth place, sometimes in your own contact lists under a slightly different spelling.
- A maps search returns a company with a similar name, and its address goes into the campaign.
- Credits get spent on addresses that are already leads in another campaign, or on a lookup that was broken that day and returned nothing for everyone.

This repo is the method and the code for doing that job in order, with a test in front of every step that costs money.

## How it works

You run the steps in order. Each step writes its files to a run folder, so a stopped run picks up where it stopped and never pays twice for the same lookup.

```mermaid
flowchart TD
    list["Company list"] --> prepare["Clean the names, match your own contact lists, set aside hold-out firms"]
    prepare --> controls["Test the maps search with a known business and an invented one"]
    controls --> lookup["Search the maps listings for each company still without an address"]
    lookup --> match["Keep a listing only if it passes the name rule"]
    match --> crawl["Read each company's website for contact addresses"]
    crawl --> addresses["Collect every candidate address and where it was found"]
    prepare -. "found in your own contact lists" .-> addresses
    addresses --> lemlist["Check lemlist: is the address or its domain already in a campaign?"]
    lemlist --> verify["Verify each address, with a known-good and a known-bad control in the same upload"]
    verify --> build["Pick one address per company and give every row an outcome"]
    build --> check["Check the result file"]
    check --> ready["Campaign-ready leads"]
    check -.-> held["Rows that are not ready, each with its reason"]
```

The picture leaves out two steps: the optional `people` step, and `summary`, which comes last. The table lists every step.

| Step | What it does | Costs money |
|---|---|---|
| `prepare` | Counts rows and distinct firms, cleans the names, matches your own contact lists, takes out firms on your hold-out list | No |
| `controls` | Reads the DataForSEO balance, then looks up a business you know and an invented one. `lookup` refuses to run until both behave | A few tasks |
| `lookup` | DataForSEO Business Info and Maps search for every company still without an address | Yes |
| `match` | Applies the name rule to every listing and writes a review sheet. A person's rulings from the review file are applied | No |
| `crawl` | Reads each matched company's own website for contact addresses | No |
| `people` | Optional. Lists named people on each website, for the reviewer | No |
| `addresses` | Collects every candidate address and where it was found | No |
| `lemlist` | Checks each address, and its business domain, against every campaign in your lemlist account | No |
| `verify` | MillionVerifier, with a known-good and a known-bad address inside the same upload. Credits read before and after | Yes |
| `build` | Picks one address per company by rule, writes the greeting, the sector and an outcome with a reason | No |
| `check` | Checks the result file. Each check is first proved on a copy with that error planted in it | No |
| `summary` | Writes the outcome counts and the spend, all computed from the files | No |

Every row of the result ends with one outcome: ready, ready for the catch-all lane, already a lead, large or group firm, needs a person's ruling, no sector, no address, or duplicate row. A company with no address says where it was searched, for example "not found in: own contact list (no row with this name); maps listings (no listing matched the name)".

The name rule is the core of it. Every distinctive word of the company name must appear in the listing title. Small slips are allowed: one wrong letter in a short word, two in a long one, a word written split, initials joined up. A match that needed a slip is marked probable and waits for a person. The full method is in [docs/method.md](docs/method.md), and the order of sources for finding an address is in [docs/finding-a-company-email.md](docs/finding-a-company-email.md).

## Try it without keys

The demo runs every step on nine invented companies. Offline stand-ins answer for DataForSEO, MillionVerifier, lemlist and the websites, so nothing leaves your machine.

```
pip install -r requirements.txt
python -m leadenrich demo --folder runs/demo
```

Then open `runs/demo/07-result.csv` and `runs/demo/09-summary.md`. Part of the result:

| Company | Outcome | Address | Greeting |
|---|---|---|---|
| Northwind Tools Ltd | ready | petra.quill@example.com | Petra |
| Harbor Lane Accounting LLC | ready: catch-all lane | accounts@example.org | Harbor Lane Accounting |
| Old Mill Homes | held: already a lead | | |
| Lakeside Dental Studio | held: needs a ruling | frontdesk@example.org | Lakeside Dental Studio |

Every company, person, site and address in `sample/` is invented. The addresses use reserved example domains.

## Use it on a real list

1. Copy `settings.example.toml` to `settings.toml` and `env.example` to `.env`, and fill both in. The settings need your country's DataForSEO location code, a business you know for the maps test, and a live address you own for the verification test.
2. Put your list in a CSV with a `company` column.
3. Run the free steps first and read what they write:

```
python -m leadenrich prepare --settings settings.toml
python -m leadenrich controls --settings settings.toml
python -m leadenrich lookup --settings settings.toml
python -m leadenrich match --settings settings.toml
```

4. Read `02-review-sheet.txt` and `00-own-list-review.txt` in the run folder. Write your rulings into the review file (start from `sample/reviews.json`), each with a reason.
5. Run the rest: `crawl`, `people`, `addresses`, then read `04-address-review.txt` and exclude any address that belongs to someone else. Then `lemlist`, `verify`, `build`, `check`, `summary`.

`python -m leadenrich all --settings settings.toml` runs every step in one go and stops at the first refusal.

The code only reads from lemlist. It never adds, moves or launches a lead. Loading and launching need a person's yes for that exact set of leads; [docs/method.md](docs/method.md) steps 10 to 12 cover how.

## Tests

```
python -m unittest discover -s tests -t .
```

The tests run the whole pipeline and each vendor client against offline stand-ins that answer at the HTTP layer. A test that tries a real network call fails.

## The vendor calls

Vendor APIs, prices and plans change. Check each vendor's own page before you run this. The table is what the code calls, as read on each vendor's documentation on 2026-11-11.

| Vendor | What the code uses | Source (read 2026-11-11) |
|---|---|---|
| DataForSEO | `POST /v3/business_data/google/my_business_info/task_post`, at most 100 tasks per call. The page says the account is charged for setting a task and points to the pricing page | [Business Info task_post](https://docs.dataforseo.com/v3/business_data/google/my_business_info/task_post/) |
| DataForSEO | `POST /v3/serp/google/maps/task_post`, at most 100 tasks per call; `depth` is the number of results | [Maps task_post](https://docs.dataforseo.com/v3/serp/google/maps/task_post/) |
| DataForSEO | `GET /v3/appendix/user_data`, balance at `money.balance`. The page says this call is not charged | [User data](https://docs.dataforseo.com/v3/appendix/user_data/) |
| DataForSEO | Status codes 20100 Task Created, 20000 Ok, 40102 No Search Results, 40601 Task Handed, 40602 Task In Queue | [Errors](https://docs.dataforseo.com/v3/appendix/errors/) |
| MillionVerifier | Bulk upload `bulkapi/v2/upload`, bulk file info `bulkapi/v2/fileinfo`, single check `api/v3` | [API docs](https://developer.millionverifier.com/) |
| lemlist | Base URL `https://api.lemlist.com/api`; Basic authentication, empty username, API key as password | [Authentication](https://developer.lemlist.com/api-reference/getting-started/authentication) |
| lemlist | `GET /leads/{email}` with `version=v2`: a list of lead records, each with a `campaign` object; 404 "Lead not found" | [Get lead by email](https://developer.lemlist.com/api-reference/endpoints/leads/get-lead-by-email) |
| lemlist | `GET /campaigns`, at most 100 per call | [Get many campaigns](https://developer.lemlist.com/api-reference/endpoints/campaigns/get-many-campaigns) |
| lemlist | `GET /v2/campaigns/{campaignId}/export/leads?state=all`, CSV by default | [Export campaign leads](https://developer.lemlist.com/api-reference/endpoints/campaigns/export-campaign-leads-v2) |

The MillionVerifier bulk download and credits calls are in `leadenrich/millionverifier.py`. Their paths did not show on that docs page on 2026-11-11, so check them there before a run.

## Limits

- The code runs three of the eight sources in the method: your own contact lists, the maps listings and the company website. Licensing registers, social profiles, guessing on a known domain, a search engine and asking the list's owner are method only.
- The vendor clients came from scripts that ran against these APIs in October 2026. The lemlist calls were then changed to match the documentation read on 2026-11-11, and have not run against a live account since that change.
- The website reader reads the HTML a server sends. A site that builds its pages in the browser with JavaScript shows no addresses.
- The name rule works on Latin letters. Accents are folded; names written only in another script give no words to match.
- Business Info answers "No Search Results" for many businesses that have a map pack of branches, so the Maps search always runs too. That behaviour was seen in use, not read in the vendor's documentation.
- Python 3.11 or later.

Built with Claude Code.

## Licence

MIT. See [LICENSE](LICENSE).

Last updated: 2026-11-11
