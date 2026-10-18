import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.emailer import send_email
from src.env import load_env
from src.report import money, render_html, render_table_page

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def latest_run():
    runs = [p for p in (PROJECT_ROOT / "runs").iterdir() if (p / "report.md").exists()]
    if not runs:
        raise SystemExit("No runs with a report.md found")
    return max(runs, key=lambda p: (p / "report.md").stat().st_mtime)


def build_email(run_dir):
    """Returns (subject, text, html, attachments, has_review). Includes review.md only if it is newer than the report it reviews."""
    shortlist = json.loads((run_dir / "shortlist.json").read_text())
    cfg = json.loads((run_dir / "run_config.json").read_text())
    report, review = run_dir / "report.md", run_dir / "review.md"
    review_text = review.read_text() if review.exists() and review.stat().st_mtime >= report.stat().st_mtime else None
    top = shortlist[0]
    subject = f"Deal screen {run_dir.name}: top pick {top['address']}, {top['city']} (${top['price']:,.0f}, {'+' if top['monthly_cash_flow'] >= 0 else ''}{money(top['monthly_cash_flow'])}/mo)"
    text = report.read_text() + (f"\n\n## Review notes\n{review_text}" if review_text else "")
    extended_path = run_dir / "shortlist_extended.json"
    extended = json.loads(extended_path.read_text()) if extended_path.exists() else shortlist
    attachment = ("deal-screen-table.html", render_table_page(extended, cfg["funnel"], cfg, review_text).encode(), "html")
    return subject, text, render_html(shortlist, cfg["funnel"], cfg, review_text), [attachment], review_text is not None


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
        print("Note: no current review.md in this run, so the email has the table only (the agent review step comes first).")
    if args.dry_run:
        (run_dir / "email.html").write_text(html_body)
        (run_dir / "email_table.html").write_bytes(attachments[0][1])
        print(f"Subject: {subject}\nWrote email.html and email_table.html in {run_dir} (not sent)")
        return 0
    provider = send_email(subject, text, html_body, to=args.to, attachments=attachments)
    print(f"Sent via {provider} to {args.to or os.environ.get('EMAIL_TO')}: {subject}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
