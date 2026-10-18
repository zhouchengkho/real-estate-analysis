import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.emailer import EmailConfigError, send_email
from src.report import render_html
from src.send_report import build_email

HOME = {
    "address": "1 <b>Main</b> St", "city": "McKinney", "url": "https://example.com/a?x=1&y=2", "price": 300000, "beds": 4, "sqft": 2000,
    "estimated_monthly_rent": 2800, "cap_rate_pct": 6.14, "rent_low": 2500, "rent_high": 3100, "monthly_cash_flow": -120, "stress_cash_flow": -500,
    "breakeven_price": 290000, "discount_needed_pct": 3.3, "list_date": "2026-09-01T00:00:00Z", "price_reduced_amount": 5000,
}
CFG = {"assumptions": {"down_payment_pct": 25, "interest_rate_pct": 7.5, "loan_term_years": 30, "vacancy_rate_pct": 5, "maintenance_rate_pct": 8},
       "stress": {"management_rate_pct": 8, "vacancy_rate_pct": 7}, "funnel": "10 listings"}


class TestRenderHtml(unittest.TestCase):
    def test_escapes_listing_text_and_links_the_home(self):
        out = render_html([HOME], "10 listings", CFG)
        self.assertNotIn("<b>Main</b>", out)
        self.assertIn("&lt;b&gt;Main&lt;/b&gt; St", out)
        self.assertIn('href="https://example.com/a?x=1&amp;y=2"', out)
        self.assertIn("-$120", out)

    def test_review_text_is_included_and_escaped(self):
        out = render_html([HOME], "f", CFG, review_text="Watch <script>alert(1)</script>")
        self.assertIn("Review notes", out)
        self.assertNotIn("<script>", out)


class TestEmailLayout(unittest.TestCase):
    def test_cap_rate_column_comes_right_after_cash_flow(self):
        out = render_html([HOME], "f", CFG)
        headers = [h for h in ("Cash flow", "Cap rate", "Stress") if h in out]
        self.assertEqual(headers, ["Cash flow", "Cap rate", "Stress"])
        self.assertLess(out.index(">Cash flow<"), out.index(">Cap rate<"))
        self.assertLess(out.index(">Cap rate<"), out.index(">Stress<"))
        self.assertIn("6.1%", out)

    def test_table_scrolls_sideways_instead_of_shrinking(self):
        out = render_html([HOME], "f", CFG)
        self.assertIn("overflow-x:auto", out)
        self.assertIn("min-width:1250px", out)
        self.assertIn("white-space:nowrap", out)

    def test_body_font_is_at_least_16px(self):
        self.assertIn("font-size:16px", render_html([HOME], "f", CFG))

    def test_stress_definition_is_spelled_out(self):
        out = render_html([HOME], "f", CFG)
        self.assertIn("25th percentile", out)
        self.assertIn("8% property manager", out)


class TestSendEmail(unittest.TestCase):
    def test_resend_payload(self):
        env = {"RESEND_API_KEY": "re_key", "EMAIL_TO": "me@example.com"}
        with mock.patch("src.emailer.requests.post") as post:
            post.return_value.status_code = 200
            self.assertEqual(send_email("Subj", "plain", "<p>html</p>", env=env), "resend")
        kwargs = post.call_args.kwargs
        self.assertEqual(kwargs["json"]["to"], ["me@example.com"])
        self.assertEqual(kwargs["json"]["subject"], "Subj")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer re_key")

    def test_resend_failure_raises_with_reason(self):
        with mock.patch("src.emailer.requests.post") as post:
            post.return_value.status_code = 403
            post.return_value.text = "domain not verified"
            with self.assertRaisesRegex(RuntimeError, "domain not verified"):
                send_email("s", "t", "h", env={"RESEND_API_KEY": "k", "EMAIL_TO": "me@example.com"})

    def test_smtp_path_uses_starttls_and_login(self):
        env = {"SMTP_HOST": "smtp.example.com", "SMTP_USER": "me@example.com", "SMTP_PASSWORD": "pw", "EMAIL_TO": "me@example.com"}
        with mock.patch("src.emailer.smtplib.SMTP") as smtp:
            self.assertEqual(send_email("Subj", "plain", "<p>html</p>", env=env), "smtp")
        server = smtp.return_value
        server.starttls.assert_called_once()
        server.login.assert_called_once_with("me@example.com", "pw")
        sent = server.send_message.call_args.args[0]
        self.assertEqual(sent["To"], "me@example.com")
        self.assertTrue(sent.is_multipart())

    def test_missing_recipient_or_provider_raises(self):
        with self.assertRaises(EmailConfigError):
            send_email("s", "t", "h", env={"RESEND_API_KEY": "k"})
        with self.assertRaises(EmailConfigError):
            send_email("s", "t", "h", env={"EMAIL_TO": "me@example.com"})


class TestBuildEmail(unittest.TestCase):
    def make_run(self, review_newer):
        d = Path(tempfile.mkdtemp()) / "2026-10-18"
        d.mkdir()
        (d / "shortlist.json").write_text(json.dumps([HOME]))
        (d / "run_config.json").write_text(json.dumps(CFG))
        (d / "report.md").write_text("# Report")
        (d / "review.md").write_text("Looks fine")
        now = time.time()
        os.utime(d / "report.md", (now, now))
        os.utime(d / "review.md", (now + 10, now + 10) if review_newer else (now - 10, now - 10))
        return d

    def test_current_review_is_included(self):
        subject, text, html_body, has_review = build_email(self.make_run(review_newer=True))
        self.assertTrue(has_review)
        self.assertIn("Looks fine", text)
        self.assertIn("1 <b>Main</b> St", subject)

    def test_stale_review_is_left_out(self):
        _, text, html_body, has_review = build_email(self.make_run(review_newer=False))
        self.assertFalse(has_review)
        self.assertNotIn("Looks fine", text + html_body)


if __name__ == "__main__":
    unittest.main()
