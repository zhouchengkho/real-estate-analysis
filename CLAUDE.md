# Real estate deal screen

Finds rental-investment candidates in the DFW corridor (Carrollton to Celina/Melissa) using RealtyAPI.io.
To run or refresh it, use the `deal-screen` skill in `.claude/skills/deal-screen/SKILL.md`; it covers cost, the agent review step, and pitfalls.

- Config and all assumptions: `config.json`. Secrets: `.env` (gitignored).
- API credits are scarce (250/month); check cost before any live call. Cached API responses live in `cache/` (gitignored, per-kind TTLs in config.json).
- Tests: `python3 -I -m unittest discover -s tests`. Stdlib + `requests` only.
