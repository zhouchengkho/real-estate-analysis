---
name: deal-screen
description: Run the DFW rental-investment deal screen end to end - fetch listings via RealtyAPI, screen, estimate rent, score cash flow, write the agent review of the shortlist, and email the report. Use when asked to find, refresh, re-rank, review, or email investment properties in this repo.
---

# Deal screen

A scripted funnel (`src/pipeline.py`) followed by an agent review of the shortlist. The script cannot judge a listing description; you can. Do both halves, in this order:

1. Check credits and cost (below), then run the tests.
2. `python3 -I src/pipeline.py` (writes `runs/<date>/`; add `--offline` to guarantee it cannot spend credits).
3. Write `runs/<date>/review.md` (judgment notes only; the facts are generated), using numbers read from the files after the final run.
4. If asked: `python3 -I src/send_report.py --dry-run`, then send.
5. Commit or push only if the user asks.

Everything you need is in this repo. Never rely on remembered conversation: read the numbers from the files, and if you change behaviour, update this skill in the same change.

## Standing decisions by the owner (do not undo without asking)
- Corridor and filters live in `config.json`: Carrollton, Richardson, Plano, Frisco, McKinney, Allen, Prosper, Celina, Melissa; houses at or under $500k built 2011 or later. Homes from 2000-2010 were tested and yield worse, so the age cutoff stays. Duplexes essentially do not exist in this range, so expect none.
- Show the **top 12 only**, in the email and the attachment. A longer list was tried and rejected to avoid analysis paralysis. Do not add "near miss" lists.
- Underwriting: 25% down, 7.5%, 30 years, 3% closing, 5% vacancy, insurance 0.9% of price. Management fee is one setting, `assumptions.management_fee`: `{"type": "flat", "value": 120}` (the owner's manager charges $120/month) or `{"type": "percent", "value": 8}`. It is included in every case.
- Maintenance reserve depends on age (`assumptions.maintenance_by_age`): 4% of rent for homes up to 3 years old, 8% for 4-8 years, 12% for 9+ years. The owner wants older homes demoted: a 2014 house should not get the same repair allowance as a new build. Age = current year minus year built. There is no roof/HVAC inspection data, so say this is a bracket, not a measurement.
- Naming: the pessimistic cash-flow column is called **Worst case** (internally `stress_cash_flow`). Never call it "stress" in anything the owner reads. Definition: rent at the model's 25th percentile plus 7% vacancy; it is a pessimistic case, not a disaster and not a repair cost.
- Ranking is by **rent cushion** (estimated rent divided by break-even rent, minus 1), not dollars of cash flow, because dollars favour expensive houses. Cap rate, days listed, price cuts, incentives and the zero-cash-flow price are displayed but do not affect rank.
- Privacy: the GitHub repo is private and `.env` must never be committed (`.gitignore` covers `.env*` except `.env.example`). Do not print secrets. Commit and push only when the user asks.
- No scraping of Redfin or Zillow, no browser automation on them, no getting past their CAPTCHA/WAF. All data comes through RealtyAPI.

## Before running
1. Needs `REALTYAPI_API_KEY` in `.env` (copy `.env.example`). Python 3 with `requests`; no venv or sudo, so use `python3 -I`.
2. Credits: `.request_budget.json` has the last vendor-reported usage (plan: 250/month, 1 credit per call, failed calls cost nothing). If missing, assume the full 250.
3. Use `python3 -I src/pipeline.py --offline` whenever you expect everything to be cached: it stops with a message instead of spending a credit if anything is missing or expired. Without it, a stale cache silently spends credits.
4. Cost: responses are cached in `cache/` (gitignored) with lifetimes in `config.json` (`cache_ttl_days`): sale searches 1 day, rent comps 30 days, property details 180 days. A fully cold run is about 45 credits (11 sale searches, 5 rent searches, up to 25 detail calls). Cache labels include price and year filters, so changing those re-fetches. A repeat run on the same day costs 0; later runs cost roughly 11 plus any new detail calls. Tell the user the expected cost before any run that makes live calls, and never exceed what they approve. `--refresh` re-fetches everything; use it only if asked.

## What the pipeline does
- Rent: `RentModel` regression (log size, beds, build year, ZIP; about 10% leave-one-out error; the bedroom coefficient is ~0, so rent is driven by size, year and ZIP and a wrong bedroom count barely matters) on asking-rent comps (listed within 90 days, built 2011+, from the cities in `rent.fetch_cities`), giving a median and a 25th-75th percentile band. A ZIP the comps never saw gets the average ZIP effect.
- Tax: the real rate (tax / assessment) from `/details/byid` only for homes built 2023 or earlier with a rate of at least 1.5%; otherwise the per-city assumption (new builds' tax history is land-only). Actual rates come from the seller's bill and may include homestead exemptions an investor will not get, so treat them as a floor. MUD/PID taxes are invisible to the data. A missing HOA is imputed at `hoa_default_monthly` and flagged `HOA assumed`.
- Selection for real tax/HOA data (`src/selection.py`): all ~630 screened listings get a cheap score, plus a best-case cushion (lowest believable tax, no HOA). Detail calls run in order of best case and stop when the next listing's best case is below the 12th-best real cushion, so no unchecked listing can reach the top 12. The report states if the cap (`detail_check.max`) stopped it first. This covers tax/HOA only; rent is good to about 10%, so ranks past the first few are close to a tie.
- Cities: the API's `address.city` is a mailing city and is wrong for about 14% of listings; the pipeline takes the city from the listing URL, which agrees with the zip. Keep it that way, since tax and rent assumptions key on city.
- Duplicates: identical builder homes (same city, beds, sqft, price) collapse to one; one listing per builder floor plan is kept in the shortlist.

Outputs in `runs/<date>/`: `report.md`, `review_facts.md`, `shortlist.json` (full descriptions, `days_listed`), `candidates_scored.csv`, `screened_out.csv`, `listings_snapshot.csv`, `run_config.json`.

## Review: what is scripted and what is yours
Anything rule-based is generated by `src/review_facts.py` into `runs/<date>/review_facts.md` on every pipeline run, so it is always current and deterministic: the bottom line (how many homes are positive in the base case, the worst-case range, the "where to negotiate, not where to buy" framing), one fact line per home (age, days listed, price cuts, HOA and tax source, zero-cash-flow price versus list) and mechanical cautions (completion unverified for this year's builds, HOA/tax assumed, lender incentive, at the price ceiling, same builder plan, MUD/PID or tenant wording, listing price more than 15% above Realtor's value estimate, value estimate far above list, bedroom count in the text lower than the listing's, motivated-seller wording, raised repair reserve for older homes). The email includes this file automatically. Do not retype these facts, and extend the script (with a test) if you find another rule-based check.

Your part is only what a script cannot judge, written to `runs/<date>/review.md` as short **judgment notes** (target 150-250 words, plain prose; a soft cap):
- Read each shortlisted description in `shortlist.json` for things regexes miss: damage, repairs, foundation/flood, odd layouts, unusual restrictions, a seller's tone ("motivated"), anything that makes the numbers misleading, and anything the scripted cautions got wrong (say so).
- Say which one to three homes you would look at first and why, using the generated facts (leverage, actual versus assumed data, age).
- Any number you quote must come from `shortlist.json` or `review_facts.md` as they are now, never from memory or an earlier run. If you rerun the pipeline, re-read before writing.
- State what is unverified and the credits spent (the pipeline prints `API credits: N live calls this run`).
If you have nothing to add, write one sentence saying you read the descriptions and found nothing the facts missed. `review.md` older than `report.md` is left out of the email automatically.

## Email (only when the user asks, or after a scheduled run)
The email body is one large card per home: a wide table gets shrunk to unreadable by Gmail's phone app. The full table (more columns) is attached as `deal-screen-table.html` to open in a browser. The generated review facts are always in the email; your `review.md` is added after them only if it is newer than `report.md` (so after any rerun, re-verify and rewrite it).
```bash
python3 -I src/send_report.py --dry-run     # writes runs/<date>/email.html and email_table.html, sends nothing
python3 -I src/send_report.py               # sends the most recent run to EMAIL_TO
```
Needs `EMAIL_TO` plus either `RESEND_API_KEY` (its default sender can only email the Resend account's own address) or `SMTP_HOST`/`SMTP_USER`/`SMTP_PASSWORD` (Gmail needs a 16-letter app password; the owner uses this). Sending is outbound mail: do it only when asked.

## Pitfalls
- Use `realtor.realtyapi.io` (`src/realtor_client.py`). The `redfin.realtyapi.io` rental search returns no prices; Redfin sale search works but lacks descriptions.
- Never send `page=1` explicitly. Back-to-back calls can return a spurious `401 Not enough credits`; `_get` retries with backoff. Do not "fix" it by spending credits.
- If saving API responses as test fixtures, strip embedded Google API keys (`AIza...`) and URL signatures first.
- Change assumptions only in `config.json`, say which you changed, and add a test for any new math or screening logic. Run the tests before and after.

## Tools (no API credits)
- `python3 -I tools/eval_rent_model.py`: leave-one-out error of rent estimators on cached comps; run after changing the rent model.
- `python3 -I tools/diff_runs.py runs/<old> runs/<new>`: new listings, delistings and price changes between runs.
- What-if runs: copy `config.json`, change it, run with `--config other.json --run-name label` so the main report is not overwritten (`config_experiment_2000_2010.json` is an example).
