import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.emailer import EmailConfigError, send_email
from src.report import render_html, render_table_page
from src.send_report import build_email

HOME = {
    "address": "1 <b>Main</b> St", "city": "McKinney", "url": "https://example.com/a?x=1&y=2", "price": 300000, "beds": 4, "sqft": 2000,
    "estimated_monthly_rent": 2800, "cap_rate_pct": 6.14, "rent_low": 2500, "rent_high": 3100, "monthly_cash_flow": -120, "stress_cash_flow": -500,
    "breakeven_price": 290000, "monthly_tax": 470.0, "monthly_insurance": 225.0, "discount_needed_pct": 3.3, "list_date": "2026-09-01T00:00:00Z", "price_reduced_amount": 5000,
    "year_built": 2025, "hoa_monthly": 53, "tax_rate_pct": 1.85, "tax_source": "city assumption", "rent_cushion_pct": 5.8, "cash_on_cash_pct": 4.2,
}
CFG = {"assumptions": {"down_payment_pct": 25, "interest_rate_pct": 7.5, "loan_term_years": 30, "vacancy_rate_pct": 5, "maintenance_rate_pct": 8, "management_fee": {"type": "flat", "value": 120},
                       "closing_cost_pct": 3, "home_insurance": {"type": "percent", "value": 0.6}},
       "stress": {"vacancy_rate_pct": 7}, "funnel": "10 listings"}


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


class TestEmailBodyIsReadableOnAPhone(unittest.TestCase):
    def test_body_uses_cards_not_a_wide_table(self):
        out = render_html([HOME], "f", CFG)
        self.assertNotIn("<table", out)
        self.assertIsNone(re.search(r"min-width:([5-9]\d\d|\d{4,})px", out), "no wide fixed-width element in the phone body")

    def test_card_shows_the_key_numbers_in_large_type(self):
        out = render_html([HOME], "f", CFG)
        for label in ("Cash-on-cash", "Cash flow / mo", "Cap rate", "Worst case / mo", "Est. rent / mo", "Property tax / mo", "Insurance / mo", "HOA / mo"):
            self.assertIn(label, out)
        self.assertIn("6.1%", out)
        self.assertIn("font-size:21px", out)

    def test_card_shows_a_location_line_when_there_is_location_data(self):
        out = render_html([{**HOME, "schools": {"district": "Prosper Independent School District", "elementary": 9, "middle": 8, "high": 7},
                            "flood_zone": "X (unshaded)"}], "f", CFG)
        self.assertIn("<b>Location:</b>", out)
        self.assertIn("Prosper ISD, nearest rated schools 9/8/7", out)
        self.assertNotIn("<b>Location:</b>", render_html([HOME], "f", CFG))

    def test_location_text_is_escaped(self):
        out = render_html([{**HOME, "schools": {"district": "<b>X</b> Independent School District", "elementary": 1}}], "f", CFG)
        self.assertNotIn("<b>X</b> ISD", out)

    def test_card_drops_zero_cash_flow_price_and_shows_tax_and_insurance_in_dollars(self):
        out = render_html([HOME], "f", CFG)
        self.assertNotIn("Zero cash-flow price", out)
        self.assertIn("Property tax / mo", out)
        self.assertIn("$470", out)
        self.assertIn("1.85% of price, assumed (city assumption)", out)
        self.assertIn("Insurance / mo", out)
        self.assertIn("$225", out)
        self.assertIn("0.90% of price, estimated", out)

    def test_card_still_renders_for_an_older_run_without_the_dollar_fields(self):
        old = {k: v for k, v in HOME.items() if k not in ("monthly_tax", "monthly_insurance")}
        old["tax_rate_pct"] = 1.9                                    # 300,000 x 1.9% / 12 = $475
        out = render_html([old], "f", CFG)
        self.assertIn("Property tax / mo", out)
        self.assertIn("$475", out)
        self.assertIn("n/a", out)

    def test_cap_rate_follows_cash_flow_in_the_card(self):
        out = render_html([HOME], "f", CFG)
        self.assertLess(out.index("Cash-on-cash"), out.index("Cash flow / mo"))
        self.assertLess(out.index("Cash flow / mo"), out.index("Cap rate"))
        self.assertLess(out.index("Cap rate"), out.index("Worst case / mo"))

    def test_stress_is_called_worst_case_and_explained(self):
        out = render_html([HOME], "f", CFG)
        self.assertNotIn("Stress", out)
        self.assertIn("Worst case", out)
        self.assertIn("25th percentile", out)
        self.assertIn("$120/month management fee", out)
        self.assertIn("not a disaster", out)


