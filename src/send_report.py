import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.emailer import send_email
from src.env import load_env
from src.explorer import render_explorer
from src.report import money, render_html, render_table_page

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def latest_run():
    runs = [p for p in (PROJECT_ROOT / "runs").iterdir() if (p / "report.md").exists()]
    if not runs:
        raise SystemExit("No runs with a report.md found")
    return max(runs, key=lambda p: (p / "report.md").stat().st_mtime)


def build_email(run_dir):
    """Returns (subject, text, html, attachments, has_notes).

    The generated review facts (review_facts.md, always current) go in every email. The agent's judgment notes (review.md) are
    added only if newer than the report they review.
    """
    shortlist = json.loads((run_dir / "shortlist.json").read_text())
    cfg = json.loads((run_dir / "run_config.json").read_text())
    report, review = run_dir / "report.md", run_dir / "review.md"
    notes = review.read_text().strip() if review.exists() and review.stat().st_mtime >= report.stat().st_mtime else None
    facts_path = run_dir / "review_facts.md"
    facts = facts_path.read_text().strip() if facts_path.exists() else ""
    review_text = "\n\n".join(part for part in (facts, f"Judgment notes:\n{notes}" if notes else "") if part) or None
    top = shortlist[0]
    subject = f"Deal screen {run_dir.name}: top pick {top['address']}, {top['city']} (${top['price']:,.0f}, {'+' if top['monthly_cash_flow'] >= 0 else ''}{money(top['monthly_cash_flow'])}/mo)"
    text = report.read_text() + (f"\n\n## Review notes\n{review_text}" if review_text else "")
    requested_path = run_dir / "requested.json"
    requested = json.loads(requested_path.read_text()) if requested_path.exists() else []
    attachments = [("deal-screen-table.html", render_table_page(shortlist, cfg["funnel"], cfg, review_text).encode(), "html"),
                   ("deal-explorer.html", render_explorer(shortlist, requested, cfg).encode(), "html")]
    return subject, text, render_html(shortlist, cfg["funnel"], cfg, review_text, requested), attachments, notes is not None


def main():
    p = argparse.ArgumentParser(description="Email a run's report (and agent review, if current) to yourself.")
    p.add_argument("--run", help="Run folder, e.g. runs/2026-10-18 (default: most recent)")
    p.add_argument("--to", help="Override EMAIL_TO")
    p.add_argument("--dry-run", action="store_true", help="Write email.html into the run folder instead of sending")
    args = p.parse_args()

    load_env(str(PROJECT_ROOT / ".env"))
    run_dir = Path(args.run) if args.run else latest_run()
    subject, text, html_body, attachments, has_review = build_email(run_dir)
    if not has_review:
        print("Note: no current review.md (agent judgment notes) in this run; the email has the generated review facts only.")
    if args.dry_run:
        (run_dir / "email.html").write_text(html_body)
        (run_dir / "email_table.html").write_bytes(attachments[0][1])
        (run_dir / "email_explorer.html").write_bytes(attachments[1][1])
        print(f"Subject: {subject}\nWrote email.html, email_table.html and email_explorer.html in {run_dir} (not sent)")
        return 0
    provider = send_email(subject, text, html_body, to=args.to, attachments=attachments)
    print(f"Sent via {provider} to {args.to or os.environ.get('EMAIL_TO')}: {subject}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
