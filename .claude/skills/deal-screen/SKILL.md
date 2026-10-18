---
name: deal-screen
description: Run the DFW rental-investment deal screen end to end - fetch listings via RealtyAPI, screen, estimate rent, score cash flow, then review the shortlist and report. Use when asked to find, refresh, or re-rank investment properties in this repo.
---

# Deal screen

Scripted funnel (`src/pipeline.py`) followed by an agent review of the shortlist. The script cannot judge a listing description; you can. Do both halves.

## Before running
1. Needs `REALTYAPI_API_KEY` in `.env` (copy `.env.example`; never commit `.env`). Python 3 with `requests`; no venv or sudo is available, so use `python3 -I`.
2. Check credits: `.request_budget.json` holds the last vendor-reported usage (plan: 250/month, 1 credit per call, a failed call costs nothing). If it is missing, assume the full 250.
3. Cost: responses are cached in `cache/` (gitignored) with per-kind lifetimes in `config.json` (`cache_ttl_days`): sale searches 1 day, rent comps 30 days, property details 180 days. A fully cold run is about 45 credits (11 sale searches, 5 rent searches, up to 25 detail calls). A repeat run on the same day costs 0, and later runs cost roughly 11 plus any new detail calls. Tell the user the expected cost before any run that will make live calls, and never exceed what they approve. Use `--refresh` only when the user wants everything re-fetched.

## Run
```bash
python3 -I -m unittest discover -s tests      # must pass
python3 -I src/pipeline.py                    # filters, cities, assumptions all live in config.json
```
Outputs in `runs/<date>/`: `report.md` (table), `shortlist.json` (includes full descriptions), `candidates_scored.csv` (detail-pass rows), `screened_out.csv` (why each listing was dropped), `run_config.json`.

Ranking is by rent cushion (estimated rent vs the rent needed to break even), not dollars of cash flow, because dollars just favour the cheapest house. `Stress` is cash flow with 8% management, 7% vacancy and 3% lower rent; a pick that is only positive in the base case is marginal. Rent has about 11% typical error, so neighbouring ranks are not meaningfully different.

## Agent review (required, not optional)
Read `shortlist.json`. For each listing check the description for what numbers cannot show, and write findings to `runs/<date>/review.md`:
- Not actually rentable: lot sale, auction, tear-down, fire/flood/foundation damage, currently tenant-occupied on a lease, under construction.
- Cost surprises: MUD/PID/special-district taxes, high or unknown HOA, builder incentives that need a specific lender (price may not be real).
- Suspicious data: a big `estimate_gap_pct` is usually a bad value estimate, not a bargain (it is blanked for new builds). Flags in the report (`HOA assumed`, `MUD/PID?`, `tenant?`, `N identical`, `incentives`) each need a sentence from you.
- Leverage: days listed (`list_date`), price reductions, "motivated seller".
Then report the top picks, state plainly if nothing cash-flows (at 25% down / 7.5% almost nothing does), list what is unverified, and give the cost in credits that you spent.

## Hard rules and known pitfalls
- Do NOT scrape Redfin or Zillow, use browser automation on them, or try to get past their CAPTCHA/WAF. All data comes through RealtyAPI. This was decided deliberately.
- Use `realtor.realtyapi.io` (src/realtor_client.py). The `redfin.realtyapi.io` rental search returns no prices and is useless for rent; Redfin sale search works but lacks descriptions.
- Never send `page=1` explicitly. Back-to-back calls can return a spurious `401 Not enough credits`; `_get` already retries with backoff. Do not "fix" it by spending credits.
- Tax: the real rate (tax / assessment) is used only for homes built 2023 or earlier with a plausible rate; newer homes use per-city assumptions in `config.json` because their tax history is land-only. MUD/PID district taxes are invisible to the data (the report flags when the description mentions them). A missing HOA is imputed at `hoa_default_monthly` and flagged `HOA assumed`. State these limits whenever you show cash flow.
- Rent is the median of asking-rent comps (fresh listings, built 2011+; not achieved rents). Comps are fetched only for the cities in `rent.fetch_cities`; other cities use the pooled comps. Duplexes: essentially none exist at <= $500k built 2011+, so expect zero.
- The API's `address.city` is a mailing city and is wrong for about 14% of listings (e.g. "Weston" for Celina, "Princeton" for McKinney 75071, "Celina" for Aubrey). The pipeline takes the city from the listing URL, which agrees with the zip. Keep it that way, since tax and rent assumptions key on city.
- "Actual" tax rates come from the seller's tax bill and may include homestead exemptions an investor will not get, so treat them as a floor.
- Change assumptions only in `config.json`, and say which you changed. Add a test for any new screening or math logic.
