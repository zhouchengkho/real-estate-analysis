# Real estate deal screen

Finds rental-investment candidates using RealtyAPI.io, ranks them, and emails a report with an interactive cash-flow explorer. Markets: the DFW corridor (`config.json`) and Pittsburgh (`config_pittsburgh.json`); a new metro is a new config. Human setup steps are in `README.md`.
To run, refresh, review, or email it, use the `deal-screen` skill in `.claude/skills/deal-screen/SKILL.md`. It holds the owner's standing decisions, the cost model, the required review format, and the pitfalls.

Conventions for any agent working here:
- Instructions live in the repo, not in chat. When you change behaviour (assumptions, ranking, email layout, selection), update `SKILL.md` in the same change so a fresh agent can reproduce the report.
- Numbers in reviews and summaries come from the current `runs/<date>/shortlist.json`, never from memory.
- Config and all assumptions: `config.json` (Dallas) or `config_pittsburgh.json`. Secrets: `.env` (gitignored; never print or commit). Cached API responses: `cache/` (gitignored).
- API credits cost money and belong to whoever's key is in `.env`. Check `.request_budget.json` (vendor-reported usage) and state the cost before any live call.
- Tests: `python3 -I -m unittest discover -s tests`. Stdlib plus `requests` only. Commit and push only when the user asks.
- This repo is PUBLIC. Never commit credentials or personal information (keys, signed URLs, `.env`, `cache/`, personal emails, phones, addresses). Scan the staged diff before every commit, use the GitHub noreply author email, and ask if anything looks personal. See "Privacy" in `SKILL.md`.
