---
name: deal-screen
description: Run the DFW rental-investment deal screen end to end - fetch listings via RealtyAPI, screen, estimate rent, score cash flow, then review the shortlist and report. Use when asked to find, refresh, or re-rank investment properties in this repo.
---

# Deal screen

Scripted funnel (`src/pipeline.py`) followed by an agent review of the shortlist. The script cannot judge a listing description; you can. Do both halves.

## Before running
1. Needs `REALTYAPI_API_KEY` in `.env` (copy `.env.example`; never commit `.env`). Python 3 with `requests`; no venv or sudo is available, so use `python3 -I`.
2. Check credits: `.request_budget.json` holds the last vendor-reported usage (plan: 250/month, 1 credit per call, a failed call costs nothing). If it is missing, assume the full 250.
3. Cost: responses are cached in `cache/` (gitignored) with per-kind lifetimes in `config.json` (`cache_ttl_days`): sale searches 1 day, rent comps 30 days, property details 180 days. A fully cold run is about 45 credits (11 sale searches, 5 rent searches, up to 25 detail calls). Cache labels include the price and year filters, so changing those re-fetches. A repeat run on the same day costs 0, and later runs cost roughly 11 plus any new detail calls. Tell the user the expected cost before any run that will make live calls, and never exceed what they approve. Use `--refresh` only when the user wants everything re-fetched.

## Run
```bash
python3 -I -m unittest discover -s tests      # must pass
python3 -I src/pipeline.py                    # filters, cities, assumptions all live in config.json
```
Outputs in `runs/<date>/`: `report.md` (table), `shortlist.json` (includes full descriptions), `candidates_scored.csv` (detail-pass rows), `screened_out.csv` (why each listing was dropped), `run_config.json`.

Rent comes from a regression (`RentModel`: log size, beds, build year, ZIP; ~10% leave-one-out error) fit on the fetched rent comps, which also gives a 25th-75th percentile band. The report's `Worst case` column (internally `stress_cash_flow`) uses the 25th-percentile rent plus 7% vacancy; it is a pessimistic case, not a repair cost. Every case includes the management fee. Ranking is by rent cushion (estimated rent vs the rent needed to break even), not dollars of cash flow, because dollars just favour the cheapest house. A pick that is only positive in the base case is marginal. The report also shows the price at which cash flow is zero, which is the negotiation target. Rent has about 10% typical error, so neighbouring ranks are not meaningfully different.

## How listings are selected for real tax/HOA data
All ~630 screened listings are scored cheaply (guessed per-city tax, $50 HOA). Each also gets a best-case cushion: the cushion if tax were as low as we would ever believe (`tax_actual_rules.min_credible_rate_pct`) and there were no HOA. Real data (`/details/byid`, 1 credit each) is fetched in order of that best-case value, and the loop stops when the next listing's best case is below the 12th-best real cushion found, so no unchecked listing can reach the top 12 (`src/selection.py`; `detail_check.min/max` bound the cost). The report says if the cap stopped it first. This covers tax and HOA only; rent is estimated to about 10%, so ranks past the first few are soft. `shortlist_extended.json` and the attached table list the top 40 with a column showing which rows used real tax/HOA.

## Agent review (required, not optional)
Read `shortlist.json`. For each listing check the description for what numbers cannot show, and write findings to `runs/<date>/review.md`:
- Not actually rentable: lot sale, auction, tear-down, fire/flood/foundation damage, currently tenant-occupied on a lease, under construction.
- Cost surprises: MUD/PID/special-district taxes, high or unknown HOA, builder incentives that need a specific lender (price may not be real).
- Suspicious data: a big `estimate_gap_pct` is usually a bad value estimate, not a bargain (it is blanked for new builds). Flags in the report (`HOA assumed`, `MUD/PID?`, `tenant?`, `N identical`, `incentives`) each need a sentence from you.
- Leverage: days listed (`list_date`), price reductions, "motivated seller".
Then report the top picks, state plainly if nothing cash-flows (at 25% down / 7.5% almost nothing does), list what is unverified, and give the cost in credits that you spent.

## Email the result (when the user asks, or after a scheduled run)
The email body is one large card per home (a wide table gets shrunk to unreadable on Gmail's phone app); the full wide table is attached as `deal-screen-table.html` to open in a browser. Order matters: run the pipeline, write `review.md`, then send, so the email carries your review. A `review.md` older than `report.md` is left out automatically.
```bash
python3 -I src/send_report.py --dry-run     # writes runs/<date>/email.html and email_table.html, sends nothing
python3 -I src/send_report.py               # sends the most recent run to EMAIL_TO
```
Needs `EMAIL_TO` plus either `RESEND_API_KEY` (easiest; the default `onboarding@resend.dev` sender can only email the address the Resend account was created with) or `SMTP_HOST`/`SMTP_USER`/`SMTP_PASSWORD` in `.env`. Never print or commit these. Sending is outbound mail, so only do it when the user has asked for it.

## Hard rules and known pitfalls
- Do NOT scrape Redfin or Zillow, use browser automation on them, or try to get past their CAPTCHA/WAF. All data comes through RealtyAPI. This was decided deliberately.
- Use `realtor.realtyapi.io` (src/realtor_client.py). The `redfin.realtyapi.io` rental search returns no prices and is useless for rent; Redfin sale search works but lacks descriptions.
- Never send `page=1` explicitly. Back-to-back calls can return a spurious `401 Not enough credits`; `_get` already retries with backoff. Do not "fix" it by spending credits.
- Tax: the real rate (tax / assessment) is used only for homes built 2023 or earlier with a plausible rate; newer homes use per-city assumptions in `config.json` because their tax history is land-only. MUD/PID district taxes are invisible to the data (the report flags when the description mentions them). A missing HOA is imputed at `hoa_default_monthly` and flagged `HOA assumed`. State these limits whenever you show cash flow.
- Rent comes from asking-rent comps (listed within 90 days, built 2011+; not achieved rents), fetched only for the cities in `rent.fetch_cities` and pooled into one model; a ZIP the comps never saw gets the average ZIP effect. Duplexes: essentially none exist at <= $500k built 2011+, so expect zero.
- The API's `address.city` is a mailing city and is wrong for about 14% of listings (e.g. "Weston" for Celina, "Princeton" for McKinney 75071, "Celina" for Aubrey). The pipeline takes the city from the listing URL, which agrees with the zip. Keep it that way, since tax and rent assumptions key on city.
- "Actual" tax rates come from the seller's tax bill and may include homestead exemptions an investor will not get, so treat them as a floor.
- Management fee is one setting, `assumptions.management_fee`: `{"type": "flat", "value": 120}` (dollars per month; the owner's current manager) or `{"type": "percent", "value": 8}` (percent of rent). It applies to every case.
- Change assumptions only in `config.json`, and say which you changed. Add a test for any new screening or math logic.

## Tools (no API credits)
- `python3 -I tools/eval_rent_model.py` - leave-one-out error of the rent estimators on cached comps. Run after changing the rent model.
- `python3 -I tools/diff_runs.py runs/<old> runs/<new>` - new listings, delistings and price changes between two runs (uses `listings_snapshot.csv`).
- What-if runs: copy `config.json`, change filters, and run with `--config other.json --run-name label` so the main report is not overwritten. `config_experiment_2000_2010.json` is an example; it showed homes built 2000-2010 yield worse than 2011+ (best cushion -1.5% vs +5.8%), so the age cutoff is not costing yield.
