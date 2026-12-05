import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.breakdown import cash_flow_lines, explorer_inputs, render_breakdown_html
from src.explorer import PAGE, render_explorer

JS_FLAG = 'document.documentElement.classList.add("js");'
from src.financials import score_candidate

CFG = json.loads((ROOT / "config_pittsburgh.json").read_text())
A = {**CFG["assumptions"], "property_tax_rate_pct": 3219 / 285000 * 100}
LISTING = {"property_id": "9370696574", "address": "3626-3628 Perrysville Ave", "city": "Observatory Hill/Perry North 15214", "url": "https://x",
           "price": 285000, "year_built": 1920, "beds": 6, "sqft": 2736, "units": 2, "owner_utilities_monthly": 250, "hoa_monthly": 0}


def scored(rent=2795):
    c = score_candidate(LISTING, monthly_rent=rent, assumptions=A)
    return {**c, "tax_rate_pct": A["property_tax_rate_pct"], "tax_source": "actual", "hoa_source": "assumed", "rent_low": 2500, "rent_high": 3100,
            "stress_cash_flow": -300, "rent_note": "in-place leases"}


class TestCashFlowLines(unittest.TestCase):
    def test_lines_reproduce_the_ranking_numbers(self):
        c = scored()
        rent, expenses, noi, mortgage, cash_flow, s = cash_flow_lines(explorer_inputs(c, CFG))
        self.assertAlmostEqual(cash_flow, c["monthly_cash_flow"], delta=1)
        self.assertAlmostEqual(s["cap_rate_pct"], c["cap_rate_pct"], delta=0.02)
        self.assertAlmostEqual(s["cash_on_cash_pct"], c["cash_on_cash_pct"], delta=0.02)
        self.assertAlmostEqual(mortgage, c["mortgage_payment"], delta=0.01)
        self.assertEqual(dict(expenses)["Owner-paid utilities"], 250)

    def test_breakeven_price_zeroes_cash_flow_in_both_tax_regimes(self):
        for follows in (False, True):
            i = {**explorer_inputs(scored(), CFG), "tax_follows_price": follows}
            b = cash_flow_lines(i)[5]["breakeven_price"]
            at = {**i, "price": b, "tax_annual": i["tax_annual"] * b / i["price"] if follows else i["tax_annual"]}
            self.assertAlmostEqual(cash_flow_lines(at)[4], 0, places=4)

    def test_email_table_lists_each_line(self):
        out = render_breakdown_html({**scored(), "address": "1 <b>Main</b>"}, CFG)
        for label in ("Rent", "Repairs and capex reserve", "Owner-paid utilities", "Net operating income", "Mortgage", "Cash flow", "in-place leases"):
            self.assertIn(label, out)
        self.assertIn("1 &lt;b&gt;Main&lt;/b&gt;", out)
        self.assertNotIn("<script", out)


class TestExplorer(unittest.TestCase):
    def test_data_cannot_close_the_script_tag(self):
        page = render_explorer([{**scored(), "address": "</script><b>x"}], [], CFG)
        self.assertEqual(page.count("</script>"), 1)
        self.assertIn("<\\/script>", page)

    def test_requested_homes_come_first_without_duplicates(self):
        other = {**scored(), "property_id": "2", "address": "Other St"}
        page = render_explorer([other, scored()], [{**scored(), "requested": True}], CFG)
        homes = json.loads(re.search(r"const HOMES = (\[.*?\]);\n", page, re.S).group(1).replace("<\\/", "</"))
        self.assertEqual([h["address"] for h in homes], ["3626-3628 Perrysville Ave", "Other St"])
        self.assertTrue(homes[0]["requested"])

    def test_page_reads_without_scripts(self):
        page = render_explorer([scored()], [], CFG)
        static = page.split('<div id="static">')[1].split('<div class="grid live">')[0]
        self.assertIn("3626-3628 Perrysville Ave", static)
        self.assertIn(f'{scored()["monthly_cash_flow"]:,.0f}'.lstrip("-"), static)
        self.assertIn("Open in", static)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_javascript_matches_python(self):
        script = PAGE.split("<script>")[1].split("let cur=")[0].replace("__DATA__", "[]").replace(JS_FLAG, "")
        for change in ({}, {"rate_pct": 6.0, "rent": 3000}, {"tax_follows_price": True, "price": 250000, "management_flat": 120, "management_pct": 0}):
            inputs = {**explorer_inputs(scored(), CFG), **change}
            js = script + f"\nconst r = compute({json.dumps(inputs)}); console.log(JSON.stringify([r.cf, r.cap, r.coc, r.noi]));"
            cf, cap, coc, noi = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
            _, _, py_noi, _, py_cf, s = cash_flow_lines(inputs)
            self.assertAlmostEqual(cf, py_cf, places=6)
            self.assertAlmostEqual(noi, py_noi, places=6)
            self.assertAlmostEqual(cap, s["cap_rate_pct"], places=6)
            self.assertAlmostEqual(coc, s["cash_on_cash_pct"], places=6)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_javascript_breakeven_price_zeroes_cash_flow(self):
        script = PAGE.split("<script>")[1].split("let cur=")[0].replace("__DATA__", "[]").replace(JS_FLAG, "")
        for follows in (False, True):
            inputs = {**explorer_inputs(scored(), CFG), "tax_follows_price": follows}
            js = script + f"""
const i = {json.dumps(inputs)}; const b = compute(i).breakeven;
const at = {{...i, price: b, tax_annual: i.tax_follows_price ? i.tax_annual * b / i.price : i.tax_annual}};
console.log(JSON.stringify(compute(at).cf));"""
            self.assertAlmostEqual(json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout), 0, places=4)


class TestRequestedBreakdowns(unittest.TestCase):
    def test_stated_rent_replaces_the_estimate_and_missing_homes_are_skipped(self):
        from src.pipeline import requested_breakdowns
        row = {**scored(2600), "estimated_monthly_rent": 2600}
        cfg = {**CFG, "assumptions": A}
        out = requested_breakdowns([{"property_id": "9370696574", "rent": 2795, "rent_note": "leases"}, {"property_id": "nope"}],
                                   [row], [], [], None, cfg, None, None, None)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["estimated_monthly_rent"], 2795)
        self.assertAlmostEqual(out[0]["monthly_cash_flow"], scored(2795)["monthly_cash_flow"], delta=1)
        self.assertAlmostEqual(out[0]["rent_low"], 2500 * 2795 / 2600, places=0)
        self.assertEqual(out[0]["rent_note"], "leases")


if __name__ == "__main__":
    unittest.main()
