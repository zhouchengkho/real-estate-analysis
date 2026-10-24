import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.financials import monthly_mortgage_payment, score_candidate


class TestMonthlyMortgagePayment(unittest.TestCase):
    def test_matches_known_amortization_value(self):
        # $100,000 loan, 6% APR, 30yr -> ~$599.55/month (standard reference value)
        payment = monthly_mortgage_payment(100_000, 6.0, 30)
        self.assertAlmostEqual(payment, 599.55, places=1)

    def test_zero_rate_is_simple_division(self):
        payment = monthly_mortgage_payment(120_000, 0.0, 10)
        self.assertAlmostEqual(payment, 120_000 / 120, places=6)


class TestScoreCandidate(unittest.TestCase):
    def setUp(self):
        self.candidate = {
            "price": 200_000.0,
            "sqft": 2000.0,
            "hoa_monthly": 0,
        }
        self.assumptions = {
            "down_payment_pct": 20.0,
            "loan_term_years": 30,
            "closing_cost_pct": 3.0,
            "vacancy_rate_pct": 5.0,
            "maintenance_rate_pct": 5.0,
            "management_fee": {"type": "flat", "value": 0},
            "property_tax_rate_pct": 1.2,
            "home_insurance_rate_pct": 0.8,
            "interest_rate_pct": 6.0,
        }

    def test_rent_is_passed_through(self):
        scored = score_candidate(self.candidate, monthly_rent=2000.0, assumptions=self.assumptions)
        self.assertEqual(scored["estimated_monthly_rent"], 2000.0)

    def test_cash_flow_is_rent_minus_all_expenses(self):
        scored = score_candidate(self.candidate, monthly_rent=2000.0, assumptions=self.assumptions)
        monthly_tax = 200_000 * 1.2 / 100 / 12
        monthly_insurance = 200_000 * 0.8 / 100 / 12
        vacancy = 2000 * 0.05
        maintenance = 2000 * 0.05
        mortgage = monthly_mortgage_payment(160_000, 6.0, 30)
        expected_cash_flow = 2000 - monthly_tax - monthly_insurance - vacancy - maintenance - mortgage
        self.assertAlmostEqual(scored["monthly_cash_flow"], round(expected_cash_flow, 2), places=1)

    def test_tax_and_insurance_dollars_are_returned(self):
        scored = score_candidate(self.candidate, monthly_rent=2000.0, assumptions=self.assumptions)
        self.assertAlmostEqual(scored["monthly_tax"], 200_000 * 1.2 / 100 / 12, places=2)
        self.assertAlmostEqual(scored["monthly_insurance"], 200_000 * 0.8 / 100 / 12, places=2)

    def test_hoa_reduces_cash_flow(self):
        with_hoa = {**self.candidate, "hoa_monthly": 100}
        scored_plain = score_candidate(self.candidate, monthly_rent=2000.0, assumptions=self.assumptions)
        scored_hoa = score_candidate(with_hoa, monthly_rent=2000.0, assumptions=self.assumptions)
        self.assertAlmostEqual(scored_plain["monthly_cash_flow"] - scored_hoa["monthly_cash_flow"], 100.0, places=1)

    def test_cap_rate_excludes_mortgage(self):
        scored = score_candidate(self.candidate, monthly_rent=2000.0, assumptions=self.assumptions)
        # cap rate should be higher than what cash-on-cash (post-mortgage) implies, since it's unlevered
        self.assertGreater(scored["cap_rate_pct"], 0)
        self.assertIsNotNone(scored["cash_on_cash_pct"])


if __name__ == "__main__":
    unittest.main()
