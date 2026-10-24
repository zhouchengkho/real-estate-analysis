import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from whatif import breakeven_cap_rate, load, rescore, scenarios, summarize

ASSUMPTIONS = {
    "down_payment_pct": 25.0, "loan_term_years": 30, "interest_rate_pct": 7.5, "closing_cost_pct": 3.0, "vacancy_rate_pct": 5.0,
    "maintenance_rate_pct": 8.0, "management_fee": {"type": "flat", "value": 120}, "home_insurance": {"type": "percent", "value": 0.9},
    "property_tax_rate_pct": 2.0,
}
ROWS = [
    {"address": "A", "city": "X", "neighborhood": "1", "price": 300000.0, "rent": 3000.0, "tax_rate_pct": 1.8, "hoa_monthly": 50.0, "year_built": 2022},
    {"address": "B", "city": "X", "neighborhood": "2", "price": 400000.0, "rent": 2600.0, "tax_rate_pct": 2.0, "hoa_monthly": 50.0, "year_built": 2022},
]


class TestWhatIf(unittest.TestCase):
    def test_breakeven_cap_rate_is_the_annual_mortgage_constant_on_the_loan_share(self):
        self.assertAlmostEqual(breakeven_cap_rate(ASSUMPTIONS), 6.29, delta=0.02)
        self.assertLess(breakeven_cap_rate({**ASSUMPTIONS, "interest_rate_pct": 6.0}), breakeven_cap_rate(ASSUMPTIONS))

    def test_a_lower_rate_or_price_or_a_higher_rent_improves_every_home(self):
        base = rescore(ROWS, ASSUMPTIONS)
        for better in (rescore(ROWS, {**ASSUMPTIONS, "interest_rate_pct": 6.0}), rescore(ROWS, ASSUMPTIONS, price_factor=0.9), rescore(ROWS, ASSUMPTIONS, rent_factor=1.1)):
            self.assertTrue(all(b["monthly_cash_flow"] > a["monthly_cash_flow"] for a, b in zip(base, better)))

    def test_summary_counts_homes_and_distinct_neighborhoods(self):
        rows = ROWS + [{**ROWS[0], "address": "C"}]          # a second positive home in neighborhood 1
        s = summarize(rescore(rows, ASSUMPTIONS))
        positive = [r for r in rescore(rows, ASSUMPTIONS) if r["monthly_cash_flow"] > 0]
        self.assertEqual((s["homes"], s["neighborhoods"]), (len(positive), len({p["neighborhood"] for p in positive})))
        self.assertEqual(s["homes"], 2)
        self.assertEqual(s["neighborhoods"], 1)

    def test_scenarios_do_not_mutate_the_base_assumptions(self):
        before = json.dumps(ASSUMPTIONS, sort_keys=True)
        for _, assumptions, kwargs in scenarios(ASSUMPTIONS):
            rescore(ROWS, assumptions, **kwargs)
        self.assertEqual(json.dumps(ASSUMPTIONS, sort_keys=True), before)

    def test_load_reads_a_run_folder(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "run_config.json").write_text(json.dumps({"assumptions": ASSUMPTIONS}))
        with (folder / "listings_snapshot.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["address", "city", "neighborhood", "price", "estimated_monthly_rent", "tax_rate_pct", "hoa_monthly", "year_built"])
            w.writeheader()
            w.writerow({"address": "A", "city": "X", "neighborhood": "1", "price": "300000", "estimated_monthly_rent": "2800", "tax_rate_pct": "1.8", "hoa_monthly": "", "year_built": "2022.0"})
        rows, assumptions = load(folder)
        self.assertEqual((rows[0]["price"], rows[0]["hoa_monthly"], rows[0]["year_built"]), (300000.0, 0.0, 2022))
        self.assertEqual(assumptions["interest_rate_pct"], 7.5)


if __name__ == "__main__":
    unittest.main()