class TestTablePage(unittest.TestCase):
    def test_wide_table_scrolls_and_has_extra_columns(self):
        out = render_table_page([HOME], "f", CFG)
        self.assertIn("overflow-x:auto", out)
        self.assertIn("min-width:3250px", out)
        for header in ("Built", "Tax %", "Tax source", "Price cut", "Worst case"):
            self.assertIn(f">{header}</th>", out)
        self.assertLess(out.index(">Cash flow</th>"), out.index(">Cap rate</th>"))
        self.assertLess(out.index(">Cap rate</th>"), out.index(">Worst case</th>"))
        self.assertTrue(out.startswith("<!doctype html>"))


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

    def test_resend_attachment_is_base64_encoded(self):
        import base64
        env = {"RESEND_API_KEY": "re_key", "EMAIL_TO": "me@example.com"}
        with mock.patch("src.emailer.requests.post") as post:
            post.return_value.status_code = 200
            send_email("s", "t", "h", env=env, attachments=[("table.html", b"<table></table>", "html")])
        att = post.call_args.kwargs["json"]["attachments"]
        self.assertEqual(att[0]["filename"], "table.html")
        self.assertEqual(base64.b64decode(att[0]["content"]), b"<table></table>")

    def test_smtp_attachment_is_attached(self):
        env = {"SMTP_HOST": "smtp.example.com", "SMTP_USER": "me@example.com", "SMTP_PASSWORD": "pw", "EMAIL_TO": "me@example.com"}
        with mock.patch("src.emailer.smtplib.SMTP") as smtp:
            send_email("s", "t", "<p>h</p>", env=env, attachments=[("table.html", b"<table></table>", "html")])
        sent = smtp.return_value.send_message.call_args.args[0]
        names = [part.get_filename() for part in sent.iter_attachments()]
        self.assertEqual(names, ["table.html"])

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
        subject, text, html_body, attachments, has_review = build_email(self.make_run(review_newer=True))
        self.assertTrue(has_review)
        self.assertIn("Looks fine", text)
        self.assertIn("1 <b>Main</b> St", subject)
        self.assertEqual(attachments[0][0], "deal-screen-table.html")

    def test_generated_facts_are_always_included_even_without_judgment_notes(self):
        d = self.make_run(review_newer=False)
        (d / "review_facts.md").write_text("Bottom line: facts here")
        _, text, html_body, attachments, has_notes = build_email(d)
        self.assertFalse(has_notes)
        self.assertIn("Bottom line: facts here", text)
        self.assertIn("Bottom line: facts here", html_body)
        self.assertNotIn("Looks fine", text)

    def test_judgment_notes_follow_the_facts_when_current(self):
        d = self.make_run(review_newer=True)
        (d / "review_facts.md").write_text("Bottom line: facts here")
        _, text, _, _, has_notes = build_email(d)
        self.assertTrue(has_notes)
        self.assertLess(text.index("Bottom line: facts here"), text.index("Judgment notes:"))
        self.assertIn("Looks fine", text)

    def test_stale_review_is_left_out(self):
        _, text, html_body, attachments, has_review = build_email(self.make_run(review_newer=False))
        self.assertFalse(has_review)
        self.assertNotIn("Looks fine", text + html_body)


if __name__ == "__main__":
    unittest.main()
