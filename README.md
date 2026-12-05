# Rental deal screen

Finds rental-investment candidates in a metro, ranks them by cash-on-cash return, and emails a report with an interactive cash-flow calculator. Listings, rents and property details come from [RealtyAPI.io](https://realtyapi.io) (Realtor.com data); nothing is scraped.

Two markets ship ready to run:

| Config | Market | Buy box |
|---|---|---|
| `config.json` | Dallas north corridor (Carrollton to Celina, plus Forney) | houses and duplexes, built 2011+, up to $500k |
| `config_pittsburgh.json` | 15 Pittsburgh zips (Lawrenceville, North Side, Carrick, Beechview/Dormont, ...) | houses and 2-4 unit buildings, built 1900+, $150k-450k |

## Set up (about 5 minutes)

1. Python 3.10+ with `requests` (`pip install -r requirements.txt`). Node is optional (one test checks the calculator's JavaScript).
2. Copy `.env.example` to `.env` and fill in:
   - `REALTYAPI_API_KEY`: your own key from realtyapi.io. Every API call costs 1 credit; see "Cost" below.
   - Email (only needed to send reports): `EMAIL_TO` plus Gmail SMTP, `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_USER` (your Gmail address) and `SMTP_PASSWORD` (a 16-letter app password from myaccount.google.com/apppasswords; needs 2-Step Verification, and your normal password will not work). Resend (`RESEND_API_KEY`) also works and takes priority if set.
   `.env` is gitignored: never commit it.
3. `python3 -I -m unittest discover -s tests` should pass.
4. After your first run of a new market, cache its supermarkets/hospitals/freeways once (free): `python3 -I tools/fetch_poi.py --config config_pittsburgh.json`.

## Run

```bash
python3 -I src/pipeline.py --config config_pittsburgh.json --run-name pittsburgh --monthly-request-limit <your plan's monthly credits>
python3 -I src/send_report.py --run runs/<date>-pittsburgh --dry-run   # writes email.html, email_table.html, email_explorer.html
python3 -I src/send_report.py --run runs/<date>-pittsburgh             # sends it
```

Add `--offline` to any pipeline run to guarantee it spends nothing (it stops if something is not cached).

Each run writes `runs/<date>[-name]/`: `report.md`, `review_facts.md` (generated cautions per home), `shortlist.json`, `explorer.html` (open in a browser: pick a home and drag rent, price, rate, tax, vacancy, repairs, management, utilities), `requested.json`, and CSVs of everything scored and screened out. The email opens with a map (each home labelled with its number and street, from OpenStreetMap), then one card per home naming its type (single family, duplex, triplex...), a line-by-line cash-flow table for any home you asked about, and two attachments: the wide table and the calculator.

## Make it yours

- **A specific property:** add it to `detail_properties` in the config, e.g. `{"property_id": "9370696574", "rent": 2795, "rent_note": "current leases"}`. The `property_id` is in the Realtor.com URL after `_M` (`..._M93706-96574` is 9370696574). It is scored even if it misses the top 12, and `rent` (optional) overrides the model with real leases.
- **Buy box:** `filters` (price floor/ceiling, oldest build year, `max_units`, `min_beds`), `cities` plus `allowed_zips` (search areas), `assumptions` (down payment, rate, closing costs, vacancy, repair reserve by age, management, insurance, owner-paid utilities per unit).
- **A new metro:** copy `config_pittsburgh.json` and change the zips, labels and assumptions. Read the "Markets" section of `.claude/skills/deal-screen/SKILL.md` first: tax rules differ by state (`tax_actual_rules.bill_carries_over`), and the multi-unit rent factor must be re-measured from local rent rolls.

## Using an AI agent

The repo is set up for Claude Code: `CLAUDE.md` and the `deal-screen` skill (`.claude/skills/deal-screen/SKILL.md`) hold the full procedure, the evidence behind every modelling choice, and the pitfalls. Ask the agent to "run the Pittsburgh deal screen" or "analyse this property: <Realtor.com link>". It states the credit cost before spending any.

## Cost

RealtyAPI charges 1 credit per call; responses are cached (`cache/`, gitignored): sale searches for 1 day, rent comps 30 days, property details 180 days. A first Pittsburgh run costs about 70-100 credits (15 zips of sale and rent searches, local rent searches, up to 40 detail lookups); a weekly rerun about 20-40.

## Limits worth knowing

Rents are model estimates from asking rents (Pittsburgh typical error about 15%, Dallas about 9%), so treat the list as where to negotiate, not what to buy. Condition, achieved versus asking rent, and tax appeals after a sale are not in the data.
