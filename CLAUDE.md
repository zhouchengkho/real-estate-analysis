# Real estate deal screen

Finds rental-investment candidates in the DFW corridor (Carrollton to Celina/Melissa) using RealtyAPI.io, ranks them, and emails a report.
To run, refresh, review, or email it, use the `deal-screen` skill in `.claude/skills/deal-screen/SKILL.md`. It holds the owner's standing decisions, the cost model, the required review format, and the pitfalls.

Conventions for any agent working here:
- Instructions live in the repo, not in chat. When you change behaviour (assumptions, ranking, email layout, selection), update `SKILL.md` in the same change so a fresh agent can reproduce the report.
- Numbers in reviews and summaries come from the current `runs/<date>/shortlist.json`, never from memory.
- Config and all assumptions: `config.json`. Secrets: `.env` (gitignored; never print or commit). Cached API responses: `cache/` (gitignored).
- API credits are scarce (250/month). State the cost before any live call.
- Tests: `python3 -I -m unittest discover -s tests`. Stdlib plus `requests` only. Commit and push only when the user asks.
